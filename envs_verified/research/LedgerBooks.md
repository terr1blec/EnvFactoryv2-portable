## 1. Direction

**LedgerBooks** — the internal double-entry book of record for the AccountsOffice July 2026 close: the ledger accountant posts vendor bills keyed by vendor bill number and period, records and applies credit notes, allocates settled payments, and keeps journal lines across the June/July periods. It fills the gap between the supplier's submission (VendorPortal) and the reconciliation/payment members by owning the postings that make an "open balance" a real, auditable number.

## 2. Overview

The operator is the ledger accountant at the Riverton, Oregon accounts office. Two connected workflows run through this member: (a) **post-and-adjust** — the posted supplier bill NW-4471 (twelve lines, 10 ordered / 8 received on line 7) is found by bill number and July period, credit CN-118 is recorded and applied so the bill's open balance drops, and the resulting balance plus the credit's journal reference are read back for the workbook; (b) **settle-and-allocate** — a settled payment from the payment run (payment reference, amount, currency, date) is allocated against the same bill so the open balance reaches zero, with the credit and payment both visible as linked transactions and journal lines.

Source basis: **Intuit QuickBooks Online Accounting API, v3 REST surface** — the `Bill`, `VendorCredit`, `BillPayment`, `JournalEntry`, `Account` and `Vendor` entity references, the `query` endpoint and its query language, and the documented `SyncToken` optimistic-concurrency rule. I rely on knowledge of those public references (no live documentation access this run); every place where I could not confirm exact wire detail is marked as an adaptation or an unknown rather than asserted. Scope is USD-only, single AP control account, no sales tax (`GlobalTaxCalculation = NotApplicable`), no multi-currency, no fixed-asset or payroll postings; the member does not approve, reopen, reconcile, or move money — those are ApprovalDesk, Workbook and PayRun.

## 3. Entities

All internal identifiers are local to LedgerBooks. The operator's business key is the supplier's **vendor bill number** (`DocNumber`) plus the **accounting period**; QBO does not enforce uniqueness on `DocNumber`, so the same number may legitimately appear more than once and the period/vendor disambiguates (simulator relies on the shared fact that bill numbers are the cross-member key, not an internal ID).

**Bill** (posted supplier bill) — QBO `Bill` entity. Read-only: `Id`, `SyncToken`, `TotalAmt`, `Balance`, `MetaData{CreateTime, LastUpdatedTime}` (dateTime with the company's UTC-7 offset). Writable: `DocNumber` (supplier's bill number, e.g. `NW-4471`), `TxnDate` (date `YYYY-MM-DD`; its calendar month *is* the period), `DueDate` (date; Net 30 from `TxnDate` if omitted), `VendorRef{value,name}`, `APAccountRef{value,name}`, `SalesTermRef{value}`, `CurrencyRef{value:"USD", name}`, `ExchangeRate` (1 for USD), `PrivateNote` (free text ≤4000), `GlobalTaxCalculation`, and `Line[]`. `TotalAmt` is derived from the lines and is not an accepted input; `Balance` = `TotalAmt` less applied credits and allocated payments. `LinkedTxn[{TxnId, TxnType, TxnLineId}]` shows the bill payments and credit applications attached to the bill (documented for `Bill`). Each line carries `Id` (required when updating an existing line), `LineNum`, `Description`, `Amount` (line total, USD, 2 dp), `DetailType` ∈ {`ItemBasedExpenseLineDetail`, `AccountBasedExpenseLineDetail`}; item-based detail carries `ItemRef`, `Qty` (decimal), `UnitPrice` (decimal), `BillableStatus`; account-based detail carries `AccountRef` and `BillableStatus`.

**VendorCredit** (supplier credit note) — QBO `VendorCredit` entity. `DocNumber` is the supplier's credit number (`CN-118`); `TxnDate`, `VendorRef`, `APAccountRef`, `CurrencyRef`, `PrivateNote`, `Line[]` (same detail types as a bill), read-only `Id`, `SyncToken`, `TotalAmt`, `Balance`, `MetaData`. **`Balance` is the unapplied remainder of the credit** — the field that makes "issued but not yet applied" observable. `LinkedTxn` records the application to a bill.

**BillPayment** (allocation of money to a bill) — QBO `BillPayment` entity. `TotalAmt` (must equal the sum of `Line[].Amount`), `PayType` ∈ {`Check`, `CreditCard`}, `CheckPayment{BankAccountRef, PrintStatus}` (PrintStatus ∈ {`NotSet`, `NeedToPrint`, `PrintComplete`}), `CreditCardPayment{CCAccountRef}`, `VendorRef`, `APAccountRef`, `DocNumber` (payment reference), `TxnDate`, `CurrencyRef`, `PrivateNote`, and `Line[]{Amount, LinkedTxn[{TxnId, TxnType:"Bill", TxnLineId:"0"}]}`. Read-only `Id`, `SyncToken`, `MetaData`. A payment smaller than the bill's balance leaves the bill open (partial payment); an allocation may not exceed the bill's `Balance`.

**JournalEntry** (manual/adjusting postings and the ledger-side record of an application) — QBO `JournalEntry` entity. `DocNumber`, `TxnDate`, `Adjustment` (boolean, default `false`), `CurrencyRef`, `ExchangeRate`, `PrivateNote`, read-only `Id`, `SyncToken`, `MetaData`, and `Line[]{Id, Description, Amount (positive), DetailType:"JournalEntryLineDetail", JournalEntryLineDetail{PostingType ∈ {Debit, Credit}, AccountRef, Entity{Type:"Vendor", EntityRef}, ClassRef, DepartmentRef, TaxCodeRef}}`. Direction is carried by `PostingType`, not by sign; debits must equal credits (QBO rejects an unbalanced entry).

**Account** — QBO `Account` entity: `Id`, `Name`, `FullyQualifiedName`, `AccountType` (closed vocabulary including `Accounts Payable`, `Bank`, `Expense`, `Cost of Goods Sold`, `Other Current Liability`), `AccountSubType`, `Classification`, `CurrentBalance` (read-only, as of a date), `Active`, `AcctNum`, `SyncToken`.

**Vendor** — QBO `Vendor` entity: `Id`, `DisplayName` (unique per company), `CompanyName`, `PrimaryEmailAddr`, `PrimaryPhone`, `BillAddr`, `TermRef`, `CurrencyRef`, `AcctNum`, read-only `Balance` (total open AP for that vendor), `Active`, `SyncToken`. Vendor **bank details are not here** — they belong to PayRun.

**Journal-line view (local adaptation)** — the operator needs journal lines *across periods* and *across sources*. QBO exposes general-ledger lines through reporting/`Journals` surfaces, not as a `JournalEntry` record per bill or payment, so LedgerBooks maintains a read view of journal lines tagged with `source_type` ∈ {Bill, VendorCredit, BillPayment, JournalEntry}, `source_reference` (doc number), `period` (calendar month), `account`, `debit`/`credit` and `journal_reference`. This view is a simulator construct; the postings it shows correspond to the real QBO transactions above, and a credit application's `journal_reference` is likewise local (QBO does not return a journal-entry id from a credit application).

## 4. Tools

Source operations are named where documented; local names/signatures are Draft's.

**Discovery and readback**
- **Search bills** — QBO `query` on `Bill`: `select * from Bill where DocNumber = 'NW-4471'` (also `TxnDate >= '2026-07-01' and TxnDate <= '2026-07-31'`, `VendorRef = '56'`). Returns `QueryResponse` with `startPosition`, `maxResults` (default 100, max 1000), `totalCount`. Because duplicates are allowed, the tool must return all matches and let the operator pick by vendor and period.
- **Get bill** — QBO `GET /v3/company/{realmId}/bill/{id}`: lines, `TotalAmt`, `Balance`, `LinkedTxn`, `PrivateNote`, `SyncToken`. This is the post-credit / post-payment readback that Workbook consumes.
- **Get credit** — `GET /vendorcredit/{id}` or query by `DocNumber`: `TotalAmt`, **`Balance`** (unapplied), `TxnDate`, `LinkedTxn`.
- **List vendors** / **list accounts** — `query` on `Vendor` and `Account`; accounts expose `CurrentBalance` as of a date, needed for the AP control and expense mapping.
- **List journal lines** — date-range/period, account, source reference and vendor filters over the journal-line view (adaptation described above). This is how the accountant reads "the journal lines" and "across periods".

**Writes**
- **Post vendor bill** — QBO `POST /bill`. Inputs: vendor bill number, `TxnDate`, vendor, term, `APAccountRef`, lines (account, description, qty, unit price, amount), private note. Effects: creates the bill with `TotalAmt` = line sum and `Balance` = `TotalAmt`; posts the underlying expense/AP journal lines. Refusals: unknown vendor or account; non-positive or unbalanced line set; `TotalAmt` supplied as input; a second post of the same vendor bill number + vendor + period (local duplicate guard — stricter than QBO, which permits duplicates).
- **Update vendor bill** — QBO sparse update `POST /bill` with `Id` + current `SyncToken`. Allowed corrections: `DocNumber` (mistaken bill number), `TxnDate` (which moves the bill between calendar-month periods), `DueDate`, `PrivateNote`, line description/amount with line `Id`. Refusals: missing/stale `SyncToken` (fault code `5010`, "Stale Object Error"); vendor change on a bill that already has applied credits or payments; reducing `TotalAmt` below the amount already applied.
- **Void vendor bill** — QBO `POST /bill?operation=void` with `Id` + `SyncToken`. Effect: the record survives, is marked void, and carries no open balance; it cannot then be paid or credited. Refusal when any credit or payment is linked (those must be unapplied first). *Confidence note: void is the documented QBO operation pattern for transactions and is supported for bills; Draft should treat "no linked applications" as the operative precondition.*
- **Record vendor credit** — QBO `POST /vendorcredit`. Inputs: credit `DocNumber` (e.g. `CN-118`), `TxnDate`, vendor, `APAccountRef`, credit lines (the credited quantity/amount and the expense account to relieve), private note naming the bill it relates to. Effect: `TotalAmt` and `Balance` set to the credit value (unapplied). Refusals: credit for a vendor with no matching bill; credit dated before the bill.
- **Apply vendor credit** — source semantics: a vendor credit is applied to a bill through a linked bill payment; both the credit's `Balance` and the bill's `Balance` drop, and the link is recorded on `LinkedTxn`. Local operation (adaptation): takes bill number + period and credit number; refuses a credit whose `Balance` is zero, a credit and bill with different vendors, a voided bill, and an amount exceeding the bill's open balance (the excess stays as unapplied credit). Effect: `applied_amount`, remaining bill `Balance`, remaining credit `Balance`, and the **`journal_reference`** of the application's journal (Debit AP control / Credit expense, `Entity` = vendor, note naming the credit and the short shipment). One economic event, one posting — the journal entry *is* the application, not an additional one. *Unknown to flag for Draft: the exact JSON QBO uses to link a credit into a bill payment could not be verified this run; the balance/link semantics are documented, the wire construction is not.*
- **Unapply vendor credit** — recovery path for a credit applied to the wrong bill: reverses the application journal and restores both balances; refused if the bill has since been settled in full (the credit must then remain an unapplied balance on the vendor).
- **Record bill payment (partial)** — QBO `POST /billpayment` with `PayType`, bank account, `TotalAmt` ≤ bill `Balance`, `TxnDate`, `DocNumber`, line linked to the bill. Effect: partial payment reduces `Balance`; the bill stays open. Refusals: amount above the open balance; zero/negative amount; voided bill.
- **Allocate settled payment** (PayRun handoff) — records the payment run's settled amount as a bill payment against the identified bill: inputs vendor bill number + period, payment reference, settled amount, currency (`USD`), settlement date, and the approval ID as a *text* reference only (no foreign key; the approval itself is PayRun's to verify). Refusals: duplicate payment reference (idempotency), amount above the bill's open balance, currency other than USD, voided or already-settled bill.
- **Void bill payment** — QBO `DELETE /billpayment?operation=delete` with `Id` + `SyncToken` (or the void equivalent): restores the bill's balance so a misallocated payment can be re-allocated to the right bill.
- **Post journal entry** — QBO `POST /journalentry`: balanced debit/credit lines with `PostingType`, `AccountRef`, `Entity` (vendor) where relevant, `TxnDate`, `DocNumber`, `Adjustment`, `PrivateNote`. Refusals: debits ≠ credits; non-positive `Amount`; inactive or bank account used in a way the chart of accounts forbids; date inside a closed period if a closing date is set.
- **Reverse journal entry** — creates a mirror entry with `PostingType` swapped and a note referencing the original `DocNumber`; refused for an entry that is the basis of an active credit application (unapply the credit first). Posted entries are not edited; corrections are reversal + repost (local policy consistent with audit practice — QBO itself permits a sparse update of a journal entry, which this member does not expose).

## 5. State & Rules

**Bill lifecycle.** Posted (open, `Balance = TotalAmt`) → partly relieved (credits and/or partial payments reduce `Balance`) → settled (`Balance = 0`) → or voided (record retained, no balance, unpayable). A bill is posted once from the supplier submission and found thereafter by bill number + period.

**The bill line is the supplier's document.** Line 7's 10 ordered units stay on the bill even though 8 were received; the 2-unit shortfall is relieved by CN-118, never by editing the posted line quantity to 8. Editing billed quantities to match receipts destroys the audit trail and would make the credit unexplainable. (Business rule, consistent with the shared workflow; amounts are Draft's to choose.)

**Credit application order and limits.** A credit can only be applied to a bill of the same vendor, only up to the bill's open balance, and only once per credit. Any excess stays as the credit's unapplied `Balance` (QBO's vendor-credit balance behavior). A credit already at `Balance = 0` cannot be applied again. Applying after a full settlement leaves the credit unapplied rather than driving the bill negative — relevant when CN-124 arrives after an approval but before the payment is released.

**Payment allocation.** A payment may not exceed the bill's open balance; `TotalAmt` must equal the sum of its line amounts; the payment reference is unique within LedgerBooks (duplicate submission from a retried payment run is refused, and the existing allocation is returned for inspection). Allocation does not verify the approval — PayRun owns that check — but a settled payment that arrives after the reconciliation was reopened is still recorded; it is PayRun's hold, not a LedgerBooks refusal.

**Concurrency and versioning.** Every update/void/delete must carry `Id` and the current `SyncToken`; a stale token returns fault code `5010` ("Stale Object Error") and the operator must re-read and retry (documented QBO optimistic concurrency). `SyncToken` is internal version metadata and is never part of the cross-member payload; the shared identity remains vendor bill number + period, and the reconciliation version belongs to Workbook.

**Periods.** The period is the calendar month of `TxnDate` (shared fact). Correcting `TxnDate` moves the bill, its journal lines and its balance between June and July; the July block therefore must be re-read after such a correction. June 2026 bills, credits, partial payments and journal lines remain readable after July activity — retention across periods is a read/query requirement, not a separate archive. If the company sets a book-closing date (QBO "Close Books" setting), dated entries on or before it are rejected and the correction must be posted in the open period with a memo; whether Riverton sets 2026-06-30 as the closing date is a Draft fixture choice, not a documented fact here.

**Correction coverage.** (a) Wrong bill number: `DocNumber` is editable, but it is the shared cross-member key — the correction must be noted in `PrivateNote` (prior number) and the divergence is a workflow risk the operator must surface, not silently absorb. (b) Wrong date: edit `TxnDate`; the entry changes period. (c) Wrong vendor: void and repost; a vendor change on a bill with applied links is refused. (d) Credit applied to the wrong bill: unapply (reverses the application journal, restores both balances), then apply to the right bill. (e) Payment allocated to the wrong bill: void the bill payment, then re-allocate with the same or a corrected reference. (f) Duplicate posting: the duplicate guard refuses a second bill with the same number/vendor/period; a duplicate that already exists is voided, not deleted. (g) Unposted drafts do not exist in this member — a bill either posts or is not present; there is no half-posted bill to reconcile.

**Immutability and reversal.** Posted transactions are not rewritten: journal entries are reversed and reposted, bills are corrected by sparse update (fields only) or voided and reposted when the error is structural. Reversing a journal that underpins an active credit application is refused so balances cannot drift apart from their links.

**Caller assertions.** A settlement or credit assertion that contradicts a known posting (e.g., amount above open balance, credit for a different vendor, payment against a voided bill) is refused rather than recorded; the operator's evidence is the posted transaction, not the caller's message.

## 6. Reference Data

Chart of accounts (needed to post bill lines and journal entries; `AccountType` is QBO's closed vocabulary):

| Id | Name | AccountType / SubType | Classification |
|---|---|---|---|
| 33 | Accounts Payable (A/P) | Accounts Payable / `AccountsPayable` | Liability |
| 35 | Checking – Riverton | Bank / `Checking` | Asset |
| 64 | Office Supplies | Expense / `OfficeGeneralAdministrativeExpenses` | Expense |
| 65 | Repairs & Maintenance | Expense | Expense |
| 66 | Freight & Delivery | Expense | Expense |
| 67 | Cost of Goods Sold – Materials | Cost of Goods Sold | Expense |
| 69 | Ask My Accountant | Expense | Expense |

Vendors (posting and search prerequisites): `56` Northwind Supplies; `57` Cascade Paper & Packaging; `58` Willamette Tool Repair; `59` Riverton Freight Co. Each vendor has a `Balance` that is the sum of its open bills.

Terms: `3` "Net 30" (`DueDays` 30) — the shared Net 30 term; due date derived from `TxnDate` (e.g. a 2026-07-06 bill is due 2026-08-05).

Periods: June 2026 (`2026-06-01`–`2026-06-30`) and July 2026 (`2026-07-01`–`2026-07-31`, the open fiscal month). June bills and partial payments exist as prerequisite context so the "across periods" readback and the partial-payment path are reachable; they are fixtures, not a closed catalogue.

Opening records that the shared workflow fixes: bill `NW-4471` posted with twelve lines and a non-zero `Balance`; credit `CN-118` recorded with its full `Balance` unapplied; no bill payment against `NW-4471`. `CN-124` must **not** be seeded — it is created through `record_vendor_credit` when the alternate-outcome delivery notice arrives. No AP aging report or full ledger fixture is required.

## 7. Response Examples

Verified-shape examples from the QBO v3 entity references; all amounts and dates below are **illustrative** except the fixed 10-ordered/8-received quantities, the bill number `NW-4471` and credit number `CN-118`. Refer to the supplied shared wire contract for the cross-member payloads rather than reusing these.

Bill read (`GET /bill/{id}`), abridged to two of twelve lines:

```json
{"Bill": {
  "Id": "145", "SyncToken": "3", "DocNumber": "NW-4471",
  "TxnDate": "2026-07-06", "DueDate": "2026-08-05",
  "VendorRef": {"value": "56", "name": "Northwind Supplies"},
  "APAccountRef": {"value": "33", "name": "Accounts Payable (A/P)"},
  "SalesTermRef": {"value": "3"},
  "CurrencyRef": {"value": "USD", "name": "United States Dollar"},
  "GlobalTaxCalculation": "NotApplicable",
  "TotalAmt": 4820.00, "Balance": 4820.00,
  "PrivateNote": "NW-4471, July 2026 close",
  "Line": [
    {"Id": "1", "LineNum": 1, "Description": "Copy paper, case", "Amount": 420.00,
     "DetailType": "ItemBasedExpenseLineDetail",
     "ItemBasedExpenseLineDetail": {"ItemRef": {"value": "12", "name": "Copy paper"},
       "Qty": 10, "UnitPrice": 42.00, "BillableStatus": "NotBillable"}},
    {"Id": "7", "LineNum": 7, "Description": "Nitrile gloves, box", "Amount": 420.00,
     "DetailType": "ItemBasedExpenseLineDetail",
     "ItemBasedExpenseLineDetail": {"ItemRef": {"value": "18", "name": "Nitrile gloves"},
       "Qty": 10, "UnitPrice": 42.00, "BillableStatus": "NotBillable"}}
  ],
  "LinkedTxn": [],
  "MetaData": {"CreateTime": "2026-07-20T06:41:12-07:00", "LastUpdatedTime": "2026-07-20T06:41:12-07:00"}
}, "time": "2026-07-20T07:00:00.000-07:00"}
```

Vendor credit, unapplied (`Balance` = full credit):

```json
{"VendorCredit": {
  "Id": "212", "SyncToken": "1", "DocNumber": "CN-118", "TxnDate": "2026-07-14",
  "VendorRef": {"value": "56", "name": "Northwind Supplies"},
  "APAccountRef": {"value": "33", "name": "Accounts Payable (A/P)"},
  "CurrencyRef": {"value": "USD", "name": "United States Dollar"},
  "TotalAmt": 84.00, "Balance": 84.00,
  "Line": [{"LineNum": 1, "Description": "Short shipment, 2 of 10 units",
    "Amount": 84.00, "DetailType": "AccountBasedExpenseLineDetail",
    "AccountBasedExpenseLineDetail": {"AccountRef": {"value": "64", "name": "Office Supplies"},
      "BillableStatus": "NotBillable"}}],
  "LinkedTxn": [],
  "MetaData": {"CreateTime": "2026-07-14T09:02:51-07:00", "LastUpdatedTime": "2026-07-14T09:02:51-07:00"}
}}
```

Bill payment allocating the settled amount to the bill:

```json
{"BillPayment": {
  "Id": "389", "SyncToken": "0", "DocNumber": "PR-2026-0723-NW4471",
  "TxnDate": "2026-07-23",
  "VendorRef": {"value": "56", "name": "Northwind Supplies"},
  "APAccountRef": {"value": "33", "name": "Accounts Payable (A/P)"},
  "TotalAmt": 4736.00, "PayType": "Check",
  "CheckPayment": {"BankAccountRef": {"value": "35", "name": "Checking – Riverton"}, "PrintStatus": "NotSet"},
  "CurrencyRef": {"value": "USD", "name": "United States Dollar"},
  "PrivateNote": "Settlement of NW-4471; approval recorded in ApprovalDesk",
  "Line": [{"Amount": 4736.00, "LinkedTxn": [{"TxnId": "145", "TxnType": "Bill", "TxnLineId": "0"}]}],
  "MetaData": {"CreateTime": "2026-07-23T13:10:04-07:00", "LastUpdatedTime": "2026-07-23T13:10:04-07:00"}
}}
```

Journal entry (the credit application posting; local `journal_reference` is derived from `DocNumber`):

```json
{"JournalEntry": {
  "Id": "512", "SyncToken": "0", "DocNumber": "JE-2026-0714-CN118",
  "TxnDate": "2026-07-14", "Adjustment": false,
  "CurrencyRef": {"value": "USD", "name": "United States Dollar"},
  "PrivateNote": "Apply CN-118 to NW-4471 (2 of 10 units short-shipped)",
  "Line": [
    {"Id": "0", "Description": "CN-118 applied to NW-4471", "Amount": 84.00,
     "DetailType": "JournalEntryLineDetail",
     "JournalEntryLineDetail": {"PostingType": "Debit",
       "AccountRef": {"value": "33", "name": "Accounts Payable (A/P)"},
       "Entity": {"Type": "Vendor", "EntityRef": {"value": "56", "name": "Northwind Supplies"}}}},
    {"Id": "1", "Description": "Short shipment relief", "Amount": 84.00,
     "DetailType": "JournalEntryLineDetail",
     "JournalEntryLineDetail": {"PostingType": "Credit",
       "AccountRef": {"value": "64", "name": "Office Supplies"}}}
  ],
  "MetaData": {"CreateTime": "2026-07-14T09:03:10-07:00", "LastUpdatedTime": "2026-07-14T09:03:10-07:00"}
}}
```

Query response and fault envelope:

```json
{"QueryResponse": {"Bill": [ /* Bill objects */ ], "startPosition": 1, "maxResults": 10, "totalCount": 1},
 "time": "2026-07-20T07:00:00.000-07:00"}

{"Fault": {"Error": [{"Message": "Stale Object Error", "Detail": "The supplied SyncToken is not current.",
  "code": "5010", "element": ""}], "type": "ValidationFault"},
 "time": "2026-07-20T07:00:00.000-07:00"}
```

**Unverified / for Draft:** exact fault message text and business-rule error codes beyond `5010` (e.g. the unbalanced-journal and over-balance refusals); the precise JSON construction QBO uses to link a vendor credit into a bill payment; and whether `?operation=void` is accepted for `Bill` in every realm version. These should be represented as local refusals with clear reasons rather than copied as vendor error strings.