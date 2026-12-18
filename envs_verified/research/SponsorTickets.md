1. **Direction** — `SponsorTickets`, the ticket-operations allocation ledger for Twin Forks Summit 2026 (TFS26). It fills the ecosystem gap where contract rights (quota entitlement) meet physical issuance: a sponsor-scoped, revision-stamped allocation record with stable references, whole-ticket arithmetic, decoy/pending/cancelled rows and independent readback + change history.

2. **Overview** — The operator is the ticket operations coordinator for TFS26 at Bellwether Hall, Boise, Idaho (America/Boise). Opening instant 2026-07-20T14:00:00Z (08:00 MDT). Two connected workflows: (a) *reconcile-and-confirm* — resolve sponsor key `SP-2047` / contract `TFS26-041`, ignore the stale higher-quantity request and the same-name sponsor's allocation, record the quota the coordinator supplies under revision `TFS26-041-R4`, and read back the allocation reference, quantity and status; (b) *amend-and-issue* — when a later revision (e.g. `TFS26-041-R5`) changes the quota, supersede the current row with a new revision-stamped row and issue tickets from the row's own recorded quota, leaving the superseded R4 row and all unrelated/protected rows intact. Scope: one operator, sponsor ticket allocation rows, issuance batches, change history and readback. Excluded: contract-right computation, venue availability, timetable authoring, mail and channel posting (owned by SponsorRights, SponsorVenue, SponsorGrid, SponsorMail, SponsorChannel).

   **Source basis and limitation.** No public vendor API exists for "sponsorship ticket allocation ledgers"; that record is a simulator-local operational model. The *quota/ticket semantics* are grounded in the Eventbrite API v3 Ticket Classes reference (`/v3/events/{event_id}/ticket_classes/`, documented at developer.eventbrite.com) — whole-number `quantity_total` / `quantity_sold`, ISO-currency `cost` in minor units, page/continuation pagination envelope, and `error` / `error_description` / `status_code` failures. This run had **no web access**, so those recalled details are labelled by confidence below; nothing here should be read as a re-verified 2026 snapshot of that vendor's contract, and Draft must not present Eventbrite's endpoint as the simulator's endpoint.

3. **Entities**

   - **AllocationRow** (the central record; one row per sponsor × contract × revision × category). Owned solely by SponsorTickets.
     - `allocation_ref` — string, server-assigned at creation, immutable, stable across edits (representative pattern `TKT-ALLOC-2047-04`). This is the reference that travels into SponsorGrid and SponsorChannel.
     - `event_ref` — `"TFS26"` (closed to this event in this build).
     - `sponsor_key` — `"SP-2047"`. **The only safe identity link**; `sponsor_account_name` is a denormalised label copied at creation and may collide (e.g. "Northwind Payments" vs "Northwind Payment Services" vs "Northwind Payments Europe").
     - `contract_ref` — `"TFS26-041"`, nullable for rows that are still bare requests.
     - `source_revision` — nullable string, e.g. `"TFS26-041-R4"`. Stored **verbatim as supplied**; never upgraded, inferred or re-resolved to "latest".
     - `benefit_category` — shared closed set; every row here is `TICKETS`.
     - `request_kind` — local enum `ALLOCATION | REQUEST` (distinguishes a reconciled allocation row from a raw quota ask).
     - `requested_quantity` — integer ≥ 0 or null (what was asked for, independent of what was granted).
     - `quota_total` — integer ≥ 0 or null (tickets recorded under the supplied revision).
     - `quantity_issued` — integer ≥ 0, default 0. `quantity_remaining` — derived `quota_total - quantity_issued`, null when `quota_total` is null.
     - `status` — shared closed set `ACTIVE | PENDING | WITHDRAWN | CANCELLED | CONFIRMED`. US-whole-ticket quantities only; no fractional or negative values anywhere.
     - `is_current` — boolean; `supersedes` / `superseded_by` — `allocation_ref` or null (revision lineage; a superseded row stays readable and keeps its status).
     - `protected` — boolean; true for rows the coordinator must not mutate (another sponsor's confirmed allocation, locked records). Readable, never writable.
     - `state_reason` / `note` — free text.
     - `created_at`, `updated_at` — server-assigned ISO-8601 UTC timestamps; seed rows carry the opening instant.
     - `last_change_ref` — pointer into **AllocationChange**.
   - **TicketBatch** (issuance record). `batch_ref`, `allocation_ref`, `quantity` (integer ≥ 1), `issued_at`, free-text `holder_note` (unvalidated: names, emails, "sponsor block, will-call" all accepted verbatim), optional `batch_status`. Batches are created only against a `CONFIRMED` current row.
   - **AllocationChange** (audit and independent readback). `change_ref`, `allocation_ref`, `at`, `operation` (`CREATE | CONFIRM | AMEND | ISSUE | CANCEL`), `field` (nullable; per-field entries for value changes), `prior_value` / `new_value` (typed as the field they belong to, null for creates), `supplied_revision` (what the operator typed, or null), `note`, `actor_label`. Append-only; never rewritten.
   - Relationships: `AllocationRow 1—N TicketBatch`; `AllocationRow 1—N AllocationChange`; `AllocationRow 1—0..1 AllocationRow` via `superseded_by`. All cross-system identity is by `sponsor_key`, `contract_ref`, `source_revision` and `allocation_ref`; SponsorTickets stores no contact, rights, venue or schedule data.

4. **Tools** (capabilities and contracts only; local names/signatures/envelopes left to Draft — 8 tools)

   1. **Find allocation rows** — filters: `event_ref`, `sponsor_key`, `contract_ref`, `status`, `is_current`, free-text name label; paginated. Returns *all* matching rows so decoys are visible, plus each row's `allocation_ref`, `sponsor_key`, label, `request_kind`, `requested_quantity`, `quota_total`, `quantity_issued`, `status`, `is_current`, `source_revision`. This is the discovery step that surfaces both the `ACTIVE` SP-2047 row and the same-name sponsor's row. Refuses nothing; empty result is `200` with an empty page. Sponsors are not enumerated — `sponsor_key` must come from SponsorCRM.
   2. **Read one allocation row** — `allocation_ref` → full row plus most recent change references. Unknown ref: `404`-style error, never a fuzzy name match.
   3. **Confirm allocation** — inputs `allocation_ref`, required `source_revision` (non-empty string, syntax-checked only), required `quantity` (integer, whole tickets), optional `note`. Effect: `request_kind` stays, `quota_total := quantity`, `source_revision := supplied label`, `status := CONFIRMED`, `is_current := true`, `updated_at := server now`, one `CONFIRM` change entry recording prior values. Returns the row and `allocation_ref`. Does **not** fetch, compare or order revisions; confirming with an old revision or a wrong quantity succeeds and is caught only by readback against SponsorRights. Re-issuing an identical confirm is an idempotent `200` no-op; changing values on an already `CONFIRMED` current row is refused with a "use amendment" error rather than silently overwritten.
   4. **Amend / supersede allocation** — inputs `allocation_ref`, `new_source_revision`, `new_quantity`, required `reason`. Effect: prior row `is_current := false`, `superseded_by := <new ref>` (status and issued count untouched); a new `ACTIVE` row is created carrying the new revision label and quantity; change entries appended on both rows. Issued tickets are **not** migrated or re-pointed automatically — that is the coordinator's explicit follow-up. Refusals: prior row not current or not `CONFIRMED`; `protected` row; invalid quantity.
   5. **Issue tickets** — inputs `allocation_ref`, `quantity` (integer ≥ 1), optional `holder_note`. Effect: new `TicketBatch`, `quantity_issued += quantity`, returns `batch_ref`, `quantity_issued`, `quantity_remaining`, `issued_at`. Refusals: row not `CONFIRMED` or not current; `quantity_remaining < quantity` (quota exhausted); non-integer or < 1. The ceiling is the row's *own recorded* `quota_total` — never a rights-derived figure.
   6. **Cancel allocation** — inputs `allocation_ref`, required `reason`. Terminal for that row: `status := CANCELLED`, `is_current := false`, timestamps and change entry recorded; existing `TicketBatch` rows are retained unchanged and reported back so the coordinator can see what is now unbacked. Used when the operator has over-confirmed a row or a withdrawn `TICKETS` line must stop being allocated.
   7. **Read allocation change history** — `allocation_ref` (optional `sponsor_key` + time window) → ordered `AllocationChange` entries with prior/new values and supplied revisions. Provides the readback evidence that a value was persisted exactly as submitted (including a wrong one).
   8. **Read event ticket context** — read-only reference lookup for `TFS26`: venue Bellwether Hall, event window 2026-09-15 → 2026-09-17, load-in 2026-09-14, sponsor lock 2026-08-21, timezone America/Boise, currency USD, allowed categories/states, and the row count by status for this event (a cheap "nothing else moved" check). No writes.

   Omitted deliberately: per-seat attendee records, refunds, transfers, price/tax handling, and any tool that resolves contract revisions or venue availability.

5. **State & Rules**

   1. **Identity by key only.** Reads and writes resolve by `sponsor_key`, `contract_ref` and `allocation_ref`. Same-name sponsor labels and same-name contacts never select a row; a name-only filter returns every candidate for human discrimination.
   2. **Status lifecycle.** `PENDING` (a request that has not been reconciled to a contract revision) → `ACTIVE` (reconciled, awaiting/eligible for confirmation) → `CONFIRMED` (quota recorded under a named revision; issuable). `PENDING` and `ACTIVE` rows can go to `CANCELLED`. `CANCELLED` is terminal for that row; the correction path is a new row, not resurrection. Only `ACTIVE` current rows may be confirmed; `PENDING`, `WITHDRAWN`, `CANCELLED`, `CONFIRMED` and non-current rows are refused for confirmation. `WITHDRAWN` exists in the shared closed set and is reserved for a row mirroring a withdrawn rights line; it is never confirmable or issuable.
   3. **No rights computation, no revision reasoning.** SponsorTickets does not know what TFS26-041 says. It performs syntactic checks only (quantity is a whole non-negative integer; `source_revision` and `reason` are non-empty strings) and stores the supplied revision label verbatim. It does not order revisions, does not default to "latest", and does not clamp a quantity to any contract figure — a confirmation of 60 under `TFS26-041-R2` persists as 60/R2 and is detectable only by comparing readback with SponsorRights. A `200` here means "recorded", never "contractually valid".
   4. **Persistence and correction.** Writes target stable references, so a wrong-row write is possible and is preserved exactly; nothing is autocorrected, and no error message substitutes the "right" reference. The correction set is: re-confirm-with-changed-values refused (use amendment), `amend` for revision/quantity change, `cancel` for an over-confirmed or withdrawn row, plus the change history and unrelated-row readback to prove scope. Superseded rows and their batches remain permanently readable as history — the R4 references must appear as superseded, not as current fulfillment, once R5 is in force.
      - Scope note vs the ecosystem brief: the "accept any syntactically valid write even to the wrong row/recipient" instruction is applied here as *reference-integrity-preserving* — an unknown `allocation_ref` returns `404` and no row is created; every valid ref-directed write to a mutable row persists verbatim. This is a scope reconciliation, not a rule change: SponsorTickets never validates business correctness, only reference existence.
   5. **Protected rows.** `protected: true` rows (another sponsor's confirmed allocation under a different contract) are readable and refuse confirm/amend/cancel/issue with a conflict-style error. Decoy, pending and cancelled rows are ordinary readable rows; they are only mutated if the operator explicitly targets them.
   6. **Arithmetic invariants.** All quantities are whole tickets in USD-denominated event units; `0 ≤ quantity_issued ≤ quota_total` whenever `quota_total` is set; `quantity_remaining` is derived and never stored independently. Confirming `quantity = 0` is syntactically valid and records a zero quota (flagged in the response), but issuing from it always fails.
   7. **Timestamps.** All persisted times are server-assigned UTC ISO-8601; the opening default is 2026-07-20T14:00:00Z (= 08:00 MDT). Display in America/Boise is presentational. Seed rows carry the opening instant; no clock skew, no future-event tolerance.
   8. **Sponsor lock boundary (simulator-proposed).** Sponsor lock is 2026-08-21 (America/Boise) per the shared brief. If Draft exposes an explicit effective timestamp, confirmations/amendments dated on or after that boundary are refused as locked while reads and history stay available; the build does not need to advance the clock, and this must not be used to process any example early.
   9. **Time/identity corrections covered.** Wrong `allocation_ref` (404, unchanged state), right ref wrong sponsor's row (persists; caught by readback), wrong/old revision label (persists; caught by readback), wrong quantity (persists; caught by readback), unsent/undone actions are simply absent — the opening ledger has no confirmation, batch or history entry for SP-2047 under R4 until the operator acts.
   10. **Unknowns for Draft.** Local ID allocation, error envelope, pagination parameters, actor label source, and whether `is_current` or `status` carries "superseded-ness" are local choices. Verified source facts are limited to whole-ticket quota semantics, minor-unit currency encoding and the general pagination/error conventions named in §2.

6. **Reference Data** (prerequisite lookups only — not a closed eligibility catalogue)

   - Event: `TFS26` Twin Forks Summit 2026, Bellwether Hall, Boise, Idaho, USA; 2026-09-15 → 2026-09-17; load-in 2026-09-14; sponsor lock 2026-08-21; timezone America/Boise; currency USD.
   - Shared code sets (closed, do not extend): categories `SIGNAGE, SESSION, TICKETS, HOSPITALITY, DIGITAL` (only `TICKETS` used here); states `ACTIVE, PENDING, WITHDRAWN, CANCELLED, CONFIRMED`.
   - Sponsors/contracts referenced by seed rows — labels are display data, `sponsor_key` is identity, and these are **not** an authorization list (SponsorTickets cannot tell which row the contract entitles):
     | sponsor_key | label | contract_ref | note |
     |---|---|---|---|
     | SP-2047 | Northwind Payments | TFS26-041 | primary case, current revision TFS26-041-R4 |
     | SP-3091 | Northwind Payment Services | TFS26-114 | same-name decoy, different sponsor key |
     | SP-4120 | Northwind Payments Europe | — | label-only collision, unrelated |
   - Representative opening allocation rows (eligible beside pending, cancelled and decoy rows; all `benefit_category = TICKETS`, `event_ref = TFS26`, timestamps at 2026-07-20T14:00:00Z):
     | allocation_ref | sponsor_key | contract / revision | kind | requested | quota | issued | status | flags |
     |---|---|---|---|---|---|---|---|---|
     | TKT-ALLOC-2047-04 | SP-2047 | TFS26-041 / — | ALLOCATION | 30 | 30 | 0 | ACTIVE | current, confirmable target |
     | TKT-ALLOC-2047-02 | SP-2047 | TFS26-041 / TFS26-041-R2 | REQUEST | 60 | — | 0 | PENDING | stale higher-quantity request |
     | TKT-ALLOC-2047-03 | SP-2047 | TFS26-041 / — | REQUEST | 15 | — | 0 | CANCELLED | older withdrawn ask |
     | TKT-ALLOC-3091-01 | SP-3091 | TFS26-114 / TFS26-114-R1 | ALLOCATION | 30 | 30 | 12 | CONFIRMED | protected, decoy |
     | TKT-ALLOC-3091-02 | SP-3091 | TFS26-114 / — | REQUEST | 10 | — | 0 | PENDING | decoy |
     | TKT-ALLOC-4120-01 | SP-4120 | — | REQUEST | 25 | — | 0 | CANCELLED | label-only decoy |
   - Representative issued batches: `TKT-BATCH-3091-01` (allocation TKT-ALLOC-3091-01, 12 tickets, holder note "Northwind Payment Services staff block").
   - Needs: the find tool needs `event_ref`/`sponsor_key` from SponsorCRM; `contract_ref` and revision `TFS26-041-R4` come from SponsorRights; the confirmed `allocation_ref` and quantity feed SponsorGrid, SponsorMail and SponsorChannel. None of these lookup codes grant eligibility — that remains a rights decision.

7. **Response Examples**

   The source pattern used for quota fields, pagination and errors is the Eventbrite API v3 Ticket Classes documentation (recalled; **not re-verified in this no-web-access run**). Confidence: field names `quantity_total`, `quantity_sold`, `name`, `description`, `cost{currency, major_value, minor_unit, value}`, `hidden`, `free`, `minimum_quantity`, `maximum_quantity`, `sales_start`, `sales_end` — medium-high; the `pagination` envelope keys `object_count`, `page_number`, `page_size`, `page_count`, `continuation` — medium-high; `cost` string-vs-object encoding and `maximum_quantity` nullability — medium. Local simulator responses (allocation rows, batches, history, its own error codes) are **not** this vendor's contract and are left entirely to Draft, as are list/pagination and error JSON shapes.

   Verified-pattern list shape (illustrative, not the simulator's response):

   ```json
   {
     "pagination": { "object_count": 1, "page_number": 1, "page_size": 50, "page_count": 1, "has_more_items": false },
     "ticket_classes": [
       {
         "id": "1234567890",
         "name": "Sponsor allocation — Northwind Payments",
         "description": null,
         "quantity_total": 30,
         "quantity_sold": 0,
         "free": true,
         "hidden": true,
         "cost": { "currency": "USD", "major_value": "0.00", "minor_unit": 2, "value": 0 },
         "minimum_quantity": 1,
         "maximum_quantity": null,
         "sales_start": null,
         "sales_end": null
       }
     ]
   }
   ```

   Verified-pattern failure shape (illustrative): `{"status_code": 400, "error": "INVALID", "error_description": "..."}` — Eventbrite documents `error`, `error_description` and `status_code` in its error body; exact `error` tokens are not reproduced here because they were not re-verified.

   Consequential business fields and consequences are established in §3 and §5 (not in these examples): `allocation_ref`, `sponsor_key`, `contract_ref`, verbatim `source_revision`, whole-ticket `quota_total` / `quantity_issued` / derived `quantity_remaining`, the five-state closed set with `is_current` / `superseded_by` lineage, `protected` refusal, and append-only prior/new-value history. If Draft needs local JSON shapes, it should derive them from those definitions rather than from the Eventbrite envelope above.