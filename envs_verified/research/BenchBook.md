## 1. Direction

**BenchBook** — the hire-coordinator's booking desk for WorkshopHire, a tool-and-equipment hire cooperative: it owns the client/site-access record, the category rate-and-availability picture, and the numbered, immutable booking versions that YardDispatch and DepositLedger key their job and money records on. It fills the "upstream booking basis" gap: the other two members cannot act until a confirmed version exists, and BenchBook must read back their standing before it can show the hire closed.

## 2. Overview

Operator: the hire coordinator at WorkshopHire (14 Water Street, Troy, New York; America/New_York, EDT = UTC−4). Opening instant 2026‑07‑20T13:00:00Z (09:00 local). Two connected workflows are in scope: (a) **make a promised hire releasable** — complete missing site access on booking WH‑2026‑0718 for Riverside Renovations, issue a confirmed version carrying the exact hire window, the SCAFF and POWER category lines, the USD 500 refundable deposit and the USD 340 agreed hire charge, then read back dispatch and deposit standing to close; (b) **amend the dates once** — issue a new version for an extended end date so downstream users reschedule one collection job and supersede one unsettled charge rather than duplicating them.

**Source status.** No publicly documented OpenAPI/Swagger specification or SDK reference could be verified for the tool-hire systems that model this area (Point of Rental, MCS Rental Software, inspHire, HireHop); their integrations are partner/enterprise and the interface documentation is not public. So this member is grounded in **business practice**, not a vendor wire contract: standard equipment-rental agreement practice (American Rental Association rental-agreement guidance: hire period, day/week rates with a minimum period, refundable security deposit, deposit deductions for cleaning, damage or missing items) and hire-period/off-hire amendment practice (Construction Plant-hire Association *Model Conditions for the Hiring of Plant*: charges accrue from delivery until off-hire, and the hire period is varied by notice). Every API-level shape below is therefore **simulator-local**; the fixed business values in the shared brief are treated as the contract.

**Exclusions.** No payment capture, card handling or invoicing beyond reading DepositLedger standing; no vehicle/driver assignment or delivery execution; no deposit-release or deduction decision; no client self-service, pricing negotiation engine, or fleet maintenance records.

## 3. Entities

**Client** — BenchBook-owned register. `client_id` (local), legal/trading name, contact name, phone, billing reference. Seeded: *Riverside Renovations* (the client on WH‑2026‑0718) plus a deliberate near-name distractor (*Riverside Restoration LLC*) so identification by name alone is unsafe and lookups must use the booking reference.

**Site** — the place of use, owned by BenchBook because the coordinator holds access details. Label `St. Agnes Lofts`, address `8 State Street, Troy, New York, USA`, site contact name (nullable), site contact phone (nullable), `gate_code` (nullable, sensitive — surfaced only where the operator needs it). Relationships: one site per booking version snapshot; site may be reused by several bookings. The access fields may legitimately be **absent** (opening state) and are completed by the coordinator.

**Booking** — the hire case, identified publicly by `booking_ref` = `WH-2026-0718`. Fields: reference, client, site, current confirmed version reference (nullable at opening), overall standing (derived: awaiting access / confirmed / amended / dispatched / closed / cancelled), created_at, cancelled_at + cancellation reason (nullable). Local surrogate IDs stay internal; peers see only `booking_ref` + version identity.

**BookingVersion** — the immutable published basis and the shared handoff record. Fields: `booking_ref`, **version identity** (stable, opaque, ordered, never reused or renumbered), issued_at, superseded flag / supersedes pointer, revision reason (`SITE_ACCESS_COMPLETED` | `WINDOW_AMENDED` | `ACCESS_CORRECTED`, local vocabulary), hire window **start_local** and **end_local** (wall-clock America/New_York with −04:00 offset; opening window Tue 2026‑07‑21T08:00 → Fri 2026‑07‑24T16:00), equipment lines, `deposit_amount_usd` = 500.00, `hire_charge_usd` = 340.00 for the opening window, site-contact snapshot and gate-code snapshot, client snapshot. Versions are complete snapshots (no deltas) so a peer reading one version never has to reconstruct from an older one.

**EquipmentLine** (inside a version) — `category_code` from the shared closed set `SCAFF | POWER | LIGHT`, description (`6.0 m alloy scaffold tower`, `3.5 kVA generator`), quantity (metres for SCAFF, kVA rating for POWER — carry the descriptive string; the brief's 6.0 m / 3.5 kVA are attributes, not a booking quantity of 6). At least one line per version.

**EquipmentCategory / Availability** — reference record per category (code, name, day rate, fleet units) plus derived availability per category per window: fleet units minus quantities committed by other confirmed versions whose windows overlap. Opening case needs capacity for one SCAFF tower and one POWER generator over 21–24 July.

**StandingObservation** — readback record appended per booking version: `dispatch_state` (`RELEASED | DELIVERED | COLLECTED | BLOCKED`), `return_condition` (nullable; on COLLECTED one of `CLEAN | WORN | DAMAGED | MISSING`), deposit standing (`HELD | RELEASED | DEDUCTED`), settled charge amount and count, source member, `source_version`, observed_at. Read-only from BenchBook's side; nothing here is writable by the hire coordinator.

## 4. Tools

No verified source endpoints; the capabilities below are the workflow necessities. Keep at least 70% at ≤2 inputs — the marked single-input reads carry most traffic.

- **Read one booking** by `booking_ref` (1 input). Returns booking, current version (or "no confirmed version yet"), site-access completeness, and the latest standing observations for the current version. Must refuse an unknown reference rather than fuzzy-matching a client name.
- **Read the current version basis** by `booking_ref` (1 input) — the exact payload peers consume (version identity, window, lines, deposit, charge, site contact, gate code).
- **Check category availability** by `category_code` (1 input; current window inferred or default = today's local date) or by category + window (3 inputs) — returns fleet units, committed units, free units, next free date. Scoped, never a full booking dump.
- **Set/complete site access** by `booking_ref` + contact name + phone + gate code (3–4 inputs; one of the deliberate >2 tools). Writes to the draft basis only; does not itself publish anything.
- **Issue a confirmed version** by `booking_ref` (1 input) — snapshots the current draft basis and publishes it as the new current version, superseding the prior one. Atomic refusal conditions listed in §5.
- **Amend the end date** by `booking_ref` + `new_end_date` (2 inputs; time-of-day carried from the current version) — publishes a new version with the amended window and a recomputed charge, superseding the current one.
- **Correct site access** by `booking_ref` + corrected field(s) (2–3 inputs) — new version; exists because a wrong gate code must be fixable without cancelling the hire.
- **Cancel the booking** by `booking_ref` + reason (2 inputs) — terminal; the standing peers read becomes CANCELLED so DepositLedger releases the hold and captures no charge.
- **Read standing** by `booking_ref` (1 input) — dispatch state, return condition, deposit standing, settled charge amount, and the version each observation refers to; flags superseded-version observations.
- **Close** — preferred as a *derived* condition shown on every read, not a separate write: closed when the current version's dispatch standing is COLLECTED with a return condition and the deposit standing is settled (released or deducted) with exactly one settled charge. If Draft prefers an explicit confirm action, it must refuse when either evidence is missing (1 input).

## 5. State and Rules

**Opening state.** The booking exists with client, site address, hire window, SCAFF and POWER lines, USD 500 deposit and USD 340 charge already held in the **unconfirmed draft basis**; site contact and gate code are null. No confirmed version has been issued, which is consistent with YardDispatch and DepositLedger holding nothing. Do not create a dispatch job, deposit hold or charge in BenchBook's fixtures.

**Issuing a version.** Preconditions, all atomic (any failure = no write, no partial version):
1. Site contact name, phone and gate code all present and non-blank; a gate code of only whitespace is missing.
2. Window valid: both ends inside counter/yard hours 07:30–17:00 local, Monday–Saturday (Sunday is closed); start strictly before end; start not earlier than the current local time.
3. Every line's `category_code` is in `{SCAFF, POWER, LIGHT}`.
4. Capacity available for every line over the window (overlap check against other confirmed versions).
5. **No-op refusal:** if the pending basis is byte-for-byte identical to the current version's basis, do not mint a new version — return the existing version. This is the main guard against the "charge twice" failure: DepositLedger keys on `booking_ref` + version, so a gratuitous version would look like a new basis.
6. Deposit amount is carried, not recomputed, on any non-initial issue.

**Version identity.** One current version per booking; earlier versions are retained read-only and flagged superseded with their issuance time. Peers never see a renumbered or mutated version; an amendment always adds a version. Standing observations must name the version they describe; an observation naming a superseded version is displayed as historical and **cannot close or otherwise advance the current version**.

**Amendment.** Only the hire coordinator may change dates (YardDispatch does not). Extension scenario: on 2026‑07‑22 the client asks to extend to Saturday 25 July — a working day, so the end becomes 2026‑07‑25T16:00−04:00 and the revised charge becomes 5 billable days. Rules: the new end must be strictly after the start; the start cannot be moved once the current version reports DELIVERED (a started hire is only extinguishable by collection); after COLLECTED or after the deposit is settled, date amendment is refused and the booking is terminal — a settled charge is not superseded by a BenchBook version. Deposit stays at USD 500 on every amended version (DepositLedger keeps the original hold). The charge basis for an amended window is recomputed on the local rate rule (§6) or recorded as a new agreed amount; either way **one** charge basis is published per version.

**Cancellation.** Only BenchBook may cancel. Allowed while the current version is not COLLECTED and the deposit is not settled; refused otherwise. Cancellation is terminal; a cancelled booking cannot be reinstated — the coordinator opens a fresh booking instead. The BLOCKED dispatch path terminates here (BenchBook cancels, DepositLedger releases, no charge captured).

**Closure.** Derived from evidence, not asserted: closed ⇔ current version has a COLLECTED observation with a return condition from the shared set **and** a deposit standing of RELEASED or DEDUCTED with exactly one settled charge for that version. A caller (or a stale observation) cannot declare closure; BenchBook never computes the deduction, the released amount or the charge — it displays DepositLedger's standing and refuses to show "closed" if the settled charge amount contradicts the current version's basis.

**Evidence and time.** Standing observations record `observed_at` and source version. An observation timestamped before the version it names was issued is invalid and refused. Delivery standing arriving before the hire window starts is acceptable (the 07:30–09:00 delivery window precedes the 08:00 start); no clock-skew tolerance is invented. Reading does not mutate peer state — a read that shows RELEASED is not a delivery.

**Correction coverage.** Wrong booking reference → refused lookup (no inference from the similar client name). Wrong gate code or wrong contact → ACCESS_CORRECTED version. Wrong amended end date → another amendment version; only the latest is current, so the downstream job/charge supersedes rather than duplicating. An unsent draft (access still incomplete) is never visible as confirmed and produces no peer record.

## 6. Reference Data

| Table | Entries (representative) | Needed by |
|---|---|---|
| `category_code` (shared closed set, complete) | `SCAFF` scaffold towers & access; `POWER` generators & distribution; `LIGHT` lighting towers | version lines, availability check |
| Local category rate card *(simulator choice, reproduces the fixed 340)* | SCAFF 65.00/day, fleet 4; POWER 20.00/day, fleet 6; LIGHT 15.00/day, fleet 8 | charge recomputation on amendment |
| Hire-day rule *(local)* | billable days = calendar days touched by the window in America/New_York, minimum 1; 21→24 July = 4 days × (65+20) = 340.00; 21→25 July = 5 days = 425.00 | explains the agreed 340 and the single revised charge |
| `dispatch_state` (shared, complete) | RELEASED, DELIVERED, COLLECTED, BLOCKED | standing readback |
| `return_condition` (shared, complete) | CLEAN, WORN, DAMAGED, MISSING | closure evidence |
| Cancellation reasons (local) | CLIENT_REQUEST, ACCESS_DENIED, EQUIPMENT_UNAVAILABLE | cancel action |
| Hours calendar | Mon–Sat 07:30–17:00 America/New_York; Sunday closed | window validation |
| Prerequisite people/places | Riverside Renovations; Riverside Restoration LLC (distractor); St. Agnes Lofts, 8 State Street, Troy; 2–3 other confirmed bookings placed to make SCAFF/POWER availability non-trivial | identification and availability |

The rate card and day rule are simulator decisions offered because the brief fixes an *agreed* 340 with no rate schedule; if Draft prefers to treat the charge as an operator-entered agreed amount, the deposit of 500 must still be carried unchanged across amendments. Category codes, dispatch states and condition codes are source-grounded closed sets and must be implemented in full on both sides.

## 7. Response Examples

No verified vendor response shapes exist for this member (no public OpenAPI/SDK documentation found for the named tool-hire products), so no JSON envelope is asserted here. Draft owns the local record, list and error shapes. The consequential values that are fixed and must appear unchanged in any published basis are: booking reference `WH-2026-0718`; client `Riverside Renovations`; site `St. Agnes Lofts, 8 State Street, Troy`; window `2026-07-21T08:00−04:00` → `2026-07-24T16:00−04:00`; category codes `SCAFF`, `POWER`; deposit `500.00` USD refundable; agreed hire charge `340.00` USD; dispatch states `RELEASED | DELIVERED | COLLECTED | BLOCKED`; return conditions `CLEAN | WORN | DAMAGED | MISSING`. Standing readback must expose, at minimum, dispatch state, return condition when COLLECTED, deposit standing, settled-charge amount, and the version identity each observation refers to — including the nullable/absent case before any peer has recorded anything.