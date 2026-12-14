1. **Direction**
VendorPortal — the supplier-submission intake member of the Riverton, Oregon accounts office: the AP intake clerk records supplier bills, credit notes and delivery notices under the supplier's own bill number and calendar-month period, keeps corrected, reissued and duplicate submissions inspectable, and never approves, applies a credit or pays.

2. **Overview**
One signed-in AP intake clerk works a single queue of supplier submissions for the July 2026 close (period `2026-07`, fiscal month ending 2026-07-31, America/Los_Angeles). The two connected workflows are (a) record a supplier bill submission with its quantity/unit-price lines, its attached delivery notice and any credit-note references, and (b) keep that submission correct and trustworthy afterwards — fix a mis-keyed bill number or period, fix a mis-keyed line, supersede a document the supplier reissues, withdraw a document the supplier retracts, and mark a second upload of the same document as a duplicate. The member's output is one recorded, versioned submission retrievable by supplier bill number + period, which is the upstream fact the ledger accountant matches to the posted bill and the bookkeeper reconciles in the workbook.

Record/document contract is grounded in the **QuickBooks Online Accounting API v3** entities `Bill`, `VendorCredit`, `Attachable` and `Vendor`, and in QBO's `query` operation, `SyncToken` optimistic concurrency and Fault envelope (Intuit developer documentation, "Accounting API entity reference": Bill, VendorCredit, Attachable, Vendor; "Query operations"; "Uploading attachments"; "Error codes"). The *supplier-facing submission channel itself has no public QBO endpoint*: QBO is the office's book of record, not a supplier portal, so receiving the supplier's document, its channel, its received instant, the delivery notice and the credit reference are **simulator adaptations** modelled on AP intake practice (invoice receipt → three-way match against delivery note and credit note). Bill.com's AP API and the Coupa/SAP Business Network supplier-invoice APIs were considered as the "supplier network" product, but their field-level public contracts were not verified in this run, so no field of this member is taken from them.

Scope: supplier master resolution, submission drafts, bill/credit/delivery-notice recording, file attachments, corrections, supersession, withdrawal, duplicate marking, and an append-only event trail. Exclusions: no expense-account or GL coding (LedgerBooks), no applied-credit balance (LedgerBooks), no receipt scan file (ReceiptDrawer), no reconciliation or exception judgement (Workbook), no approval or amount payable (ApprovalDesk), no bank details, payment reference or remittance (PayRun).

3. **Entities**

All amounts USD, 2 decimal places; quantities are decimal with a unit of measure; dates `YYYY-MM-DD`; instants stored UTC with a derived Pacific (`America/Los_Angeles`) rendering.

- **Supplier** — prerequisite master record the clerk resolves before any submission. Fields: local `supplier_reference`, `supplier_account_number` (the supplier's account number with the office), `display_name`, `company_name`, `primary_email`, `currency` (always `USD` here), `term_name` (`Net 30`), `term_days` (30), `active`. Mirrors QBO `Vendor` (`Id`, `DisplayName`, `CompanyName`, `AcctNum`, `TermRef`, `CurrencyRef`, `Active`) [QBO Vendor entity]. It holds **no** bank/remit-to details (PayRun) and no open balance (LedgerBooks). A submission cannot be recorded against an unknown or inactive supplier.
- **Submission (header)** — one supplier document as the office received it; the member's central record and the unit of versioning. Fields: local `submission_reference` (member-local, never shared, never equal to the vendor bill number), `document_type` (`bill` | `credit_note` | `delivery_notice`), `supplier_reference`, `vendor_bill_number` (the business key the whole office keys on; required for `bill` and `credit_note`, optional on a delivery notice that precedes the invoice), `period` (`YYYY-MM`, calendar month — the office's accounting period label, derived from the document's invoice/service month; *not* a QBO field, simulator-local), `supplier_document_number` (the supplier's own invoice no. / credit no. / delivery-note no.), `document_date`, `due_date` (bill only; Net 30 from document date unless the supplier states otherwise), `received_at` (UTC, immutable), `received_at_local`, `source_channel`, `currency`, `status`, `revision`, `supersedes_submission_reference`, `superseded_by_submission_reference`, `duplicate_of_submission_reference`, `stated_total` (nullable — the total the supplier printed on the document), `line_total` (derived), `total_mismatch` (boolean), `note`, `recorded_by`, `meta.created_at`/`meta.updated_at`. Bill-shaped headers additionally carry the QBO names `doc_number` (= `vendor_bill_number`), `txn_date`, `vendor_ref`, `sales_term_ref`, `currency_ref`, `total_amt`, `balance` semantics — but see State & Rules: this member's `balance` is *not* the ledger's open balance.
- **BillSubmissionLine** — one billed line; the record line 7's "8 of 10 units" question is read against. Fields: `line_number` (1..n, contiguous), `supplier_line_reference` (nullable), `sku` (nullable), `description`, `quantity` (billed quantity), `ordered_quantity` (nullable; the quantity the supplier states was ordered), `unit_of_measure`, `unit_price`, `amount` (= `quantity × unit_price`, rounded half-up to cents), `note`. Maps to QBO `ItemBasedExpenseLineDetail` when quantity and unit price are present (`ItemRef`, `Qty`, `UnitPrice`) or `AccountBasedExpenseLineDetail` (`AccountRef`, `Amount`) when only an amount is known [QBO Bill entity]. Expense-account coding is deliberately absent — the supplier does not code to the office's chart of accounts.
- **CreditNoteLine** — one credited line. Fields: `line_number`, `description`, `quantity`, `unit_price`, `amount`, `credit_reason_code`, `related_bill_line_number` (nullable). The credit header carries `applies_to_vendor_bill_number`.
- **DeliveryNoticeLine** — one delivered line on the supplier's delivery note / packing slip. Fields: `line_number`, `bill_line_number` (nullable mapping to the bill submission's line), `description`, `sku`, `ordered_quantity`, `delivered_quantity`, `unit_of_measure`, `condition_code`, `note`. No QBO counterpart; grounded in the paper delivery note and in the receiving record used for three-way match — simulator adaptation.
- **SubmissionFile** — the scanned/uploaded document identity. Fields: `file_reference`, `submission_reference`, `file_name`, `content_type`, `size_bytes`, `checksum_sha256` (simulator-local integrity field; QBO `Attachable` exposes `FileName`, `ContentType`, `Size`, `Note`, `Category`, `AttachableRef` but no checksum [QBO Attachable entity]), `uploaded_at`, `note`, `category`, `status`. Replacing a scan adds a new file version; the earlier one stays readable.
- **SubmissionEvent** — append-only trail: `event_id`, `submission_reference`, `vendor_bill_number`, `period`, `event_type` (draft_saved, draft_discarded, recorded, file_attached, header_corrected, line_corrected, delivery_notice_corrected, superseded, withdrawn, duplicate_marked), `occurred_at`, `occurred_at_local`, `actor`, `field_name`, `previous_value`, `new_value`, `reason_code`, `note`.

Relationships: Supplier 1—n Submission; Submission 1—n lines (by document type); Submission 1—n SubmissionFile; a `credit_note` submission names one `vendor_bill_number` and optionally one bill line; a `delivery_notice` submission names one `vendor_bill_number` (or is unlinked until the invoice arrives); a bill submission lists the credit numbers and delivery-notice numbers it references. All cross-member linkage is by `vendor_bill_number` + `period` only — never by another member's internal ID.

4. **Tools**

Source operations named where verified; local tool names, signatures, defaults and envelopes are Draft's. Every write is by the intake clerk; none of these approves, applies, or pays.

- **Reference and supplier resolution.** `get_reference_data` — returns the closed catalogs (document types, source channels, unit codes, condition codes, credit reason codes, statuses, correction/withdrawal reason codes) plus the Pacific rendering of the current instant so a clerk can form `received_at`/`document_date` without guessing (the same role QBO's term/currency/entity reference lists play). `search_suppliers` — discovery by name, account number or active flag; returns `supplier_reference`, `supplier_account_number`, `display_name`, `company_name`, `term_name`, `currency`, `active`. Source analogue: QBO `query` on `Vendor`.
- **Draft staging (unsent).** `save_submission_draft` — create or update a draft submission and its lines without recording it; a draft is never an upstream fact and is invisible to the ledger accountant. `discard_submission_draft` — abandon a draft (blank scan, wrong supplier) without consuming the supplier bill number.
- **Record the bill submission.** `record_bill_submission` — inputs: supplier reference, `vendor_bill_number`, `period`, `supplier_document_number`, `document_date`, `due_date` (default document date + 30 days), `received_at`, `source_channel`, currency, optional `stated_total`, lines, optional `referenced_credit_numbers`, optional delivery-notice reference, note. Effect: creates a `bill` submission at `revision 1`, status `recorded`, derives each `amount` and `line_total`, sets `total_mismatch` if `stated_total` ≠ `line_total`. Refusals: unknown/inactive supplier; non-USD currency; malformed bill number; non-contiguous or empty lines; negative quantity; `received_at` in the future; a `recorded` (non-duplicate, non-withdrawn) bill submission already holding the same supplier + bill number + period. Source analogue: QBO `POST /v3/company/{realmId}/bill` (create `Bill`).
- **Record a credit note.** `record_credit_submission` — inputs: supplier reference, credit `vendor_bill_number` (the credit's own number, e.g. `CN-118`), `applies_to_vendor_bill_number` (e.g. `NW-4471`), `period`, `document_date`, `received_at`, `source_channel`, `stated_total`, lines with reason codes, note. Effect: creates a `credit_note` submission, status `recorded`, unapplied — this member records that the supplier issued it and nothing about whether the ledger applied it. Refusals: a credit naming an `applies_to_vendor_bill_number` with no recorded bill submission in that period is accepted but flagged `unlinked_bill` (the credit may arrive before the bill) — mark this as a simulator choice; duplicate credit number for the same supplier + period.
- **Record a delivery notice.** `record_delivery_notice` — inputs: supplier reference, `supplier_document_number` (delivery-note no.), `vendor_bill_number` (optional), `period`, `document_date`, `received_at`, `source_channel`, lines with `ordered_quantity`, `delivered_quantity`, `unit_of_measure`, `condition_code`, note. Effect: creates a `delivery_notice` submission whose delivered quantities are the per-line received evidence the bookkeeper copies into the workbook. Refusals: `delivered_quantity` negative; `condition_code` outside the closed set; a bill line reference that does not exist on the named bill submission (refused, not silently dropped).
- **Attach a document.** `attach_submission_file` — inputs: submission reference, `file_name`, `content_type`, `size_bytes`, `checksum_sha256`, note, category. Effect: adds a file version to a draft or recorded submission. Source analogue: QBO `POST /v3/company/{realmId}/upload` with multipart parts `file_metadata_01` (JSON `Attachable`) and `file_content_01` (binary) [QBO "Uploading attachments"].
- **Corrections.** `correct_submission_header` — fix `vendor_bill_number`, `period`, `supplier_document_number`, `document_date`, `due_date`, `stated_total` or note on a recorded submission, with a reason code; the previous values stay in `SubmissionEvent` and the submission's revision increments. `correct_submission_line` — fix `line_number`, `sku`, `description`, `quantity`, `ordered_quantity`, `unit_of_measure` or `unit_price` on a recorded bill or credit submission; `amount` and `line_total` recompute and `total_mismatch` re-evaluates. `correct_delivery_notice` — fix a delivered quantity, condition code, bill-line mapping or bill linkage on a delivery notice. All three refuse when the submission is `withdrawn` or `duplicate`; none silently mutates history.
- **Lifecycle.** `supersede_submission` — the supplier reissues the same document (revised quantities, revised credit amount); records a new submission at revision n+1 with the corrected content and marks the prior revision `superseded`, readable and referenceable, with a reason code and the new reference. `withdraw_submission` — the supplier retracts the document (issued in error, wrong supplier); status `withdrawn`, it stops being the upstream fact but keeps its reference, files, lines and history readable; a later genuine document for the same bill number + period is then recordable. `mark_duplicate_submission` — the same document arrived twice (portal upload plus email); the second submission becomes `duplicate` with `duplicate_of_submission_reference`, is excluded from the upstream-fact read, and the primary is untouched.
- **Readback.** `get_submission` — full readback by `submission_reference` or by `vendor_bill_number` + `period`: header, all lines, delivery notices and credit references, file versions, revision/supersession/duplicate chain, `total_mismatch`, current status. `list_submissions` — discovery by supplier, bill number, period, document type, status and received-date window, paged. `list_submission_events` — the append-only trail for one submission or one vendor bill number, with before/after values.

5. **State & Rules**

**Lifecycle.** `draft` → `recorded` → (`superseded` | `withdrawn` | `duplicate`). `draft` is invisible to every downstream member. `recorded` is the only status that counts as the upstream fact; the ledger accountant and bookkeeper read recorded submissions by supplier bill number + period. `superseded` and `withdrawn` remain readable and resolvable but no longer serve as the fact. `duplicate` is readable and points at its primary. Re-recording after withdrawal or supersession is a normal path, not an override.

**Identity and keys.** The supplier's bill number is the office-wide business key; `submission_reference` is member-local and never published to peers. `period` is `YYYY-MM` and is the office's calendar-month accounting period — for a bill it is derived from the supplier's invoice date/service month (workbook period columns are calendar months), and it is *not* the same thing as QBO's `TxnDate`, which is kept separately. A credit note's own number (e.g. `CN-118`) is its `vendor_bill_number`; `applies_to_vendor_bill_number` names the bill it credits. QBO `DocNumber` semantics: duplicate document numbers are an office-level concern (QBO surfaces error `6140` "Duplicate Document Number Error" when its duplicate-number preference rejects them) — here the duplicate decision is the clerk's explicit `mark_duplicate_submission`, not a hard block on receipt, because the same bill legitimately arrives twice through two channels.

**Evidence and totals.** VendorPortal records what the supplier submitted; it never asserts the office's financial state. `line_total` is the sum of line amounts; `stated_total` is the supplier's printed total and is kept separately so a disagreement is visible as `total_mismatch` (simulator choice: exact cent equality, no tolerance). No GL account, no applied-credit balance, no amount payable, no approval ID, no payment reference exists in this member — `balance`-like figures must be read as supplier-stated or derived-from-lines only. The authoritative post-credit balance and journal reference come from LedgerBooks.

**Partial delivery.** A delivery notice may deliver fewer units than the bill line ordered (line 7: 10 ordered, 8 delivered) — that is valid evidence, not an error, and it is what makes the supplier's short shipment and credit `CN-118` credible. Delivered quantity may exceed ordered quantity only with a note, and the excess is flagged. Condition codes on delivered lines (`good`, `short`, `damaged`, `not_delivered`) are the supplier-visible basis for a later credit note reason.

**Correction vs replacement vs retraction.** A mis-keyed header or line (wrong bill number, wrong period, transposed quantity or unit price, wrong unit) is fixed in place with a reason code, prior values kept in the event trail. A *document the supplier reissued with different content* is superseded by a new submission revision, not edited, so the version the ledger accountant matched stays reproducible. A *document the supplier retracted* is withdrawn. A second arrival of the same document is marked duplicate. No correction may delete a file version, a line or an event.

**Temporal constraints.** `received_at` may not be after the current instant (`2026-07-20T14:00:00Z` at opening = 2026-07-20 07:00 PDT). `document_date` may not be after `received_at`. A late submission for a prior period (e.g. a June bill received in July) is legitimate and must not be refused. **No period-close lock is invented**: the office's July close is Workbook/ApprovalDesk business and this member has no grounded rule for refusing a submission into a closing period — Draft must not add one. Future `due_date` values are ordinary future attributes.

**No approval, no payment, no application.** There is no tool here that approves an amount payable, applies or offsets a credit note, allocates a payment, or issues a remittance. The supplier's statement that a credit is unapplied is recorded as the supplier's stated status on the credit submission; only LedgerBooks can say a credit is unapplied or applied.

**Downstream handoff.** The recorded bill submission (bill number, period, lines with quantity/unit price, referenced delivery notices and their delivered quantities, referenced credit numbers and the credits' recorded amounts) is the fact the ledger accountant matches; corrections and supersessions after that match are the *other* member's problem to mirror (LedgerBooks `update_vendor_bill`, ApprovalDesk `correct_case_key`), and this member's job is only to make the change and its reason inspectable.

**Unknowns / simulator choices marked for Draft:** the `period` attribute and its derivation; `total_mismatch` tolerance; `unlinked_bill` flag on early credits; the receipt instant vs document date ordering rule; the duplicate-marking model; the checksum on files; statuses and reason-code catalogs; all local IDs and envelopes. The wire contract of `Bill`/`VendorCredit`/`Attachable` fields (types, `SyncToken`, `LinkedTxn`, `MetaData`, Fault codes) is documented; the *supplier-channel* layer is adaptation.

6. **Reference Data**

Needed because the clerk must form inputs from closed vocabularies rather than free text.

- **Document types:** `bill`, `credit_note`, `delivery_notice`.
- **Source channels:** `portal_upload`, `email_attachment`, `supplier_api`, `paper_scan` (simulator-local catalog; QBO has no equivalent).
- **Submission statuses:** `draft`, `recorded`, `superseded`, `withdrawn`, `duplicate`.
- **Units of measure:** `EA`, `CS` (case), `PK` (pack), `KG`, `LB` — enough for a supplies vendor; a closed set the line must use.
- **Condition codes:** `good`, `short`, `damaged`, `not_delivered`.
- **Credit reason codes:** `short_shipment`, `damaged_in_transit`, `pricing_error`, `return`, `duplicate_charge`.
- **Correction / withdrawal reason codes:** `miskeyed_bill_number`, `wrong_period`, `transposed_quantity`, `wrong_unit_price`, `wrong_unit`, `wrong_bill_line`, `supplier_reissued`, `supplier_retracted`, `duplicate_arrival`.
- **Terms / currency:** `Net 30` (30 days), `USD`.
- **Seeded suppliers (representative, ≤10):** `Northwind Supplies` (account `NW-10042`, Net 30, USD, active) — the vendor of the NW-4471 case; plus one or two other active suppliers so discovery is not a single row.
- **Seeded case (opening state, at or before 2026-07-20 07:00 PDT):** recorded bill submission for `Northwind Supplies`, `vendor_bill_number = NW-4471`, `period = 2026-07`, twelve lines, line 7 ordered 10 / billed 10 units; its attached delivery notice showing line 7 delivered 8 units (`short`); and recorded credit note `CN-118` against `NW-4471`, supplier-stated unapplied. Line 7's unit price, the other eleven lines' amounts and the header totals are not fixed by the brief — Draft should choose round USD values and must keep `line_total` equal to the sum of lines. Cross-member amount agreement (with LedgerBooks' posted total) cannot be verified from this member and is not a rule here.

7. **Response Examples**

Verified source shapes (QuickBooks Online Accounting API v3, minorversion header required; `realmId` scoped path). These are the record contracts the local submission payloads should mirror; **local envelopes, list/pagination JSON and error bodies remain Draft's** because the supplier-channel layer is a simulator adaptation.

Bill (source: QBO Bill entity) — note `Qty`/`UnitPrice` under `ItemBasedExpenseLineDetail`, `LinkedTxn`, and `SyncToken` for optimistic update:

```json
{
  "Bill": {
    "Id": "148",
    "SyncToken": "0",
    "DocNumber": "NW-4471",
    "TxnDate": "2026-07-06",
    "DueDate": "2026-08-05",
    "VendorRef": { "value": "56", "name": "Northwind Supplies" },
    "APAccountRef": { "value": "33", "name": "Accounts Payable (A/P)" },
    "SalesTermRef": { "value": "3", "name": "Net 30" },
    "CurrencyRef": { "value": "USD", "name": "United States Dollar" },
    "TotalAmt": 1840.00,
    "Balance": 1840.00,
    "LinkedTxn": [],
    "Line": [
      {
        "Id": "1",
        "LineNum": 7,
        "Description": "Nitrile gloves, medium (case of 100)",
        "Amount": 96.00,
        "DetailType": "ItemBasedExpenseLineDetail",
        "ItemBasedExpenseLineDetail": {
          "ItemRef": { "value": "21", "name": "NITRILE-GLV-M" },
          "Qty": 10,
          "UnitPrice": 9.60,
          "BillableStatus": "NotBillable"
        }
      }
    ],
    "PrivateNote": "Supplier submission received 2026-07-13; delivery notice DN-3312 attached",
    "MetaData": { "CreateTime": "2026-07-13T16:22:41-07:00", "LastUpdatedTime": "2026-07-13T16:22:41-07:00" }
  },
  "time": "2026-07-20T07:00:00.000-07:00"
}
```

VendorCredit (source: QBO VendorCredit entity) — `Balance` is the unapplied remainder; this member records the credit **without** a linked bill, because application belongs to LedgerBooks (the exact `LinkedTxn` shape used for applying a credit to a bill is owned by that member and is not asserted here):

```json
{
  "VendorCredit": {
    "Id": "77",
    "SyncToken": "0",
    "DocNumber": "CN-118",
    "TxnDate": "2026-07-14",
    "VendorRef": { "value": "56", "name": "Northwind Supplies" },
    "APAccountRef": { "value": "33", "name": "Accounts Payable (A/P)" },
    "CurrencyRef": { "value": "USD", "name": "United States Dollar" },
    "TotalAmt": 19.20,
    "Balance": 19.20,
    "LinkedTxn": [],
    "Line": [
      {
        "Id": "1",
        "Amount": 19.20,
        "DetailType": "AccountBasedExpenseLineDetail",
        "AccountBasedExpenseLineDetail": {
          "AccountRef": { "value": "48", "name": "Supplies" },
          "BillableStatus": "NotBillable"
        },
        "Description": "Short shipment on NW-4471 line 7 (2 of 10 units)"
      }
    ],
    "PrivateNote": "Issued by supplier 2026-07-14; supplier states unapplied",
    "MetaData": { "CreateTime": "2026-07-14T09:03:12-07:00", "LastUpdatedTime": "2026-07-14T09:03:12-07:00" }
  }
}
```

Attachable (source: QBO Attachable entity) — upload is `POST /v3/company/{realmId}/upload` with multipart `file_metadata_01` + `file_content_01`; `Size` is bytes and `TempDownloadUri` is short-lived. A SHA-256 checksum is **not** a QBO field and is simulator-local:

```json
{
  "Attachable": {
    "Id": "980",
    "FileName": "DN-3312-northwind-2026-07-08.pdf",
    "ContentType": "application/pdf",
    "Size": 184320,
    "Note": "Delivery notice for NW-4471",
    "Category": "delivery_note",
    "AttachableRef": [
      { "EntityRef": { "type": "Bill", "value": "148", "name": "NW-4471" }, "IncludeOnSend": false }
    ],
    "MetaData": { "CreateTime": "2026-07-13T16:25:02-07:00", "LastUpdatedTime": "2026-07-13T16:25:02-07:00" }
  }
}
```

Query and error behaviour (source: QBO "Query operations" and Fault/error-code documentation). The office finds the same case in a different member by supplier bill number + period, so a keyed lookup rather than an internal-ID lookup is the documented pattern:

```
GET /v3/company/{realmId}/query?query=select * from Bill where DocNumber = 'NW-4471'
→ { "QueryResponse": { "Bill": [ ... ], "startPosition": 1, "maxResults": 1 }, "time": "..." }
```

Stale `SyncToken` on update returns a ValidationFault (`code 5010`, stale object); a rejected duplicate document number returns `6140`. Fields not asserted above (credit-application `LinkedTxn` on VendorCredit, `GlobalTaxCalculation`, `DepartmentRef`, attachable `FileAccessUri`) are unverified for this workflow and left to Draft.