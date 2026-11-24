# HollisFarm — Research Report

**Retrieval note.** Live search and page extraction were unavailable in this session because the tool quota was exhausted before any external page could be opened. No vendor product, public OpenAPI/Swagger specification, SDK, or single authoritative API exists for this multi-party grain workflow. The operative contract for every field, enum, version rule and handoff is the supplied PiattGrainShed shared facts and structured handoffs. External standards below are cited only for domain context and were not re-verified live; they are not presented as response schemas. This limitation does not change the fixed wire contract.

## 1. Direction

**HollisFarm — the grower-side grain-marketing desk for the 2026 Piatt County, Illinois corn harvest.** The gap is the missing grower seat in an otherwise complete elevator/inspection/lab/mill chain: no existing environment lets a family grower version truckload delivery appointments, receive authoritative scale tickets and settlement statements, assign loads to fields, and reconcile payment against the exact ticket version.

## 2. Overview

The signed-in operator is the grain-marketing manager of **Hollis Farm (GRW-0142)**, a family grower near Argenta, Piatt County, Illinois. The operator works two connected workflows:

1. **Outbound delivery planning.** Draft, correct and withdraw versioned delivery appointments to **Argenta Elevator (ELEV-IL-0142)** for shelled yellow corn, naming the delivery date, AM/PM window, truck and estimated bushels. An appointment is intent only; it carries no weight, grade or custody.
2. **Inbound settlement reconciliation.** Receive the elevator’s versioned scale tickets and settlement statements, preserve every received version, assign each load to a farm field, and record payment received against the settlement. The scale ticket is the authoritative settlement weight/moisture record; custody passes to the elevator at `weighed_at`.

No vendor product or public API is named. The workflow is an adaptation of U.S. country-elevator practice: a grower delivers corn, the elevator weighs it and issues a scale ticket, official grading is performed by a licensed inspectorate, and the elevator later issues a settlement statement. The simulator’s exact fields are the supplied contract, not a vendor schema. For context: USDA AMS publishes the official U.S. corn grade standards, codified in [7 CFR Part 810](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-VIII/part-810); a U.S. bushel of shelled corn is 56 lb, the conversion fixed by the contract ([USDA AMS corn standards](https://www.ams.usda.gov/grades-standards/corn-grades-and-standards)). The mill’s ≤20 ppb aflatoxin spec is consistent with the FDA action level for aflatoxin in corn for human food ([FDA aflatoxin action levels](https://www.fda.gov/food/chemical-contaminants-food/action-levels-aflatoxins-food-and-animal-feed)), but HollisFarm never receives the laboratory result or the mill acceptance.

**Scope and exclusions.** HollisFarm does not operate a scale, mint lots or samples, grade grain, run laboratory analyses, release lots, receive mill acceptance, or issue settlements. Those belong to ArgentaElevator, PrairieGrainInspection, CornBeltLab and SangamonFeedMill. HollisFarm has no certificate, laboratory-result, release or acceptance import, and no tool may add such a wire. It also does not own the elevator’s drying-charge schedule, bin map, price basis or mill spec.

At opening, HollisFarm holds its own reference rows plus **APT-2026-0087 version 1**, already exported to ArgentaElevator. No scale ticket, settlement statement or payment exists. The future wire examples for `TKT-2026-0412`, `LOT-2026-0451`, `SET-2026-0311`, etc. are not opening fixtures and must not be preloaded.

## 3. Entities

All wire payloads are fixed by the supplied handoff contract. Local fields below never travel on a wire. A received wire version is immutable; only a new producer version can change it.

### 3.1 DeliveryAppointment (HollisFarm-owned aggregate)

Purpose: the grower’s versioned intent to deliver a truckload of corn to the elevator.

| Field | Type / constraint |
|---|---|
| `appointment_id` | Text; minted by HollisFarm, e.g. `APT-2026-0087`; immutable across versions. |
| `appointment_version` | Integer ≥ 1; one row per exported version. |
| `grower_id` | Fixed `GRW-0142`. |
| `commodity` | Fixed `YELLOW_CORN`. |
| `estimated_bushels` | Decimal US bushels, > 0; an estimate, not a cap or reservation. |
| `unit` | Literal `bu`. |
| `delivery_date` | Calendar date, `YYYY-MM-DD`, interpreted in America/Chicago. |
| `window` | Closed enum `AM` or `PM`; intent only. |
| `truck_id` | Text; must resolve to a local truck record at draft/export. |
| `status` | Closed enum `SCHEDULED` or `WITHDRAWN`. |
| `predecessor_appointment_version` | Integer or null; null only on version 1. |

Local-only audit fields may include `exported_at`, `local_note`, `source_field_id` and a draft linkage. They must not appear in the exported payload. The current appointment is the highest exported version; a `WITHDRAWN` current version is terminal intent and the elevator must not weigh against it.

### 3.2 AppointmentDraft (local, unsent)

Purpose: editable staging for a new appointment, a correction of a sent version, or a withdrawal of a sent version.

Suggested local fields: `draft_id`, `appointment_id` (minted for a new appointment or existing for a correction/withdrawal), `mode` (`NEW` / `CORRECTION` / `WITHDRAWAL`), `base_version` (null for new; the sent version being corrected/withdrawn otherwise), proposed wire fields, `created_at`, `updated_at`. A draft has no `appointment_version`; it becomes one only on export. At most one active draft per appointment is recommended to prevent competing versions.

### 3.3 ScaleTicketVersion (received, append-only)

Purpose: the elevator’s authoritative record of settlement weight and moisture for one load.

The version carries every wire field exactly: `ticket_id`, `ticket_version`, `appointment_id`, `grower_id`, `lot_id`, `commodity`, `gross_weight_lb`, `tare_weight_lb`, `net_weight_lb`, `net_bushels`, `moisture_percent`, `test_weight_lb_bu`, `status`, `predecessor_ticket_version`, `weighed_at`.

Consequential constraints:

- `gross_weight_lb`, `tare_weight_lb`, `net_weight_lb` are integer pounds; `net_weight_lb = gross_weight_lb - tare_weight_lb`.
- `net_bushels` is decimal US bushels, derived from `net_weight_lb / 56` and rounded to two decimals. Example: 80,700 / 56 = 1,441.0714… → 1,441.07.
- `moisture_percent` and `test_weight_lb_bu` are one-decimal numbers; `moisture_percent` is 0–100.
- `status` is `FINAL`, `CORRECTED` or `VOID`. `CORRECTED` describes that version, not a permanent aggregate state.
- `predecessor_ticket_version` is null only on version 1; later versions name the prior version.
- `weighed_at` is the custody-transfer instant and is preserved across corrected versions.
- `ticket_id`, `appointment_id`, `grower_id`, `lot_id`, `commodity` and `weighed_at` are immutable across versions.

Local-only fields: `received_at`, `validation_state`, `validation_notes`. The grower echoes `lot_id` and `ticket_id`; it does not mint them.

### 3.4 SettlementStatementVersion (received, append-only)

Purpose: the elevator’s versioned payment statement for a scale ticket.

The version carries every wire field exactly: `settlement_id`, `settlement_version`, `grower_id`, `ticket_id`, `ticket_version`, `net_bushels`, `unit`, `price_per_bushel`, `gross_amount`, `drying_charge`, `net_amount`, `currency`, `status`, `predecessor_settlement_version`, `issued_at`.

Consequential constraints:

- `settlement_id`, `grower_id` and `ticket_id` are immutable across versions.
- `ticket_version` names the exact ticket version relied on; a correction may name a different ticket version.
- `net_bushels` must equal the cited ticket version’s `net_bushels`.
- `gross_amount = round(ticket.net_bushels × price_per_bushel, 2)` in USD.
- `net_amount = gross_amount - drying_charge`, in USD.
- `status` is `FINAL`, `CORRECTED` or `VOID`; `predecessor_settlement_version` is null only on version 1.
- `issued_at` is the instant that settlement version was issued; unlike a corrected ticket, a corrected settlement gets a new `issued_at`.

Local-only fields: `received_at`, `validation_state`, `validation_notes`. HollisFarm does not recompute the elevator’s drying charge from moisture or substitute a market price; it validates the arithmetic identities above.

### 3.5 Truck (local reference)

Purpose: the grower’s truck roster. `truck_id` is the only value that crosses the wire.

Suggested fields: `truck_id` (e.g. `TRK-HF-04`), `description`, `license_plate`, `state`, optional `capacity_bu`, `active`, `notes`. Capacity is descriptive only; the wire carries no capacity and the appointment estimate is not a legal load limit. `TRK-HF-04` must exist and be active at opening.

### 3.6 Field (local reference)

Purpose: the grower’s field/production reference for assigning loads to land.

Suggested fields: `field_id`, `name`, `crop_year` (2026), `acres`, optional production estimate, `active`, `notes`. A field is not an elevator lot and is never transmitted. Local grain inventory may be represented by field production estimates and load-origin links; no on-farm bin balance is required by any wire, and Draft may keep it simple.

### 3.7 LoadOrigin (local)

Purpose: records which field produced the corn in a delivered load.

Suggested fields: `ticket_id` (not ticket version), `field_id`, `assigned_at`, `note`. One current origin per ticket; updating it corrects a mistaken assignment. A ticket correction does not change physical origin, so the link stays on `ticket_id`, not on a version.

### 3.8 SettlementPayment (local)

Purpose: the grower’s record of money received for a settlement.

Suggested fields: `payment_id` (local, e.g. `PAY-2026-####`), `settlement_id`, `settlement_version_at_payment`, `amount` (USD, > 0, two decimals), `received_on` (date, America/Chicago), `method` (`CHECK` / `ACH` / `WIRE`), `reference`, `memo`, `status` (`POSTED` / `VOIDED`), `voided_at`, `void_reason`.

Payments aggregate by `settlement_id`, not by settlement version, so a corrected statement does not reset money already received. `settlement_version_at_payment` preserves which version was current when the payment was recorded. A payment is local evidence of money received, not proof of grain custody or mill acceptance.

### 3.9 Relationships

- One DeliveryAppointment has one or more exported versions and at most one active draft.
- One ScaleTicket cites one appointment by `appointment_id`; multiple tickets may cite the same appointment. The ticket does not carry an appointment version, so do not infer one.
- One ScaleTicket has one peer `lot_id` echo and zero or one LoadOrigin.
- One SettlementStatement cites one ticket and one `ticket_version`; it has zero or more SettlementPayments.
- One Truck has zero or more appointments; one Field has zero or more load origins.

`lot_id` and `sample_id` are opaque peer keys. HollisFarm must not mint a lot or sample, and must not create a master lot/sample record from a future example. `ticket_id` and `settlement_id` are elevator-minted and echoed verbatim.

## 4. Tools

Tool names and signatures are left to Draft. The following capabilities are required; all inputs referring to shared records use the definitions in §3.

### Appointment planning and versioning

- **Create appointment draft.** Start a `NEW` appointment or a `CORRECTION`/`WITHDRAWAL` based on a sent version. For `NEW`, the operator supplies `delivery_date`, `window`, `truck_id` and `estimated_bushels`; grower, commodity and unit are fixed. For correction/withdrawal, the operator supplies `appointment_id` and `base_version`. Effect: local draft only; no version, no wire. Refuse an unknown or inactive truck, a delivery date before today in America/Chicago, a non-positive estimate, a stale/non-current base version, a terminal withdrawn appointment, or (recommended) an appointment already cited by a ticket.
- **Update appointment draft.** Change the proposed wire fields or local note. Refuse if the draft has already been exported or discarded.
- **Discard appointment draft.** Retire an unsent draft. Refuse if it was already exported.
- **Export delivery appointment.** Turn a draft into the next wire version: version 1 for new, or current + 1 for correction/withdrawal. Derive `predecessor_appointment_version` from the prior version, never from a caller assertion. Status is `SCHEDULED` for a correction and `WITHDRAWN` for a withdrawal. Append the immutable wire record, mark the draft sent, and return the exact declared payload with no local fields. Refuse a stale base, invalid truck/date, duplicate version, terminal appointment, or an attempt to change immutable identity fields. Export does not mutate prior versions and does not contact another member.
- **Read appointments.** List current appointments with filters for date, status and truck; read one appointment by `appointment_id` with every exported version, the active draft, the current marker and any ticket ids citing it.

### Inbound scale tickets

- **Import scale ticket.** Accept the exact `scale_ticket` payload. Append one version; set current if it is the highest received version. Preserve every wire value and the received instant locally. Refuse malformed payloads, a `grower_id` other than `GRW-0142`, an exact duplicate of an already-held version, a same-version payload with different content, an invalid status/version/predecessor shape, or a correction that changes ticket identity or `weighed_at`. Accept legal later versions and legal lower versions as history. Do not edit an appointment, create a settlement, or mark anything paid.
- **Read scale tickets.** List the current version per `ticket_id`, with filters for appointment, lot, status and date; read one ticket by `ticket_id` with all versions and the current marker.

### Inbound settlements

- **Import settlement statement.** Accept the exact `settlement_statement` payload. Append one version; set current if highest. Refuse malformed payloads, wrong grower, exact duplicates, same-version collisions, invalid status/version/predecessor shape, or a statement that cannot be parsed. For a well-formed but inconsistent statement—arithmetic mismatch, net-bushel mismatch, unknown ticket version, void ticket, or a ticket version that is not the current ticket version—recommended behavior is to store it verbatim as `EXCEPTION`, never normalize it, and block new payments until the elevator corrects or voids it. Draft may instead hard-reject such a payload under strict contract validation, but must not silently fix it.
- **Read settlement statements.** List current statements with filters for grower, ticket, status and date; read one by `settlement_id` with all versions, current marker, validation state, ticket currentness, paid-to-date and balance.

### Local records and payments

- **Record settlement payment.** Input `settlement_id`, the current `settlement_version`, `amount`, `received_on`, `method`, `reference`, optional `memo`. Effect: local POSTED payment. Refuse if the settlement is unknown, the cited version is not current, the current status is `VOID`, validation is `EXCEPTION`, the cited ticket version is superseded or void, `received_on` is before the settlement’s `issued_at` date in America/Chicago or in the future, `amount <= 0`, or the new payment would make total posted payments for that `settlement_id` exceed the current `net_amount`. Existing overpayment from a correction is surfaced, not erased.
- **Void settlement payment.** Input `payment_id`, reason, void instant. Effect: status `VOIDED`, never delete. Refuse if already voided. Re-recording is the correction path for a mistaken amount, date, method or reference.
- **Read payments.** List payments by settlement, date range or status.
- **Maintain trucks and fields.** Save/update local truck and field records, list them, and deactivate rather than delete a record that is referenced by an appointment or load origin.
- **Assign load field.** Input `ticket_id`, `field_id`, optional note. Effect: create or replace the local LoadOrigin. Refuse unknown ticket/field. This is the correction path for a mistaken field assignment; it never touches the ticket wire.

**No correction-request handoff exists.** The grower cannot send the elevator a ticket-correction request, because no such wire family is declared. It surfaces a local exception and waits for a producer `CORRECTED` or `VOID` ticket version. Do not invent a request wire, a grade wire or a lab wire.

## 5. State & Rules

### 5.1 Version identity, currentness and duplicate handling

- Wire stores are append-only. A sent appointment version and a received ticket/settlement version are never edited.
- Currentness is by highest version for the same id: highest exported appointment version for HollisFarm’s own aggregate; highest received version for tickets and settlements. A lower version arriving after a higher one is stored as history but does not become current.
- An exact duplicate import—same id, same version and every wire value equal—returns a native error and writes nothing. A same id/version with different content is a version collision and is refused. Neither is a successful no-op acknowledgment.
- A successful import of a genuinely lower, not-yet-held version is a write of history, not a no-op.
- `predecessor_*` is null only on version 1 and must name the immediately prior version on later versions. For received records, a missing predecessor version is retained as history and flagged; a predecessor that is not `version - 1` is a defect.
- Readback must expose all versions and mark the current one. Local audit fields, validation flags and routing data never enter the wire payload.

### 5.2 Delivery-appointment lifecycle

- HollisFarm mints `appointment_id`; `grower_id`, `commodity` and `unit` are fixed and immutable. A correction cannot retarget the appointment to another grower or commodity.
- Version 1 is `SCHEDULED` with a null predecessor. A correction is a new `SCHEDULED` version naming the prior version. A withdrawal is a new `WITHDRAWN` version naming the prior version and should copy all other wire fields unchanged; a withdrawal is not a reschedule.
- `WITHDRAWN` is terminal for that appointment. There is no `REINSTATED` status in the contract; a later delivery requires a new appointment id. Do not keep issuing versions against a withdrawn appointment.
- The appointment is intent only. `estimated_bushels` is not a cap: the future example’s 980.0 estimate and 1,441.07 actual ticket are compatible. Do not reject a ticket for exceeding the estimate.
- `window` is intent only. Do not reject a ticket because `weighed_at` falls outside an assumed AM/PM clock boundary; the contract does not define those boundaries.
- The ticket cites `appointment_id`, not `appointment_version`. Do not claim the ticket was weighed against a particular appointment version.
- The elevator must not weigh a load whose current version is `WITHDRAWN`. HollisFarm cannot enforce the elevator’s behavior, but if a ticket arrives citing a withdrawn appointment, preserve the ticket and flag `WEIGHED_AFTER_WITHDRAWAL`.
- Recommended local policy: once any ticket cites an appointment, refuse further appointment versions because custody has already occurred; a withdrawal cannot undo it. This is a simulator choice, not a wire field.

### 5.3 Scale-ticket receipt, correction and custody

- The scale ticket is the authoritative record of settlement weight and moisture. At `weighed_at`, custody passes from HollisFarm to ArgentaElevator.
- Validate hard identity: `ticket_id` + `ticket_version` uniqueness, grower `GRW-0142`, immutable `appointment_id`/`lot_id`/`commodity`/`weighed_at` across versions, and the arithmetic `net_weight_lb = gross_weight_lb - tare_weight_lb`; derive/check `net_bushels = round(net_weight_lb / 56, 2)`. If arithmetic is inconsistent, preserve the wire verbatim and surface an exception; do not rewrite the elevator’s weights.
- A version-1 ticket is `FINAL`; a later `CORRECTED` version keeps the same `ticket_id`, `sample`-free identity, `lot_id`, `appointment_id`, grower, commodity and original `weighed_at`, and names its predecessor. A `VOID` version retires the ticket and is terminal.
- A correction must be grounded in the received FINAL official certificate’s values. HollisFarm does not receive the certificate and cannot independently verify that grounding. It accepts the corrected ticket as producer evidence, preserves the prior version, and should not derive an official grade from the ticket.
- `official_grade` is not a ticket field. Do not add one. The official grade is an official determination; the wire’s `damage`, `foreign material` and `test_weight` subset is not sufficient to compute it, and the future example’s `U.S. NO. 2 YELLOW CORN` must not be “corrected” by arithmetic.
- A `VOID` ticket has no settlement value. No settlement may cite a voided ticket version. If one arrives, flag it and block payment.
- A ticket correction retired by version does not automatically alter an appointment or a settlement. It makes any settlement citing the old ticket version stale until the elevator issues a corrected/void settlement.

### 5.4 Settlement receipt, payment and staleness

- The settlement names the exact ticket version it pays. Validate that `net_bushels` equals that ticket version’s `net_bushels`; validate `gross_amount = round(net_bushels × price_per_bushel, 2)` and `net_amount = gross_amount - drying_charge` to the cent. Do not recalculate the drying charge from moisture: HollisFarm does not own the elevator’s drying schedule.
- A version-1 settlement is `FINAL`; later versions are `CORRECTED` or `VOID`. A correction may cite a different ticket version. A `VOID` settlement retires the payment obligation and is terminal.
- Current settlement = highest received version. The grower should not pay a superseded version. A payment records the current settlement version at the time of payment but aggregates to the settlement id, so a later correction does not erase money already received.
- Recommended local policy: block new payments while the settlement’s cited ticket version is superseded by a later ticket version or is void. Surface the stale link for elevator correction/void. This is a simulator policy, not a new wire field.
- If a ticket is corrected after a settlement, do not auto-void or auto-correct the settlement. Preserve it, mark it stale, and wait for the elevator’s `CORRECTED` or `VOID` settlement version.
- If a settlement is corrected to a lower net amount after payment, surface overpayment; if corrected higher, surface balance due. Do not silently rewrite payment records.
- If a settlement is voided after payment, no new payment may be recorded; existing payments remain visible and are flagged for refund. Refund/repayment handling is outside the declared wire workflow.
- Payment is evidence of money received only. It is not proof of physical receipt, mill acceptance, or the correctness of the settlement.

### 5.5 Correction and recovery coverage

| Situation | Required path | Forbidden |
|---|---|---|
| Unsent appointment draft is wrong | Edit or discard the draft | Creating a wire version from an invalid draft |
| Sent appointment has wrong date, window, truck or estimate | Export a new `SCHEDULED` correction version naming the prior version | Editing the sent version |
| Sent appointment should be cancelled | Export a `WITHDRAWN` version; terminal | Reusing the same appointment id for a later delivery |
| Appointment withdrawn by mistake | Create a new appointment id | Reviving the withdrawn aggregate |
| Ticket is wrong | Preserve it; wait for producer `CORRECTED`/`VOID`; flag locally | Local edit, local re-version, or local re-derivation of official grade |
| Settlement is wrong or cites a stale ticket version | Preserve it; flag; wait for producer `CORRECTED`/`VOID` | Local arithmetic rewrite or local settlement version |
| Payment amount/date/method/reference is wrong | Void the payment record and re-record | Deleting or editing the posted payment |
| Load assigned to wrong field | Replace the LoadOrigin | Editing the ticket |
| Exact duplicate import | Native error, no write | Silent overwrite or no-op acknowledgment |
| Wrong ticket/settlement id or version arrives | Preserve and flag if well-formed; do not invent a replacement | Creating a local id or version to “fix” a peer record |

### 5.6 Time, units, arithmetic and opening state

- Calendar dates (`delivery_date`, `received_on`) are America/Chicago dates. Wire timestamps (`weighed_at`, `issued_at`) are timezone-aware ISO 8601 instants; store the instant and permit readback to normalize `Z`/offset spelling only. Local `received_at` audit timestamps are outside the wire.
- All wire timestamps must be `format: date-time` in the public schema. Do not accept a future `weighed_at` or `issued_at` relative to the member’s current time; do not invent clock skew or a future-event tolerance. The future ticket at `2026-10-06T14:22:00Z` is not present at opening.
- Bushels are decimal US bushels of 56 lb shelled corn; unit literal is always `bu`. Weights are integer pounds. Percentages and test weight are one-decimal; USD amounts are two-decimal. Use decimal arithmetic, round half-up to cents.
- Opening current time is exactly `2026-10-05T13:00:00Z` (08:00 CDT). Only APT-2026-0087 v1 and local reference rows exist. No lot, sample, ticket, settlement, certificate, lab result, release or acceptance is preloaded. The elevator’s receipt instant `2026-10-05T12:40:00Z` is a shared fact; HollisFarm’s own export instant is not specified and should not be asserted on the wire.
- No member’s approval constitutes physical receipt. Custody is established by `weighed_at`; mill custody is not visible here.

## 6. Reference Data

These are lookup/reference rows, not a populated fixture database.

| Table | Representative entries | Needed by |
|---|---|---|
| Shared parties / commodity | `GRW-0142` “Hollis Farm”; `ELEV-IL-0142` “Argenta Elevator”; `YELLOW_CORN`; `bu`; `USD` | All appointment, ticket and settlement validation/readback |
| Appointment windows | `AM`, `PM` | Appointment draft/export |
| Trucks | `TRK-HF-04` (active, 1,500 bu, “Peterbilt 389 / Wilson hopper”); `TRK-HF-02` (active, 1,000 bu); `TRK-HF-07` (active, 1,200 bu); `TRK-HF-01` (inactive spare) | Appointment draft/export; `truck_id` echo on appointment |
| Fields | `FIELD-NORTH-80` “North 80” (80.0 ac, 2026); `FIELD-RIVER-40` “River Bottom 40” (40.0 ac, 2026); `FIELD-HOME-22` “Home Place 22” (22.0 ac, 2026); `FIELD-EAST-15` “East 15” (15.0 ac, 2026) | Local load-origin assignment and field production view |
| Payment methods | `CHECK`, `ACH`, `WIRE` | Local payment recording |
| Local id sequences | `APT-2026-####` for appointments; `PAY-2026-####` for payments | Draft/export and payment creation |

- The shared references `GRW-0142`, `ELEV-IL-0142`, `YELLOW_CORN`, `bu` and `USD` are fixed. Do not rename them or create a second grower/elevator.
- `lot_id`, `sample_id`, `ticket_id`, `settlement_id` and `certificate_id` are peer-owned identifiers. They arrive only through the declared imports and must not be seeded as reference rows. The future `LOT-2026-0451` / `TKT-2026-0412` / `SET-2026-0311` examples are not opening data.
- Trucks and fields are mutable local references; deactivate rather than delete when referenced. They are not eligibility gates for peer records: a peer’s ticket is preserved even if its `truck_id` or appointment relationship looks stale.
- The elevator’s drying-charge schedule and bin map, the inspectorate’s licensed-inspector and fee roster, and the laboratory’s analyte/method catalogue are **not** HollisFarm reference data. HollisFarm sees only the `drying_charge` and prices on the settlement statement.
- The mill’s receiving window and corn spec (≤20 ppb aflatoxin, ≤15.0% moisture for No. 2 corn) are not mirrored. HollisFarm does not receive releases or acceptances and must not build an eligibility rule from them.
- No official-grade catalog is needed: HollisFarm does not receive inspection certificates and has no `official_grade` field.

## 7. Response Examples

No verified vendor response shape exists. There is no public API, OpenAPI document or SDK for this workflow, and the external references could not be retrieved live in this session. The supplied wire examples in the shared handoff contract are the authoritative payload shapes; they should be referenced, not copied into a new “source API” section. Local list/readback/pagination/error JSON is left to Draft.

Useful readback fields to expose, without adding them to the wire:

| Readback | Derived/local content |
|---|---|
| Appointment | All wire versions; `current_version`; `active_draft`; `ticket_ids` citing it; local field note; terminal marker for `WITHDRAWN`. |
| Scale ticket | All wire versions; `current_version`; `validation_state`; `received_at`; assigned `field_id`; any settlement ids citing this ticket/version. |
| Settlement | All wire versions; `current_version`; `validation_state`; cited ticket’s current version; `paid_to_date`; `balance_due`; stale/void ticket flags. |
| Payment | Local payment fields; `voided_at` null while POSTED; settlement current version at read time. |

Recommended local error categories (names are Draft’s choice, not wire fields): duplicate wire version, version collision, unknown/inactive truck, past delivery date, stale base version, terminal withdrawn appointment, ticket already weighed, wrong grower, invalid predecessor, settlement not current, settlement void, ticket void, ticket version superseded, arithmetic mismatch, overpayment, future timestamp.

## 8. Source / Brief Notes and Non-Conflicts

- **No blocking contract conflict is identified.** The supplied facts, opening state and wire contracts are internally usable for HollisFarm.
- **Official grade is authoritative, not derivable from the ticket subset.** The future certificate’s `U.S. NO. 2 YELLOW CORN` with 56.4 lb/bu, 2.8% damaged and 0.9% foreign material is not a contradiction: the wire omits other official grading factors (for example heat damage and broken corn/foreign material), and HollisFarm does not receive the certificate. Never recompute or downgrade `official_grade`.
- **Estimated bushels is not a cap.** The future appointment’s 980.0 estimate and the ticket’s 1,441.07 actual bushels are compatible. The elevator weighs actual grain.
- **Ticket moisture and certificate moisture are different records.** The future ticket’s 15.8% and certificate’s 15.6% can coexist; the ticket remains authoritative for settlement until a corrected ticket version arrives. A corrected ticket would preserve `weighed_at` and may reflect the certificate values, but HollisFarm cannot verify the certificate itself.
- **The future release’s 1,200.0 bushels is a partial lot release**, not a contradiction with the 1,441.07-bu ticket. HollisFarm does not receive releases or acceptances and has no rule over them.
- **The future examples are illustrative, not opening fixtures.** Do not preload `TKT-2026-0412`, `LOT-2026-0451`, `SMP-2026-00714`, `SET-2026-0311`, `REL-2026-0078`, `ACC-2026-0064`, any certificate or any result. Only APT-2026-0087 v1 exists at `2026-10-05T13:00:00Z`.
- **Illinois setting.** The environment is set in Piatt County, Illinois, but no Illinois statutory deadline or field is asserted beyond the supplied contract. The record model is country-elevator business practice, not a claim about a particular vendor or statute.