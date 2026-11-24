## 1. Direction

**ChargeSheet** — the billing-coordinator member of the CarShare ecosystem: it takes BookingBoard's booking reference and stored rate snapshot plus ReturnBay's return ticket (return time in PDT, odometer in miles), computes the USD settlement line by line, posts one settled charge per booking, and supersedes, corrects or voids that charge without erasing it.

## 2. Overview

One signed-in billing coordinator at Alder Commons car-sharing cooperative (Tacoma, Washington, opening instant 2026-07-24T16:00-07:00) works two connected workflows: **settle a returned rental** (transcribe the booking's quoted terms → transcribe the return facts → preview the calculation → post the settled charge) and **correct a settlement** (a corrected return ticket, a corrected snapshot, a charge posted in error, or a booking that never had usage gets a superseding charge, a credit, a void or a no-charge record, with the original always readable). ChargeSheet never edits the reservation, the vehicle, the return ticket or the rate publication.

**Source status.** No public, versioned API specification exists for car-sharing settlement: Zipcar, Turo, Getaround and the former car2go/sharenow expose vehicle and trip data only to partners or not at all, and their published material is consumer rate/fee documentation, not an API contract (Zipcar Help Center "How it works / Rates & fees"; Turo Help Center "Trip price and post-trip charges"; car2go developer API covered vehicles only). ChargeSheet's own wire contract is therefore a **simulator adaptation**. The *billing mechanics* it follows are documented and verifiable in Stripe's public API reference (Invoicing, Credit notes, idempotent requests) and in ISO 4217. The *fee categories* (hourly rate, included mileage, excess-mileage charge, late-return fee, protection/insurance charge) are grounded in published car-share rate terms, with the concrete numbers owned by RateBoard, not by this member.

**Scope / exclusions once:** USD amounts in integer cents; one charge per return ticket; corrections and voids. Out of scope: capturing card payments, member credit balances, damage/repair cost recovery (ServiceBay classifies faults; ChargeSheet prices only terms present in the booking's snapshot), tax rate determination (no verified Tacoma/Washington rate is supplied by the shared facts — see §5), and any change to reservation or vehicle state.

## 3. Entities

**BookingSnapshot** — ChargeSheet's local copy of the quote snapshot BookingBoard stored for the booking, transcribed by the coordinator from BookingBoard's booking record (which in turn mirrors RateBoard's published offer, protection option and return terms). One active version per booking reference; corrections create a new version, older versions stay readable.
- `snapshot_id`, `snapshot_version` (integer, starts at 1), `recorded_at` (ISO 8601 with offset)
- `booking_reference` (peer key from BookingBoard), `member_reference` (peer key from MemberDesk), `fleet_number` (peer key from VehicleYard)
- `scheduled_pickup_at`, `scheduled_return_at` (ISO 8601, America/Los_Angeles offsets)
- `hourly_rate_cents` (integer > 0, USD cents), `included_miles` (integer ≥ 0, whole miles for the booking), `excess_mile_rate_cents` (integer ≥ 0, USD cents per mile)
- `late_grace_minutes` (integer ≥ 0), `late_fee_cents_per_hour` (integer ≥ 0, USD cents per hour started)
- `protection_option_label` (free text copied from RateBoard's label), `protection_fee_cents` (integer ≥ 0; 0 = none)
- `pickup_odometer_miles` (integer ≥ 0; may be absent when the snapshot is first recorded, must be present before settling)
- `released_at` (optional ISO 8601 instant copied from VehicleYard's release result; overrides scheduled pickup as the billing start when present)

**ReturnFacts** — ChargeSheet's record of ReturnBay's ticket, identified by ReturnBay's `return_ticket_reference` plus the shared `booking_reference`.
- `return_facts_id`, `return_ticket_reference`, `booking_reference`, `fleet_number`, `received_at`
- `returned_at` (ISO 8601 with offset; the authoritative return time), `odometer_in_miles` (integer ≥ 0, whole miles)
- `condition_summary` (free text), `fault_observed` (boolean), `faults` (list of free-text observations — descriptive only, never priced here)
- `supersedes_return_facts_id` (nullable), `correction_reason` (nullable)

**Settlement (charge)** — the posted billing record.
- `charge_reference` (ChargeSheet's own), `booking_reference`, `return_ticket_reference`, `return_facts_id`, `snapshot_id`, `snapshot_version_used`, `member_reference`, `fleet_number`
- `status` (closed catalog, §6), `version` (integer), `currency` = `"USD"`, `settled_at`
- calculation outputs: `effective_pickup_at`, `billed_hours` (integer ≥ 1), `miles_driven` (integer ≥ 0), `included_miles`, `excess_miles` (integer ≥ 0), `late_minutes` (integer ≥ 0), `late_hours_charged` (integer ≥ 0)
- `lines` (ordered `ChargeLine` list), `subtotal_cents`, `total_cents` (integers; USD cents)
- lineage: `supersedes_charge_reference`, `adjustment_of_charge_reference`, `voided_at`, `void_reason`, `no_charge_reason` (all nullable)

**ChargeLine** — `line_type` (closed catalog, §6), `description` (human-readable), `quantity` (number), `unit` (`hour` | `mile` | `booking`), `unit_rate_cents` (integer ≥ 0), `amount_cents` (integer, may be negative only for `CREDIT`/`ADJUSTMENT`), `direction` (`charge` | `credit`).

## 4. Tools

Necessary capabilities, stated as information requirements and effects; local names, signatures and envelopes are Draft's.

**Discovery / reference**
- Read reference data (line types, settlement statuses, currency and rounding rules, distance unit, time zone).
- Read a recorded booking snapshot by `booking_reference`; read return facts by `return_ticket_reference`; read a settlement by `charge_reference`; list settlements filtered by booking reference, fleet number, member reference, status and settled-date range.

**Core lifecycle writes**
- **Record booking snapshot** — input: the fields in §3 (booking reference, member reference, fleet number, window, hourly rate, included miles, excess-mile rate, late grace and late fee, protection label/fee, optional pickup odometer and released-at). Effect: creates version 1 or, with an explicit `supersedes_snapshot_version` and reason, a new version. Refusals: non-positive hourly rate; negative mileage/fee fields; `scheduled_return_at` not after `scheduled_pickup_at`; unknown booking reference reuse with a different fleet number without an explicit correction.
- **Correct booking snapshot** — the corrected-version path for the same booking reference (RateBoard/BookingBoard corrected the quote before settlement); requires a reason; the prior version stays readable.
- **Record return facts** — input: return ticket reference, booking reference, fleet number, `returned_at`, `odometer_in_miles`, condition summary, fault observations. Effect: stores one active return-fact record per return ticket. Refusals: `returned_at` earlier than the snapshot's effective pickup; fleet number that contradicts the snapshot's fleet number (mismatched case must be refused, not silently settled — the shared identity is booking reference **and** fleet number).
- **Correct return facts** — new version superseding a prior one (wrong time, mis-keyed odometer, wrong ticket), with a reason; does not touch the peer's ticket.
- **Preview settlement** — computes and returns the full line breakdown and totals for a booking reference + return ticket without posting; the operator's check before committing. Same preconditions and refusals as posting.
- **Settle charge** — posts the charge for one booking + one return ticket. Effect: creates a `SETTLED` settlement whose total and lines are frozen. Refusals: missing snapshot; missing return facts; missing `pickup_odometer_miles`; `odometer_in_miles` < `pickup_odometer_miles`; a booking already carrying a live (`SETTLED` or `SUPERSEDED`) charge for the same return ticket (idempotent — return the existing charge instead of duplicating).
- **Re-settle charge** — after a corrected return-fact version or a corrected snapshot version on an already-settled booking: recomputes, marks the prior settlement `SUPERSEDED`, and posts a new settlement version plus the delta as an `ADJUSTMENT` line (positive) or `CREDIT` line (negative) referencing the prior charge. Requires the correction reason. Refuses when the recomputed total equals the prior total (no-op) and when the prior charge is `VOIDED`.
- **Void charge** — for a charge posted in error (wrong booking, wrong member, duplicate): marks `VOIDED` with a reason and posts a reversing credit for the full amount; both records remain readable. Refuses without a reason.
- **Record no-charge settlement** — for a booking that had no billable usage (release refused by VehicleYard, or reservation cancelled before pickup): records a zero-total settlement with `no_charge_reason`, so the reservations coordinator has a charge reference to close the booking out. Refuses if live return facts exist for that booking.
- **List charge events** — audit trail of snapshot recordings, return-fact recordings and corrections, previews, settlements, re-settlements, voids and no-charge records, with timestamps.

Peripheral CRUD variants (delete, hard-update, bulk import, payment capture, invoice PDF, member account statements) are omitted: nothing in the two workflows needs them.

## 5. State & Rules

**Money and arithmetic (documented mechanics).** All amounts are integer USD cents (`currency` `"USD"`, ISO 4217 minor unit 2 — Stripe API reference, "Currencies and amounts"; ISO 4217). No floating-point money. Each line amount is computed as `round_half_up(quantity × unit_rate_cents)`; `total_cents` is the integer sum of line amounts. A settlement is never recalculated in place after posting.

**Calculation rules (ChargeSheet's calculation model; derived from published car-share rate structures, marked simulator choices where the source is silent).**
1. `effective_pickup_at` = snapshot `released_at` when present, else `scheduled_pickup_at`.
2. `billed_hours` = max(1, ceil((`returned_at` − `effective_pickup_at`) in minutes / 60)); time line amount = `billed_hours × hourly_rate_cents`. Early returns bill actual time used with a one-hour minimum (simulator choice; the shared brief says return *time* settles the charge, so reserved-but-unused hours are not billed — Zipcar/Turo consumer terms instead bill reserved days or actual usage depending on plan, so this must not be presented as a vendor rule).
3. `late_minutes` = max(0, `returned_at` − `scheduled_return_at`); if `late_minutes > late_grace_minutes`, `late_hours_charged` = ceil((`late_minutes` − `late_grace_minutes`) / 60) and the late line = `late_hours_charged × late_fee_cents_per_hour`. When the snapshot carries zero grace and zero fee, no late line is produced.
4. `miles_driven` = `odometer_in_miles` − `pickup_odometer_miles`; `excess_miles` = max(0, `miles_driven` − `included_miles`); mileage line = `excess_miles × excess_mile_rate_cents`. Mileage allowance is the booking-level allowance in the snapshot, not a per-day figure derived locally.
5. Protection line = `protection_fee_cents` once per booking when non-zero, labelled with RateBoard's protection option label.
6. **No repricing from later publications:** settlement reads only the pinned snapshot version; a later RateBoard offer never changes an existing or in-flight settlement (shared contract). A snapshot correction must arrive as a new recorded version and be applied through re-settlement.
7. **Faults are not priced here.** A fault observation, a ServiceBay severity classification or a maintenance hold does not change the settlement amount and does not block settlement; the just-returned trip still settles (shared contract). If a fault/cleaning fee schedule is ever required, it needs an explicit snapshot field and rate source — unresolved, left to Draft.

**Lifecycle and evidence authority.**
- `UNSETTLED` is not stored as a settlement status; a booking simply has no settlement until one is posted. Statuses: `SETTLED` → `SUPERSEDED` (replaced by a later version) or `SETTLED` → `VOIDED`; `NO_CHARGE` terminal; `CREDIT_POSTED`/`ADJUSTMENT_POSTED` are represented as the new version's lines, not extra statuses (Draft may collapse this).
- Authorizing evidence: the settlement exists only because (a) BookingBoard's booking reference with its stored rate snapshot identifies the case, and (b) ReturnBay's return ticket for the same booking reference and fleet number supplies time and odometer. Neither can be substituted: a caller's assertion of a different fleet number, member reference, rate or return time than the recorded snapshot/ticket is refused.
- **Mileage basis gap (flagged for Draft).** The shared contract says ChargeSheet uses ReturnBay's return time and odometer reading, but a distance requires a start reading, and the brief's VehicleYard release facts list lock, range and availability only. ChargeSheet therefore holds `pickup_odometer_miles` (and optional `released_at`) in its own snapshot record, transcribed by the operator from the pickup record; settlement refuses without it. This is a local input, not a peer wire field, and must not be described as a VehicleYard API field.
- **Time basis.** All times America/Los_Angeles (PDT, UTC−7 in July 2026); the current instant is 2026-07-24T16:00:00-07:00 and the requested pickup is Saturday 2026-07-25. Timestamps with other offsets are normalized; naive timestamps are refused. No clock skew or early-processing tolerance is introduced: a settlement for a return cannot precede its return time, and return facts timestamped in the future relative to the operator's current time are refused.

**Correction, replacement, terminal paths.**
- *Corrected return ticket* (ReturnBay later fixes return time or odometer): record corrected return facts → re-settle. Prior charge retained as `SUPERSEDED`; delta posted as adjustment (extra amount) or credit (reduction). This covers mis-keyed odometer, wrong return time and mistaken return-ticket reference.
- *Corrected snapshot* (wrong rate, wrong window, wrong fleet): correct snapshot → re-settle with reason. A snapshot correction alone never mutates a posted charge.
- *Charge posted against the wrong booking or member*: void with reason plus reversing credit; the correct booking is settled separately.
- *Mistaken identity*: a return ticket whose fleet number or booking reference does not match the snapshot is refused at recording, not netted into a settlement.
- *No usage*: refused release or pre-pickup cancellation → no-charge record; if a charge was already posted in error, void it.
- Downward and upward corrections are both permitted; nothing is ever hard-deleted. Immutable peer evidence (the return ticket, the snapshot version, the prior charge) is retired or superseded, never rewritten.
- **Tax (open).** Published car-share pricing in Washington is normally quoted before tax, and the shared facts supply no tax rate; ChargeSheet posts the documented line items with no tax line and does not invent a rate. If Draft wants a tax line it needs an explicit, cited rate source. Marked unresolved rather than decided.

## 6. Reference Data

ChargeSheet owns closed catalogs for its own line and status vocabulary; rate values, protection prices and mileage allowances are peer-owned and arrive only through a recorded snapshot, so they are not a seed catalog.

**Line types** (needed to build and read a settlement): `TIME_HOURLY` (unit `hour`), `MILEAGE_EXCESS` (unit `mile`), `LATE_RETURN` (unit `hour`), `PROTECTION_FEE` (unit `booking`), `ADJUSTMENT` (unit `booking`, positive delta on re-settlement), `CREDIT` (unit `booking`, negative correction or void reversal).

**Settlement statuses**: `SETTLED`, `SUPERSEDED`, `VOIDED`, `NO_CHARGE`.

**Units and constants**: currency `USD`, minor unit 2, rounding half-up per line; distance in whole miles; duration in whole hours, minimum 1; time zone `America/Los_Angeles`.

**Prerequisite data**: ChargeSheet opens with **no** snapshots, return facts or settlements — consistent with the shared opening facts (no reservation existed at 2026-07-24T16:00, hence no return ticket and no charge). The first snapshot appears only when the reservations coordinator's booking exists and the coordinator transcribes its terms.

**Illustrative (not fixture) snapshot values**, only to show shape: hourly rate 1250 cents ($12.50/h), included miles 180, excess-mile rate 45 cents/mile, late grace 29 minutes, late fee 1500 cents/hour started, protection "Standard" at 0 cents. Real values come from RateBoard's current publication for the chosen rate code.

## 7. Response Examples

**Limitation:** no verified public car-share settlement API exists, so ChargeSheet's record, list, pagination and error JSON is simulator-local and is left to Draft. The only verified shapes below are from the billing-mechanics reference (Stripe API reference, Invoicing/Credit notes), showing the documented conventions ChargeSheet's amounts follow — not ChargeSheet's envelope and not a car-share vendor response.

Stripe invoice object (excerpt; integers in minor units, lowercase ISO currency, status enum):
```json
{
  "id": "in_1Nxxxx",
  "object": "invoice",
  "amount_due": 3750,
  "amount_paid": 0,
  "amount_remaining": 3750,
  "currency": "usd",
  "status": "open",
  "created": 1753401600
}
```
Stripe credit note (excerpt; the documented mechanism for reducing an already-issued amount):
```json
{
  "id": "cn_1Nxxxx",
  "object": "credit_note",
  "amount": 500,
  "currency": "usd",
  "invoice": "in_1Nxxxx",
  "type": "post_payment",
  "status": "issued"
}
```
Documented behaviors worth preserving: amounts are integers in the currency's minor unit; a posted document is voided or credit-noted rather than deleted or edited; repeated submissions with the same idempotency key return the original object instead of creating a duplicate (Stripe API reference, "Idempotent requests"). ChargeSheet's equivalent choices are one live settlement per return ticket and a reversing credit on void.

**Sources consulted from memory (no web access this run):** Stripe API reference — Invoicing, Credit notes, Idempotent requests, currencies/amounts; ISO 4217; IANA time zone database (`America/Los_Angeles`); Zipcar Help Center rate/fee and mileage-allowance pages; Turo Help Center trip-price, extra-mileage and post-trip-charge pages; Getaround Help Center fee pages; car2go/sharenow developer API documentation (vehicles only). These establish fee categories and billing conventions, not an API contract for this member.