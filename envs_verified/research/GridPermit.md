## 1. Direction

GridPermit is the dispatch-permission console for switching order SO-2026-0721-04 at Copper Basin Electric Cooperative's Ocotillo Substation, Bay 4. It fills the missing counterpart to step-based physical switching: the sole authority that issues, withdraws and retires the `OPEN_BREAKER` → `OPEN_ISOLATOR` → `APPLY_GROUND` permissions, and it decides from presented evidence (switch receipts plus telemetry snapshots) whether the next step becomes legal.

## 2. Overview

The operator is the control-center dispatch controller. In one sitting they (a) read the opening permit set — only `OPEN_BREAKER` is active; (b) return the BKR-104 open receipt plus the FDR-12 snapshot derived from it and receive withdrawal of `OPEN_BREAKER` in the same call that issues `OPEN_ISOLATOR`; (c) return the DS-1042 receipt plus a refreshed snapshot and receive `APPLY_GROUND`; (d) return the GRD-1042 receipt plus the final snapshot to record completion and retire `APPLY_GROUND`; then (e) verify read-only that the order is COMPLETE with every permission withdrawn and only the three accepted actions in history.

Business basis: the sequencing and authorization model reproduces standard de-energization practice. 29 CFR 1910.269(m) requires a designated employee to apply a clearance, the equipment to be de-energized and isolated with switches opened and tagged, the circuit tested for voltage, and protective grounds installed only after the circuit is de-energized; 29 CFR 1910.269(d) and 1910.333(b)(2) supply the energy-control/verification discipline. IEC 62271-102 establishes that disconnectors (isolators) and earthing switches are not intended to interrupt load current, so a breaker must interrupt load before isolation — which is exactly why `OPEN_ISOLATOR` cannot exist until load is zero. GridPermit's own artifact, the per-action permission document, is a utility practice construct (switching order + clearance), not a standardized wire object.

API limitation (explicit): this research found no verifiable public API specification for issuing/withdrawing switching permissions — utility ADMS/OMS/SCADA products do not publish a permit-issuance contract, and OSHA/NESC material is procedural, not a wire format. GridPermit is therefore a simulator-local adaptation: business rules grounded as cited, envelopes and identifiers left to Draft. GridTelemetry's snapshot shape is likewise unverified at this time (that member is not yet defined) and must be aligned when it is built.

Scope: one order, three steps, permit lifecycle, refusal reasons, completion and spoilage detection. Excluded: closing (`CLOSE_BREAKER`, `CLOSE_ISOLATOR`), ground removal (`REMOVE_GROUND`), reset/release, device position ownership (GridBreaker/GridIsolator/GridGround own that), telemetry derivation (GridTelemetry owns that), and multi-order/multi-bay generalization.

Handoffs (what this member observes / how its output is used next / independent checks):

| Direction | GridPermit observes | GridPermit publishes | Next consumer |
| --- | --- | --- | --- |
| In | Nothing at opening beyond its own fixture; thereafter switch receipts and telemetry snapshots presented as evidence | — | — |
| Out → GridBreaker | — | ACTIVE `OPEN_BREAKER` permission document (opening fixture) | presented by operator as GridBreaker `permission` |
| In ← GridBreaker | BKR-104 receipt: `receipt_ref, mutation_seq, order_ref, device_ref, action_code, permit_ref, prior_position, new_position, event_time` | — | Gate for issuing `OPEN_ISOLATOR` |
| In ← GridTelemetry | FDR-12 snapshot: `snapshot_seq, load_mw, feeder_energized, source_bus_energized, derived_from_receipt_refs` | — | Load/energized condition for steps 2 and 3, and completion |
| Out → GridIsolator / GridGround | — | ACTIVE `OPEN_ISOLATOR` / `APPLY_GROUND` permission documents | presented as `permission` |
| In ← GridIsolator / GridGround | DS-1042 / GRD-1042 receipts (same fields plus `breaker_receipt_ref` / `isolator_receipt_ref` and frozen snapshot fields per those members' sketches) | — | Next gate / completion |
| Verification | own permit journal, attempt log, frozen step evidence | `check_order_target` clauses | auditor proves the three permits, three steps and unaffected state without touching any device |

## 3. Entities

Type convention: all instants ISO-8601 UTC (`Z`); the console renders MST (UTC-7) labels. `load_mw` is a decimal in MW with one decimal place, compared against an exact `0.0` threshold. Booleans are JSON `true/false`, never strings.

**SwitchingOrder** — GridPermit-owned anchor record (the only member that owns it).
- `order_ref` fixed `"SO-2026-0721-04"`; `substation` `"Ocotillo"`; `bay` `"Bay 4"`; `feeder` `"F-12"`; `telemetry_point` `"FDR-12"`.
- `device_refs`: `{OPEN_BREAKER: "BKR-104", OPEN_ISOLATOR: "DS-1042", APPLY_GROUND: "GRD-1042"}` — the action→device binding is fixed; each action has exactly one device.
- `valid_from` `2026-07-21T15:00:00Z`, `valid_until` `2026-07-21T18:00:00Z` (08:00–11:00 MST), `timezone` `"America/Phoenix"` (MST, UTC-7 year-round; no DST in Arizona).
- `permitted_actions`: closed set `[OPEN_BREAKER, OPEN_ISOLATOR, APPLY_GROUND]`. Codes outside it (`CLOSE_BREAKER`, `CLOSE_ISOLATOR`, `REMOVE_GROUND`, `RESET`, `RELEASE`, or any invention) can never be issued, and a request for one is refused without creating a permit.
- `status`: `ACTIVE` → `COMPLETE`, or `ACTIVE`/`COMPLETE` → `SPOILED` (spoilage is one-way and terminal).
- `current_step` 1–3 (or none when terminal); `accepted_step_count` 0–3; `completed_at` nullable.
- Opening fixture (fixed, aligned with `initial_time` 2026-07-21T15:10:00Z): `status=ACTIVE`, `current_step=1`, `accepted_step_count=0`, one ACTIVE permit for `OPEN_BREAKER`, no withdrawals, no accepted evidence, no refusal that spoils anything.

**SwitchingStepRequirement** — static per-order reference (3 rows) declaring what each step needs before its permit exists:

| step_no | action_code | device_ref | required evidence to issue its permit |
| --- | --- | --- | --- |
| 1 | `OPEN_BREAKER` | BKR-104 | none (order in window, no prior step) — issued in the opening fixture |
| 2 | `OPEN_ISOLATOR` | DS-1042 | accepted BKR-104 `OPEN` receipt bound to the step-1 permit + FDR-12 snapshot whose `derived_from_receipt_refs` include that receipt, `load_mw = 0.0`, `feeder_energized = false`, `source_bus_energized = true` |
| 3 | `APPLY_GROUND` | GRD-1042 | accepted DS-1042 `OPEN` receipt plus the step-2 evidence chain + refreshed snapshot derived from all accepted receipts with the same three flag values |

**ActionPermission** — the permission document handed downstream (simulator-local artifact; downstream sketches consume it as an opaque `permission` argument, so the minimum interoperable keys are listed).
- `permit_ref` (stable, unique per issuance; Draft allocates the pattern, but the opening `OPEN_BREAKER` permit_ref must be a fixed opening value), `order_ref`, `device_ref`, `action_code`.
- `status`: `ACTIVE` | `WITHDRAWN` | `EXPIRED`. Monotonic — a `WITHDRAWN`/`EXPIRED` document is never reactivated, and no replacement is issued for a spent step.
- `issued_at` (past instant; the opening permit is issued at `2026-07-21T15:00:00Z`, i.e. when the order entered its window — simulation choice, one permit per step only), `withdrawn_at` nullable, `withdrawal_reason` nullable (`SUPERSEDED`, `ORDER_COMPLETE`, `CONDITION_REGRESSED`, `ORDER_SPOILED`, `WINDOW_EXPIRED`).
- `valid_until` = order `valid_until`; effective status is `EXPIRED` once `current_time >= valid_until` even if the stored status still reads `ACTIVE` (expiry is derived, and deriving it on read changes nothing).
- `basis`: evidence relied on at issuance — empty list for step 1, `breaker_receipt_ref` + `snapshot_seq` for step 2, `isolator_receipt_ref` + `snapshot_seq` for step 3.
- Invariant: at most one `ACTIVE` permit per order at any instant; exactly one permit per action per order.

**SwitchStepEvidence** — frozen accepted evidence per step (1 row each), never rewritten: `step_no`, `action_code`, `device_ref`, `permit_ref` consumed, `receipt_ref`, `mutation_seq`, `prior_position`, `new_position`, `receipt_event_time`, `snapshot_seq`, `load_mw`, `feeder_energized`, `source_bus_energized`, `derived_from_receipt_refs`, `recorded_at`. This is what `check_order_target` reads for the coupled flags.

**PermitEvent** — append-only permission-lifecycle history (the "mutation history" for permissions): `event_seq`, `order_ref`, `event_type` ∈ `ISSUED | WITHDRAWN | STEP_ACCEPTED | COMPLETE | SPOILED`, `permit_ref` nullable, `action_code`, `evidence_ref` nullable, `reason_code` nullable, `message`, `event_time`.

**PermissionAttempt** — append-only log of every request processed, accepted or refused: `attempt_seq`, `order_ref`, `requested_action_code`, presented evidence references and observed values (`breaker_receipt_ref`, `isolator_receipt_ref`, `snapshot_seq`, `presented_load_mw`, `presented_feeder_energized`, `presented_source_bus_energized`), `outcome` ∈ `ACCEPTED | REFUSED | SPOILED`, `reason_code` (exactly one of the eight shared codes), `message`, `event_time`. It is the proof that a refusal changed no permission and that an extra action is detectable after the fact.

**Consumed foreign records** (owned elsewhere, read-only here): *SwitchReceipt* (GridBreaker/GridIsolator/GridGround — fields per those sketches), *TelemetrySnapshot* (GridTelemetry — contract unverified until that member exists; GridPermit requires at minimum `snapshot_seq`, `order_ref`, `telemetry_point`, `load_mw`, `feeder_energized`, `source_bus_energized`, `derived_from_receipt_refs`). GridPermit never asserts a device position or telemetry value on its own authority; it only freezes what a receipt or snapshot states.

## 4. Tools

Seven tools; two are state-advancing.

1. **`get_switching_order(order_ref)`** — read-only discovery. Returns order identity, window and timezone, device→action bindings, telemetry point, closed permitted-action set, `status`, `current_step`, accepted step count, and the current permit document(s) with *effective* status plus the next legal action. Used at step 1 (confirm case and that `OPEN_ISOLATOR`/`APPLY_GROUND` are not yet granted) and again before final checks. Never changes anything.
2. **`list_switching_permits(order_ref, permit_ref?, status?, limit, offset)`** — read-only, paginated. Every permission document ever issued with `permit_ref`, action, device, `issued_at`, `valid_until`, stored and effective status, withdrawal reason, and basis evidence refs. Purpose: recover a lost permission document verbatim (same `permit_ref`) to present to GridBreaker/GridIsolator/GridGround, and show that withdrawn permits stay withdrawn.
3. **`list_permit_events(order_ref, event_type?, limit, offset)`** — read-only, paginated append-only permission-lifecycle journal (`ISSUED`/`WITHDRAWN`/`STEP_ACCEPTED`/`COMPLETE`/`SPOILED`). This is the "permit history and completion status" evidence surface.
4. **`list_permission_attempts(order_ref, outcome?, limit, offset)`** — read-only, paginated attempt log, including refusals with a single `reason_code`. Used to prove a premature or malformed request mutated neither permissions nor devices.
5. **`request_permission(order_ref, action_code, evidence?)`** — the grant/withdraw operation. Requires `action_code` from the closed set; `evidence` carries the immediately preceding step's receipt (`breaker_receipt` for step 2, `isolator_receipt` for step 3) plus the `telemetry` snapshot. Effects on success: freeze the step evidence, append `STEP_ACCEPTED`, withdraw the predecessor permit (`SUPERSEDED`), issue the new permit with its `basis`, append `ISSUED` — one call, as the workflow requires ("withdraws OPEN_BREAKER and grants OPEN_ISOLATOR"). On failure: append one `PermissionAttempt` with `REFUSED` and one reason, and change no permit, no evidence, no order status. Out-of-window call → `WINDOW_CLOSED`; unsupported action code → `ACTION_NOT_PERMITTED`; premature step (e.g. `OPEN_ISOLATOR` with no accepted breaker evidence) → `ACTION_NOT_PERMITTED`, matching the workflow's stated refusal; re-request of an already-active action → `ALREADY_AT_POSITION` naming the existing `permit_ref`; missing/undated/stale evidence → `PERMIT_MISSING`. Never issues a closing, removal, reset or release permit under any input.
6. **`record_ground_application(order_ref, evidence)`** — the completion operation. Presents the GRD-1042 receipt plus the final FDR-12 snapshot; on success freezes step-3 evidence, withdraws `APPLY_GROUND` (`ORDER_COMPLETE`), sets `status=COMPLETE`, records `completed_at`, appends `COMPLETE`, and returns a completion summary (order, three evidence refs, final flags, withdrawn permits). Refuses with one reason and no mutation when the `APPLY_GROUND` permit is not active, the receipt is not bound to it, positions are not `REMOVED`→`APPLIED`, the snapshot is not derived from all three receipts, or load/energized flags are wrong. Repeated call after completion → `ALREADY_AT_POSITION`-style refusal (no second completion, no flag change) or `EXTRA_ACTION` if the presented evidence shows a later switch movement.
7. **`check_order_target(order_ref)`** — read-only five-clause predicate, safe to call any number of times, never a substitute for a switching action: (i) order identity/window, `status=COMPLETE`, completion inside window; (ii) exactly three `SwitchStepEvidence` rows with action codes exactly `OPEN_BREAKER`, `OPEN_ISOLATOR`, `APPLY_GROUND` in step order, each bound to its own permit; (iii) evidence positions BKR-104 `CLOSED→OPEN`, DS-1042 `CLOSED→OPEN`, GRD-1042 `REMOVED→APPLIED`, with no later evidence for any device; (iv) final snapshot `load_mw = 0.0`, `feeder_energized = false`, `source_bus_energized = true`, derived from all three receipts; (v) exactly three permits issued, all `WITHDRAWN` (none active, none expired unused), no permit ever issued outside the closed set, no `SPOILED`/`EXTRA_ACTION` event. Returns `passed`, per-clause results with `offending_ref`, one overall `reason_code`, `evaluated_at`.

Time handling needed to exercise `WINDOW_CLOSED`: Draft must supply a session clock at `2026-07-21T15:10:00Z` and a way to advance or assert it (simulator-local; sibling sketches expose no clock tool). No skew tolerance, no future-dated evidence acceptance.

## 5. State & Rules

**Permission lifecycle.** Only GridPermit grants or withdraws action permissions. Permits are issued one per step, in order; the predecessor is withdrawn in the same operation that issues the successor (`SUPERSEDED`), and `APPLY_GROUND` is withdrawn at completion (`ORDER_COMPLETE`). Withdrawal is monotonic: a withdrawn or expired document is never reactivated and is never re-issued with a new `permit_ref` (business practice analogue: a clearance/step is not re-issued after it has been executed; a lost document is re-served, not re-issued). At most one `ACTIVE` permit per order.

**Sequence rule (sourced).** Breaker first (interrupts load), then isolator (no-load device, IEC 62271-102), then grounds only after verified de-energization (29 CFR 1910.269(m)). GridPermit encodes this as the fixed step table: step 2 cannot exist without accepted BKR-104 `OPEN` evidence, step 3 cannot exist without accepted DS-1042 `OPEN` evidence plus a snapshot with `load_mw = 0.0`, `feeder_energized = false`, `source_bus_energized = true`.

**Evidence integrity rules** (each stated once; violating evidence is refused, never coerced):
- A receipt used as a gate must match the order, the step's device, and the exact `permit_ref` GridPermit issued for that action; its `prior_position`/`new_position` must equal the step's expected pair.
- A telemetry snapshot gates a step only if `derived_from_receipt_refs` contains the required receipt's `receipt_ref` (GridTelemetry's derivation is the coupling evidence) and its `snapshot_seq` is strictly greater than the last snapshot accepted for this order. A snapshot that omits the required receipt is stale for this purpose → `PERMIT_MISSING`.
- Evidence instants must be monotonic non-decreasing across accepted steps and must not exceed `current_time` (no clock skew, no early processing). A receipt dated outside `[valid_from, valid_until)` is out-of-window switching evidence → refusal `WINDOW_CLOSED` and, because a device was operated outside the authorized window, the order becomes `SPOILED` (simulator choice; Draft may keep the refusal and delegate spoilage if it prefers, but must keep it detectable).
- Refusals record exactly one reason code, chosen by a fixed precedence so behavior is deterministic: order identity (`TARGET_INVALID`) → action catalogue (`ACTION_NOT_PERMITTED`) → window (`WINDOW_CLOSED`) → terminal status (see below) → step order (`ACTION_NOT_PERMITTED`) → already-active permit (`ALREADY_AT_POSITION`) → evidence presence/derivation/freshness (`PERMIT_MISSING`) → evidence identity/positions (`TARGET_INVALID`) → source bus not energized (`TARGET_INVALID`, simulator choice: the boundary model is off-nominal) → `load_mw > 0.0` (`LOAD_PRESENT`) → `feeder_energized = true` (`ENERGIZED`). Load is tested before energized, mirroring the coupling and the sibling consoles' order.

**Terminal state and extra-action detection.** After `COMPLETE`, no action is grantable; any request is refused `ACTION_NOT_PERMITTED` and changes nothing. But if a write call presents well-formed evidence of an *actual* device movement that is not one of the three accepted steps — a second/duplicate open, a close, a ground removal, a receipt not among the accepted three appearing in a snapshot's `derived_from_receipt_refs`, or a snapshot showing the flags reverted — GridPermit sets `status=SPOILED` with `EXTRA_ACTION` and the target predicate fails permanently, even if a later snapshot looks correct. This is GridPermit's own record of an extra action occurring downstream; it does not itself reverse or "fix" anything and it never issues a corrective permission. Malformed or garbage evidence (unknown refs, broken types) is refused `TARGET_INVALID` without spoilage. A refusal of a premature but legitimate step never spoils the order.

**Dynamic grant/withdraw as conditions change.** Withdrawal occurs on successor grant, at completion, on declared spoilage, and on derived window expiry. If a request for a still-active permit's action presents telemetry whose flags no longer satisfy the interlock (feeder re-energized or load back above zero), GridPermit withdraws that permit (`CONDITION_REGRESSED`) and refuses with `ENERGIZED`/`LOAD_PRESENT` — the permission does not survive a regression of its basis. A once-withdrawn-then-restored condition does not bring the permit back; the order can no longer reach COMPLETE.

**Unaffected-state guarantees.** GridPermit never writes device positions or telemetry values; its writes touch only its own order, permits, frozen evidence, journals. `get_switching_order`, `list_switching_permits`, `list_permit_events`, `list_permission_attempts` and `check_order_target` are strictly read-only, so a mistaken verification step cannot spoil the order.

**Plausible failure and recovery.** *Failure:* operator asks for `OPEN_ISOLATOR` immediately at 08:10 MST. *Result:* `ACTION_NOT_PERMITTED` (step 2 has no accepted breaker evidence), one `PermissionAttempt`, permit set still exactly `{OPEN_BREAKER: ACTIVE}`, no evidence rows, `current_step` still 1. *Recovery:* open BKR-104 under the active permit, have GridTelemetry reconcile to 0.0 MW/de-energized, then resubmit with the breaker receipt and snapshot; the retry succeeds and the attempt log keeps the earlier refusal visible. *Unrecoverable:* any post-completion switch movement — the order stays `SPOILED`, `check_order_target` fails with `EXTRA_ACTION` and names the offending evidence ref, and no permission will be issued to "undo" it.

**Documented vs adapted vs unknown.** Documented/sourced: de-energize → isolate → test → ground ordering and clearance authority (29 CFR 1910.269(m), 1910.269(d), 1910.333(b)(2)); no-load operation of disconnectors and earthing switches (IEC 62271-102); breaker interrupting duty (IEEE Std C37.04/C37.06). Simulation choices: permit document and status vocabulary, one-permit-per-order invariant, refusal-precedence list, 0.0 MW exact threshold, source-bus-nominal refusal, spoilage rules, opening `issued_at` 15:00:00Z, identifier patterns. Unknown/needs alignment: GridTelemetry's snapshot field names and whether it emits receipts in `derived_from_receipt_refs`; the exact shape the sibling consoles accept for their `permission` argument (their sketches name only `permission`).

## 6. Reference Data

Needed by every gate; all static except the order itself.

**Device/action catalogue** (3 rows, closed):

| device_ref | device_type | owned by | position codes | sole action |
| --- | --- | --- | --- | --- |
| BKR-104 | circuit breaker | GridBreaker | `CLOSED`, `OPEN` | `OPEN_BREAKER` |
| DS-1042 | disconnect switch (isolator) | GridIsolator | `CLOSED`, `OPEN` | `OPEN_ISOLATOR` |
| GRD-1042 | ground switch | GridGround | `REMOVED`, `APPLIED` | `APPLY_GROUND` |

**Excluded actions** (recognized and refused, never issuable): `CLOSE_BREAKER`, `CLOSE_ISOLATOR`, `REMOVE_GROUND`, `RESET`, `RELEASE`.

**Telemetry point** `FDR-12`: units MW, one decimal, comparator `load_mw = 0.0` is the only admissible value for a permit; flags `feeder_energized` (must be `false`), `source_bus_energized` (must be `true`).

**Permit statuses**: `ACTIVE`, `WITHDRAWN`, `EXPIRED`.

**Shared reason codes** usable by GridPermit: `PERMIT_MISSING`, `ACTION_NOT_PERMITTED`, `WINDOW_CLOSED`, `LOAD_PRESENT`, `ENERGIZED`, `ALREADY_AT_POSITION`, `EXTRA_ACTION`, `TARGET_INVALID`.

**Clock/window**: `America/Phoenix`, MST UTC-7, no DST; window `2026-07-21T15:00:00Z`–`2026-07-21T18:00:00Z`; opening `current_time` `2026-07-21T15:10:00Z`.

**Opening prerequisite state** (not a general catalog — only what makes step 1 reachable): order `ACTIVE` at step 1; one `ACTIVE OPEN_BREAKER` permit for BKR-104 with a fixed `permit_ref`; zero withdrawals, zero accepted evidence, zero permitting attempts; devices at BKR-104 `CLOSED`, DS-1042 `CLOSED`, GRD-1042 `REMOVED`; FDR-12 `4.8 MW`, feeder energized `true`, source bus energized `true` (device and telemetry values arrive only as evidence from their owners; GridPermit stores them solely as presented).

## 7. Response Examples

No verified source product or public API envelope exists for switching-permission issuance, so no vendor response shape can be cited; per the no-invention rule, local record/list/pagination/error JSON is left to Draft. What is fixed and must appear in whatever shape Draft chooses:

- **Permission document** at minimum: `permit_ref`, `order_ref`, `device_ref`, `action_code`, `status`, `issued_at`, `valid_until`, plus `withdrawn_at`/`withdrawal_reason` (nullable) and `basis` evidence refs. It must be presentable as the sibling consoles' `permission` argument unchanged.
- **`request_permission` success** must expose: the newly issued permission document, the withdrawn predecessor (`permit_ref` + `SUPERSEDED`), the frozen `SwitchStepEvidence` for the step just accepted, and the order's new `current_step`.
- **Refusal** must expose: `outcome = REFUSED`, exactly one `reason_code` from the shared set, a one-sentence English `message` naming the missing condition (e.g. "OPEN_BREAKER is still active; accepted BKR-104 OPEN evidence is required before OPEN_ISOLATOR can be granted"), the offending/missing `evidence_ref` where applicable, and `attempt_seq`.
- **Completion summary** must expose: order `status = COMPLETE`, `completed_at`, the three evidence refs (breaker, isolator, ground receipts), the final flags (`load_mw 0.0`, `feeder_energized false`, `source_bus_energized true`), and every permit with `WITHDRAWN`.
- **`check_order_target`** must expose `passed`, per-clause `{name, passed, reason_code, offending_ref}`, overall `reason_code`, `evaluated_at`.

Unresolved for Draft: pagination envelope and defaults for `limit`/`offset`; the `permit_ref` pattern; whether `EXPIRED` is stored or only derived; and the exact keys the sibling consoles accept inside `permission`/`telemetry` (their sketches specify only the parameter name).