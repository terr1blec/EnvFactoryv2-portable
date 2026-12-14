## 1. Direction

**ExpenseReview** — the expense auditor's console where MapleAdvisory's September-2026 employee expense reports are received, policy-checked, and split into two different kinds of money: client-billable charges exported to ClientBilling and employee reimbursements exported to AccountsPayable as batches. It is the head of the firm's monthly finance chain (expense → billing / payables), and the only member that decides *how much of one report is recoverable from a client versus owed to an employee*.

## 2. Overview

The signed-in operator is MapleAdvisory's expense auditor (institution MADV-001, Raleigh, Wake County, NC; all calendar dates, cutoffs and pay dates in `America/New_York`, wire timestamps as ISO 8601 instants). The console does two connected things:

1. **Approve-and-split.** A submitted employee report (opening: ER-2026-0907 v1, EMP-0142, C-0142/ENG-2026-0142, total 2,415.60 = 1,890.40 billable + 525.20 reimbursable; ER-2026-0917 v1, EMP-0207, C-0187/ENG-2026-0187, total 1,240.00, all billable) is checked against local policy and either approved — releasing per-line billable-expense charges to ClientBilling and, when reimbursement is non-zero, a reimbursement batch to AccountsPayable — or returned to the employee with a comment for revision. This mirrors the SAP Concur Expense approver model, where a report advances through an approval workflow with `Approve`, `Send Back to Employee` and `Recall to Employee` actions and the caller must verify the report's `ApprovalStatusName` before acting ([Post an Expense Report Workflow Action](https://developer.concur.com/api-reference/expense/expense-report/post-report-workflow-action.html)).
2. **Correct without rewriting history.** Before approval, the report is simply edited/returned; after approval and export, the same business ID (BEX-…, RB-…) is corrected by a higher version while the predecessor is still `APPROVED`, or terminated by a `VOID` version — the shared contract's versioning, not a mutable record.

Scope and exclusions: ExpenseReview owns employee expense reports, their lines, the policy decision, and the two outbound wire families. It does **not** issue invoices, run vendor payables, execute or confirm payments, reconcile the bank, compute payroll/W-2, store receipt images, or receive any peer wire (no inbound handoff exists in this contract; the opening RB-2026-0907 v1 is a wire ExpenseReview already *sent* and AccountsPayable processed).

Source/version grounding: business behavior is grounded in **SAP Concur Expense** (Reports v3/v4, Entries v3, workflow-action endpoint v1.1, Payment Batches v1.1), **IRS Publication 463 (2025)** accountable-plan rules, and **GSA FY2026 CONUS per-diem rates**. Concur is a reference for field semantics and workflow behavior, **not** the target API: ExpenseReview's flat JSON wires, report `version` numbers and one-batch-per-report shape are simulator adaptations stated in §5.

## 3. Entities

Reference rows (employees, clients, engagements, policy rows) are operator-visible lookups; employees, clients and engagements are **records**, never callers.

**Employee** (reference, read-only) — `employee_id`, name, default reimbursement method (`ACH`/`CHECK`, matching the batch enum). Opening: EMP-0142 Jordan Ellis, EMP-0207 Priya Raman. Concur models the employee-side bank account and reimbursement method per report (`reimbursementMethod`: `ADPPAYR`, `APCHECK`, `CNQRPAY`, `PMTSERV`; `EmployeeBankAccountID` on entries) ([Reports v3](https://developer.concur.com/api-reference/expense/expense-report/v3.reports.html)).

**Client / Engagement** (reference, read-only) — C-0142 Cape Fear Utilities with ENG-2026-0142 “Cape Fear grid modernization”; C-0187 Piedmont Health Alliance with ENG-2026-0187 “Piedmont Health operating model”. A billable line must name both, and the engagement must belong to that client (ClientBilling enforces the same pairing on receipt).

**ExpenseReport** (owned) — one employee's submission for a period. Consequential fields: `report_id` (business key, e.g. ER-2026-0907), `employee_id`, default `client_id`/`engagement_id`, `currency` (USD), `submitted_at`, local status, `total_amount`, `billable_total`, `reimbursement_total`, `approved_at`/`approved_by`, `return_comment`, `ever_sent_back` (Concur exposes `EverSentBack`, `SubmitDate`, `TotalClaimedAmount`, `TotalApprovedAmount`, `PersonalAmount`, `AmountDueEmployee`, `AmountDueCompanyCard` on the report header — the last being exactly the billable-vs-reimbursable split this console exports).
Opening reports: ER-2026-0907 v1 (EMP-0142, C-0142/ENG-2026-0142, approved, total 2,415.60, billable 1,890.40, reimbursement 525.20) and ER-2026-0917 v1 (EMP-0207, C-0187/ENG-2026-0187, approved, total 1,240.00, billable 1,240.00, reimbursement 0.00). Both are the fixed opening state; their per-line composition is not fixed (see §5 and §7).

**ExpenseLine** (owned) — the unit that carries category and date, therefore the unit each billable charge wire is built from. Fields: `line_id` (the `-NN` suffix of a charge_id, e.g. `BEX-2026-0907-01`), `expense_date` (YYYY-MM-DD, America/New_York), `category` (closed enum `TRAVEL`, `MEALS`, `LODGING`, `SUPPLIES`, `OTHER`), `amount` (USD decimal, 2dp), `paid_by` (`COMPANY_CARD` / `EMPLOYEE`), `billable` claim, `client_id`/`engagement_id` when billable, `receipt_attached` (boolean; possibly `receipt_received_by_processor`), `location` (for per-diem basis), description. Concur's entry object is the mapping source: `IsBillable` (read-only, boolean), `IsPersonal` (“personal (that is, non-reimbursable)”), `PaymentTypeID`/`PaymentTypeName` (cash vs company-card payment types), `TransactionAmount`, `TransactionCurrencyCode`, `TransactionDate`, `ExpenseTypeCode`, `ReportID`, `ApprovedAmount`, `PostedAmount`, `HasImage`, `IsImageRequired`, `HasExceptions` ([Entries v3](https://developer.concur.com/api-reference/expense/expense-report/expense-entry.html)). Note Concur treats billable and reimbursable as **independent** flags; §5 explains the partition this universe requires.

**PolicyException** (owned, derived) — code, human message, `blocking` flag, line/report reference. Concur materializes entry-level exceptions and a report-level `HasException`/`everSentBack` flag; ExpenseReview needs the same visible pre-approval evidence.

**BillableExpenseCharge** (owned, exported) — the wire record per billable line: `charge_id`, `version`, `report_id`, `employee_id`, `client_id`, `engagement_id`, `expense_date`, `category`, `amount`, `currency`, `billable` (always `true` on exported wires), `status` (`APPROVED`|`VOID`), plus local `current` and `sent_at`. Opening: `BEX-2026-0907-01` v1 and `BEX-2026-0917-01` v1 exist **unsent**.

**ReimbursementBatch** (owned, exported) — one batch per report with a non-zero employee reimbursement: `batch_id` (RB-…), `version`, `report_id`, `employee_id`, `reimbursement_total`, `currency`, `payment_method` (`ACH`|`CHECK`), `pay_date`, `status` (`APPROVED`|`VOID`), local `current`, `sent_at`. Opening: `RB-2026-0907` v1, 525.20, ACH, pay_date 2026-10-09, APPROVED, already sent and processed by AccountsPayable. A report with `reimbursement_total = 0.00` (ER-2026-0917) produces **no** batch. Concur's payment batch is the closest real object: `BatchID`, `BatchTotal`, `Currency`, `Count`, `Type` (Employee or Card Program), `PaymentMethod`, status OPEN/CLOSED ([Payment Batches v1.1](https://developer.concur.com/api-reference/expense/payment-batch/v1.payment-batches.html)) — adaptation: MapleAdvisory's batch is per report, one employee payee, and carries an explicit `pay_date`.

**PolicyReference / PerDiemRate** (reference) — receipt threshold, substantiation window, and locality per-diem rates (§6).

## 4. Tools

Capabilities the operator needs; local names, signatures, defaults and envelopes are Draft's, and all shared wire keys/units come from the supplied contract (referenced once, not repeated).

**Report intake and revision (pre-approval).** Record a submitted employee report from its capture sheet: employee, client/engagement (required only when any line is claimed billable), period/currency, and lines (date, category, amount, paid_by, billable claim, receipt flag, location). Preconditions: employee/client/engagement exist and the pair matches; amounts are non-zero USD with 2dp; category is in the closed enum; a billable line without a client or engagement is refused at intake because it cannot ever become a valid charge. Effect: report becomes reviewable with derived totals. A report still in review or returned may be edited, re-priced, have lines added/removed, or be withdrawn without consuming any wire version (the “unsent draft” analogue of the contract), which matches Concur's rule that entries cannot be created once a report has entered workflow at all — revision happens by sending the report back, not by editing a submitted report ([Entries v3](https://developer.concur.com/api-reference/expense/expense-report/expense-entry.html); [Update Submitted Report](https://developer.concur.com/api-reference/expense/expense-report/v4.reports.html)).

**Evaluate / preview policy.** Read-only pre-approval pass returning per-line exceptions (missing receipt at or above threshold, missing lodging receipt, per-diem overage, expense older than the substantiation window, billable line missing engagement) and the resulting billable/reimbursable split. Refuses nothing; it is the evidence the approve decision cites.

**Approve report.** Preconditions: report is in review and is the current state of that report (no concurrent revision); no blocking exception, or the exception is a non-blocking advisory. Concur's own guidance is explicit that the caller must not post a workflow action without being certain of the report's current step, and returns `“The action cannot be executed because the item has recently been changed. Please refresh your list and try again.”` on a stale state — the local analogue is refusing approval of a stale/returned/approved report. Effect: status APPROVED with approver and decision time; `billable_total` and `reimbursement_total` are fixed from the lines; billable charge version(s) and (if any) the reimbursement batch version are created as **unsent** prepared exports. Approval authorizes both exports and is not payment.

**Return report to employee.** Precondition: report is in review. Requires a comment (Concur: comment required for `Send Back to Employee`, max 2,000 characters). Effect: status RETURNED with the comment; no wire, no version consumed; the report may be edited and resubmitted, and a resubmission goes through review again (Concur: “When the user resubmits the report, it travels through the entire workflow again”). Refuse to return an approved report.

**Export billable expense charge.** Precondition: report approved, charge current and `APPROVED`, `amount > 0`, `billable = true`, `version` is the current prepared version, and that version has not already been sent. Effect: emits the fixed `{charge_id, version, report_id, employee_id, client_id, engagement_id, expense_date, category, amount, currency, billable, status}` payload to ClientBilling and records the send. Re-exporting an already-sent identical version is refused with a native error naming the prior send and writes nothing (silent duplication would double-bill the client).

**Export reimbursement batch.** Precondition: report approved, batch current, `APPROVED`, `reimbursement_total > 0.00`, `pay_date` present, `payment_method` in `ACH`/`CHECK`, not already sent. Effect: emits `{batch_id, version, report_id, employee_id, reimbursement_total, currency, payment_method, pay_date, status}` to AccountsPayable. Refuse to create/export a batch for a zero-reimbursement report (ER-2026-0917 shows the world where no batch exists).

**Correct an exported charge or batch.** Precondition: the current version is `APPROVED`; the corrected values reconcile to the corrected report. Effect: creates version *n+1* of the **same** business ID with corrected amounts/category/date, marks it current and predecessor non-current while both stay readable and auditable; the new version is unsent until exported. Correcting only one of the two wire families when the underlying report error changes both totals must be refused (e.g. moving 100.00 from billable to reimbursable requires a new charge version and a new batch version).

**Void an exported charge or batch.** Precondition: current version `APPROVED`. Effect: creates the next version with `status = VOID`, terminal for that business ID; a VOID batch retains the last `pay_date` (contract). A report whose approved content was wholly wrong is retired by voiding its current charge and batch versions rather than by pretending the original was never sent. Refuse any further correction/export of a VOID chain.

**Readbacks.** Lists/filters over reports (with lines, exceptions and split), over billable charges and reimbursement batches with **every version and status preserved** (opening wires must read back exactly, including the AP-processed RB-2026-0907 v1 values), plus reference-data lookup for employees, clients, engagements and policy/per-diem rows. Immutable unsent drafts may be discarded; sent versions may not be deleted.

No inbound import tool exists in this member: nothing in the contract sends to ExpenseReview, and the “exact duplicate import” rule therefore has no surface here.

## 5. State & Rules

**Report lifecycle.** `IN_REVIEW → RETURNED → IN_REVIEW → APPROVED`, with withdrawal/discard allowed only before approval. `APPROVED` is the only state that produces exports; `VOID` wire versions are the terminal retirement path. Report-level revision after approval keeps the same `report_id` and produces new wire versions — this is a simulator adaptation: Concur reports also keep their ID, but real Concur has no wire-level `version`; the contract's version integer is local.

**The billable/reimbursable split.** Two consequences are exported from one approval: the client-recoverable charges (BEX) and the employee reimbursement (RB). The opening reports fix the arithmetic `total_amount = billable_total + reimbursement_total` (2,415.60 = 1,890.40 + 525.20; 1,240.00 = 1,240.00 + 0.00). Real systems keep billable and reimbursable as separate axes (`IsBillable` and `IsPersonal`/payment type are independent in Concur; an out-of-pocket client expense can in principle be both). Because this universe's fixed opening values are a partition, implement the partition: each line is either company-card and client-billable, employee-paid and reimbursable, or personal/non-reimbursable. Do not create a line that is simultaneously billable and reimbursable unless the split arithmetic is redefined — that would contradict the fixed opening totals.

**Money and currency.** USD only; wire monetary fields are decimal dollars with 2dp; amounts on exported components are strictly positive (the only negative amounts in the ecosystem belong to Treasury receipt reversals, never here). Counts are integers. `period`/dates follow `America/New_York`.

**Eligibility to approve (policy).** Grounded in the IRS accountable plan: a reimbursement is excluded from wages only if the arrangement requires a business connection, substantiation of time/place/amount/business purpose, and return of excess — “You adequately account for your expenses within 60 days after they were paid or incurred. You return any excess reimbursement within 120 days after the expense…” (IRS Pub. 463 (2025), Accountable Plans). Derived local rules:
- Receipts required for every `LODGING` line and for any other line at or above the receipt threshold (Pub. 463's recordkeeping rule; $75 is the standard cited threshold and is a fine local default — Draft may set it, but should label it a local threshold).
- A report whose `expense_date` is more than 60 days before submission is outside the accountable-plan window: its lines are not reimbursable (they may still be billable if they were company-paid). There is no payroll peer to tax-report a late reimbursement, so refusing the reimbursement is the only coherent local outcome.
- Per-diem caps apply to MEALS/LODGING by expense locality (see §6); amounts above cap are non-recoverable.
- A billable line must carry client + engagement consistent with the report, otherwise approval is blocked.
These are simulator policy rows; they are not described as any vendor's out-of-the-box rule.

**Approval evidence and its scope.** The audit decision authorizes exactly one report's exports and nothing else: it does not pay, does not write to the bank, and never silently updates ClientBilling or AccountsPayable. Approval is stamped with approver identity and decision time; it is evidence for later correction, not a licence to re-export.

**Currentness and correction.**
- Unsent/prepared versions: editable or discardable with no version bump.
- Sent wires: corrected only by a new version of the same business ID while the predecessor is `APPROVED`; the highest received version is current; earlier versions remain audit (`ClientBilling` and `AccountsPayable` follow the same rule, so a v2 arriving is a legal later producer record).
- `VOID` is terminal. A VOID batch retains its last `pay_date`. A VOID charge/batch cannot be followed by a correction.
- ExpenseReview receives no payment confirmation and therefore has no evidence that a batch was paid; it must not invent a “paid” state or refuse a contract-legal correction on the basis of a peer's undisclosed status. The opening RB-2026-0907 v1 is APPROVED and has a future pay date (2026-10-09), so at the opening instant it is still correctable by v2 if its report were wrong.
- Mistyped identity/reference inputs (wrong employee, wrong client, wrong engagement, mis-keyed amount, wrong category/date) are corrected in the local report before approval; if discovered after export, they are corrected by new wire version (or VOID when the line should never have been billed/reimbursed), never by deleting v1. Never send a known-wrong unsent version.

**Derived pay date.** The RB `pay_date` must be a local reimbursement-calendar derivation in `America/New_York` that reproduces **2026-10-09** for ER-2026-0907 (the only fixed example). Two consistent options: a Friday ACH cycle with a five-business-day lead (approval 2026-10-01 → 2026-10-09), or a “second Friday of the month” ACH cycle (October 2026's second Friday is 2026-10-09). Draft owns the calendar; it may not emit a pay date already in the past at approval time.

**State/consistency invariants.** One RB per report with non-zero reimbursement; one BEX per billable line (charge_id suffix = line suffix); `payment_count`-style counts are not ExpenseReview's concern (that is AccountsPayable's wire). Sum of current, non-VOID charge amounts plus current reimbursement equals the report's fixed split; a correction must preserve that identity across both wire families.

**Unknowns / for Draft.** (a) The per-line composition of ER-2026-0907 and ER-2026-0917 is not fixed by the brief; the opening charge `BEX-2026-0907-01` v1 must be given a feasible category/date/amount consistent with the 1,890.40 billable total (if Draft models one charge per line, the report has exactly one billable line of 1,890.40). Same for `BEX-2026-0917-01` and 1,240.00. (b) Whether a VOID RB carries 0.00 or its last total — the contract fixes only that it retains `pay_date`. (c) Local report status vocabulary and the number of decimal/rounding helpers are Draft's.

## 6. Reference Data

| Table | Representative entries | Used by |
|---|---|---|
| Employees | EMP-0142 Jordan Ellis (ACH), EMP-0207 Priya Raman | report intake, batch payee |
| Clients | C-0142 Cape Fear Utilities, C-0187 Piedmont Health Alliance | billable allocation, charge wire |
| Engagements | ENG-2026-0142 (C-0142) “Cape Fear grid modernization”; ENG-2026-0187 (C-0187) “Piedmont Health operating model” | billable allocation; must match client |
| Expense categories (closed) | `TRAVEL`, `MEALS`, `LODGING`, `SUPPLIES`, `OTHER` | line entry, charge wire |
| Payment methods (batch) | `ACH`, `CHECK` | RB wire |
| Billable-expense status | `APPROVED`, `VOID` | BEX wire |
| Reimbursement-batch status | `APPROVED`, `VOID` | RB wire |
| Policy rows | receipt threshold 75.00 USD; substantiation window 60 days; reimbursement cycle rule (see §5) | approval evaluation |
| Per-diem FY2026 (GSA CONUS, Oct 1 2025–Sep 30 2026) | Raleigh, NC (Wake County): lodging 131.00/night, M&IE 74.00/day | MEALS/LODGING caps |

GSA's FY2026 bulletin keeps FY2025 rates, with standard lodging $110 and M&IE tiers $68–$92 ([GSA Per Diem Bulletin FTR 26-01](https://www.gsa.gov/policy-regulations/regulations/federal-travel-regulation/ftr-and-related-files/gsa-per-diem-bulletin-ftr-2601)); Raleigh's FY2026 non-standard rate is $131 lodging / $74 M&IE per the GSA look-up (mirrored at [federalpay.org](https://www.federalpay.org/perdiem/2026/northcarolina/raleigh)). The per-diem row is keyed by *expense locality*, not by the Raleigh office — most travel is to the two NC client sites, so seed at least Raleigh and let Draft add one or two destination rows if its cases need them. These are lookup values only; the eligibility decision (cap exceeded → unrecoverable) is local policy, not a GSA rule. Only the two clients, two engagements and two employees above are shared, stable reference rows; a business ID appearing in a future wire (e.g. a new report) is not a reference row until the workflow creates it.

## 7. Response Examples

The outbound wire shapes are fixed by the supplied contract; use them as given (billable charge `{charge_id, version, report_id, employee_id, client_id, engagement_id, expense_date, category, amount, currency, billable, status}`; reimbursement batch `{batch_id, version, report_id, employee_id, reimbursement_total, currency, payment_method, pay_date, status}`) and read the opening Values`RB-2026-0907` v1 exactly as stated. ExpenseReview's own record/list/pagination/error envelopes are unverified local design — Draft owns them.

Verified source shapes that ground the local fields:

**Report header (SAP Concur Reports v3, GET `/api/v3.0/expense/reports/{id}`) — abbreviated:**
```json
{"Name":"Test 02","Total":307.01,"CurrencyCode":"USD","CreateDate":"2016-04-04T23:33:08.21","SubmitDate":null,
 "ApprovalStatusName":"Not Submitted","ApprovalStatusCode":"A_NOTF","PaymentStatusName":"Not Paid","PaymentStatusCode":"P_NOTP",
 "PersonalAmount":0,"AmountDueEmployee":290,"AmountDueCompanyCard":0,"TotalClaimedAmount":307.01,"TotalApprovedAmount":307.01,
 "EverSentBack":false,"HasException":true,"ID":"39BD9F7C5C3F4986A6A5"}
```
Standard approval codes include `A_NOTF` (not submitted), `A_PEND` (pending manager approval), `A_FILE` (submitted), `A_RESU` (needs resubmission), `A_APPR` (approved), `A_ACCO` (pending reviews); payment codes `P_NOTP`, `P_PROC`, `P_PAID`, `P_PAYC`, `P_HOLD`. `SubmitDate` is nullable; `ApproverLoginID`/`ApproverName` are null before approval; `reimbursementMethod` is one of `ADPPAYR`, `APCHECK`, `CNQRPAY`, `PMTSERV`. Reports v4 adds `canRecall`, `isReopened`, `canReopen`, `approvedAmount`/`amountNotApproved` and a `reportVersion` counter (a read counter, not the contract's wire `version`).

**Entry (SAP Concur Entries v3) — consequential fields only:** `IsBillable` (boolean, read-only), `IsPersonal` (boolean — “personal (that is, non-reimbursable)”), `PaymentTypeID`/`PaymentTypeName`, `TransactionAmount` (decimal), `TransactionCurrencyCode` (ISO 4217), `TransactionDate` (`YYYY-MM-DD`), `ExpenseTypeCode`, `ReportID`, `ApprovedAmount`/`PostedAmount` (decimal, report currency), `HasImage`/`IsImageRequired`/`HasExceptions` (boolean), `HasItemizations`, `AllocationType` (`P`/`F`/`N`).

**Workflow action failure (Concur v1.1):**
```xml
<ActionStatus><Message>The action cannot be executed because the item has recently been changed. Please refresh your list and try again.</Message><Status>FAILURE</Status></ActionStatus>
```
The success shape is `<ActionStatus><Message>SUCCESS!</Message><Status>SUCCESS!</Status></ActionStatus>` — i.e. the native workflow call acknowledges the action, it does not return the report; ExpenseReview should likewise acknowledge the approval and let list/get readbacks expose the derived split and prepared exports.

**Payment batch list (Concur v1.1) — field contract for the RB analogue:** `BatchName`, `BatchID`, `BatchTotal` (decimal), `Currency` (ISO 4217), `Count`, `Type` (`Employee` or `Card Program`), `PaymentMethod` (Expense Pay / Company Check via Accounts Payable / ADP EPIP / Other), status `OPEN`/`CLOSED`.