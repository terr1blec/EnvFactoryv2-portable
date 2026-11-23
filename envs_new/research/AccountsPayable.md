## 1. Direction

**AccountsPayable** is MapleAdvisory’s AP-specialist console for the September 2026 close: record vendor invoices, match them to purchase orders and receipts, hold or approve them, import employee reimbursement batches, schedule partial or full payment batches, confirm settlement or return, and export AP aging. It fills the payable-side gap between ExpenseReview’s approved reimbursements and TreasuryOperations’ bank execution, without taking custody of funds or mutating peer systems.

## 2. Overview

The signed-in operator is an AP specialist at MapleAdvisory in Raleigh, North Carolina. The two connected workflows are:

1. **Vendor invoice-to-payment:** record local purchase-order and receipt evidence, record a vendor invoice, run a line-level three-way match, approve or hold it, add it to a payment batch with any received employee reimbursement batch, and export the batch to TreasuryOperations.
2. **Close evidence:** import Treasury’s payment confirmation, mark the batch’s liabilities settled or returned, and export the September AP aging snapshot to MonthEndClose.

The shared opening has received reimbursement batch `RB-2026-0907` v1, approved vendor invoice `VINV-2026-0442` v1, and unsent payment batch `PB-2026-1001` v1 already containing both. No payment confirmation or AP aging export exists.

**Source boundary.** This is a local MapleAdvisory console, not a reproduction of one vendor’s API. BILL v3 informs bill, approval, bulk-payment and payment-status behavior; Dynamics 365 Finance informs three-way invoice matching and tolerances; QuickBooks informs the AP-aging column pattern. AutomationBench is a simulator-local benchmark, not a production contract: its public Finance domain has 100 tasks across simulated SaaS tools, and its fixtures/app roster were not copied. BILL’s `stp`/`00n` IDs, D365’s vendor-invoice forms, and QuickBooks’ report layout are not the shared wire contract.

**Exclusions.** AP does not issue client invoices, apply client cash, adjudicate expense policy, custody bank funds, import bank statements, reconcile the bank, make MonthEndClose adjustments, create vendor-master records, or calculate tax. Those belong to ClientBilling, ExpenseReview, TreasuryOperations and MonthEndClose.

## 3. Entities

### Reference records

| Record | Purpose and consequential fields | Relationships / constraints |
|---|---|---|
| **Vendor** | AP reference row: `vendor_id`, `name`, `status`, `default_currency`. | Read-only in this console. `V-0031` Piedmont Research Partners and `V-0044` Carolina Cloud Services. A vendor invoice or vendor payment line must name one of these supported vendors; AP does not create vendors. |
| **Employee payee** | AP reference row: `employee_id`, `name`, `status`. | Read-only. `EMP-0142` Jordan Ellis and `EMP-0207` Priya Raman. Used only to resolve employee reimbursement lines. |
| **Bank account** | `BANK-OPER-01`, USD operating account. | Used only as the `funding_account` value on payment batches; AP does not debit it. |

### Local match-evidence records

| Record | Purpose and consequential fields | Relationships / constraints |
|---|---|---|
| **PurchaseOrder** | Local evidence of what was ordered: `po_id`, `vendor_id`, `po_date`, `currency`, `status` (`OPEN`, `CLOSED`, `CANCELLED`), and lines with `po_line_id`, `description`, `quantity` (decimal), `unit_price` (USD decimal), `amount` (USD decimal). | One vendor per PO. Line amounts must equal quantity × unit price, rounded to USD 2 decimals. AP records this evidence but does not approve procurement. This is a local adaptation because the ecosystem has no procurement member. |
| **PurchaseReceipt** | Local evidence of goods or services accepted: `receipt_id`, `po_id`, `received_date`, `status` (`POSTED`, `VOID`), and lines with `po_line_id`, `quantity_received` (decimal). | Receipt lines must reference PO lines. Cumulative posted receipt quantity cannot exceed ordered quantity in this build. A service acceptance may be represented by a receipt line with quantity 1. Voided receipts cannot support a match. |

### Vendor invoice

**VendorInvoice** is AP’s local payable record, not a shared wire:

- `invoice_id` — MapleAdvisory business ID, e.g. `VINV-2026-0442`; exact case-sensitive string.
- `version` — positive integer starting at 1.
- `vendor_id`, `vendor_invoice_number`, `invoice_date` (calendar date), `due_date` (calendar date), `currency` (`USD`).
- Lines: `line_id`, optional `po_line_id`, `description`, `quantity` (decimal), `unit_price` (USD decimal), `amount` (USD decimal).
- `total_amount` — USD decimal; must equal the sum of line amounts.
- `match_status` — local vocabulary such as `NO_PO`, `MATCHED`, `VARIANCE`, `MISSING_RECEIPT`.
- `approval_status` — local vocabulary such as `PENDING`, `APPROVED`, `HELD`, `VOID`.
- `payment_status` — local vocabulary `UNPAID`, `PARTIALLY_PAID`, `PAID`.
- `paid_amount`, `open_amount` — USD decimals; `open_amount = total_amount - paid_amount`.
- Local audit fields: `received_at`, `approved_at`, `hold_reason`, `override_reason`.

The vendor-invoice number must be unique among current, non-void invoices for the same vendor. A revised invoice is a new version of the same `invoice_id`; an earlier version remains audit. The shared facts fix only `VINV-2026-0442` v1 as approved for `V-0031` at `18,400.00` USD; its invoice date, due date and PO/receipt lineage are not supplied. Draft should choose a feasible September 2026 invoice date and a due date consistent with the scheduled `2026-10-09` payment, and must not claim a three-way match unless matching local PO/receipt evidence is actually seeded.

### Imported reimbursement batch

**ReceivedReimbursementBatch** is the verbatim wire record from ExpenseReview:

`batch_id`, `version`, `report_id`, `employee_id`, `reimbursement_total`, `currency`, `payment_method`, `pay_date`, `status`, plus local `received_at`.

- Status is exactly `APPROVED` or `VOID`; a `VOID` batch retains its last `pay_date`.
- The highest received version is current unless the status is terminal; `VOID` is terminal.
- AP preserves every received version and every wire value. AP never changes the wire status to “paid”; payment state is local.
- Opening record: `RB-2026-0907` v1 exactly as supplied — `report_id ER-2026-0907`, `employee_id EMP-0142`, `reimbursement_total 525.20`, `currency USD`, `payment_method ACH`, `pay_date 2026-10-09`, `status APPROVED`.

### Payment batch and confirmation

**PaymentBatch** is AP’s local batch plus its outbound wire:

- Wire fields: `batch_id`, `version`, `payment_date`, `currency`, `total_amount`, `payment_count`, `funding_account`, `status` (`READY` or `CANCELLED`), `lines`.
- Each line has exactly `payment_id`, `payee_type` (`EMPLOYEE` or `VENDOR`), `payee_id`, `amount`, `reference_id`.
- Local fields: `transmission_state` (`UNSENT`, `SENT`), `settlement_state` (`OPEN`, `SETTLED`, `RETURNED`, `CANCELLED`), `exported_at`.
- `total_amount` equals the sum of line amounts; `payment_count` equals the number of lines. A `READY` batch has at least one positive line. A `CANCELLED` batch may have `lines: []`, `total_amount: 0.00`, and `payment_count: 0`.
- One line per source reference. An employee line references a received reimbursement `batch_id`; a vendor line references a vendor `invoice_id`.
- Opening record: `PB-2026-1001` v1, `payment_date 2026-10-09`, `currency USD`, `total_amount 18,925.20`, `payment_count 2`, `funding_account BANK-OPER-01`, `status READY`, lines:
  - `PAY-2026-1001-01`, `EMPLOYEE`, `EMP-0142`, `525.20`, `RB-2026-0907`
  - `PAY-2026-1001-02`, `VENDOR`, `V-0031`, `18,400.00`, `VINV-2026-0442`
  
  It is **unsent**; AP must not show it as sent to Treasury.

**PaymentConfirmation** is Treasury’s verbatim wire record:

`batch_id`, `version`, `confirmation_id`, `payment_date`, `currency`, `total_paid`, `payment_count`, `bank_reference`, `status` (`SETTLED` or `RETURNED`), plus local `received_at`.

- `total_paid` is the amount actually debited; it is `0.00` when `RETURNED`.
- The confirmation names an exact payment-batch version. It is terminal evidence for that batch version.
- Opening state: no confirmation exists.

### AP aging snapshot

**APAgingSnapshot** is the outbound close snapshot:

`aging_id`, `version`, `period` (`YYYY-MM`), `as_of_date`, `currency`, `total_ap`, `current_amount`, `days_30`, `days_60`, `days_90_plus`, `status` (`FINAL` or `SUPERSEDED`).

- `current_amount + days_30 + days_60 + days_90_plus = total_ap`.
- The snapshot is derived from open AP liabilities; it is not authority to pay and does not mutate invoices or batches.
- Opening state: no current-period AP aging has been exported.

## 4. Tools

### A. Match-evidence tools

**Record purchase order.** Inputs: vendor, PO date, USD currency, line descriptions, quantities, unit prices. Effect: creates a local `OPEN` PO with line IDs and amounts. Refuse unknown vendors, non-USD currency, empty lines, non-positive quantities/prices, or line arithmetic that does not equal the stated amount. This is local AP evidence, not a procurement approval.

**Record purchase receipt.** Inputs: PO, received date, receipt lines. Effect: creates a `POSTED` receipt available to matching. Refuse a missing/cancelled PO, unknown PO lines, non-positive received quantities, or cumulative receipt quantity above the ordered quantity. A mistaken receipt can be voided before it supports an approved invoice; a voided receipt cannot be used.

### B. Vendor-invoice intake, matching and approval

**Record vendor invoice.** Inputs: vendor, vendor invoice number, invoice date, due date, USD currency, line details, and optional PO reference. Effect: creates invoice v1, computes line-level match status, and sets `approval_status PENDING` or `HELD` when a variance exists. Refuse duplicate current vendor-invoice numbers, unknown vendors, non-USD currency, empty/negative lines, a total that does not equal line amounts, a PO/vendor mismatch, an invoice line whose quantity exceeds the remaining received quantity, or a unit price outside the configured tolerance. A failed match is not rejected outright; it becomes a hold with a recorded reason.

**Review vendor invoice.** Inputs: invoice ID/version, decision `APPROVE` or `HOLD`, optional override reason. Effect: `APPROVE` authorizes the invoice’s open amount to be included in a payment batch; `HOLD` blocks inclusion. An invoice with a match variance may be approved only with a documented override reason; a clean match may be approved directly. Refuse approval of a stale/superseded version, a void invoice, or an invoice already fully paid.

**Revise vendor invoice.** Inputs: invoice ID, new line/date/amount data. Effect: creates a new version of the same invoice, re-runs matching, and supersedes the prior version for current balance only while the prior version is unpaid and no payment batch has a committed line against it. Refuse if any exported `READY` batch or settlement references the prior version, or if the invoice is fully paid. This is the correction path for a wrong vendor, PO line, quantity, price or due date before payment.

**Void vendor invoice.** Effect: sets `approval_status VOID` and `open_amount 0.00` only if the invoice is unpaid and no committed batch line references it. If an unsent batch draft references it, the line must first be removed or the draft discarded. A paid invoice is terminal; AP does not issue a vendor credit memo in this build.

### C. Reimbursement-batch intake

**`import_reimbursement_batch`** receives the fixed ExpenseReview payload at payload path `[]`.

Validation and effects:

- Accept exact wire keys/types; `currency` must be `USD`; `payment_method` must be `ACH` or `CHECK`; `pay_date` is a calendar date; `status` must be `APPROVED` or `VOID`.
- Accept a higher version of the same `batch_id`; it becomes current for local inclusion while the predecessor is non-terminal. A `VOID` version is terminal and removes the batch from payable eligibility.
- An exact duplicate import — same `batch_id`, same `version`, identical payload — returns a native duplicate error and performs no write.
- A higher version with identical business values is a legal later version, not a duplicate; preserve it and apply currentness.
- Preserve every wire value and every version. Do not validate `report_id` against ExpenseReview’s internal reports; AP does not own them.
- Refuse unknown employees, unsupported currency, invalid status/enum, zero/negative reimbursement totals, or a missing required field.

### D. Payment-batch preparation and export

**Save or update payment-batch draft.** Inputs: payment date, funding account, line references and amounts. Effect: validates each line and computes `total_amount`/`payment_count`; remains local and unsent. Refuse an empty `READY` draft, unknown funding account, duplicate `payment_id`, duplicate source reference, unapproved/held/void invoice, superseded or void reimbursement batch, amount above the source’s available amount, or an employee line that does not equal the reimbursement batch’s full `reimbursement_total`.

A vendor line may be **less than** the invoice’s open amount; employee reimbursement lines may not be partially paid in this build. The batch is all-or-nothing: if any line is invalid, no line is committed.

**Discard payment-batch draft.** Effect: deletes the unsent draft and releases its local earmarks. No wire version is created.

**`export_payment_batch`** sends the exact shared payload to TreasuryOperations.

- On first export, assigns/uses v1; while the batch is still an unsent draft, edits do not create a new wire version. Once exported, the version is immutable.
- A later correction is a new version of the same `batch_id` while the predecessor is `READY` and no terminal confirmation exists. A new version supersedes the earlier for currentness; the earlier remains audit.
- Refuse export if there are no lines, any line has become invalid, any amount exceeds available funds/liability, the batch is already settled, or a correction would follow a terminal confirmation.
- Exporting a `READY` batch reserves its line amounts locally. An unsent but locally validated `READY` batch also earmarks amounts so the same invoice/reimbursement cannot be scheduled twice.

**Prepare/export payment-batch cancellation.** Inputs: existing `batch_id` whose prior `READY` version was sent. Effect: creates a new `CANCELLED` version with `lines: []`, `total_amount: 0.00`, `payment_count: 0`, preserving `payment_date`, `currency` and `funding_account`; releases local reservations. Refuse if the prior batch was never sent (just discard/edit the unsent draft instead), if a `SETTLED` confirmation exists, or if the batch is already cancelled. This is the shared replacement path for a known-wrong sent batch before settlement.

### E. Payment-confirmation intake

**`import_payment_confirmation`** receives the fixed TreasuryOperations payload at payload path `[]`.

Validation and effects:

- Find the named `batch_id` and exact `version`; it must be the current sent `READY` version and must not be cancelled, settled or returned.
- Accept status `SETTLED` or `RETURNED`; currency must be `USD`; `payment_count` is an integer; `total_paid` is a USD decimal.
- `RETURNED` must have `total_paid 0.00`: preserve the confirmation, mark the batch locally `RETURNED`, release all reservations, and leave every underlying invoice/reimbursement open.
- `SETTLED` with `total_paid` equal to the batch `total_amount` and matching `payment_count`: preserve the confirmation, mark the batch `SETTLED`, consume reservations, and apply each line amount to its source invoice/reimbursement.
- `SETTLED` with a different `total_paid` or `payment_count`: preserve the confirmation as evidence but do **not** guess a line-level allocation. Mark a local settlement exception for operator review; underlying liabilities remain open until resolved. The shared contract does not provide per-line settled amounts.
- An exact duplicate confirmation import returns a native duplicate error and performs no write. A confirmation for a stale version, cancelled batch, or unknown batch is refused without write.
- AP preserves the confirmation wire; it does not rewrite the payment-batch wire from `READY` to `SETTLED`.

### F. AP aging export

**`export_ap_aging`** builds and sends the fixed MonthEndClose payload at payload path `[]`.

- Inputs: `period` (`2026-09` for this close) and `as_of_date` (`2026-09-30`).
- Effect: computes open approved vendor invoices and current approved employee reimbursement batches not settled; assigns each open amount to exactly one aging bucket; creates a versioned snapshot.
- First export is `v1 FINAL`; a later export of the same `aging_id` is a new version, `FINAL`, and the prior local version becomes `SUPERSEDED`. MonthEndClose uses the highest received version.
- Refuse a period/as-of combination outside September 2026, non-USD currency, or a snapshot whose bucket sum does not equal `total_ap`.
- Export does not mutate any invoice, reimbursement batch or payment batch.

### G. Readback

Expose readback by documented lookup arguments for:

- vendors and employees;
- purchase orders and receipts;
- vendor invoices by ID, all versions, match/approval/payment state and open amount;
- received reimbursement batches by `batch_id`, all versions and wire values;
- payment batches by `batch_id`, all versions, transmission and settlement state, exact lines;
- payment confirmations by `confirmation_id` and by `batch_id`/`version`;
- AP aging snapshots by `aging_id`, all versions and exact bucket values.

Readback must retain the complete received/produced wire values. Local database IDs may differ, but wire IDs, versions and amounts may not.

## 5. State & Rules

### 5.1 Time, period and currency

- Place: Raleigh, Wake County, North Carolina, United States. Every calendar date, period cutoff, pay date and close window uses `America/New_York`; wire timestamps are timezone-aware ISO 8601 instants.
- Fiscal year 2026; the September 2026 period is `2026-09-01` through `2026-09-30` and is open at the opening instant `2026-10-01T13:00:00Z`.
- Currency is USD; monetary fields are decimal dollars with two decimals and may be negative only for a receipt reversal, which is not an AP transaction. AP amounts are non-negative. Counts are integers.
- AP’s default current time is exactly `2026-10-01T13:00:00Z`.

### 5.2 Versions, currentness and duplicates

- Versions are positive integers starting at 1. The highest received/produced version is current unless its status is terminal.
- A new version supersedes the earlier for currentness; the earlier remains audit. A terminal status ends the chain.
- An exact duplicate import of the same business ID, version and payload is a native error with no write. A higher version is not a duplicate even if its values are unchanged.
- Received wires are immutable as received. Local settlement, matching and reservation state is kept outside the wire and never rewrites a received wire’s status to an unsupported enum.

### 5.3 Three-way match and holds

**Documented source behavior (Dynamics 365 Finance).** Accounts payable invoice matching compares the vendor invoice, purchase order and product receipt. Three-way matching compares invoice price to PO price and invoice quantity to the matched product-receipt quantity; differences are compared with configured tolerances. A discrepancy can leave the invoice saved until resolved, or require approval before posting when “Post invoice with discrepancies” is set to require approval. The default legal-entity price tolerance is 0 percent. ([D365 invoice matching overview](https://learn.microsoft.com/en-us/dynamics365/finance/accounts-payable/accounts-payable-invoice-matching); [matching setup](https://learn.microsoft.com/en-us/dynamics365/finance/accounts-payable/tasks/set-up-accounts-payable-invoice-matching-validation))

**Local application.**

- A PO-backed invoice is three-way matched line by line. The invoice quantity for a PO line cannot exceed that line’s remaining received quantity after subtracting quantities already invoiced on other current, non-void invoices. The invoice net unit price must equal the PO unit price within the configured tolerance. Opening policy is zero price tolerance and zero quantity tolerance.
- The invoice total must equal the sum of its line amounts. No unit-of-measure conversion is performed; PO, receipt and invoice quantities must use the same unit. A unit mismatch is a hold, not a conversion.
- A clean match may proceed to approval. A variance, missing receipt, cancelled/closed PO, over-receipt, duplicate invoice number, or arithmetic mismatch places the invoice in `HELD`/`PENDING` and blocks payment-batch inclusion.
- A held invoice may be released only by (a) a corrected invoice version that re-matches, or (b) an explicit approval override with a recorded reason. The override is scoped to that invoice version and open amount only.
- A non-PO invoice has no three-way match; it requires explicit approval and is recorded with a `NO_PO` match basis. It must not be described as “matched.”
- If receipt evidence is voided or a PO is cancelled after invoice approval but before settlement, the approval is stale: AP must hold the invoice and remove/cancel any unsent or `READY` batch line. If payment is already settled, the payment is terminal; AP records a local exception rather than reversing the wire.

### 5.4 Vendor-invoice lifecycle and correction

- `PENDING`/`HELD` → `APPROVED` only by review; approval is not payment.
- `APPROVED` → `PARTIALLY_PAID` or `PAID` only after a `SETTLED` confirmation allocates a batch line to the invoice.
- A wrong invoice version may be replaced by a new version while it is unpaid and has no committed batch line. The new version re-runs matching and approval.
- A wrong invoice may be voided only while unpaid and uncommitted. A paid invoice is terminal; AP does not change its identity or amount.
- A vendor invoice is not a shared wire, so AP does not use ClientBilling’s `CM-YYYY-NNNN` credit-memo rule. Vendor credits and debit memos are out of scope.

### 5.5 Reimbursement-batch currentness

- Only the current `APPROVED` version of a received reimbursement batch is payable. A `VOID` version is terminal and removes the batch from payable eligibility.
- AP may include a reimbursement batch only after actually receiving it through `import_reimbursement_batch`; the opening `RB-2026-0907` v1 satisfies that.
- An employee payment line must equal the current reimbursement batch’s full `reimbursement_total`. Partial payment of one reimbursement batch is not supported by this wire shape.
- AP does not verify the underlying expense report’s policy or approval; `report_id` is a peer-owned reference only.

### 5.6 Payment-batch composition, partial payment and cancellation

- A `READY` batch must have at least one line; line amounts are positive USD decimals; `total_amount` is their sum; `payment_count` is their count; `funding_account` must be `BANK-OPER-01`.
- A vendor line may pay part of the invoice’s open amount. The remaining open amount stays outstanding and may be paid by a later batch. This is the supported partial-payment path.
- A batch may include a subset of open liabilities; this is not a partial execution of the batch. The batch is all-or-nothing at validation: if any line fails, no `READY` batch is exported.
- A vendor line may not exceed the invoice’s available amount after subtracting local reservations from other `READY` batches. BILL’s “Cannot overpay a bill” rule is the source analogue. ([BILL bulk payments](https://developer.bill.com/docs/ap-bulk-payments))
- An unsent `READY` batch is a draft even if it carries a provisional v1 label; edits/discards do not create a new wire version. Once exported, the version is immutable and later changes are new versions.
- A sent `READY` batch may be corrected by a new `READY` version, or cancelled by a new `CANCELLED` version with empty lines and `total_amount 0.00`, while no terminal confirmation exists. BILL permits cancellation only while a payment is still scheduled and requires void/credit/reissue after processing; the shared wire has no `SCHEDULED` status, so “sent READY and not yet terminally confirmed” is the local cancellable stage. ([BILL cancel payment](https://developer.bill.com/reference/cancelpayment); [BILL void payment](https://developer.bill.com/reference/voidpayment))
- A `CANCELLED` batch is terminal for that `batch_id`. Paying later requires a new `batch_id`. A `RETURNED` batch is also terminal for that batch version; reattempt with a new `batch_id`.
- If a batch is settled, no cancellation or correction is allowed. A later overpayment or duplicate payment is a local exception/recovery entry; it does not rewrite the settled wire.

### 5.7 Confirmations and settlement

**Documented source behavior (BILL v3).** BILL payment statuses progress through scheduled, processing, sent/cleared, and failure/void states; cancellation is allowed only while scheduled, and a processed payment must use the void/credit/reissue path. The shared contract simplifies these to `SETTLED` and `RETURNED`; this is a local adaptation, not BILL’s exact status vocabulary. ([BILL payment status values](https://developer.bill.com/docs/single-status-payment-values))

- A confirmation is evidence of bank execution, not a request to pay. AP does not execute funds.
- `SETTLED` with matching full batch amount and count marks every named batch line paid and consumes its reservation. The batch’s local `settlement_state` becomes `SETTLED`; the payment-batch wire remains `READY` as sent.
- `RETURNED` with `total_paid 0.00` marks the batch `RETURNED`, releases all reservations, and leaves every underlying invoice/reimbursement open. No paid amount is recorded.
- A mismatched `SETTLED` amount/count is preserved but held as a settlement exception; AP does not invent per-line allocation.
- A confirmation for a cancelled, unknown, stale or already-settled batch is refused without write. An exact duplicate is a native duplicate error.

### 5.8 AP aging

**Documented source pattern (QuickBooks).** The A/P Aging report summarizes unpaid bills and shows `Current`, `1–30`, `31–60`, `61–90`, and `>90` overdue columns, with a total amount owed. ([QuickBooks AP aging guidance](https://quickbooks.intuit.com/learn-support/en-us/reports-and-accounting/ap-aging-reports/00/792518))

**Local application and adaptation.**

- `period` is `2026-09`; `as_of_date` is `2026-09-30`; currency is USD.
- Include approved or partially paid vendor invoices with `invoice_date <= 2026-09-30` and positive open amount, and current approved employee reimbursement batches with `pay_date <= 2026-09-30` and no settled payment. Exclude `PENDING`/`HELD`/`VOID` invoices, fully paid invoices, `VOID` reimbursement batches, and liabilities whose only payment is a settled batch.
- A `READY` but unsettled or unsent batch does not remove the liability from AP aging; only a `SETTLED` confirmation does. A `CANCELLED` or `RETURNED` batch also leaves the liability in aging.
- Age from the due date; for an employee reimbursement batch, use `pay_date` as the due date. An item due on or after `as_of_date` is current; 1–30 days past due is `days_30`; 31–60 is `days_60`; the residual 61+ days is `days_90_plus`. The shared schema has only four columns, so `days_90_plus` must absorb the 61+ residual to satisfy the mandated sum; this is a local contract adaptation, not a claim that QuickBooks has only four columns.
- `current_amount + days_30 + days_60 + days_90_plus = total_ap`. The snapshot is versioned: first export `v1 FINAL`; a re-export is a later `FINAL` version and the prior local record is `SUPERSEDED`. Preserve each as-sent payload.
- AP aging is a close snapshot only. MonthEndClose may use it for reporting, but it does not authorize payment or permit AP to mutate a subledger. September close adjustments stay in MonthEndClose.
- Do not seed the illustrative `AP-2026-09` example total `64,210.00` from the shared handoff examples; it is a future illustrative wire, not an opening balance. Compute from actual AP records.

### 5.9 Authority and terminal paths

- Vendor-invoice approval authorizes inclusion of that invoice version and open amount in a payment batch; it is not payment.
- Receipt of an approved reimbursement batch authorizes its inclusion; it is not payment.
- An exported `READY` payment batch authorizes TreasuryOperations to disburse only the named batch version and its lines.
- A `SETTLED` confirmation authorizes AP to mark only the named batch version’s lines paid and reduce the underlying liabilities.
- A `RETURNED` confirmation authorizes no paid amount; AP releases the reservations and keeps the liabilities open.
- Terminal: a settled payment batch, a settled invoice, a void reimbursement batch, a cancelled payment batch, a terminal payment confirmation, and a superseded aging snapshot’s prior version for currentness.
- AP never silently updates TreasuryOperations, ExpenseReview, ClientBilling or MonthEndClose. A local change is visible only through AP’s own readback until the relevant producer/recipient wire is sent or received.

### 5.10 Opening invariants

- `RB-2026-0907` v1 is present exactly as supplied and is current/APPROVED.
- `VINV-2026-0442` v1 is present for `V-0031`, `18,400.00` USD, approved, unpaid. Do not create a second invoice for that vendor invoice number.
- `PB-2026-1001` v1 is present as a `READY` unsent local batch with `18,925.20` USD and the two exact lines above. It earmarks both liabilities; no other batch may reuse them while it remains `READY`/unsettled.
- No payment confirmation, no AP aging export, and no sent payment batch exists at opening.
- The vendor invoice’s due date and PO/receipt lineage are not supplied; Draft may seed a feasible September invoice date and `2026-10-09` due date, but must not invent a three-way match. If a PO/receipt is seeded, it must sum exactly to `18,400.00` and leave the invoice approved. A sanity check, not a fixture: with a `2026-10-09` due date, an as-of `2026-09-30` AP aging of the fixed opening records would be `18,925.20` current; this is derived from the records, not a supplied wire.

## 6. Reference Data

### Vendors (read-only AP reference)

| vendor_id | name | status | default_currency |
|---|---|---|---|
| V-0031 | Piedmont Research Partners | ACTIVE | USD |
| V-0044 | Carolina Cloud Services | ACTIVE | USD |

Needed by vendor-invoice intake and vendor payment lines. Unknown vendors are refused; AP does not create vendor masters.

### Employees (read-only AP reference)

| employee_id | name | status |
|---|---|---|
| EMP-0142 | Jordan Ellis | ACTIVE |
| EMP-0207 | Priya Raman | ACTIVE |

Needed to resolve reimbursement batches and employee payment lines.

### Bank account

| account_id | currency | purpose |
|---|---|---|
| BANK-OPER-01 | USD | MapleAdvisory operating account; the only allowed `funding_account` on AP payment batches |

AP uses the account ID only; TreasuryOperations owns the bank statement and reconciliation.

### Local policy and status references

| Reference | Values / meaning | Workflow use |
|---|---|---|
| Match policy | `THREE_WAY` for PO-backed invoices; price tolerance `0.00%`; quantity tolerance `0`; non-PO requires explicit approval | Invoice matching and hold decisions |
| Aging buckets | `CURRENT` (not yet due), `DAYS_30` (1–30), `DAYS_60` (31–60), `DAYS_90_PLUS` (61+ residual) | AP aging construction |
| Reimbursement status | `APPROVED`, `VOID` | ExpenseReview import |
| Payment-batch status | `READY`, `CANCELLED` | AP export / cancellation |
| Payment-confirmation status | `SETTLED`, `RETURNED` | Treasury confirmation import |
| Aging status | `FINAL`, `SUPERSEDED` | MonthEndClose snapshot |
| Payee types | `EMPLOYEE`, `VENDOR` | Payment-batch lines |
| Payment methods | `ACH`, `CHECK` | Reimbursement-batch import |

Clients `C-0142`/`C-0187` and engagements `ENG-2026-0142`/`ENG-2026-0187` are **not** AP reference requirements for this member. AP does not issue client invoices or apply client cash. If Draft adds optional engagement coding to a vendor invoice, it is a local optional field, not an eligibility or payment rule.

## 7. Response Examples

### Verified BILL v3 bill response — documented source shape only

BILL bills are amounts owed for goods/services; create requires `vendorId`, `dueDate` and `billLineItems`, and can include `invoiceNumber`/`invoiceDate`. The response separates payment status from approval status. ([BILL Bills](https://developer.bill.com/docs/ap-bills))

```json
{
  "id": "{bill_id}",
  "archived": false,
  "vendorId": "{vendor_id}",
  "amount": 228.99,
  "dueDate": "2026-12-31",
  "invoice": {
    "invoiceNumber": "202601",
    "invoiceDate": "2026-12-31"
  },
  "billLineItems": [
    {
      "id": "{bill_line_item_id}",
      "amount": 149.00,
      "description": "USB audio interface"
    }
  ],
  "paymentStatus": "UNPAID",
  "approvalStatus": "UNASSIGNED",
  "createdTime": "2026-12-30T23:15:23.127+00:00",
  "updatedTime": "2026-12-30T23:15:23.127+00:00"
}
```

BILL’s generated IDs and `UNPAID`/`UNASSIGNED` vocabulary are not the local vendor-invoice record or the shared wire.

### Verified BILL v3 bulk-payment response — documented source shape only

BILL bulk payments pay existing bills, support multiple vendors, are all-or-nothing, and cannot overpay a bill. ([BILL bulk payments](https://developer.bill.com/docs/ap-bulk-payments))

```json
{
  "payments": [
    {
      "id": "{payment_id}",
      "vendorId": "{vendor_id}",
      "billId": "{bill_id}",
      "billPayments": [
        {
          "id": "{bill_payment_id}",
          "billId": "{bill_id}",
          "amount": 228.99
        }
      ],
      "processDate": "2026-12-16",
      "fundingAccount": {
        "type": "BANK_ACCOUNT",
        "id": "{funding_account_id}"
      },
      "amount": 228.99,
      "status": "SCHEDULED",
      "disbursementType": "CHECK",
      "singleStatus": "SCHEDULED"
    }
  ]
}
```

BILL’s `SCHEDULED` status and `stp`/`blp` IDs must not be substituted into the shared `READY`/`CANCELLED` payment-batch wire.

### Verified D365 Finance matching result — documented field behavior

Dynamics 365 Finance documents three-way matching as invoice price versus PO price plus invoice quantity versus matched product-receipt quantity. This is a documented matching result, not a JSON wire: ([D365 three-way matching](https://learn.microsoft.com/en-us/dynamics365/finance/accounts-payable/accounts-payable-invoice-matching))

| Field | Invoice value | Match status |
|---|---:|---|
| Invoice quantity | 4.00 | |
| Total product receipts matched | 0.00 | Failed |
| Unit price | 55.40 | |
| Purchase-order unit price | 55.38 | Passed within tolerance in the source example |

The local console uses a zero-tolerance opening policy and raises a local hold on a failed quantity or price match.

### AP aging source pattern

QuickBooks documents an A/P Aging report with `Current`, `1–30`, `31–60`, `61–90`, and `>90` columns and a total amount owed. The shared AP aging wire has only `current_amount`, `days_30`, `days_60`, and `days_90_plus`; the local adaptation must use the last field as the 61+ residual so the four fields cover every open dollar and sum to `total_ap`.

### Local record/list/error shapes

The local vendor-invoice, PO, receipt, payment-batch, confirmation and aging JSON envelopes are **not verified vendor responses**. Draft owns their local record/list/pagination/error JSON. The shared handoff payload keys, values, units and nullability are fixed by the supplied contracts; do not replace them with BILL, D365 or QuickBooks envelopes.