## 1. Direction
**BillDesk** — the household treasurer's bill-intake desk for Maplewood, Minnesota: it records each biller invoice against a PayeeBook payee reference, owns the USD amount due, due date, bill date and statement period, issues the bill reference downstream payment scheduling cites, and revises, corrects or voids bills without erasing what was already cited.

## 2. Overview
The operator is one household treasurer working the 2026-07-01…2026-07-31 budget period on Monday 20 July 2026, 09:00 America/Chicago (14:00Z). Two connected workflows: (a) intake of Northline Electric's July bill (USD 142.80, bill date 2026-07-15, due 2026-07-28) against the payee reference PayeeBook issued, so PayQueue can cite the bill reference for the first scheduled payment; (b) a later biller reissue of USD 151.20 recorded as a new bill version that supersedes the 142.80 version for scheduling purposes while the original stays readable, and the settled July payment stays untouched.

Business basis and API limitation: this is a local AP bill-entry desk, not a vendor product. Its field and lifecycle conventions are grounded in two documented accounts-payable contracts — the Intuit **QuickBooks Online Accounting API v3 `Bill` entity** (DocNumber, TxnDate, DueDate, TotalAmt, Balance, CurrencyRef, VendorRef, SyncToken optimistic concurrency, sparse update, `?operation=void`/`delete`) and the **Xero Accounting API `Invoices` endpoint with `Type=ACCPAY`** (InvoiceNumber, Date, DueDate, AmountDue, AmountPaid, Status `DRAFT|SUBMITTED|AUTHORISED|PAID|VOIDED`). No single vendor's contract is reproduced verbatim, and BillDesk is not claimed to implement either API; local names, identifiers, status catalog and JSON envelopes are simulator adaptations for Draft to settle.

Scope exclusions (once): no payment execution, no funding-account ledger, no card statements, no dispute/freeze, no line-item or tax engine, no multi-currency, no bill approval workflow beyond record/void, no payee master (PayeeBook owns it). BillDesk also does not track whether a bill was paid — that is PayQueue's and AccountLedger's fact.

## 3. Entities

**PayeeReferenceRecord** (local mirror of a peer-owned reference — the legitimate arrival path for a PayeeBook value). Purpose: let BillDesk validate that a cited payee reference resolves before attaching amount and due-date facts. Fields: `payee_reference` (opaque, exactly as returned by PayeeBook), `biller_display_name`, `biller_account_number`, `default_funding_account_reference`, `recorded_at`, optional `superseded_by`/`status`. Ownership: PayeeBook owns payee identity, biller account number and funding-account choice; this record is a read-only mirror and must not become a second payee master — corrections to name or account number arrive as a new recorded reference value, never as a BillDesk edit of payee identity.

**BillDraft** — unissued intake record: `payee_reference`, `biller_invoice_number`, `amount_due` (USD, 2 dp), `bill_date`, `due_date`, `statement_period_start`, `statement_period_end`, `memo`. Drafts are invisible to `list_bills` and to downstream lookups; a draft is never a bill reference.

**Bill** (one version of a biller invoice). Fields and constraints:
- `bill_reference` — stable, issued only by BillDesk when a bill is recorded; the value PayQueue cites.
- `payee_reference` — required; must resolve to a recorded PayeeReferenceRecord.
- `biller_invoice_number` — the biller's own statement/invoice number (QuickBooks `DocNumber`, Xero `InvoiceNumber`); optional but strongly recommended.
- `amount_due` — decimal USD, positive, at most 2 decimals; currency fixed `USD` (ISO 4217). This is the outstanding amount the biller states, not a running balance — BillDesk never decrements it after a payment.
- `bill_date` (QuickBooks `TxnDate`, Xero `Date`) and `due_date` (Xero `DueDate`) — calendar dates in America/Chicago, no time component.
- `statement_period_start`, `statement_period_end` — the biller's service/statement period the brief requires; both required, `end >= start`.
- `status` — closed local catalog, see §5.
- lineage: `supersedes_bill_reference`, `superseded_by_bill_reference`, `version_number`.
- `recorded_at`, `updated_at`, `voided_at`, `void_reason_code`, `void_note`, `memo`.
Relationship: one payee reference → many bills; one lineage → ordered versions; at most one version per lineage is `RECORDED` (current) at a time.

**BillVersionEvent** — append-only audit entry (event type, actor, `recorded_at`, changed fields with prior/new values, reason code/note, related bill references). Purpose: keeps a corrected bill date, corrected period, re-pointed payee reference, supersession and void explainable after the current bill shows only current values. It is local audit metadata and never part of the downstream payload.

## 4. Tools (capabilities; names/signatures/envelopes left to Draft)
Approximately 15 tools, all operator-facing and single-household.

**Discovery / intake of the upstream fact**
- Reference-data read: returns the closed catalogs the treasurer needs to form valid inputs (bill statuses, void and correction reason codes, statement-period conventions, currency).
- Record payee reference: takes a `payee_reference` with biller display name, biller account number and default funding account as obtained from PayeeBook; stores the mirror and returns it for later validation. Refuses a blank/duplicate reference or an attempt to overwrite a different biller's facts under the same reference (use a new recorded value).
- List payee references / get one: answers "does this reference resolve, and to which biller" before a bill is keyed.

**Core intake**
- Save bill draft / update bill draft / discard bill draft: stage an invoice before it is issued; discard is the only way to remove an unissued draft (unsent drafts are absent from downstream reads).
- Record bill: validates the payee reference, positive USD amount with 2 decimals, `due_date >= bill_date`, `statement_period_end >= statement_period_start`, `bill_date` not in the future relative to the operator clock, and (adaptation) refuses a bill whose `biller_invoice_number` already exists as a non-voided bill for the same payee reference — the standard duplicate-bill control. Effects: issues `bill_reference`, sets status `RECORDED`, version 1, writes the audit event. The bill reference is the handoff key PayQueue cites; BillDesk does not create, schedule or settle anything.
- Get bill / list bills: read by `bill_reference`; list filtered by payee reference, status, bill-date or due-date range and statement period, newest first. Listing surfaces the current version by default and must not silently hide superseded versions when asked for history.

**Corrections and lifecycle**
- Correct bill: fixes mis-keyed facts on the current version — `biller_invoice_number`, `bill_date`, `statement_period_start/end`, `memo`, and a mis-selected `payee_reference` — keeping the same `bill_reference`, with prior values preserved in the audit trail and a reason code. Refuses a correction to `amount_due` or `due_date` (those are biller facts, use the revision path) and refuses any change to a `VOIDED` or superseded version.
- Revise bill: records the biller's reissued statement — new `amount_due` and/or `due_date`, optionally a new `biller_invoice_number` and new statement period — issues a **new `bill_reference`** for the new version, marks the prior version `SUPERSEDED` with `superseded_by_bill_reference`, and keeps the prior version readable and citable by its old reference. This is the path the brief's "revised bill reference and new USD amount" requires; a settled payment against the old reference is not touched. Refuses on a `VOIDED` bill.
- Void bill: terminal status for a bill recorded in error, a duplicate, or a biller-cancelled statement; requires `void_reason_code` and optional note, sets `voided_at`, and never deletes the record or its reference. Refuses a second void; refuses voiding a draft (discard instead).
- List bill versions: returns the lineage ordered by version with each version's status and references, so the treasurer can show which reference is current.
- List bill events: append-only audit read for one bill/lineage (recorded, corrected, revised, voided, with prior values).
- Check bill reference: cheap downstream validity read for PayQueue-style callers — does the reference resolve, is it the current version or superseded/voided, and what amount/due date it carries — without exposing the whole audit record.

Recovery path: mistaken bill reference cited downstream is fixed in PayQueue, not here; BillDesk's recovery for its own mistake is `correct_bill` (same reference, wrong descriptive fact), `revise_bill` (new reference, changed biller amount/date) or `void_bill` plus re-record (wrong biller entirely).

## 5. State & Rules
**Lifecycle (simulator adaptation of the Xero ACCPAY/QBO bill status vocabulary):** `DRAFT` → `RECORDED` (issued, reference live, citable) → `SUPERSEDED` (a later version in the lineage is current) or `VOIDED` (terminal). A draft may be discarded with no trace beyond local draft storage. `SUPERSEDED` and `VOIDED` versions stay readable indefinitely; nothing is hard-deleted once a reference is issued. BillDesk deliberately has no `PAID`/`PARTIALLY_PAID` status: payment state belongs to PayQueue and AccountLedger, and BillDesk must not infer settlement from a downstream read it does not own.

**Input rules:** amounts in USD only, positive, 2 decimals, no thousands separators or currency symbols in the value; dates as `YYYY-MM-DD` calendar dates in America/Chicago; `due_date >= bill_date`; `statement_period_end >= statement_period_start`; `bill_date <= current_time`'s local date (refuse future-dated intake); `recorded_at` comes from the server clock and is not operator-supplied. These are local controls informed by, but not identical to, QuickBooks' and Xero's validations (QuickBooks requires a valid `DueDate`/`TxnDate` on a bill and treats `TotalAmt` as a decimal in the document currency; Xero rejects duplicate ACCPAY invoice numbers).

**Versioning and identity:** the brief fixes that a revised bill is cited by a *revised bill reference*, so each version gets its own `bill_reference` and the lineage is explicit; Draft must not reuse the old reference for changed amount/due date, and must not mutate a cited version in place. Optimistic concurrency follows the QuickBooks `SyncToken` pattern only as a local convention: an update/void call supplies the version the operator last read and is refused if a newer version exists (analogous to QBO's stale-object error), with a re-read recovery path. Exact field names and error codes are Draft's.

**Evidence and time scope:** the authorizing evidence for a recorded bill is the biller's invoice number plus the bill/statement dates; for a revision it is the biller's reissued statement (the reason code distinguishes biller correction from keying error). A bill's facts are scoped to that payee reference and that statement period — a correction or revision must not retroactively alter another period's bill or another payee's bill. Duplicate control is scoped per payee reference plus biller invoice number across non-voided bills.

**Correction coverage:** mis-keyed amount (→ correct only via revise, or void + re-record), mis-keyed due date, mis-keyed bill date, wrong statement period, wrong payee reference, wrong biller invoice number, duplicate intake, and an unsent draft all have a defined path. A `VOIDED` bill is not resurrected; the replacement is a new record, and the void record remains to explain the gap. A superseded version may be voided only to explain a withdrawn reissue, never to make it look as though it never existed (Draft may refuse this outright — mark the choice).

**Downstream expectations BillDesk satisfies, without owning them:** PayQueue cites `bill_reference` for the first scheduled amount/date; after a revision the treasurer uses the new reference and amount for the *next* scheduled amount while the settled payment remains as AccountLedger recorded it. BillDesk must therefore keep both references resolvable and must expose which is current. BillDesk must not block a revision or void because a peer already cited the bill — that coordination is the treasurer's action in PayQueue.

**Unknowns for Draft:** whether the revised 151.20 bill keeps due date 2026-07-28 and whether it carries a new biller invoice number; the exact statement-period values for the July bill (a monthly cycle ending on the bill date, e.g. 2026-06-16…2026-07-15, is illustrative only); whether `SUPERSEDED` versions accept a void; and the local error envelope.

## 6. Reference Data
Needed because every mutation requires closed codes and the payee reference must be validated.
- **Bill status catalog** (closed): `DRAFT`, `RECORDED`, `SUPERSEDED`, `VOIDED`.
- **Void reason codes** (closed): `DUPLICATE_BILL`, `RECORDED_IN_ERROR`, `BILLER_CANCELLED`, `BILLER_REISSUED`, `WRONG_PAYEE`. Each requires a note.
- **Correction reason codes** (closed): `KEYING_ERROR`, `BILLER_CORRECTION`, `PERIOD_CORRECTION`, `PAYEE_REFERENCE_CORRECTION`.
- **Currency**: `USD` only, exponent 2 (ISO 4217); no conversion rate is read here.
- **Statement-period convention**: monthly biller cycle, dates inclusive; the July budget period 2026-07-01…2026-07-31 is a scheduling frame, not a bill field.
- **Payee references** (mutable, peer-owned): arrive only by the treasurer recording what PayeeBook returned (e.g. the reference issued for Northline Electric, biller account number and default funding account checking …2210). Seeded examples, if any, are a convenience for discovery and are not a closed eligibility catalog — a reference not yet recorded must be recordable, and a reference PayeeBook later archives is still resolvable for bills already citing it. No Northline Electric bill and no Northline payee reference may exist in the opening state.

## 7. Response Examples
Verified source shapes (documented behavior; not BillDesk's wire format):

QuickBooks Online `Bill` read (`GET /v3/company/{realmId}/bill/{id}`) returns, abbreviated:
```json
{"Bill":{"Id":"148","SyncToken":"2","DocNumber":"NL-2026-07-4471","TxnDate":"2026-07-15","DueDate":"2026-07-28","TotalAmt":142.80,"Balance":142.80,"CurrencyRef":{"value":"USD","name":"United States Dollar"},"VendorRef":{"value":"56","name":"Northline Electric"},"MetaData":{"CreateTime":"2026-07-20T09:12:03-07:00","LastUpdatedTime":"2026-07-20T09:12:03-07:00"}}}
```
Notable documented behavior: `Balance` equals `TotalAmt` until payment; `DueDate` may be omitted in some documents; updates are sparse and require the current `SyncToken`, with a stale token rejected (Intuit error 5010); void uses `POST /bill?operation=void` with `Id` and `SyncToken`, zeroes `Balance` while retaining `TotalAmt`; delete uses `operation=delete` and removes the record — BillDesk deliberately keeps a voided, readable record instead of deleting. `DocNumber` is not enforced unique by QuickBooks, which is why BillDesk's duplicate control is an explicit adaptation.

Xero ACCPAY invoice response (`POST /api.xro/2.0/Invoices`, abbreviated):
```json
{"Invoices":[{"InvoiceID":"...","InvoiceNumber":"NL-2026-07-4471","Type":"ACCPAY","Contact":{"ContactID":"..."},"Date":"2026-07-15","DueDate":"2026-07-28","Status":"AUTHORISED","LineAmountTypes":"Exclusive","Total":142.80,"AmountDue":142.80,"AmountPaid":0.00,"AmountCredited":0.00,"CurrencyCode":"USD"}]}
```
Documented behavior: `Status` moves `DRAFT → SUBMITTED → AUTHORISED → PAID` or `VOIDED`; `AmountDue` decreases as payments allocate; a duplicate `InvoiceNumber` for the contact is refused. BillDesk keeps only the intake half of this (no payment allocation, no approval chain) and uses its own status catalog.

Limitation: no public specification exists for "BillDesk"; the shapes above are cited only as the business conventions behind the fields. BillDesk's own bill/draft/lineage/list/pagination/error JSON is unverified and left entirely to Draft.