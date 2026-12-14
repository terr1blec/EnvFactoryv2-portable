1. **Direction**
InvoiceDesk — the bookkeeper's deposit-invoicing desk at Northlight Studio, Providence: it takes SignoffDesk's acceptance for one named proposal revision, checks that signing is complete and that the revision is still current, issues the 50% USD deposit invoice with a Net 15 due date, records payment received, and voids/re-issues when a scope change supersedes the billed revision. It is the missing finance member of the DesignStudio ecosystem (no existing member issues or settles the deposit invoice; ProposalDesk stops at issued revisions and SignoffDesk stops at acceptance).

2. **Overview**
One signed-in operator — the studio's bookkeeper — works two connected workflows. **Workflow A (bill the deposit):** record the SignoffDesk acceptance handoff and the ProposalDesk revision standing, confirm the acceptance is valid *and* names the current revision, create a draft deposit invoice priced at 50% of the accepted fee with a Net 15 due date, issue it, and later record the bank payment. **Workflow B (supersede / void / re-issue):** when ProposalDesk issues a later revision (or SignoffDesk voids or supersedes the envelope), the revision-1 acceptance becomes stale; the bookkeeper voids any live revision-1 deposit invoice and issues a replacement against the new acceptance, keeping the voided invoice, its lines, payments and audit trail readable. Recovery paths cover a mis-keyed draft (correct/discard before issue), a mis-keyed issued reference or date (audited correction), and a payment applied to the wrong invoice (reversal before voiding).

Grounding: the record model, status vocabulary, numbering, void/delete constraints and payment semantics are modelled on the **Xero Accounting API — Invoices endpoint (`POST /Invoices`, `GET /Invoices/{InvoiceID}`, `POST /Invoices/{InvoiceID}/Void`) and Payments endpoint (`POST /Payments`)**, as documented in the Xero Developer Centre, including Xero's invoice status enumeration (`DRAFT`, `SUBMITTED`, `AUTHORISED`, `PAID`, `VOIDED`, `DELETED`), `AmountDue`/`AmountPaid`/`FullyPaidOnDate`, `DueDate`, `LineItems`, `Reference` and `CurrencyCode` (Xero Developer documentation; no live retrieval available in this run, so exact sample payloads below are marked as recalled shape, not quoted responses). InvoiceDesk is **not** a Xero tenant replica and no Xero credential, webhook or external service is involved: it is the studio's own bookkeeping desk whose invoice lifecycle follows those documented accounting semantics. The 50% deposit, Net 15 term, USD currency and 30-day proposal validity are supplied shared facts, not Xero facts.

Scope exclusions (stated once): no payment-gateway capture or card authorisation, no general ledger, journal entries, bank reconciliation or tax filing, no credit notes/refunds beyond reversing a recorded payment, no production scheduling, no proposal or envelope authoring, and no second customer/invoice type (no supplier bills, no ACCPAY equivalents).

3. **Entities**

- **AcceptanceBasis** — the bookkeeper's local mirror of one SignoffDesk acceptance, and the only admissible authority to bill a revision. Fields (from SignoffDesk's `AcceptanceRecord`, cited above): `acceptance_reference` (identity used by StudioFloor and InvoiceDesk), `envelope_reference`, `proposal_reference`, `revision_number`, `asset_reference`, `asset_revision`, `export_reference`, `export_format`, `accepted_fee_total_usd`, `currency`, `signer_name`, `signer_role`, `signed_at` (studio local, America/New_York), `studio_signer_name`, `studio_signed_at`, `completed_at`, `state` (`valid | stale | superseded | void | expired`), `state_reason`, `superseded_by_revision`, plus local `recorded_at`, `recorded_by`, `corrected_from`. Relationship: many acceptances may exist per proposal; at most one is billable at a time because only one revision is current. Amounts are USD with 2 decimals.
- **ProposalRevisionStanding** — local mirror of the ProposalDesk revision facts needed for the staleness check: `proposal_reference`, `revision_number`, `state` (ProposalDesk revision state, e.g. `awaiting_approval` / `accepted` / `superseded`), `fee_total_usd`, `currency`, `issued_at`, `valid_until`, `supersedes_revision`, `superseded_by_revision`. The highest recorded revision number is the current revision; recording a higher one is what makes an earlier acceptance stale.
- **DepositInvoice** — the bookkeeper's invoice of record for one acceptance and one revision. Fields: `invoice_reference` (local identity read by StudioFloor), `invoice_number` (studio-visible sequential number, Xero-style `INV-0001`, unique and immutable once issued), `proposal_reference`, `revision_number`, `acceptance_reference`, `envelope_reference`, `bill_to_name` (client business named on the acceptance; operator-supplied, see State & Rules), `currency` (`USD`), `issue_date` (local date), `due_date` (local date = `issue_date` + 15 calendar days), `payment_terms_code` (`NET_15`), `deposit_percentage` (50), `accepted_fee_total_usd`, `subtotal_usd`, `total_usd`, `amount_paid_usd`, `amount_due_usd`, `payment_state` (`UNPAID | PARTIALLY_PAID | PAID`), `status` (`DRAFT | ISSUED | PAID | VOIDED | DISCARDED`), `reference` (free text, e.g. "Deposit 50% PROP-… rev 2"), `memo`, `replaces_invoice_reference`, `replaced_by_invoice_reference`, `void_reason_code`, `voided_at`, `paid_on_date`, `created_at`, `created_by`, `updated_at`. Currency amounts are USD, 2 dp, non-negative.
- **InvoiceLine** — ordered cost line of a draft/issued invoice: `line_number`, `description`, `quantity`, `unit_amount_usd`, `line_amount_usd` (= quantity × unit amount, 2 dp), `account_code`, `tax_type`. For the deposit this is a single line at quantity 1.
- **PaymentRecord** — a payment the bookkeeper observes on an invoice: `payment_reference`, `invoice_reference`, `amount_usd`, `received_at` (local timestamp), `method_code`, `bank_reference`, `status` (`applied | reversed`), `reversed_at`, `reversal_reason_code`. Relationship: sum of `applied` payments = `amount_paid_usd`.
- **InvoiceEvent** — append-only audit of every write (draft created/corrected/discarded, issued, payment recorded/reversed, voided, replaced), with `occurred_at`, `actor`, `event_type` and before/after values, so a correction never erases the prior value.
- **ReferenceCatalog** — the closed vocabularies and fixed terms every write validates against (Section 6).

4. **Tools**
Local names/signatures/envelopes are Draft's choice; the capabilities and gates below are the research output.

Discovery and handoff intake
- **read the reference data** before any write: statuses, payment states, void/discard/reversal reason codes, payment methods, account codes, tax type, deposit percentage, Net days, currency.
- **record the acceptance handoff** (mirror of SignoffDesk `get_acceptance`): requires the acceptance reference and its consequential facts (proposal reference, revision number, accepted fee, currency, signer identity/role, signing time, state, `superseded_by_revision`). Idempotent by `acceptance_reference`; re-recording a changed state supersedes the prior local copy rather than overwriting silently.
- **record the proposal revision standing** (mirror of ProposalDesk `list_proposal_revisions` / revision facts): proposal reference, revision number, state, fee total, currency, issue time, validity, supersession links. Recording a higher revision number stales earlier acceptances and flags any live invoice for the earlier revision as voidable.
- **list billable acceptances**: filter by proposal reference, revision, state, signer, completion window; returns each acceptance's computed billing eligibility and the invoice reference already issued for it (if any).
- **get one acceptance**: returns the mirrored acceptance plus the signing-status verdict and the current proposal revision number, i.e. the direct signing check the brief requires ("voided, expired or superseded envelope blocks billing").
- **preview the deposit** (dry run, no write): given an acceptance reference, returns accepted fee, 50% deposit, issue date and Net 15 due date, or the coded refusal. Needed so the bookkeeper sees the computed money before creating anything.
- **list invoices / get one invoice**: the end-to-end readback StudioFloor and the bookkeeper use — invoice number and reference, proposal/revision/acceptance binding, amount, issue and due dates, amount paid and due, payment state, status, void/supersession chain, lines and payment records.
- **list invoice events**: append-only trail for verifying a correction, void or reversal after the fact.

Core lifecycle writes
- **create a deposit invoice draft**: requires an acceptance reference that passes the eligibility gates (Section 5) and a `bill_to_name`; allocates `invoice_reference`, computes the single 50% line and the Net 15 due date, leaves `status=DRAFT`, consumes no `invoice_number`. Refuses a second live invoice for the same `(proposal_reference, revision_number)` while one exists in `DRAFT`/`ISSUED`/`PAID`, and refuses an acceptance already invoiced and not voided.
- **correct a draft or issued invoice** (audited): on `DRAFT` may change `bill_to_name`, `reference`, `memo`, `issue_date` (recomputing `due_date`) and, if re-priced, the deposit line — always re-derived from `accepted_fee_total_usd`, never hand-typed; on `ISSUED`/`PAID` may change only `bill_to_name`, `reference` and `memo`. Amount changes after issue are refused: the path is void + re-issue. Every correction writes before/after to the event trail.
- **discard a draft**: deletes a never-issued draft (`status=DISCARDED`), keeps it readable, frees the acceptance for a fresh draft.
- **issue the deposit invoice**: requires `DRAFT` status, a live and current acceptance, an un-superseded revision, and no conflicting live invoice; allocates the next `invoice_number`, sets `status=ISSUED`, stamps `issue_date` (default: current studio local date) and `due_date = issue_date + 15 days`, computes `amount_due_usd`. Issue is the only transition that consumes a number; a discarded draft never does (simulator choice).
- **void an invoice**: requires `ISSUED` with `amount_paid_usd = 0` and a `void_reason_code`; sets `status=VOIDED`, zeroes `amount_due_usd`, keeps lines and events. Refuses `PAID` (and any invoice with an applied payment) and refuses `DRAFT` (discard instead) — mirroring Xero's documented rule that only authorised, unpaid invoices can be voided. Refuses an already voided invoice.
- **re-issue the deposit invoice**: from a voided invoice, opens a replacement draft bound to a named acceptance (normally the newer revision's acceptance, or the same acceptance after a corrective void), setting `replaces_invoice_reference` on the new record and `replaced_by_invoice_reference` on the voided one; then the normal issue step applies. Refuses when the named acceptance fails eligibility.
- **record payment received**: requires an `ISSUED` (or partially paid) invoice, `amount_usd > 0` not exceeding `amount_due_usd`, `received_at` not earlier than `issue_date` and not later than the current time; appends a `PaymentRecord`, recomputes `amount_paid_usd`/`amount_due_usd`, sets `payment_state=PAID` and `status=PAID` plus `paid_on_date` on full settlement, else `PARTIALLY_PAID`. Refuses duplicate `bank_reference` on the same invoice and refuses a `VOIDED`/`DISCARDED` invoice.
- **reverse a payment**: records `status=reversed` with a reason, recomputes amounts, returns `PAID` → `PARTIALLY_PAID`/`UNPAID` (and `status` back to `ISSUED`), and is the required prerequisite before voiding an invoice that had money applied.

Omitted deliberately: supplier bills, credit notes, statements, emailing, attachments, tax filing, bank feeds, and any Xero-style generic CRUD (contacts, accounts) beyond read-only reference data.

5. **State & Rules**

*Lifecycle (sourced from Xero's invoice status enumeration, mapped to studio wording).* `DRAFT → ISSUED → PAID`; `DRAFT → DISCARDED`; `ISSUED → VOIDED`. Xero's `AUTHORISED` corresponds to this desk's `ISSUED`, `DELETED` to `DISCARDED`, and Xero's separate `AmountDue`/`AmountPaid`/`FullyPaidOnDate` fields are the reason a partially paid invoice stays authorised rather than gaining its own status. No status may be skipped or reversed except `PAID → ISSUED` via payment reversal. Voided and discarded invoices are terminal and immutable.

*Eligibility gates to bill (all must hold at draft creation and again at issue).*
1. The acceptance is mirrored and its `state` is `valid` (SignoffDesk completed the envelope; not `void`, `expired`, `stale` or `superseded`).
2. `revision_number` equals the highest recorded `ProposalRevisionStanding.revision_number` for that proposal; otherwise the acceptance is stale and billing is refused with a code naming the current revision.
3. `accepted_fee_total_usd > 0` and its currency is `USD`; the amount is taken from the acceptance, never recomputed from fee lines by this desk.
4. No other live (`DRAFT`/`ISSUED`/`PAID`) invoice exists for that `(proposal_reference, revision_number)`.
A caller assertion cannot override gates 1–2: passing a "valid" flag with a voided envelope state or a stale revision is refused, not trusted.

*Money computation.* Deposit = `accepted_fee_total_usd × 50%`, rounded half-up to 2 decimals (simulator choice; the 50% and Net 15 are shared stated facts). One invoice line, quantity 1, unit amount = deposit, `tax_type=NONE`, `line_amount_usd = total_usd = subtotal_usd = deposit`, `amount_due_usd = total_usd − amount_paid_usd`. Worked opening-scale case: accepted fee 4,800.00 → deposit 2,400.00; issue 2026-07-20 → due 2026-08-04.

*Dates and time.* Studio local zone is America/New_York (EDT, UTC−4) and shared `current_time` is 2026-07-20T14:00:00Z = 10:00 local, so a default `issue_date` is 2026-07-20 and the default due date 2026-08-04. Net 15 is calendar days, not business days; the due date is a stored attribute, not a derived display, and survives later corrections only through the audited `issue_date` correction path. Overdue is *derived* (`payment_state != PAID` and current local date > `due_date`) and is not a status — matching Xero, which has no overdue status. Invoices and payments are recorded with local timestamps and UTC instants; no clock-skew tolerance is invented.

*Supersession / correction behaviour.* When a later revision is recorded, any `DRAFT` invoice for the earlier revision is discarded and any `ISSUED` invoice for it must be voided (`SCOPE_CHANGE_SUPERSEDED_REVISION`) before a replacement can be drafted. If the superseded invoice is already `PAID`, voiding is refused while the payment is applied: the bookkeeper reverses the payment (reason recorded), then voids, then re-issues against the new acceptance — this is the desk's resolution of the brief's "voids it" instruction against Xero's rule that a paid invoice cannot be voided. Mistaken inputs are covered explicitly: wrong revision keyed, wrong amount keyed (void + re-issue, never an in-place amount edit), wrong `bill_to_name`/reference/date (audited correction), duplicate invoice attempt (refused with the existing invoice reference), payment on the wrong invoice (reversal), and unsent drafts (discard). Immutable evidence — a voided invoice, a reversed payment, a superseded acceptance — is retired or replaced, never deleted or rewritten.

*Not asserted as peer facts (open for Draft).* `bill_to_name` is not a field on SignoffDesk's acceptance record; InvoiceDesk treats it as an operator-supplied billing party recorded with the invoice and audited (simulator-local). Whether the desk should also refuse to bill a revision past ProposalDesk's 30-day `valid_until` is unresolved — the shared facts make 30 days a proposal-validity window, and signing has already occurred, so this report leaves it to Draft rather than inventing a refusal.

6. **Reference Data**

| Table | Representative entries (≤10) | Workflow need |
|---|---|---|
| `invoice_statuses` | `DRAFT`, `ISSUED`, `PAID`, `VOIDED`, `DISCARDED` | Every lifecycle write and readback; `ISSUED` is the only status that may be paid or voided. |
| `payment_states` | `UNPAID`, `PARTIALLY_PAID`, `PAID` | Derived from amounts; the value StudioFloor mirrors as "paid status". |
| `void_reason_codes` | `SCOPE_CHANGE_SUPERSEDED_REVISION`, `WRONG_REVISION_KEYED`, `WRONG_AMOUNT_KEYED`, `ACCEPTANCE_INVALIDATED`, `DUPLICATE_INVOICE`, `CLIENT_WITHDREW` | Required argument to void and re-issue; drives the alternate outcome in the shared workflow. |
| `discard_reason_codes` | `DRAFT_IN_ERROR`, `SUPERSEDED_BEFORE_ISSUE` | Draft discard audit. |
| `payment_method_codes` | `BANK_TRANSFER`, `CHEQUE`, `CARD`, `CASH` | `record payment received`. |
| `payment_reversal_reason_codes` | `APPLIED_TO_WRONG_INVOICE`, `FUNDS_RETURNED`, `DUPLICATE_PAYMENT` | Recovery before voiding a paid invoice. |
| `payment_terms` | `NET_15` → 15 calendar days | Fixes `due_date` from `issue_date`; the only term this desk issues. |
| `fixed_terms` | `deposit_percentage = 50`, `currency = USD`, `amount_decimals = 2`, `rounding = HALF_UP`, `timezone = America/New_York`, `studio_hours = 09:00–17:30` | Money and date computation on every invoice. |
| `account_codes` | `200` Sales (default deposit income account) | Line `account_code`; read-only lookup. |
| `tax_types` | `NONE` (no tax applied to the deposit line) | Line `tax_type`; keeps the invoice total equal to the deposit. |

Prerequisite data for a reachable opening workflow: nothing is seeded as an invoice. The bookkeeper must first mirror an acceptance and the revision standing; those arrive only through the normal upstream path (SignoffDesk acceptance for revision N, ProposalDesk revision N as current). Mutable peer-owned records (acceptances, revision standings) may legitimately be re-recorded when a newer state arrives; the static lookup codes above may not be invented at call time.

7. **Response Examples**

Xero shape (recalled from the Xero Developer documentation for `GET /Invoices/{InvoiceID}`; values are illustrative, not a captured response — no network access in this run):

```json
{
  "InvoiceID": "243216c5-369e-4056-ac67-05388f86dc81",
  "InvoiceNumber": "INV-0001",
  "Type": "ACCREC",
  "Reference": "Deposit 50% PROP-1001 rev 2",
  "Contact": { "ContactID": "…", "Name": "…" },
  "Date": "2026-07-20",
  "DueDate": "2026-08-04",
  "Status": "AUTHORISED",
  "LineAmountTypes": "Exclusive",
  "LineItems": [
    { "Description": "Deposit (50% of accepted fee)", "Quantity": 1.0,
      "UnitAmount": 2400.00, "AccountCode": "200", "TaxType": "NONE",
      "LineAmount": 2400.00, "TaxAmount": 0.00 }
  ],
  "SubTotal": 2400.00, "TotalTax": 0.00, "Total": 2400.00,
  "TotalDiscount": 0.00, "AmountDue": 2400.00, "AmountPaid": 0.00,
  "CurrencyCode": "USD", "FullyPaidOnDate": null,
  "Payments": [], "HasAttachments": false,
  "UpdatedDateUTC": "2026-07-20T14:00:00.000Z"
}
```

Consequential details preserved: `Status` is a closed enumeration (`DRAFT`, `SUBMITTED`, `AUTHORISED`, `PAID`, `VOIDED`, `DELETED`); `FullyPaidOnDate` is absent/null until full settlement; `AmountDue` and `AmountPaid` coexist so partial payment needs no new status; `Payments` is an array of applied payments (`PaymentID`, `Date`, `Amount`, `Reference`) and is empty before payment; `LineItems` carry their own `LineAmount`/`TaxAmount`; `DueDate` and `Date` are plain `YYYY-MM-DD` dates; money is 2 dp in `CurrencyCode`. Xero voids via `POST /Invoices/{InvoiceID}/Void` (authorised, unpaid only; the record becomes `VOIDED` and remains retrievable) and records money via `POST /Payments` with an invoice identifier, account code, date, amount and reference; errors come back as a 400 validation envelope (`Elements[].ValidationErrors[].Message`), and the API is rate limited (60 calls/minute per tenant) — the desk does not reproduce the rate limit. Xero also documents that an invoice number is unique per organisation and that a paid invoice cannot be voided.

Local record/list/pagination/error JSON, the acceptance and revision mirrors, and the void/replacement chain are left to Draft; the established business fields and consequences for those are in Sections 3–5, and the wire contract InvoiceDesk must expose to StudioFloor is the invoice reference, amount in USD, issue date, Net 15 due date, payment state and the proposal revision/acceptance it rests on.