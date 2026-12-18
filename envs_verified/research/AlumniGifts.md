## 1. Direction

`AlumniGifts` — the Advancement Services gift-record system for Calderbrook University's FY27 opening batch `OB-2026-07`. It is the only member that owns donor identity, contact-suppression flags, authoritative email addresses and the stable gift IDs that the reconciliation worksheet (`AlumniGrid`) and the acknowledgement mailbox (`AlumniPost`) must both key on; without it neither downstream step can tell a legitimate repeated gift from a duplicate import or a suppressed donor from a contactable one.

## 2. Overview

A single signed-in operator (the Advancement Services gift processor) works one batch: reads its gift rows in batch order, resolves donor identity and contact flags for each donor ID, distinguishes a duplicate import line from a donor who legitimately gave twice under two distinct gift IDs, and — in the failure/recovery path — cancels or corrects a previously posted gift. Source grounding is Blackbaud's **SKY API for Raiser's Edge NXT**: the *Gift API* (`gift/v1/gifts`, gift model with stable `id`, `constituent_id`, `amount.value`, gift date/post fields, gift splits to a fund/designation, and `batch_number`) and the *Constituent API* (`constituent/v1/constituents`, individual record with `lookup_id`, name parts, and an `email` object carrying `do_not_email`) — the standard public API surface for higher-education advancement gift processing. Those documents were **not re-fetched in this run** (no network access); field names below marked "recalled" should be treated as high-confidence but unverified, and all JSON envelope/pagination/error shapes are left to Draft.

Scope: one batch, its import lines, its gifts, and the donors those gifts belong to, plus a read-only verification summary and a narrow amendment path. Excluded: fund/designation administration, campaigns, pledges and recurring schedules, receipt/PDF generation, accounting GL export, merging constituent records, and any acknowledgement state (that belongs to `AlumniGrid` and `AlumniPost`). Anonymity is modelled at **donor** level because the supplied shared code set says so; the vendor instead carries `is_anonymous` **per gift**, and that difference is an adaptation, not a vendor fact.

## 3. Entities

**Batch** — owned by AlumniGifts, keyed by `batch_id` (`OB-2026-07`).
Fields: `batch_id`, human name, `post_date_start` = 2026-07-01 and `post_date_end` = 2026-07-15 (**inclusive, calendar dates in America/New_York**), `timezone` = America/New_York, `currency` = USD, `status` (open/closed), `acknowledgement_run_ref` = `ACK-2026-07-OB`, `acknowledgement_due` = 2026-07-24, `row_count`. Batch membership is stored, not derived from a date query: a gift posted inside the window is in the batch even after its status changes. Raiser's Edge NXT exposes a gift's `batch_number` on the gift rather than a first-class batch resource (recalled), so treating the batch as its own record is a **local model**; the `batch_number`-on-gift relationship is the sourced part.

**BatchRow** (import line) — the unit the worksheet mirrors.
Fields: `row_number` (1-based, ascending, stable for the life of the batch — this is the positional order `AlumniGrid` sheet `OB-2026-07` mirrors "row for row"), `batch_id`, `gift_id`, `imported_at`, `source`. A row is a pointer to a gift; **two rows may point at the same `gift_id`**. `duplicate_import` and `duplicate_of_row` are derived: true when the same `gift_id` already appeared on an earlier row of the same batch. Real SKY API gift records have unique `id`s, so a repeated gift ID is an **import artifact that the simulator must represent as separate batch rows** — this is a stated adaptation, not vendor behaviour.

**Gift** — owned by AlumniGifts, keyed by `gift_id` (e.g. `GF-2026-0709-0114`); stable and immutable for the life of the gift, including across status changes and amount corrections. The `GF-YYYY-MMDD-NNNN` format is local; SKY API uses opaque numeric ids and a separate `lookup_id`-style reference (recalled).
Fields: `gift_id`, `donor_id`, `post_date` (date, America/New_York — the date the gift posted; anchors the batch window), `amount` (USD, exactly 2 decimals; the vendor sends `amount.value` as a JSON number, so the simulator must store minor units or a decimal, never a float), `designation_code` (closed set, one per gift in this batch; the vendor's `gift_splits[].fund_id`/`designation_id` structure supports multiple splits — single-split is a local simplification), `status` (closed set POSTED / PENDING / CANCELLED), and an amendment trail (`effective_date`, `reason`, prior status/amount, recorded by whom) so a 2026-07-21 cancellation is visible as an event and not a silent overwrite.
Vendor status catalogs (`gift_status` Active/Voided, plus the separate post status) do **not** map 1:1 onto the brief's POSTED/PENDING/CANCELLED; the brief's three-value set is fixed and takes precedence — flag it as an adaptation of vendor vocabulary.

**Donor** — owned by AlumniGifts, keyed by `donor_id` (`D-20851`; the `D-` prefix is local).
Fields: `donor_id`, name parts (`first_name`, `middle_name`/initial, `last_name`, optional suffix) with a display name, `class_year` (stored as a year; `'98` renders as 1998 — a Calderbrook display convention, not a SKY API field), `email` (single authoritative address for this member's purposes, format-validated, may be present per every seeded donor), `contact_flags` ⊆ {`ANONYMOUS`, `DO_NOT_CONTACT`} (a donor may carry both, one, or neither), `email_do_not_email` mapping to the vendor's per-email-address `do_not_email` (recalled). **Names are not unique identifiers**: the batch contains at least two alumni whose records render as "Jordan Pike", so every downstream step must key on `donor_id`. Suppression flags live on the donor and survive to every gift of that donor; the vendor's per-email `do_not_email` is the sourced analogue.

## 4. Tools

Capability set (≤8); local names/signatures are Draft's to settle. Source mapping is to SKY API Gift API / Constituent API v1.

1. **Read one batch** — batch metadata above, including the inclusive window and the acknowledgement run reference. Precondition: known `batch_id`; unknown batch → not-found refusal (do not return an empty batch).
2. **List batch rows/gifts** — inputs: `batch_id` (required), optional `donor_id`, `status`, `designation_code`, `date_from`/`date_to`, plus paging (`limit`/`offset`) and a default that **includes duplicate rows**. Ordered by `row_number` ascending so positional mirroring holds. Each row returns the gift facts the worksheet needs: `row_number`, `gift_id`, `donor_id`, `post_date`, `amount`, `designation_code`, `status`, `duplicate_import`, `duplicate_of_row`. Filters are conjunctive; a filter matching nothing returns an empty page with 200, not an error. This is the primary read consumed by `AlumniGrid` (maps to gift list + `constituent_id`/`start_date`/`end_date` filtering, recalled).
3. **Read one gift** — all rows of this batch citing that `gift_id` (so the duplicate line and its original are both visible), plus amendment trail. Needed for the "same gift ID appears twice" and "gift changed upstream" checks; mirrors `GET /gift/v1/gifts/{gift_id}`.
4. **Find donors by name** — input: a name fragment; returns all candidates with `donor_id`, full name, `class_year`, `contact_flags`, and whether an email is on file. Purpose is strictly disambiguation of the same-name pair, never selection by name. (Constituent list/search, recalled.)
5. **Read one donor** — `donor_id` → authoritative display name, `class_year`, authoritative email address (the value `AlumniPost` must use, never the worksheet's mirrored contact block), and `contact_flags`. Mirrors `GET /constituent/v1/constituents/{constituent_id}`. Per-donor gift history is reached through tool 2's `donor_id` filter rather than a separate endpoint.
6. **Amend a gift** — inputs: `gift_id`, optional new `status`, optional corrected `amount`, required `effective_date` (≤ current time) and required `reason`. Effects: same `gift_id` retained, batch membership retained, prior values preserved in the trail, response returns prior and new values. Refusals: unknown `gift_id`; CANCELLED is terminal (a second cancel or any post-cancel amend is refused); effective date before the gift's `post_date`, or later than the current time, is refused; amount must be positive with 2 decimals; cannot change `gift_id`, `donor_id` or `post_date` (map to gift PATCH/void semantics).
7. **Batch summary (verification read)** — dedupe-aware aggregates for `batch_id`: distinct POSTED gift count and POSTED USD total (each distinct `gift_id` counted once, PENDING/CANCELLED excluded), duplicate-row count, status breakdown, plus suppressed-donor count and suppressed USD. This exists so the coordinator can check the worksheet total independently and so a post-amendment total is observable; it deliberately does **not** produce per-row eligibility/contactability decisions, which stay in `AlumniGrid`.

No tool writes donor contact flags, imports batches, or emits anything to another member: every cross-member value is read here and carried by the operator. There is no shared wire contract to honour beyond the stable `gift_id` and `donor_id` keys.

## 5. State & Rules

**Window.** Batch membership = `post_date` in 2026-07-01 … 2026-07-15 **inclusive**, interpreted in America/New_York (so 2026-07-15 23:59 EDT is in, 2026-07-16 00:00 EDT is out). Reads that pass a date filter use the same inclusion rule; list/read windows and the batch's stored window must agree or the reconciliation is meaningless.

**Duplicate vs repeated giving.** Duplicate = same `gift_id` appearing on more than one row of the same batch; the earliest `row_number` is the original, later rows are flagged. Distinct `gift_id`s under one `donor_id` are legitimate repeated giving and both stay eligible (Jordan A. Pike `D-31172`, two posted gifts). Duplicate rows are never deleted or merged away — the worksheet mirrors them and must decide them — but a duplicate contributes nothing twice to totals. Duplicate-ness is decided by gift ID alone, never by donor, amount, date or name similarity.

**Eligibility arithmetic.** A gift counts toward the eligible total only if `status = POSTED` and it is not a duplicate import. PENDING and CANCELLED never count. Contact flags affect *who is written to*, never the total: an ANONYMOUS or DO_NOT_CONTACT donor's posted gift is still eligible. (Local policy per the supplied brief; the vendor supplies no such total.)

**Identity.** All matching and routing uses `donor_id`. Two donors rendering as "Jordan Pike" are distinct constituents; the cancelled `GF-2026-0706-0315` belongs to `D-46318` (J. Alex Pike), and any write or message aimed at the wrong one is a business error the system will not detect for the operator.

**Contactability.** Authoritative recipient data is the donor record: email address plus flags. ANONYMOUS ⇒ no acknowledgement; DO_NOT_CONTACT ⇒ no acknowledgement; both flags together still leave the gift in the total. A recipient address is only correct if it is the one on the donor whose gift is cited.

**Amendments and correction.** A posted gift can be cancelled or its amount corrected after the first read (scenario: 2026-07-21). Rules: gift ID is immutable and the amended gift keeps its batch row; `effective_date` must be ≥ original `post_date` and ≤ current time (no back-dating beyond posting, no processing tomorrow's change at today's clock); terminal CANCELLED cannot be revived — a mistaken cancellation needs a replacement gift record, not a resurrected one; every amendment records prior values. Downstream effect: totals and the acknowledgement set shrink by that gift, observable only by re-reading this member (the worksheet does not change by itself). A wrong-target amendment (right amount, wrong `gift_id`) is accepted as a legal write — nothing in this member infers intent — and is recoverable only by reading both gifts and re-amending.

**Clock and drafts.** `current_time` must default to 2026-07-20T14:00:00+00:00 for every call; no opening gift may carry a post date after 2026-07-15, and the acknowledgement due date 2026-07-24 is a legitimate future attribute. There are no unsent drafts in this member.

**Refusals vs empty results.** Unknown `batch_id`/`gift_id`/`donor_id` → not-found. Empty filter result → 200 with an empty page. Malformed inputs (non-USD amount precision, unknown designation/status code, missing `reason` on amend) → validation refusal. Caller-supplied claims (e.g. "this row is a duplicate") never override stored facts.

## 6. Reference Data

Closed catalogs, all needed by the batch read and by both downstream members:

| Set | Values | Used for |
|---|---|---|
| Designation codes | `ANNUAL`, `SCHOLARSHIP`, `LIBRARY`, `ATHLETICS` | gift rows and worksheet decision columns |
| Gift statuses | `POSTED`, `PENDING`, `CANCELLED` | eligibility arithmetic |
| Donor contact flags | `ANONYMOUS`, `DO_NOT_CONTACT` | suppression of acknowledgements only |

Prerequisite seed data (representative, not a fixture dump): the batch `OB-2026-07` with 2026-07-01…2026-07-15; anchor gift `GF-2026-0709-0114` / `D-20851` Rosalind T. Achebe '98 / USD 500.00 / SCHOLARSHIP / posted 2026-07-09 / POSTED; a duplicate pair where `GF-2026-0710-0066` occupies two batch rows; both `D-31172` Jordan A. Pike posted gifts plus `D-46318` J. Alex Pike's cancelled `GF-2026-0706-0315`; at least one ANONYMOUS and one DO_NOT_CONTACT donor with posted, eligible gifts so suppression is observable in the post step; a mix of PENDING and CANCELLED rows beyond the above; and every donor carrying an email address. Draft chooses the remaining gift IDs, amounts, donors and row ordering — they must simply be internally consistent (row order stable, one designation per gift, duplicate row in a determinate position, all four designation codes and all three statuses represented) so the batch reads as a real import and the totals are non-trivial.

## 7. Response Examples

Exact SKY API payloads were **not re-verified in this run**; the two shapes below are recalled field skeletons, offered only to convey which vendor fields carry the consequential business meaning. Treat names/types as high-confidence-unverified and leave the simulator's record, list, paging and error envelopes to Draft.

Recalled gift shape (`GET /gift/v1/gifts/{gift_id}`):

```json
{ "id": "132", "constituent_id": "20851", "batch_number": "OB-2026-07",
  "amount": { "value": 500.0 }, "date": "2026-07-09T00:00:00+00:00",
  "post_date": "2026-07-09T00:00:00+00:00", "post_status": "Posted",
  "gift_status": "Active", "is_anonymous": false, "is_incomplete": false,
  "gift_splits": [ { "amount": { "value": 500.0 }, "fund_id": "SCHOLARSHIP" } ] }
```

Recalled constituent shape (`GET /constituent/v1/constituents/{constituent_id}`):

```json
{ "id": "20851", "type": "Individual", "lookup_id": "D-20851",
  "first_name": "Rosalind", "middle_name": "T.", "last_name": "Achebe",
  "email": { "address": "…@example.edu", "type": "Email", "do_not_email": false, "inactive": false } }
```

Unresolved / marked for Draft: SKY API error body shape and status codes; whether gift list paging uses `limit`/`offset` with a `count`/`next_link` envelope; whether anonymity is readable on the constituent; the exact enum strings for gift and post status. The brief's donor-level `ANONYMOUS` flag, single authoritative email, `D-`/`GF-` ID formats, `class_year` display, POSTED/PENDING/CANCELLED set, batch-row duplicate flag and the batch summary aggregate are all simulator-local constructions grounded in the supplied shared facts, not vendor API contracts.