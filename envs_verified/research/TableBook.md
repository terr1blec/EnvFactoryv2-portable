## 1. Direction

**TableBook** — the reservations host's availability-and-acceptance desk for Bellwether Kitchen, West Asheville. It fills the missing counterpart to the supper club's dinner case: a venue-side record of published table availability by date, seating time and party size, and a numbered acceptance that fixes a party's headcount and seating (and nothing else — no menu price, no voucher terms).

## 2. Overview

Operator: the reservations host at Bellwether Kitchen, 743 Haywood Road, West Asheville, Asheville, North Carolina, working in America/New_York (EDT, UTC−4) on Monday 20 July 2026, 10:00 local (14:00Z). Two connected workflows:

1. **Publish and search availability.** The host publishes, per service date, the seatings each seating space (dining room, private room, patio) will accept, with the party-size range that space admits, its turn time and how many tables remain, then answers a party-size-and-window availability search.
2. **Record a request, then accept or decline it.** The host records the club coordinator's ask (Friday 24 July 2026, 19:00 seating, arrival 18:45, party of 12, carrying the coordinator's dinner-case reference), checks availability, and either confirms a space — issuing a reservation reference that fixes headcount 12 and the 19:00 seating in the private room — or declines with reason code `no_table_for_party`. A confirmed reservation can later be rescheduled (supersession, not editing) or cancelled, and the coordinator reads its standing back by the same reference.

**Source basis and limitation.** No public, vendor-documented restaurant reservation API is available to me for this build: OpenTable GuestCenter and Resy's partner/ResyOS APIs are partner-gated and not publicly specified, and Resy's consumer endpoints are undocumented. The closest publicly documented specification is Google's **Reserve with Google Booking Server API** (`CheckAvailability`, `CreateBooking`, `UpdateBooking`, `GetBookingStatus`, `ListBookings`, plus the availability feed `UpdateAvailability`), which I rely on from memory of Google's Maps Booking developer documentation (developers.google.com/maps-booking). Its model — merchant/service identified slots with start time, duration, party size, resource ids and a confirmation mode, and bookings that carry `booking_id`, status, party size and start time — matches this workflow, but I could not re-verify field names or enum members offline; those are flagged as unverified below. Everything else (space codes, turn times, request records, local envelopes, cancellation reasons) is a simulator adaptation grounded in ordinary restaurant practice (turn times per space, private-room capacity, party-size limits per seating area), not vendor fact.

**Explicit exclusions (stated once).** TableBook holds no menu version, dish, allergen or dietary code, no per-head price, package price, voucher terms, cancellation fee or refund, no delivery, and no post-visit review. Those belong to MenuBoard, PackageDesk, DeliveryDesk and MerchantIndex. A reservation here carries seats and a seating time only.

## 3. Entities

**SeatingSpace** (reference data, host-maintained). The physical seating area availability is published against.
- `space_code` (closed local set: `dining_room`, `private_room`, `patio`), `space_name`, `min_party_size`, `max_party_size`, `turn_minutes`, `active`, `note`, `updated_at`.
- Grounding: restaurant practice — a seating area admits a party-size band and a turn time; a private room's capacity bounds the party. Google's slot model likewise ties a slot to a resource/service and a maximum party size (unverified field names).
- Relationship: one space has many availability slots and many reservations. Party size is validated against the space's band, never against a price or menu.

**AvailabilitySlot**. One published, bookable seating of one space on one service date — the unit a search returns and a confirmation consumes.
- `slot_reference`, `service_date` (local calendar date, e.g. `2026-07-24`), `seating_time` (local wall-clock time, e.g. `19:00`), `time_zone` (`America/New_York`), `space_code`, `tables_total`, `tables_available`, `status` (`open` | `withdrawn`), `published_at`, `withdrawn_at`, `withdrawal_note`.
- Derived instant for temporal checks: local time + 4h on 2026-07-24 (EDT) → `2026-07-24T23:00:00Z` for a 19:00 seating.
- Adaptation note: Google's availability feed represents each slot with start time in epoch seconds, a duration and resource ids; this simulation uses local date + local time + space code and a remaining-table count instead. Which of the two (epoch or local wall clock) is authoritative is a Draft choice, but the shared case window is stated in America/New_York local time, so local time must be preserved on the wire.

**ReservationRequest**. The party's ask, as recorded by the host on the coordinator's behalf, before any decision.
- `request_reference`, `dinner_case_reference` (opaque external reference the coordinator supplies so the same dinner case can be identified downstream — e.g. Haywood Table's Friday 24 July 2026 dinner case; TableBook does not interpret it), `service_date`, `requested_seating_time`, `arrival_time` (mirrored input, e.g. `18:45`), `party_size`, `preferred_space_code` (optional), `contact_name`, `note` (free text; dietary/allergen content is never interpreted here), `status` (`pending` | `confirmed` | `declined` | `withdrawn`), `recorded_at`, `decided_at`, `decline_reason_code`, `reservation_reference` (set only on confirmation), `withdrawal_note`.
- Ownership: TableBook owns the request record; the party size and date it carries are the coordinator's assertion, but they become binding only through the reservation TableBook issues.

**Reservation**. The acceptance — the fact downstream copies.
- `reservation_reference` (stable, host-issued), `request_reference`, `dinner_case_reference`, `service_date`, `seating_time`, `time_zone`, `party_size` (fixed at confirmation, immutable), `space_code` / `space_name`, `turn_minutes`, `seating_ends_at` (derived: seating time + turn, e.g. 19:00 + 120 min = 21:00), `arrival_time` (mirrored input), `contact_name`, `note`, `status` (`confirmed` | `cancelled` | `superseded`), `issued_at`, `issued_by`, `cancelled_at`, `cancellation_reason_code`, `supersedes_reservation_reference`, `superseded_by_reservation_reference`.
- Explicitly absent: any USD amount, per-head price, package/voucher terms, menu version, allergen or dietary field, deposit or fee. Downstream must take those from MenuBoard/PackageDesk, never from here.
- Relationship: one request yields at most one live reservation; a reservation belongs to exactly one slot's date/time/space; a reschedule chains references rather than editing a reservation.

**ReservationEvent** (append-only audit). `event_reference`, `subject_type` (`request` | `reservation` | `slot`), `subject_reference`, `event_type` (recorded, corrected, confirmed, declined, withdrawn, rescheduled, cancelled, slot published, slot withdrawn), `occurred_at`, `detail`.

## 4. Tools

Capabilities the workflow requires (names/signatures/envelopes left to Draft):

- **Read the catalogues and rules** — space bands, turn times, slot/request/reservation statuses, the shared refusal reason set, local cancellation reasons, the local time zone and the seating-date rule. Prerequisite for every write.
- **List seating spaces** — so a host can see which area can take a party of 12 (private room, max 12) before searching.
- **Publish availability** — for one service date, one or more slots (space, seating time, party-size range validated against the space, tables offered). Refuses a duplicate (same date, time, space) and a date in the past relative to current time; superseding publication is not needed — additional slots can be added, and a wrong slot is withdrawn rather than deleted. Source analog: the Reserve with Google availability feed's `UpdateAvailability` (unverified name).
- **Withdraw an availability slot** — marks a published slot `withdrawn` with a note (private room taken for a private event, staff shortage), keeps it readable, and stops it from satisfying new requests. It does not silently cancel or alter an existing confirmed reservation.
- **Search availability** — inputs: service date, party size, earliest/latest seating time, optional space; returns open slots whose space band admits the party size and whose `tables_available` > 0, with remaining tables and turn time. This is the check the host runs before deciding. Source analog: `CheckAvailability` (Google; response shape unverified).
- **Record a reservation request** — inputs as in the ReservationRequest entity; sets status `pending`; accepts a request that cannot be fulfilled (the refusal is a decision, not an input error) but refuses a party size above every active space's maximum, a seating date/time already in the past, and an obviously duplicated live request for the same dinner-case reference, date, time and party size (simulation idempotency choice; no vendor claim).
- **Confirm a request (accept)** — inputs: `request_reference`, chosen `space_code`, and the seating time/slot it will occupy (may equal the requested time). Preconditions: request still `pending`; a slot exists for that date/time/space, is `open`, has a table left, and its space band admits the party size. Effect: decrements `tables_available`, issues the reservation reference, fixes `party_size` and `seating_time` on the reservation, sets the request to `confirmed` and stamps `decided_at`. Refusals: no qualifying slot, already-decided request, slot withdrawn, past seating instant.
- **Decline a request** — inputs: `request_reference`, `decline_reason_code` (only `no_table_for_party` from the shared set applies here), optional note. Effect: request `declined`, `decided_at`, reason stored; no reservation, no seat consumed. Idempotent re-decline is refused as already decided.
- **Read a request / list requests** — by reference, and by service date, status or dinner-case reference, so the coordinator's ask can be identified and its decision read.
- **Get a reservation and its standing** — returns the fixed headcount, seating time, space, turn, status, and, if it no longer stands, whether it was cancelled (with reason) or superseded (with the replacement reference). This is the read SupperDesk performs to observe the effect; Google's `GetBookingStatus` is the loose analog (unverified).
- **Reschedule a reservation** — inputs: `reservation_reference`, new service date/seating time and optional new space, or a target slot reference. Preconditions: reservation currently `confirmed`; a qualifying open slot exists; the party size is unchanged. Effect: releases the old slot's table, consumes the new one, issues a **new** reservation reference with `supersedes_reservation_reference` pointing back, and marks the old one `superseded` with `superseded_by_reservation_reference`. Adaptation: Google's `UpdateBooking` can return a new booking id for material changes, but I could not verify that behaviour offline — the supersession chain is this simulator's own choice.
- **Cancel a reservation** — inputs: `reservation_reference`, local cancellation reason code, note. Effect: status `cancelled`, seats returned to the slot, `cancelled_at`; re-cancel is refused. No fee, deposit, refund or voucher consequence exists here.
- **Correct recorded details** — before a decision: the request's date, seating time, party size, arrival time, contact name, preferred space or `dinner_case_reference`, while status is `pending`. After confirmation: contact name, arrival time, note and a mis-keyed `dinner_case_reference` only; headcount, seating time and space are **not** correctable in place — they require reschedule or cancel-plus-new-request. Every correction is an event, never a silent overwrite.
- **Withdraw a pending request** — when the party or the coordinator changes its mind before the host decides, so a stale pending ask does not sit in the queue.
- **List reservations / read the audit trail** — filtered by service date, status, space or dinner-case reference; plus the append-only event list for a request or reservation.

Deliberately omitted: table-number assignment, deposits/prepayment, waitlists, guest profiles, review submission, menu or price endpoints.

## 5. State & Rules

**Local time and dates.** All seatings are America/New_York wall-clock times on a local calendar date; on 2026-07-24 that is EDT, UTC−4, so 19:00 local = 23:00Z. A slot's instant is derived for eligibility checks only; the wire keeps local date/time plus zone. (Simulation convention, consistent with the shared facts.)

**Party-size eligibility.** A request or confirmation is only possible against a space whose `min_party_size ≤ party_size ≤ max_party_size`. With the opening space catalogue (dining room 2–6, private room 8–12, patio 2–4), a party of 12 can only be seated in the private room — which is why the private room's 19:00 seating is the fact that makes the main path work.

**Seat accounting.** Confirming consumes one table from the chosen slot (`tables_available` − 1); a slot with zero remaining tables cannot be confirmed. Cancelling and rescheduling-release return the table. A slot cannot be over-booked; concurrent confirms against the last table fail for all but one.

**Decision transitions.** `pending → confirmed` (seat consumed, reservation issued) or `pending → declined` (reason `no_table_for_party`, nothing consumed) or `pending → withdrawn` (host, before decision). A decided request is terminal; re-confirming or re-declining is refused and a fresh request is required. Only a `pending` request may be corrected.

**Headcount and seating are fixed by the acceptance.** The reservation's `party_size`, `seating_time` and `space_code` are set at confirmation and immutable thereafter; a party-size change requires cancelling and recording a new request, and a time change requires reschedule. This is the rule the shared workflow depends on ("the reservation fixes the headcount at 12 and the 19:00 seating"); it is stricter than Google's `UpdateBooking`, which appears to permit party-size changes, and the strictness is this simulator's choice.

**Reservation lifecycle.** `confirmed → cancelled` (with reason, seats returned) or `confirmed → superseded` (only via reschedule; the replacement reference is live and the old one reads as replaced). Terminal records stay readable. There is no in-place edit of a reservation's seating facts.

**Slot withdrawal is not a reservation action.** Withdrawing a slot stops it satisfying *new* requests and searches. An existing confirmed reservation in that slot is untouched and must be rescheduled or cancelled explicitly by the host — the recovery path for a room that becomes unavailable. A pending request whose only candidate slot was withdrawn can still be declined `no_table_for_party`.

**Temporal boundaries.** A slot whose seating instant is before current time cannot be published retroactively, requested, or confirmed; a reservation for a past service date cannot be rescheduled into the past. No clock skew or future-event tolerance is introduced to admit an example early. Marking a party seated, a no-show or a completed visit is *not* modelled: it would only be meaningful after 2026-07-24 19:00 local, which is beyond the opening state (Draft may omit it; if included it must refuse before the seating instant).

**Correction coverage.** Wrong date/time/zone entry, wrong party size, wrong contact and a mis-keyed dinner-case reference are corrected on a pending request and audited. After confirmation, only non-seating details and the case reference are correctable; a wrong headcount or time is repaired by reschedule/cancel, never by mutating a fixed reservation. There are no unsent drafts in this member: the host records the ask directly, so a mistaken ask is corrected or withdrawn, not drafted.

**Boundary rules (money and menu).** TableBook stores and returns no USD amount, per-head price, voucher term, cancellation deadline, fee, menu version, allergen code or dietary requirement code; a downstream case that needs those must read them from PackageDesk/MenuBoard/DeliveryDesk. The shared refusal set is `no_table_for_party | menu_unavailable | outside_delivery_window | over_budget`; TableBook emits only `no_table_for_party` and must not accept the other three as its own decline reasons. TableBook's cancellation reason codes are local (`guest_cancelled`, `venue_cancelled`, `space_withdrawn`, `host_corrected`) and should not be presented as part of the shared handoff contract.

**Unresolved / for Draft.** (a) Whether a reservation reference is one per booking with a supersession chain (proposed) or a versioned reference; (b) whether requests carry an expiry hold (real systems often hold a pending request for minutes/hours — not required by the workflow); (c) exact local reference formats and event vocabulary; (d) whether a slot-level "remaining tables" count or explicit table references are surfaced; (e) whether a no-show/seated marker is added at all.

## 6. Reference Data

**Seating spaces (host-maintained, opening state — representative, not a closed eligibility catalogue):**

| space_code | space_name | min_party_size | max_party_size | turn_minutes |
|---|---|---|---|---|
| `dining_room` | Dining Room | 2 | 6 | 90 |
| `private_room` | Private Room | 8 | 12 | 120 |
| `patio` | Patio | 2 | 4 | 75 |

The search tool needs the bands to answer "can you seat 12?"; confirmation needs them to validate the chosen space.

**Published availability, opening state — Friday 24 July 2026 only (all local America/New_York), illustrative counts for Draft to seed:**

| space_code | seating_time | tables_available |
|---|---|---|
| `private_room` | 17:30 | 1 |
| `private_room` | 19:00 | 1 |
| `private_room` | 20:45 | 1 |
| `dining_room` | 17:30 | 3 |
| `dining_room` | 18:45 | 2 |
| `dining_room` | 19:00 | 2 |
| `dining_room` | 19:30 | 2 |
| `patio` | 18:00 | 2 |

No requests and no reservations exist at opening; no other service date is published. The private room's 19:00 table is what makes the main path reachable; withdrawing it is what makes the `no_table_for_party` path reachable.

**Closed code sets:** slot status `open | withdrawn`; request status `pending | confirmed | declined | withdrawn`; reservation status `confirmed | cancelled | superseded`; shared refusal reasons as above (only `no_table_for_party` usable here); local cancellation reasons as above. **Conventions:** time zone `America/New_York`, EDT = UTC−4 on 2026-07-24; dates as local calendar dates; no currency fields exist in this member.

**Prerequisite data path:** spaces and slots are TableBook's own static/local records, editable only through publish/withdraw; the only peer-owned value arriving here is the coordinator's opaque `dinner_case_reference` on a request, which is accepted as given and never validated against another system.

## 7. Response Examples

**Limitation.** I could not reach the vendor documentation in this run, so no source response is verified. The Reserve with Google Booking Server API's booking shape is recalled as roughly:

```json
{ "booking": { "booking_id": "string",
               "status": "CONFIRMED",
               "merchant_id": "string",
               "service_id": "string",
               "start_time_sec": "1753398000",
               "duration_sec": "7200",
               "party_size": 12,
               "resource_ids": ["private_room"] } }
```

Treat `booking_id`, `status`, `start_time_sec` (int64 epoch seconds), `duration_sec`, `party_size`, `resource_ids` as *recalled, unverified* names; the enum members (`CONFIRMED`, `CANCELED`, `DECLINED`, and any pending state) are likewise unverified. Do not build a wire contract on this JSON.

**What is settled for this member instead (business fields, not envelopes).** A confirmation must expose, at minimum: `reservation_reference`, status `confirmed`, `service_date` `2026-07-24`, `seating_time` `19:00` with `time_zone` `America/New_York`, `party_size` 12, `space_code` `private_room` (name "Private Room"), `turn_minutes` 120, `dinner_case_reference` as supplied, `issued_at`. A decline must expose: `request_reference`, status `declined`, `decline_reason_code` `no_table_for_party`, `decided_at`. No monetary, voucher, menu-version, allergen or dietary field may appear in either payload. Local record/list/pagination/error JSON, reference formats and event shapes are Draft's to design.