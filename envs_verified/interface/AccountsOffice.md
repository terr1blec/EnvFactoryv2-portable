# AccountsOffice

## Workflow

The July 2026 close is open. A bookkeeper must clear vendor bill NW-4471 from Northwind Supplies before the next payment run: twelve bill lines, line 7 short-shipped at 8 of 10 units, credit CN-118 issued but not yet applied, and no payment made. The upstream facts belong to different members — the supplier's submission in VendorPortal, the posted bill and credit in LedgerBooks, the receipt file in ReceiptDrawer — while the match itself is done in Workbook, the sign-off in ApprovalDesk, and the money in PayRun. No member shares a database or an internal ID with another; each keys the same case by the vendor bill number and the accounting period.

1. **VendorPortal.** The AP intake clerk opens the supplier's submission for NW-4471 and reads the bill number, period, twelve lines with quantities and unit prices in USD, the attached delivery notice and the reference to credit CN-118. The clerk learns that line 7 was delivered at 8 of 10 units and that the credit is issued but unapplied. This member records supplier submissions only; it approves and pays nothing.

2. **LedgerBooks.** The ledger accountant finds the posted bill by vendor bill number and period and reads its open balance, the unapplied credit CN-118, any earlier partial payments and the journal lines. Because CN-118 belongs to this bill, the accountant posts it as a journal line and the open balance drops. The bookkeeper can now obtain the post-credit balance and the credit's journal reference, which no other member holds.

3. **ReceiptDrawer.** The bookkeeper retrieves the receipt and delivery-note scans indexed to NW-4471 and reads the received quantity and receipt reference for each line. Line 7 shows 8 units received, which agrees with the supplier's delivery notice; the receipt IDs are the drawer's own and are copied into the workbook as text references, not as foreign keys.

4. **Workbook.** The bookkeeper writes the matched quantities, receipt references and post-credit amount into the July reconciliation block using specific A1 ranges, appends a row for the newly filed receipt, and clears the stale exception rows from the previous week. After the edits the bookkeeper reads the recalculated formula values: the line 7 subtotal now matches 8 units, the reconciliation total matches the ledger's post-credit balance, and the remaining exception cells are empty. When the recalculated total and the ledger balance agree and every exception is explained, the bookkeeper submits the reconciliation, naming its version, for approval.

5. **ApprovalDesk.** The accounts supervisor opens the submitted reconciliation by vendor bill number, period and reconciliation version, reviews the partial-delivery and credit exception notes, and approves the amount payable — not the original bill total. The approval records an approval ID, the approved amount and currency, the reconciliation version it covers, and whether the reconciliation is open, approved or reopened. A return sends the case back to step 4; an approval releases it to the payment clerk.

6. **PayRun.** The payment clerk looks up NW-4471, reads the approval ID, approved amount, currency and due date, and schedules settlement for that amount to the vendor's bank details on file. PayRun records the payment reference and remittance and checks that the approval still stands before release; the clerk does not pay the full bill amount just because the ledger still shows the original total.

The bookkeeper then returns to LedgerBooks and sees the payment allocated against NW-4471 beside the credit journal line, with the open balance at zero; Workbook's July row recalculates to a zero balance with no exception flag, and PayRun shows the settled item and its remittance.

## Member cooperation

- **VendorPortal → LedgerBooks.** The AP intake clerk's recorded submission — bill number, period, lines, delivery notice and credit reference — is the upstream fact the ledger accountant matches to the posted bill. The ledger accountant identifies the same case by vendor bill number and period, since the two members keep separate internal IDs.
- **LedgerBooks → Workbook.** The bookkeeper obtains the post-credit open balance and the credit's journal reference from the ledger accountant's posting and enters them in the July block; the workbook's formulas then recalculate the reconciliation total and expose any mismatch as an exception.
- **ReceiptDrawer → Workbook.** The document clerk's received quantities and receipt references let the bookkeeper match each bill line; line 7's 8-of-10 receipt is what makes the workbook subtotal agree with the partial delivery instead of the ordered quantity.
- **Workbook → ApprovalDesk.** The bookkeeper submits a named reconciliation version with its recalculated totals and exception notes; the supervisor's approval covers that version and states the amount payable in USD, so a later version needs a new approval.
- **ApprovalDesk → PayRun.** The payment clerk reads the approval ID, approved amount, currency, due date and vendor bill number; PayRun settles only the approved amount and refuses to release an item whose approval was superseded or whose reconciliation was reopened. Only the supervisor can reopen a reconciliation.
- **PayRun → LedgerBooks.** The payment reference and settled amount let the ledger accountant allocate the payment against the bill; the bookkeeper then sees the resulting open balance in LedgerBooks and the recalculated row in Workbook, which is where completion is visible.

## Observable outcomes

- **Completed workflow.** After the final step, reading NW-4471 in LedgerBooks shows the applied credit CN-118, the payment allocation and a zero open balance; Workbook's July row recalculates to zero with no exception flag; PayRun shows the settled payment and its remittance. At the start the credit was unapplied, no payment existed, and the workbook carried a non-zero balance and an exception.
- **Alternate outcome.** If the supplier posts a second delivery notice and credit CN-124 for damaged units after approval, the AP intake clerk records it in VendorPortal, the ledger accountant reopens the bill in LedgerBooks, and the supervisor flags the reconciliation reopened in ApprovalDesk with the earlier approval superseded. PayRun then holds the scheduled settlement instead of releasing it, and Workbook recalculates to a non-zero balance with a new exception row; the case must be re-approved before any payment leaves.
