## 1. Direction

**SponsorRights** — the effective-dated contractual benefit register for one sponsorship contract (TFS26-041). It fills the one gap the ecosystem cannot get anywhere else: an authoritative, as-of-dated answer to *which revision governs* and *which benefit lines are eligible*, with withdrawn lines still visible as evidence.

## 2. Overview

The operator is the sponsorship operations coordinator for Twin Forks Summit 2026 at Bellwether Hall, Boise. SponsorRights is a read-only register she opens second in the workflow: she resolves sponsor key SP-2047 → contract TFS26-041 → the revision in force at the opening instant (TFS26-041-R4, effective 2026-07-17), and reads the benefit lines that govern the next two connected workflows — venue space reservation and ticket allocation — plus the timetable write-up. The **authoritative revision label** it returns (`TFS26-041-R4`) is the single string every downstream record must cite (venue bookings, ticket allocations, SponsorGrid rows, the SponsorMail confirmation, the SponsorChannel post), and only the ACTIVE lines authorize allocation. The withdrawn HOSPITALITY and DIGITAL lines stay readable in R4 so a peer's stale hold can be explained rather than silently reused.

**Scope of this member:** contract header, revision timeline (superseded / in force / scheduled), and benefit-line versions across revisions, plus a diff between two revisions. **Exclusions:** it holds no contact data (SponsorCRM owns that), no venue availability, no ticket allocation rows, no schedule grid, no mail or channel content; it has **no write tools at all** — every operation is a read, and the register changes only when a future executed amendment is loaded by an out-of-band contract-admin process (not exposed here).

**Source basis and limitation (important):** SponsorRights is a fictional system; there is no public vendor API specification, no OpenAPI/Swagger file and no SDK to verify against, and this run has no web access. Its semantics are therefore grounded in two well-documented, vendor-neutral practices rather than in one product's contract: (a) **amendment-and-supersession in contract lifecycle management** — an executed amendment supersedes the base agreement prospectively, carries its own effective date and label, and prior versions are retained for audit and comparison (as described in Ironclad and DocuSign CLM amendment/renewal documentation); and (b) **effective-dated validity intervals with non-overlap and "as-of" resolution**, the standard pattern in HR/finance master-data systems (Workday and SAP effective-dated records). All field names, IDs, status derivation, error envelopes and pagination below are **simulator-local** and must be labeled as adaptations, not vendor endpoints. Delivery practice for event sponsorship fulfillment (each contractual element tracked to delivery; IEG/ESP sponsorship fulfillment reporting guidance) supplies the business framing that a benefit line is a deliverable, not a booking.

## 3. Entities

Identity rule for the whole ecosystem: **stable keys only** — `sponsor_key` (SP-2047) and `contract_key` (TFS26-041) select records; names never do. Same-name accounts and same-name contracts exist purely as decoys.

### Contract
The agreement between the event organizer and one sponsor for one event.
- `contract_key` — stable, e.g. `TFS26-041` (fixed by the brief for the primary case).
- `sponsor_key` — owning sponsor, `SP-2047` for the primary case; the join to SponsorCRM and SponsorTickets.
- `event_key` — `TFS26`.
- `contract_status` — closed catalog shared with the ecosystem: `ACTIVE`, `PENDING`, `WITHDRAWN`, `CANCELLED`, `CONFIRMED`. For contracts only `ACTIVE`, `PENDING` and `CANCELLED` are seeded here.
- `agreement_title`, `executed_on` (calendar date, America/Boise), `summary`.
- Decoy contracts belong to other sponsor keys (e.g. a similarly named "Northwind Payment Services" entity under a different `sponsor_key`) and possibly a cancelled addendum of SP-2047's own; a contract must never be selected or reported because its title matches. No contact, email or phone fields exist on this record — SponsorRights "does not share contact data".

### ContractRevision
A versioned, effective-dated instrument of the contract. Provenance for every downstream citation.
- `revision_key` — the **authoritative revision label**, format `{contract_key}-R{n}` (`TFS26-041-R4`, fixed by the brief; later `TFS26-041-R5` in the alternate path). This exact string is what peers copy; no reformatting, no aliasing.
- `contract_key`, `revision_number` (integer, monotonic per contract).
- `effective_from` — instant (UTC), the beginning of the validity interval; derived from a Boise business date (see State & Rules R8).
- `effective_to` — instant or **null**; null means open-ended (no known successor).
- `executed_on` — calendar date the instrument was signed (may precede `effective_from`; that is how a forward-dated amendment appears).
- `supersedes_revision_key` — nullable; the revision this one replaces.
- `superseded_by_revision_key` — nullable; filled once a successor exists. The two fields are the audit chain and are never inferred from ordering alone.
- `amendment_note` — short description of what the amendment changed ("withdrew VIP lounge naming and stage announcement; revised ticket quota").
- Derived, not stored: whether the revision is **in force**, **superseded** or **scheduled (future-effective)** is computed from `effective_from` / `effective_to` against the queried instant.

### BenefitLine (versioned per revision)
One contractual deliverable as it stands in one revision. The unit of eligibility.
- `benefit_id` — stable across revisions (e.g. `BNF-041-HOSP-01`), so withdrawal and change are traceable.
- `revision_key` — the revision this version belongs to.
- `category` — closed shared catalog `SIGNAGE | SESSION | TICKETS | HOSPITALITY | DIGITAL` (exact spellings and casing as supplied).
- `state` — `ACTIVE | PENDING | WITHDRAWN | CANCELLED | CONFIRMED`. **Only `ACTIVE` is eligible for downstream allocation.** A withdrawn or cancelled line is retained, never deleted, so a peer can see why its earlier hold is stale. See State & Rules R3 on `CONFIRMED`.
- `quantity` — integer, whole units, never fractional; `unit` label is implied by the category (`placement`, `slot`, `ticket`, `named_room`, `announcement`). `TICKETS` quantity is a whole number of tickets; `SESSION` quantity must total exactly 2 in R4 (two slots — either two lines of 1 or one line of 2 whose count is unambiguous; Draft chooses, but the count 2 must be explicit and cannot be inferred from free text).
- `description` — deliverable wording the coordinator must reproduce in outreach ("welcome banner placement at the Bellwether Hall main entrance", "two breakout session slots", "VIP lounge naming rights, mezzanine").
- `state_reason` — nullable free text, required in substance for `WITHDRAWN` (`"withdrawn by Amendment 4 — lounge reassigned to event operations"`).
- `changed_in_revision_key` — nullable; the revision that introduced this line version's current state/quantity (supports the diff view without recomputing history).
- No booking reference, room, date, ticket-holder or delivery-status field belongs on this record: those are SponsorVenue / SponsorTickets / SponsorGrid facts. SponsorRights **never** reports that a benefit was delivered or confirmed.

### Derived read models (not stored records)
- **Revision in force** — the single revision whose interval contains the queried instant, plus its benefit lines.
- **Eligible entitlement summary for a revision** — per-category totals of ACTIVE lines (SIGNAGE 1, SESSION 2, TICKETS *n*) with the excluded lines listed alongside their state. This is the SponsorRights→SponsorVenue and SponsorRights→SponsorTickets handoff, and it is the artifact the coordinator pastes into the grid.
- **Revision diff** — per `benefit_id` from revision A to revision B: prior state/quantity → new state/quantity.

## 4. Tools

Read-only surface; no mutating operation exists, and none should be added (a write would duplicate contract-admin authority and let a successful call masquerade as an executed amendment). Local names, argument spellings, envelopes and pagination are Draft's choice; the required capabilities are:

1. **Resolve contracts by sponsor key.** Input: `sponsor_key`. Returns the contracts owned by exactly that key — contract key, status, title, and the revision currently in force plus any forward-effective revision on the timeline. Effect: proves decoy separation (a same-titled contract under a different sponsor key is returned only when that other key is supplied). Refusal: unknown `sponsor_key` → not-found, never a name-based fuzzy match.
2. **Resolve the revision in force for a contract at an instant.** Inputs: `contract_key`, optional `as_of` instant (default = the operator's current instant, 2026-07-20T14:00:00Z at opening). Returns the revision label, `effective_from`, `effective_to` (nullable), `executed_on`, supersedes/superseded-by, `amendment_note`, line-count summary. Effect: yields the authoritative label the coordinator carries forward. Refusals: unknown contract; `as_of` earlier than the first revision → no revision in force (must not fall forward to a scheduled revision); `as_of` with a non-ISO/zone-less value → input error.
3. **List the revision timeline.** Input: `contract_key`. Returns revisions ascending with interval, execution date and derived status (superseded / in force / scheduled). Effect: lets the coordinator see that a later revision exists and when it takes effect, and shows the audit chain.
4. **List benefit lines for a revision.** Inputs: `revision_key`, optional `category`, optional `state`, page size/cursor. Returns line versions with `benefit_id`, category, state, quantity, unit, description, `state_reason`, `changed_in_revision_key`. Effect: the eligibility evidence, including PENDING and WITHDRAWN lines that must not be allocated.
5. **Read the eligible entitlement summary for a revision.** Input: `revision_key`. Returns per-category ACTIVE totals and the explicitly excluded lines with reasons. Effect: the compact handoff for venue selection and ticket quota. It aggregates only; it does not reserve, allot or approve.
6. **Compare two revisions of a contract.** Inputs: `contract_key`, `from_revision_key`, `to_revision_key`. Returns per-`benefit_id` deltas (added / withdrawn / cancelled / quantity changed / unchanged) with prior and new values plus the `amendment_note`. Effect: explains a stale peer hold (HOSPITALITY ACTIVE in R3 → WITHDRAWN in R4) and drives the R4→R5 alternate path. Refusal: either revision belongs to a different contract → error, not a silent empty diff.

Deliberately absent: any create/update/cancel of revisions or lines; any booking, allocation or delivery tool; any contact lookup; anything that reads SponsorVenue/SponsorTickets state (SponsorRights cannot observe whether its entitlements were used, which is precisely why downstream readback is required).

## 5. State & Rules

**R1 — Non-overlapping effective intervals.** For one contract, revisions occupy half-open intervals `[effective_from, effective_to)`; exactly one revision is in force at any instant; `effective_to` of a revision equals `effective_from` of its successor or is null. Seed data must satisfy this invariant; overlapping or gapped intervals are a fixture defect, not a runtime fallback.

**R2 — As-of resolution, no fall-forward.** Resolution uses `effective_from ≤ as_of < effective_to`. A query before the first revision returns "no revision in force". A forward-effective (scheduled) revision is visible on the timeline but is **never** returned as in force for an instant before its `effective_from`. This is how the R5 alternate path stays legal at the fixed opening instant: R5 exists as an executed, forward-dated amendment; `as_of = 2026-07-20T14:00:00Z` (the default) resolves to R4, while a deliberate as-of read at or after R5's effective date — and any read made at the sponsor-lock date 2026-08-21 if R5 takes effect before it — resolves to R5. **Unresolved/consequential:** the R5 effective date, its `executed_on`, and whether R5 is seeded at all are scenario choices for Draft, not facts; the only hard constraint is that R5's `effective_from` must be later than 2026-07-20T14:00:00Z (and that a seeded R5 must not displace R4 at the opening instant). Do not invent clock skew, and do not make the default read return R5 at opening.

**R3 — Only ACTIVE authorizes allocation.** ACTIVE = eligible and allocatable. PENDING = proposed or awaiting execution; not eligible, must not be allocated. WITHDRAWN = removed from scope by a later instrument; never eligible from the instant that revision is in force. CANCELLED = terminally not deliverable. The shared catalog also contains CONFIRMED, but **SponsorRights must never emit CONFIRMED on a benefit line**: confirmation of a booking, an allocation or a timetable slot is owned by SponsorVenue / SponsorTickets / SponsorGrid, and a register that echoed "confirmed" would duplicate their authority and let a read stand in for fulfillment. The full five-value catalog stays closed and documented so the shared vocabulary is intact; the register's own line seeds use ACTIVE / PENDING / WITHDRAWN / CANCELLED only. The distinction between WITHDRAWN and CANCELLED is not defined by the brief — Draft should either define it locally and document the choice, or restrict seeds to one of them for benefit lines.

**R4 — Withdrawal is prospective, recorded and evidenced.** A withdrawal appears as a line version in the withdrawing revision with `state = WITHDRAWN` and a `state_reason`; the earlier ACTIVE version remains readable in the earlier revision and the diff tool shows the transition. Consequences for the ecosystem: a peer's pre-existing hold or allocation for that benefit is stale from the withdrawing revision's effective instant; it must not be re-confirmed, extended or cited as current fulfillment; SponsorRights supplies the evidence but cannot cancel it, and the predecessor record must be retired/replaced by its owner rather than forced forward. The R4 case is fixed: one SIGNAGE placement, two SESSION slots and the TICKETS quota are ACTIVE; HOSPITALITY VIP lounge naming and the DIGITAL stage announcement are WITHDRAWN; any other line that is PENDING is not eligible.

**R5 — The revision label is the citation contract.** Downstream records (venue bookings, ticket allocations, grid rows, sent mail, channel posts) must carry the exact `revision_key` resolved for the decision, together with `sponsor_key` and `contract_key`. A citation of R4 after R5 is in force is a defect that this register detects by re-read; a citation of a revision key that does not exist in this contract's timeline (e.g. a decoy contract's `…-R2`) must be reported as invalid. SponsorCRM's `Contract_Reference__c` / `Current_Revision_Label__c` are **descriptive copies owned by SponsorCRM and may be stale or wrongly typed** (its outreach record stores a free-text revision); SponsorRights' resolved label is the authority, and the disagreement is exactly what the coordinator must notice.

**R6 — Identity by key, never by name.** Contract selection uses `sponsor_key` (or an exact `contract_key`). Same-titled contracts on other sponsor keys, cancelled addenda and pending contracts are returned as distinct rows and must never be substituted. A caller assertion (e.g. "this is Northwind's contract") does not override the key.

**R7 — Read-only invariant and change control.** No tool mutates the register; a revision enters the timeline only when contract administration loads an executed instrument (out of scope). Therefore the alternate R5 path is reachable only through seeded, forward-dated data — never through an operator write, and never through a reward for a successful downstream call.

**R8 — Time semantics.** Business calendar and event times are America/Boise (MDT, UTC−6). Effective dates are Boise business dates rendered as UTC instants; a same-day effective date is treated as start of that Boise day (`2026-07-17T00:00:00-06:00` = `2026-07-17T06:00:00Z`) unless Draft documents an execution-instant convention — either choice places the opening instant 2026-07-20T14:00:00Z unambiguously inside R4. Instants are returned in UTC with the source Boise date available for display. Whether "effective 2026-07-17" means start-of-day or signature time is a local convention, not a sourced fact.

**R9 — Mistakes and recovery.** Wrong contract or revision key → not-found / not-in-timeline error, no fuzzy correction. As-of supplied with a past date → a historical revision is returned legitimately, so the coordinator must re-read with the default current instant before citing; recovering from a stale citation means re-resolving and then having the owning peer correct its own record. Reading an ACTIVE line and treating it as delivered is a category error, not a state the register can catch.

**Boundary with peers (single-writer discipline).** SponsorRights decides eligibility; SponsorVenue decides physical availability of the same category; SponsorTickets decides the allocation row and quantity; SponsorGrid records the plan; SponsorMail and SponsorChannel record what was said. SponsorRights never observes, and must not report, any of those outcomes.

## 6. Reference Data

Lookup catalogs (closed vocabularies, shared with the ecosystem — reproduce exactly):

| `category` | Business meaning | Unit implied |
|---|---|---|
| SIGNAGE | On-site signage / banner placement | placement |
| SESSION | Program session slot | slot |
| TICKETS | Sponsor ticket entitlement | whole ticket |
| HOSPITALITY | Lounge / hosting benefit | named_room |
| DIGITAL | Digital or stage announcement | announcement |

| `state` | Eligible to allocate? | Meaning in this register |
|---|---|---|
| ACTIVE | yes | in force and deliverable under this revision |
| PENDING | no | proposed / not yet effective |
| WITHDRAWN | no | removed by a later instrument; retained as evidence |
| CANCELLED | no | terminally not deliverable |
| CONFIRMED | never emitted here | fulfillment-side state owned by venue/tickets/grid |

Prerequisite seed rows, representative only (Draft fills the rest; only the bold values are fixed by shared facts):

Contracts — **TFS26-041** / **SP-2047** (Northwind Payments) ACTIVE, event **TFS26**; decoy contract under a different `sponsor_key` for a similarly named sponsor (ACTIVE); optionally a CANCELLED addendum of SP-2047's own. Which workflow needs them: key-based resolution and decoy separation (tool 1, R6).

Revisions (opening timeline, representative):

| revision_key | effective_from (UTC) | effective_to | executed_on | note |
|---|---|---|---|---|
| TFS26-041-R1 | earlier Boise date | R2 start | earlier | base agreement |
| TFS26-041-R2 | earlier | R3 start | earlier | e.g. session slots added |
| TFS26-041-R3 | earlier | **2026-07-17T06:00Z** | earlier | HOSPITALITY and DIGITAL still ACTIVE, prior ticket quota |
| **TFS26-041-R4** | **2026-07-17T06:00Z** | null | ≤ 2026-07-17 | withdrawn lounge naming + stage announcement; revised quota |
| TFS26-041-R5 *(alternate path only)* | **> 2026-07-20T14:00Z**, before sponsor lock **2026-08-21** | null | forward-dated | withdraws SIGNAGE, changes ticket quota |

Benefit lines for **TFS26-041-R4** (categories/states fixed by the brief; quantities and wording are Draft's choices):

| benefit_id | category | state | quantity | description / reason |
|---|---|---|---|---|
| BNF-041-SIGN-01 | SIGNAGE | ACTIVE | 1 | welcome banner placement, Bellwether Hall main entrance |
| BNF-041-SESS-01..02 | SESSION | ACTIVE | 1 each (total 2) | breakout session slots |
| BNF-041-TIX-01 | TICKETS | ACTIVE | whole-ticket quota, ≤ the stale request quantity elsewhere | sponsor ticket entitlement under R4 |
| BNF-041-HOSP-01 | HOSPITALITY | WITHDRAWN | — | VIP lounge naming rights; withdrawn by Amendment 4 |
| BNF-041-DIG-01 | DIGITAL | WITHDRAWN | — | stage announcement; withdrawn by Amendment 4 |
| one PENDING line (Draft's choice) | a category other than the two ACTIVE-count categories | PENDING | — | must be visibly non-eligible and not confusable with an ACTIVE line |

Prior-revision lines exist so the diff works: R3 should show HOSPITALITY and DIGITAL ACTIVE and a different ticket quantity than R4. No people, bookings, allocations or message fixtures are needed here — those belong to peers.

## 7. Response Examples

No response examples are given because **no public API specification for this product exists to verify against**; SponsorRights is a faithful *adaptation* of effective-dated amendment practice, not a documented vendor contract. Per the output contract, local record, list, pagination and error JSON are left to Draft, and Draft must label them simulator-local.

Constraints Draft must preserve in whatever shape it chooses (these are the consequential bits, not formatting):
- The revision identifier is returned as the exact label string `TFS26-041-R4` (and `-R5`), and that string is what all peers copy verbatim.
- `effective_to` and `superseded_by_revision_key` are genuinely nullable and must appear as null/omitted-consistent, not as empty strings or sentinel dates; a null `effective_to` means "open-ended", never "unknown".
- `quantity` is an integer with whole-unit semantics; ticket quantities are whole tickets.
- `category` and `state` are returned as the exact closed codes listed above, never localized or expanded.
- Derived revision status (in force / superseded / scheduled) is computed per query instant, so the same revision can legitimately be "scheduled" in one response and "in force" in another; it is not a stored column.
- Eligibility is expressed only as ACTIVE lines plus an explicit excluded-lines list with reasons; no response field may imply a booking, allocation, delivery or confirmation.
- Unknown `sponsor_key` / `contract_key` / revision-not-in-this-contract produce an error (not-found / not-in-timeline), never a nearest-match record.
- Any supplied shared wire example for this member's upstream/downstream handoffs is authoritative as written; do not reproduce or reshape it here.