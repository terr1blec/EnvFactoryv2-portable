1. **Direction**
**PayRun** — the settlement queue of the Riverton, Oregon accounts office: a payment clerk records the approval the accounts supervisor issued, schedules the approved amount onto a Monday/Thursday payment run against the vendor's bank details on file, releases it to produce a payment reference and remittance, and holds any item whose approval was reopened or superseded. It fills the gap between sign-off and the book of record: ApprovalDesk approves an amount, LedgerBooks must later allocate real money against the bill, and no member currently issues the settlement itself.

2. **Overview**
One signed-in operator — the payment clerk — works a queue of *approved payables*, not bills. The two connected workflows are (a) the happy path: read a standing approval from ApprovalDesk by vendor bill number `NW-4471` and period `2026-07`, record those facts, schedule the approved amount on the next run (Monday 2026‑07‑20 is itself a run day at the 07:00 PDT opening instant), release it, and hand the resulting payment reference, settled amount, settlement date, approval ID, currency and remittance note to the ledger accountant for allocation; and (b) the interruption path: the supervisor reopens the reconciliation because credit `CN-124` arrived after approval, the clerk records the changed standing, PayRun holds the scheduled item, and the case cannot be released until a new approval is recorded and rescheduled.

Verified source basis: **Intuit QuickBooks Online Accounting API v3**, `BillPayment` entity plus the `Batch`, `Void` and `Fault` references (Intuit developer documentation; this run has no web access, so the contract below is stated from knowledge of that public reference and uncertain points are flagged). LedgerBooks in this ecosystem already models the same product's `Bill`/`VendorCredit`/`BillPayment`/`JournalEntry` records with `SyncToken`, `doc_number` and `query` paging, so a BillPayment-shaped settlement is the contract the book of record can actually consume. Adaptations are labelled: QuickBooks Bill Payment supports only `PayType` Check or CreditCard and exposes no vendor bank routing/account fields and no remittance-advice document, so payee bank details, ACH/wire method, run-date scheduling ahead of `TxnDate`, and the remittance statement are simulator-local.

Scope exclusions (once): PayRun does not approve or reopen a reconciliation (ApprovalDesk), does not post bills, apply credits or allocate payments (LedgerBooks), does not match receipts (ReceiptDrawer), and does not touch the workbook. It never pays the original bill total, only an approved amount.

3. **Entities**

**ApprovedPayable** — PayRun's recorded copy of one standing approval read from ApprovalDesk, keyed by the shared business key `vendor_bill_number` + `period` (calendar month, e.g. `2026-07`). Carried fields (all typed as read from the source, not recomputed): `approval_id` (string, the cross-member handle), `vendor_bill_number`, `period`, `reconciliation_version` (string — the approval covers exactly one version, so a later version requires a new approval), `approved_amount` (decimal, 2 dp, USD), `currency` (`"USD"` only in this office), `due_date` (Pacific calendar date; supplier terms Net 30), `vendor_name`, optional `applied_credit_reference` and `credit_journal_reference` (text copies the remittance cites), `source_read_at` (when the clerk read it). Ownership: ApprovalDesk owns the decision and its standing; PayRun owns only what it recorded and when. Standing recorded locally is one of `standing`, `reopened`, `superseded`, `withdrawn` — recorded, never inferred.

**SettlementItem** — the queue unit the clerk works: exactly one *unreleased* item per `vendor_bill_number` + `period`, holding the current `ApprovedPayable`, the `settlement_reference` (local, opaque), `sync_token` (QuickBooks-style optimistic-concurrency token, incremented on every update — the `SyncToken` pattern used by the QBO entities), lifecycle `status`, `scheduled_run_date`, `past_due` flag, active `hold` (reason code, note, held_at/by), `cancelled_at`/`cancel_reason_code`, `superseded_approval_id` when a newer approval replaced the one it carried, and `payment_reference` once released. Released items are retained as immutable history and a later approval for the same bill opens a *new* item.

**SettledPayment** — the BillPayment-shaped record issued at release, and the exact facts the ledger accountant consumes: `payment_reference` (also the QuickBooks `DocNumber`; for `PayType: "Check"` this is the check number), `txn_date` (= the run date, Pacific), `pay_type`, `bank_account` {reference, name, last4} (mapped by the ledger accountant to its own `bank_account_id`), `total_amount` (USD, 2 dp, must equal the approved amount), `currency`, `vendor_payee` {reference, name}, `line[]` with `Amount` and `LinkedTxn[{TxnId, TxnType: "Bill"}]` where `TxnId` is the vendor bill number as the desk's reference (PayRun holds no ledger bill ID), `approval_id`, `reconciliation_version`, `remittance_note`, `check_print_status`, `sync_token`, and `MetaData` {CreateTime, LastUpdatedTime}. Reversal of a released payment is **not** performed here (see State & Rules).

**PaymentRun** — one scheduled disbursement day: `run_date` (Pacific), `status` (`open`, `locked` after cut-off, `closed`), `cut_off_local` (15:00 PDT, simulator choice), and the derived list of items scheduled on it with count and total in USD. Runs fall only on Mondays and Thursdays.

**PayeeBankDetail** — vendor remit-to record on file, required before any release: `payee_reference`, `vendor_name`, `supplier_account_number`, `payment_method` (`ACH`, `Check`, `Wire` — local adaptation), `bank_name`, `account_last4`, `routing_last4`, `remittance_email`, `status` (`active`, `on_hold`), `verified_at`. **Documented limitation:** the QBO `Vendor` entity exposes `AcctNum`, `TermRef`, `CurrencyRef`, `PrimaryEmailAddr`, `Balance`, `Active` but not bank routing/account numbers, and the Accounting API's BillPayment carries no remittance-advice document; both are simulator-local records, not vendor API fields.

**PaymentEvent** — append-only audit row: `event_id`, `settlement_reference` or `payment_reference`, `vendor_bill_number`, `period`, `event_type`, `occurred_at` (UTC) and `occurred_at_local` (America/Los_Angeles), `actor`, `reason_code`, `changed_fields` before/after, `note`.

4. **Tools**
Source operation anchors (QBO v3): create `POST /v3/company/{realmId}/billpayment`; read `GET /billpayment/{id}`; update = POST the full entity with current `Id` + `SyncToken` (sparse updates are limited to a few fields — treat as uncertain); query `SELECT * FROM BillPayment WHERE ...` with `startposition`/`maxresults`; delete `POST /billpayment?operation=delete` with `Id` + `SyncToken`; multi-operation runs `POST /batch` (`BatchItemRequest`/`BatchItemResponse`, up to 30 operations, per-item `Fault`). Documented `BillPayment` inputs used: `VendorRef` (required), `APAccountRef` (required), `TotalAmt`, `PayType`, `CheckPayment{BankAccountRef, PrintStatus}` or `CreditCardPayment{CCAccountRef}`, `Line[]` each with `LinkedTxn` of type `Bill`, `TxnDate`, `DocNumber`, `CurrencyRef`, `PrivateNote`, `LinkedTxn` (read-only rollup). Documented constraints relied on: `TotalAmt` must equal the sum of `Line` amounts; `LinkedTxn` and non-`LinkedTxn` lines cannot be mixed in one payment; a payment whose `TotalAmt` exceeds linked bill amounts leaves an unapplied vendor prepayment (documented behaviour, *not* used by this desk — it pays only approved amounts, and any unapplied payment would be an error, not a feature).

Capabilities this member needs (local names and signatures are Draft's; inputs/outputs below are the required information):
- **Catalog and clock read** — the closed vocabularies this desk accepts (statuses, hold/cancel reason codes, pay types, check print statuses, bank accounts on file, run weekdays and cut-off) plus the Pacific rendering of a UTC instant, so the clerk can form input and confirm today is a run day. Mirrors the `get_reference_data` pattern used by sibling members.
- **Payable discovery** — find items by `vendor_bill_number`, `period`, status, vendor name, approval ID, run date or due-date window, with paging (`startposition`/`maxresults` semantics).
- **Item readback** — by `settlement_reference`, by `vendor_bill_number` + `period`, or by `payment_reference`: carried approval facts, schedule, active hold, released payment with remittance, and the current `sync_token`. This is the "settled item and its remittance" view the workflow's completion check reads.
- **Run readback** — one run date's queue (items, count, USD total, status) and a list of runs, so the clerk can see what is on today's Monday/Thursday run and what is held.
- **Record approval** (write) — registers the ApprovalDesk facts against `vendor_bill_number` + `period`, creating the awaiting-schedule item. Preconditions/refusals: `approval_id` and `reconciliation_version` required; `approved_amount` > 0; `currency` must be `USD`; refuses a second *active* approval for a key that already has an unreleased item unless it is flagged as a replacement for the standing approval (which supersedes the carried one and requires rescheduling).
- **Record approval standing** (write) — records that the supervisor reopened or superseded the approval, or withdrew it, with evidence reference and note. Effect: any unreleased item carrying that `approval_id` becomes `held` with reason `reconciliation_reopened`/`approval_superseded`; an already-released payment is left untouched and stays readable, but a *new* approval is needed before anything else settles.
- **Schedule settlement** (write) — places the item on a run date for the full approved amount. Refusals: run date is not a Monday or Thursday in America/Los_Angeles; run date earlier than the current Pacific date; item held, cancelled or already released; approval standing not `standing`; payee bank details missing or `on_hold` (hold reason `bank_details_missing`). Flags `past_due` when the run date falls after `due_date` (flag, not refusal — simulator choice).
- **Reschedule settlement** (write) — moves an unreleased scheduled item to another valid run date.
- **Correct settlement** (write) — repairs a mis-keyed `vendor_bill_number`/`period`, a mis-transcribed `approved_amount`/`due_date`, or the payee, **before release only**, requiring the current `sync_token`; prior values stay in the event trail. Release-time mismatches (amount ≠ approval, wrong key) are refused rather than silently corrected.
- **Hold / release hold** (writes) — holds a scheduled item for a local reason (vendor hold, bank details missing, duplicate suspected, amount discrepancy) independent of approval standing, and releases the hold once the evidence is resolved; release of the hold is refused while the recorded approval standing is not `standing`.
- **Release one settlement** (write) — the money-adjacent write: re-verifies the item's recorded approval standing, the approved amount/currency, the run date and cut-off, and the payee bank details, then issues the `SettledPayment` with `TxnDate` = run date, an assigned `DocNumber`/payment reference, `Line` linking the bill reference for exactly the approved amount, `PrivateNote`/`remittance_note` naming bill number, period, reconciliation version, approval ID and any applied credit reference. Refusals: held item, superseded/reopened approval, amount mismatch, duplicate release for the same `approval_id`, run date in the past or past cut-off, missing bank details. Never uses the original bill total.
- **Release a payment run** (write) — releases every eligible item scheduled on a run date as one run and returns a per-item result list (succeeded payment reference, or the fault plus the hold reason applied), mirroring the QBO `Batch` request/response and per-item `Fault`. Ineligible items are held, not silently skipped.
- **Cancel settlement** (write) — cancels a scheduled, unreleased item with a reason code (scheduled in error, wrong key, approval withdrawn, duplicate); history is retained and a later approval can open a new item. Reversal of money already released is out of scope: the ledger accountant voids the allocation in LedgerBooks.
- **Payee bank details** (write + read) — create/update the vendor remit-to record and read it back before scheduling, so "to the vendor's bank details on file" is an inspectable precondition.
- **Event trail** — append-only reads for one item, payment or vendor bill number.

5. **State & Rules**
- **Business key, not internal IDs.** The clerk identifies the same case across members by `vendor_bill_number` + `period` (`NW-4471`, `2026-07`). Local `settlement_reference`, `sync_token` and payment `Id` are private and never presented as shared handles. `TxnId` on the issued `Line` carries the vendor bill number as the desk's reference; the ledger accountant performs its own mapping to its bill `id`.
- **Approval is the sole authority to pay.** A settlement may only be scheduled and released for an `approval_id` the clerk recorded from ApprovalDesk, and only for `approved_amount` — never the original bill total, never an inferred amount. The approval covers exactly one `reconciliation_version`; a new version needs a new approval, and a payment already released against an old version is not retroactively changed (source rule from ApprovalDesk's contract, enforced here at release).
- **Supersession/reopen blocks settlement, not history.** Recording a `reopened`/`superseded`/`withdrawn` standing holds unreleased items immediately; release then refuses until a new `approval_id` is recorded and the item rescheduled. Because no live external call is allowed, release checks the standing *recorded on the item*, and the event trail shows when that standing was recorded — an explicit simulation adaptation, not a QuickBooks behaviour.
- **One settlement per approval, one unreleased item per key.** A duplicate release for the same `approval_id` is refused (duplicate-payment protection); a second active approval for a key that already has an unreleased item must be declared a replacement, which supersedes the carried approval.
- **Run calendar and time.** Runs occur only on Mondays and Thursdays, America/Los_Angeles; from the opening instant (2026‑07‑20T14:00Z = 07:00 PDT, Monday) the near run dates are 2026‑07‑20, 2026‑07‑23, 2026‑07‑27, 2026‑07‑30. Release for a run date is refused after the 15:00 PDT cut-off (simulator choice) and for any run date earlier than the current Pacific date. `TxnDate`, `due_date` and run dates are Pacific calendar dates; audit timestamps are stored UTC and rendered Pacific. All amounts USD, 2 dp; `TotalAmt` must equal the sum of linked `Line` amounts.
- **Correction and terminal paths.** Mis-keyed bill number/period, mis-transcribed amount or due date, and wrong payee are correctable while unreleased, with the current `sync_token`; a stale token is refused with a `Stale Object Error` (QBO code `5010`) so a correction cannot silently overwrite a concurrent change. Unscheduled or scheduled-but-unreleased items are drafts: nothing exists in LedgerBooks until release. Cancel is the terminal path before release. A released payment's reversal belongs to LedgerBooks (`void_bill_payment`) and PayRun refuses post-release key or amount corrections — documented source intent: QuickBooks void/delete exist for `BillPayment` (Intuit's Void reference lists BillPayment among voidable transactions), but this desk does not own the reversal.
- **Retention.** Released items and their remittances stay readable across periods (June and July 2026 runs) and are never rewritten; holds, cancellations and supersessions stay inspectable beside the payment they affected.
- **Unknowns to leave to Draft:** local status names and ID formats, whether the run queue is materialised as a record or derived, cut-off handling, and the exact remittance wording.

6. **Reference Data**
Static/closed catalogs (workflow need in brackets):
- **PayType** — `Check`, `CreditCard` (QuickBooks closed enumeration; this office uses `Check` for ACH/paper disbursement as an adaptation) [forming a release].
- **PrintStatus** — `NotSet`, `NeedToPrint`, `PrintComplete` (QuickBooks closed enumeration) [check payments on a run].
- **Hold reason codes** (local) — `approval_superseded`, `reconciliation_reopened`, `bank_details_missing`, `vendor_payment_hold`, `amount_discrepancy`, `duplicate_suspected`.
- **Cancel reason codes** (local) — `scheduled_in_error`, `wrong_vendor_bill_number`, `wrong_period`, `approval_withdrawn`, `duplicate_settlement`.
- **Run calendar** — weekdays `Monday`, `Thursday`; cut-off `15:00` America/Los_Angeles; representative run dates `2026-07-20`, `2026-07-23`, `2026-07-27`, `2026-07-30`.
- **Bank accounts on file** — e.g. `1010 Operating Checking ••4417`, `1020 AP Disbursement ••8890` (local references the ledger accountant maps to its own account IDs).
- **Periods** — calendar months `2026-06`, `2026-07` (July 2026 fiscal close ends 2026-07-31).
- **Payees with bank details on file** — e.g. `Northwind Supplies` (ACH, on file), plus two other active suppliers used only by earlier-run history.
Mutable peer-owned records: the standing approval (`approval_id`, amount, currency, due date, version) arrives only through `record_approval`/standing tools from what the clerk reads in ApprovalDesk; it is not a static lookup and PayRun does not own it. Seed examples are not an eligibility catalog: any new `approval_id` the supervisor issues must be recordable.

7. **Response Examples**
Documented source shapes (Intuit QuickBooks Online Accounting API v3; values illustrative, keys/enums per the reference). Local list/pagination/error envelopes beyond these are Draft's.

`GET /v3/company/{realmId}/billpayment/{id}` — the settlement readback LedgerBooks consumes:
```json
{
  "BillPayment": {
    "Id": "147",
    "SyncToken": "0",
    "DocNumber": "1042",
    "TxnDate": "2026-07-20",
    "PayType": "Check",
    "CheckPayment": {
      "BankAccountRef": { "value": "35", "name": "Operating Checking" },
      "PrintStatus": "NeedToPrint"
    },
    "VendorRef": { "value": "56", "name": "Northwind Supplies" },
    "APAccountRef": { "value": "33", "name": "Accounts Payable (A/P)" },
    "TotalAmt": 1840.55,
    "CurrencyRef": { "value": "USD", "name": "United States Dollar" },
    "PrivateNote": "NW-4471 period 2026-07 v3 approval APR-0007; credit CN-118 applied in ledger",
    "Line": [
      { "Amount": 1840.55, "LinkedTxn": [ { "TxnId": "NW-4471", "TxnType": "Bill" } ] }
    ],
    "MetaData": {
      "CreateTime": "2026-07-20T07:12:41-07:00",
      "LastUpdatedTime": "2026-07-20T07:12:41-07:00"
    },
    "domain": "QBO",
    "sparse": false
  },
  "time": "2026-07-20T07:12:41.000-07:00"
}
```
Query (`SELECT * FROM BillPayment WHERE DocNumber = '1042'`) returns `{"QueryResponse": {"BillPayment": [ ... ], "startPosition": 1, "maxResults": 1, "totalCount": 1}, "time": "..."}`.

`POST /batch` for a run, with one item failing — the per-item result shape a run release should mirror:
```json
{
  "BatchItemRequest": [
    { "bId": "run-1", "operation": "create", "BillPayment": { "VendorRef": {"value": "56"}, "APAccountRef": {"value": "33"}, "TotalAmt": 1840.55, "PayType": "Check", "TxnDate": "2026-07-20", "Line": [ { "Amount": 1840.55, "LinkedTxn": [ { "TxnId": "NW-4471", "TxnType": "Bill" } ] } ] } },
    { "bId": "run-2", "operation": "create", "BillPayment": { "VendorRef": {"value": "61"}, "APAccountRef": {"value": "33"}, "TotalAmt": 900.00, "PayType": "Check", "TxnDate": "2026-07-20", "Line": [ { "Amount": 640.00, "LinkedTxn": [ { "TxnId": "AC-2205", "TxnType": "Bill" } ] } ] } }
  ]
}
```
```json
{
  "BatchItemResponse": [
    { "bId": "run-1", "BillPayment": { "Id": "147", "DocNumber": "1042", "SyncToken": "0" } },
    { "bId": "run-2", "Fault": { "Error": [ { "Message": "A business validation error has occurred while processing your request", "Detail": "Business Validation Error: The total amount of the bill payment must equal the sum of the linked bill amounts.", "code": "6000", "element": "" } ], "type": "ValidationFault" } }
  ],
  "time": "2026-07-20T07:15:02.000-07:00"
}
```

Single-operation error envelope (documented `Fault`), used for refusals such as a stale token or a duplicate document number:
```json
{
  "Fault": {
    "Error": [ { "Message": "Stale Object Error", "Detail": "Stale Object Error : You and xyz@example.com were working on this at the same time. You deleted it while the other person was editing.", "code": "5010", "element": "" } ],
    "type": "ValidationFault"
  },
  "time": "2026-07-20T07:20:11.000-07:00",
  "status": "400"
}
```
Documented codes relied on: `5010` stale object (SyncToken mismatch), `6240` duplicate name, `6140` duplicate document number, `610` object not found, `6000` generic business validation. Delete/void responses are minimal (`{"BillPayment": {"status": "Deleted", "domain": "QBO", "Id": "147"}}`); PayRun uses cancellation for unreleased items instead and leaves void/delete of issued payments to LedgerBooks.

**Unverified / marked gaps for Draft:** the exact sparse-update field set for `BillPayment`; whether a BillPayment may link a `VendorCredit` alongside a `Bill` (this desk never does — credits are applied in LedgerBooks, and the credit reference is carried only in text); and all simulator-local record shapes (settlement item, payment run, payee bank detail, remittance, pagination and error envelopes for the local tools).