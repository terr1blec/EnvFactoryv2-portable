# 1. Direction

An accounts-payable and vendor-payment desk for one small company, reproducing the Intuit QuickBooks Online (QBO) Accounts Payable object model — Vendor, PurchaseOrder, Bill, BillPayment, VendorCredit — filling the one clear counterpart gap in the finance domain: the existing ReceivablesCollectionDesk handles money *in* (customer invoicing); this desk handles money *out* (vendor payables and purchase-to-pay). It is self-contained: counterparties (Vendors) and reference data (Accounts, Items, Terms, TaxCodes) all live in the desk's own state.

# 2. Overview

The desk is the small business's system of record for paying its suppliers, modelled faithfully on the Intuit QuickBooks Online (QBO) API's Accounts Payable resources and the Query operation. Core resources are **Vendor** (the counterparty master carrying 1099 status, default payment terms and an open-balance projection), **Account** (the chart of accounts the desk posts against, including the Accounts Payable liability), **Item** (goods/services on purchase orders), **PurchaseOrder** (a vendor commitment that is received into a Bill), **Bill** (the open AP liability whose DueDate is derived from the payment Terms and whose Balance depletes as it is paid or offset), **BillPayment** (a check or credit-card settlement applied to one or more bills), and **VendorCredit** (an offset that reduces a bill's balance). Lifecycle: open a purchase order → receive it as a Bill (which establishes AP and derives the due date) or post a standalone Bill → offset with a VendorCredit → settle with a BillPayment → the Bill closes when its balance reaches zero. A derived dated-obligation inventory (overdue/due bills, unreceived POs, the annual 1099-NEC furnishing deadline of January 31) and a compliance gate reconcile the ledger. Every entity, tool, response shape and enum below traces to the QBO API documentation or QuickBooks 1099 / IRS rules.

# 3. Entities

## CompanyProfile
Purpose: the seed holding the desk's identity, default posting configuration and the simulated clock every derived deadline reads (from QBO CompanyInfo and Preferences).
- `company_uid` (string) — the QBO realm id; prefix of every id-generated entity.
- `company_name` / `legal_name` (string) — trade and legal names, used on printed checks.
- `country` (string, enums: US/CA) — drives 1099 (US) vs T4A (CA) elegibility.
- `fiscal_year_start_month` (int, 1–12, default 1) — from QBO FiscalYearStartMonth.
- `default_ap_account` (account_id) — the Accounts Payable liability posted by Bills and VendorCredits (from Preferences / CompanyInfo).
- `billing_account` (account_id) — the default Bank used by check BillPayments.
- `default_payment_type` (string, Check|CreditCard, default Check) — used when create_bill_payment omits pay_type.
- `purchase_orders_enabled` (bool) — from VendorAndPurchasesPrefs.EnablePurchaseOrders; gates create_purchase_order.
- `default_terms` (term_id, default "Net 30") — applied to a Bill when no SalesTermRef is given.
- `enable_1099` (bool) — from VendorAndPurchasesPrefs; gates file_1099_batch.
- `today` (date) — the simulated current date used by every deadline computation.
- `holiday_calendar` (date[]) — holidays used in business-day math.

## Vendor
Purpose: the AP counterparty master (QBO Vendor), carrying the balance projection and 1099 posture.
- `vendor_id` (string, "id") — opaque id returned by QBO.
- `sync_token` (string, default "0") — QBO concurrency token, incremented on each update.
- `display_name` (string, required, unique) — the party label.
- `print_on_check_name` (string) — printed check payee.
- `company_name` (string) — legal vendor name.
- `acct_num` (string) — vendor account number.
- `vendor_1099` (bool, default false) — marks 1099-eligible (QuickBooks 1099 field).
- `t4a_eligible` (bool, default false) — CA equivalent (T4A).
- `default_term` (term_id) — SalesTermRef applied to this vendor's bills when no term is given.
- `billing_address` (object: line1, city, region, postal, country) — BillAddr.
- `email` / `phone` (string) — PrimaryEmailAddr / PrimaryPhone.
- `tax_id_masked` (string) — last four of TaxIdentifier for 1099 matching.
- `active` (bool, default true) — QBO active flag; inactive vendors can't be billed.
- `balance` (currency, derived) — sum of open bill balances minus remaining credits.

## Account
Purpose: the chart of accounts (QBO Account) referenced by every line's AccountRef.
- `account_id` (string) — opaque id.
- `name` (string, unique) — account name.
- `account_type` (enum) — Bank, Accounts Payable, Expense, Other Current Asset, Credit Card, Cost of Goods Sold.
- `account_sub_type` (enum) — e.g. "Office Supplies", "Utilities", "Professional Fees", "Advertising", "Rent Expense".
- `classification` (enum: Asset|Liability|Equity|Revenue|Expense) — derived from account_type.
- `account_number` (string) — optional number for 1099/expense clarity.
- `current_balance` (currency, derived) — running balance.
- `active` (bool, default true).

## Item
Purpose: goods or services placed on PurchaseOrders (QBO Item, Inventory/NonInventory/Service types).
- `item_id` (string) — opaque id.
- `name` (string, unique) — e.g. "Power Drill", "Photocopy Paper".
- `sku` (string) — stock-keeping unit.
- `type` (enum: Inventory|NonInventory|Service).
- `qty_on_hand` (decimal) — inventory quantity.
- `unit_price` (currency) — default unit price on a PO line.
- `expense_account_ref` (account_id) — default expense account posted when the PO is received as a Bill.
- `active` (bool, default true).

## PurchaseOrder
Purpose: an open purchase commitment (QBO PurchaseOrder) that is received into a Bill.
- `purchase_order_id` (string) — opaque id.
- `doc_number` (string) — QBO DocNumber.
- `txn_date` (date, required) — PO date.
- `vendor_ref` (vendor_id) — the vendor to order from.
- `ap_account_ref` (account_id) — Accounts Payable account (from CompanyProfile by default).
- `po_status` (enum: Open|Closed) — Open until fully received, then Closed.
- `lines` (list) — each line: `item_ref`, `description`, `quantity`, `unit_price`, `amount`, `item_based_purchase_order_line_detail` nested.
- `total_amount` (currency, derived) — sum of line amounts.
- `open_balance` (currency, derived) — total_amount minus amounts already received into bills.
- `received_bill_ids` (list, derived) — the bills that have consumed this PO.
- `memo` (string).
- `metadata` (create/last-updated time).

## Bill
Purpose: the AP liability (QBO Bill); the desk's central state machine.
- `bill_id` (string, e.g. "126") — opaque id.
- `sync_token` (string) — QBO concurrency token.
- `txn_date` (date, required) — Date.
- `due_date` (date) — DueDate; derived as txn_date + term.due_days when not supplied.
- `vendor_ref` (vendor_id) — the creditor.
- `ap_account_ref` (account_id) — Accounts Payable account.
- `sales_term_ref` (term_id) — the payment Terms that set the due date.
- `lines` (list) — expense lines: `line_num`, `description`, `amount`, `detail_type` ("AccountBasedExpenseLineDetail"), nested `account_ref`, `billable_status`, `tax_code_ref`.
- `global_tax_calculation` (enum) — TaxInclusive/TaxExclusive/NotApplicable.
- `total_amount` (currency) — the original face value.
- `balance` (currency, derived, default total_amount) — original minus payments and credit offsets.
- `linked_purchase_order_ids` (list) — LinkedTxn PO references that were received.
- `status` (derived: open|paid|void) — open while balance>0, paid at 0, void if voided.
- `memo` (string).
- `metadata` (create/last-updated time).

## BillPayment
Purpose: a settlement applied to one or more bills (QBO BillPayment, PayType Check or CreditCard).
- `bill_payment_id` (string) — opaque id.
- `txn_date` (date) — payment date.
- `vendor_ref` (vendor_id) — payee.
- `pay_type` (enum: Check|CreditCard) — required, from profile default when omitted.
- `check_payment` (object) — `bank_account_ref`, `print_status` (NeedToPrint|PrintComplete|NotSet) — required when pay_type=Check.
- `credit_card_payment` (object) — `credit_card_account_ref`, `cc_offline_purchase_acct_num` — required when pay_type=CreditCard.
- `total_amount` (currency) — sum of applied amounts.
- `applied_bills` (list) — `LinkedTxn` rows: `bill_id`, `txn_type` ("Bill"), `amount`.
- `failed` (bool, derived) — set when a check is later marked NSF/dishonored (recovery path).
- `metadata`.

## VendorCredit
Purpose: an offset against a vendor's bills (QBO VendorCredit), the only way to reduce a bill's balance besides a payment.
- `vendor_credit_id` (string) — opaque id.
- `txn_date` (date) — credit date.
- `vendor_ref` (vendor_id) — the vendor owed the credit.
- `ap_account_ref` (account_id).
- `lines` (list) — expense lines as in Bill.
- `total_amount` (currency).
- `applied_bills` (list) — `LinkedTxn` rows showing which bills the credit offset.
- `remaining_credit` (currency, derived) — total_amount minus amounts applied; open while >0, applied when 0.
- `status` (derived: open|applied|void).
- `metadata`.

## Deadline
Purpose: a derived (never stored) dated-obligation row over every clock (QBO/IRS-driven), the single place the desk sees what is due.
- `deadline_id` (string) — kind+id.
- `category` (enum: bill_due, po_overdue, 1099_filing) — the clock type.
- `subject_type` / `subject_id` (string) — the owning entity.
- `obligation` (string) — human description.
- `basis_field` / `basis_date` (string/date) — what triggered the clock.
- `due_date` (date) — computed.
- `days_remaining` (int) — due_date − today.
- `status` (enum: met|due|at_risk|overdue|missed).
- `consequence` (string) — e.g. IRS late-filing penalty; lost discount.
- `regulation` (string) — e.g. "IRC §6041(g)".

## ReferenceTable
Purpose: shipped controlled vocabularies every tool validates against (QBO enums + Terms + deadlines rules).
- `table` (string) — e.g. terms, account_types, tax_codes, 1099_forms, pay_types, print_statuses, item_types, billable_statuses, po_statuses, deadline_rules.
- `code` / `description` / `attributes` (string/string/object).
- `is_terminal` (bool) — whether the enum forbids edits.

# 4. Tools

Names, the core use case served, parameters (name, type, default), behavior, return value, and errors are given per tool. Representative QBO source operations deliberately excluded as redundant or peripheral: the AR-side `Customer`/`Invoice`/`SalesReceipt`/`CreditMemo`/`Deposit`, the standalone spend `Check`/`JournalEntry`/`Transfer`, `TaxAgency`, `Estimate`/`ReimburseCharge`, and the QBO batch/compound endpoints.

## Get / reference
1. **get_company_profile** () — *Use case: precondition.* Returns CompanyProfile: today, holiday_calendar, default_ap_account, billing_account, default_payment_type, purchase_orders_enabled, default_terms, enable_1099, fiscal year. Errors: none.

2. **get_reference_data** (table) — *Use case: discover valid inputs.* Returns the ReferenceTable rows for terms, account_types, tax_codes, 1099_forms, pay_types, print_statuses, item_types, billable_statuses, po_statuses, deadline_rules. Errors: unknown table → error 2000 ValueError.

3. **list_vendors** (active=true, vendor_1099, q, balance_due_gt, limit=25) — *Use case: discovery.* Returns QueryResponse over Vendor with balances. Errors: bad filter → 2000.

4. **get_vendor** (vendor_id) — *Use case: verify.* Returns the Vendor with balance plus open bills summary. Errors: id not found → 6100 ObjectNotFound.

5. **list_accounts** (account_type, active, limit) — *Use case: discovery of AP/expense/bank/credit-card accounts.* Errors: none.

6. **get_account** (account_id) — *Use case: verify.* Returns Account with current_balance. Errors: 6100.

7. **list_items** (type, active, limit) — *Use case: discovery of PO line items.* Errors: none.

## Vendor lifecycle (Use case A)
8. **create_vendor** (display_name*, company_name, print_on_check_name, acct_num, vendor_1099=false, t4a_eligible=false, default_term, billing_address, email, phone, tax_id_masked) — *Use case: onboard.* Validates display_name uniqueness; creates the Vendor. Return: created Vendor. Errors: duplicate display_name → 6240 "The name supplied already exists"; invalid country/term → 6140.

9. **update_vendor** (vendor_id, vendor_1099, t4a_eligible, default_term, active, print_on_check_name, email, phone, billing_address, tax_id_masked) — *Use case: correct/recover 1099 posture and terms.* Requires current sync_token; returns updated Vendor. Errors: 6100 / sync mismatch → 10001.

## Purchase-to-pay (Use case B)
10. **create_purchase_order** (vendor_id*, txn_date, lines*[{item_id, quantity, unit_price, description}], delivery_address, memo) — *Use case: commit.* Requires purchase_orders_enabled, active vendor and items; sets po_status=Open; computes total_amount and unit open_balance. Return: PurchaseOrder. Errors: inactive vendor → InvalidParameter; disabled feature → 6100; invalid item → 6140; quantity ≤ 0 → 6240.

11. **get_purchase_order** (purchase_order_id) — *Use case: verify.* Returns PO with open_balance and received_bill_ids. Errors: 6100.

12. **list_purchase_orders** (vendor_id, po_status, open_balance_gt, vendor_query) — *Use case: aged/open-PO discovery.* Errors: 2000.

13. **create_bill** (vendor_id*, txn_date, due_date, lines*[{account_id, description, amount, tax_code_ref, billable_status}], linked_purchase_order_ids, sales_term_ref, memo) — *Use case: core AP advance.* (a) When no due_date given, derives due_date = txn_date + (sales_term_ref ?? vendor.default_term ?? profile.default_terms).```due_days```. (b) If linked_purchase_order_ids supplied, this is the "receive a PO" step: it validates each linked PO belongs to the vendor, is Open, and that the received amount does not exceed that PO's open_balance, marks the PO's open_balance down and Closes it when it hits 0. (c) Posts the bill, sets balance=total_amount. Return: Bill. Errors: 6240 "Amount exceeds open balance" on over-receipt; inactive vendor → InvalidParameter; unknown account or item → 6140; amount ≤ 0 → 6240.

14. **get_bill** (bill_id) — *Use case: verify.* Returns Bill with current balance, applied payments and credits, linked POs. Errors: 6100.

15. **list_bills** (vendor_id, status, due_before, due_after, balance_gt, page) — *Use case: aged-payables discovery.* Returns QueryResponse over Bill sorted by due_date. Errors: 2000.

16. **update_bill** (bill_id, due_date, memo, lines, ap_account_ref, sales_term_ref) — *Use case: correct an open bill.* Only permitted while balance == total_amount (no payments/credits applied); requires sync_token. Return: updated Bill. Errors: 6100; if payments exist → 10003 "Not allowed to update bill with payments."

17. **void_bill** (bill_id, reason) — *Use case: recovery/terminal.* QBO delete-bill semantics: irreversible; only while balance == total_amount; restores linked POs' open_balance (re-opens received POs that were closed). Sets status=void. Errors: 6100; if paid/offset → 10003 "Can't delete a bill that's been paid."

## Vendor credits (Use case D offset path)
18. **create_vendor_credit** (vendor_id*, txn_date, lines*[{account_id, description, amount}], ap_account_ref, memo) — *Use case: establish an offset.* Return: VendorCredit (open). Errors: inactive vendor, bad account → 6140.

19. **get_vendor_credit** (vendor_credit_id) — *Use case: verify.* Returns credit with remaining_credit and applied bills. Errors: 6100.

20. **list_vendor_credits** (vendor_id, status, remaining_gt) — *Use case: discovery.* Errors: 2000.

21. **apply_vendor_credit** (vendor_credit_id, applied_bills*[{bill_id, amount}]) — *Use case: reduce a bill's balance.* Validates the bills belong to the same vendor, are open, amounts ≤ each bill's balance; reduces each Bill.balance and the credit's remaining_credit. Return: updated VendorCredit. Errors: mismatched vendor → 6240; over-application → 10003.

## Bill payment (Use case C settlement)
22. **create_bill_payment** (vendor_id*, txn_date, applied_bills*[{bill_id, amount}], pay_type, bank_account_ref, credit_card_account_ref, print_status=NeedToPrint) — *Use case: core settlement.* pay_type default from profile. For Check requires bank_account_ref; for CreditCard requires credit_card_account_ref. Validates each referenced bill belongs to the vendor, is open, and amount ≤ balance; reduces each Bill.balance and zeroes Bill to paid. If the vendor is 1099-eligible and pay_type=Check, the payment is flagged 1099-eligible (card/third-party payments are excluded per IRC §6050W). Return: BillPayment. Errors: pay_type/method mismatch → 6140; insufficient balance → 10003 "Payment amount exceeds bill balance"; empty applied_bills → 6240.

23. **get_bill_payment** (bill_payment_id) — *Use case: verify.* Return applied bills and totals. Errors: 6100.

24. **list_bill_payments** (vendor_id, pay_type, txn_date_from, txn_date_to, limit) — *Use case: discovery.* Errors: 2000.

25. **reverse_bill_payment** (bill_payment_id, reason) — *Use case: recovery.* Marks the payment failed/dishonored, reopens the previously applied bills by adding back each applied amount, and (for a 1099 vendor) removes the 1099-eligible flag from the reversed payment so it no longer counts toward the threshold. Return: reversed BillPayment with failed=true. Errors: 6100; already failed → 10003.

## 1099 reporting (Use case A annual close)
26. **file_1099_batch** (tax_year*, payer_name, payer_tin, form_type="1099-NEC", submitted_date) — *Use case: annual reporting.* Only when enable_1099. Computes the furnishing deadline = Jan 31 following the tax year (IRC §6041(g)); selects vendors with vendor_1099=true whose cumulative 1099-eligible (Check/pay-type not CreditCard) payments in the tax year reach the $600 threshold (IRC §6041(a)); validates each selected vendor has a tax_id_masked on file; writes a filing record per vendor. Return: the batch with per-vendor records, threshold met count, deadline, and on-time/late status. Errors: 1099 disabled → 6100; missing tax_id on a threshold vendor → 6240; form_type not in 1099_forms → 6140.

## Inventory / audit
27. **list_deadlines** (category, vendor_id, due_from, due_to, horizon_days=30, include_overdue=true) — *Use case: dated inventory.* Computes bill_due (due_date from each open bill), po_overdue (POs open past vendor's / 30-day window), and 1099_filing (Jan 31) rows against today. Errors: 2000.

28. **check_compliance** (as_of_date, vendor_id) — *Use case: audit gate.* Returns violations+warnings across: overdue bills (due_date < as_of_date), POs received beyond amount, vendor balance mismatch (sum of open bills − remaining credits ≠ vendor.balance), 1099 vendors with 1099-eligible payments ≥ $600 not yet in a filed batch, void-of-paid-bill attempts, and negative remaining_credit. Errors: none.

# 5. State & Rules

**Bill state machine:** draft-of-creation → `Open` (balance = total_amount) → `Paid` (balance = 0) or `void`. Transitions: `create_bill` opens; `create_bill_payment` and `apply_vendor_credit` reduce balance; bill becomes `paid` at balance 0; `update_bill` only while balance == total_amount; `void_bill` only while balance == total_amount (else error 10003). A voided bill reopens any POs it received.

**PurchaseOrder state machine:** `Open` → `Closed`. `create_bill` with linked POs is the receive step: open_balance decreases by the received amount; a PO whose open_balance reaches 0 becomes `Closed`. Over-receipt is rejected (≤ open_balance), per QBO PO receiving behaviour.

**VendorCredit state machine:** `Open` (remaining_credit = total_amount) → `applied` (remaining credit 0). `apply_vendor_credit` reduces both Bill.balance and remaining_credit; a credit can only offset bills of the same vendor and no more than each bill's balance.

**BillPayment:** Check vs CreditCard are mutually exclusive; Check requires a Bank account, CreditCard a Credit Card account. A BillPayment's applied amounts must not exceed each bill's balance; `reverse_bill_payment` reopens the bills.

**Cross-entity balance rule (reconciliation anchor):** vendor.balance ≡ Σ(open Bill.balance) − Σ(remaining VendorCredit) for that vendor; `check_compliance` flags any mismatch.

**Terms / due-date rule:** with a Term (e.g. Net 30, DueDays=30, or 1% 10 Net 30 with DiscountDays=10), Bill.due_date = txn_date + due_days when itself omitted; a bill can also be given an explicit due_date. Discount terms produce an at-risk warning when the bill is due (payment after the discount window forfeits the %).

**1099 rules:** only vendors with `vendor_1099=true` count; only Check (non-card, non-third-party-network) payments count toward the $600 threshold (IRC §6050W excludes card/network payments, routed instead to Form 1099-K); filing furnished to payees by Jan 31 of the following year (IRC §6041(g)); threshold $600 for nonemployee compensation (IRC §6041(a), form 1099-NEC instructions); the desk flags a missing TIN as an error on election.

**Temporal rules (computed against `today`):** bill_due rows — due (due_date == today), at_risk (due_date within horizon and nearer than discount window end when a discount applies), overdue (due_date < today), missed (overdue past vendor.net terms). po_overdue — POs still Open beyond 30 days from txn_date unless a future expected delivery is on file. 1099_filing — a Jan 31 clock per tax year; missed/due status set accordingly. All derived on demand; nothing stored.

# 6. Reference Data

**Terms** (QBO Term type Standard/DateDriven; attributes due_days, discount_days, discount_percent):
Due on receipt (0), Net 7, Net 15, Net 20, Net 30, Net 45, Net 60, Net 90, 1% 10 Net 30 (due 30, disc 1 within 10), 2% 10 Net 30, 0.5% 15 Net 45, 2% 15 Net 30.

**Account types** (QBO AccountType): Bank; Accounts Payable; Credit Card; Other Current Asset; Expense; Cost of Goods Sold.
**Account subtypes** (Expense): Advertising, Office Supplies, Professional Fees, Rent Expense, Utilities, Insurance, Repair & Maintenance, Travel.

**Item types** (QBO ItemType): Inventory, NonInventory, Service.

**Tax codes** (QBO TaxCode): Non (0), Tax (standard), CA, NY, WA, TX, plus a few state standard/zero-rate rows.

**1099 forms** (QuickBooks 1099 mask): 1099-NEC, 1099-MISC, 1099-INT, 1099-DIV, 1099-K; (CA) T4A.

**Pay types** (QBO BillPayment PayType): Check, CreditCard.
**Print statuses** (QBO): NeedToPrint, PrintComplete, NotSet.
**Billable statuses** (QBO): Billable, NotBillable, HasBeenBilled.
**PO statuses** (QBO): Open, Closed.
**Deadline rules** (constants): $600 threshold; Jan 31 furnishing; 30-day PO-overdue window; due_date = txn + term.

# 7. Response Examples

All bodies follow the QBO REST API JSON conventions (camelCase keys, `id`/`syncToken`, nested `Ref` objects, `Metadata` timestamps).

**Success body — create_bill (QBO Bill):**
```json
{
  "Bill": {
    "syncToken": "0",
    "domain": "QBO",
    "sparse": false,
    "id": "126",
    "TxnDate": "2025-05-22",
    "DueDate": "2025-06-22",
    "balance": 123.0,
    "totalAmt": 123.0,
    "vendorRef": {"value": "78", "name": "Nolan's Hardware"},
    "apAccountRef": {"value": "33", "name": "Accounts Payable (A/P)"},
    "Line": [
      {
        "Id": "1",
        "LineNum": 1,
        "Description": "office supplies",
        "Amount": 123.0,
        "DetailType": "AccountBasedExpenseLineDetail",
        "AccountBasedExpenseLineDetail": {
          "BillableStatus": "NotBillable",
          "AccountRef": {"value": "39", "name": "Office Supplies"}
        }
      }
    ],
    "Metadata": {
      "CreateTime": "2025-05-22T09:02:32-07:00",
      "LastUpdatedTime": "2025-05-22T09:02:32-07:00"
    }
  },
  "time": "2025-05-22T16:58:52.297-07:00"
}
```

**Success body — create_bill_payment (QBO BillPayment):**
```json
{
  "BillPayment": {
    "Id": "140",
    "SyncToken": "0",
    "TxnDate": "2025-06-21",
    "TotalAmt": 100.0,
    "VendorRef": {"value": "78", "name": "Nolan's Hardware"},
    "PayType": "Check",
    "CheckPayment": {
      "BankAccountRef": {"value": "35", "name": "Business Checking"},
      "PrintStatus": "NeedToPrint"
    },
    "Line": [
      {
        "Amount": 100.0,
        "LinkedTxn": [{"TxnId": "126", "TxnType": "Bill"}]
      }
    ]
  }
}
```

**List / pagination envelope — Query operation for Bills (QBO QueryResponse):**
```json
{
  "QueryResponse": {
    "Bill": [
      {"Id": "126", "TxnDate": "2025-05-22", "DueDate": "2025-06-22", "TotalAmt": 123.0, "Balance": 0.0},
      {"Id": "130", "TxnDate": "2025-06-01", "DueDate": "2025-07-01", "TotalAmt": 2500.0, "Balance": 2500.0}
    ],
    "StartPosition": 1,
    "MaxResults": 25,
    "TotalCount": 2
  },
  "time": "2025-06-01T08:00:00.000-07:00"
}
```
Successful list calls return the wrapped entity array plus StartPosition/MaxResults/TotalCount; filters are authored as QBO `query` filters (e.g. `where VendorRef = '78' and Balance > 0 order by DueDate`).

**Error envelope (QBO Fault):**
```json
{
  "Fault": {
    "Error": [
      {
        "Message": "ValidationError",
        "Detail": "Payment amount exceeds bill balance.",
        "code": "10003",
        "element": "Line"
      }
    ],
    "type": "ValidationFault"
  },
  "time": "2025-06-02T11:41:27.130-07:00"
}
```
Common codes reproduced: `6100` (ObjectNotFound), `6140` (InvalidParameter), `6240` (uniqueness/validation value), `10001` (sync token mismatch), `10003` (state/balance conflict), `2000` (ValueError on filters/enums).

*Sources relied upon (by name, not link):* Intuit QuickBooks Online API documentation — resources Vendor, Bill, BillPayment, VendorCredit, PurchaseOrder, Account, Item, Term, CompanyInfo, Preferences (VendorAndPurchasesPrefs), and the Query operation and its QueryResponse/Fault envelopes; QuickBooks 1099 reporting feature for the 1099-NEC $600 threshold and card-payment exclusion; IRS 1099-NEC instructions, IRC §6041(a), §6041(g), and §6050W for the Jan 31 furnishing deadline and third-party-network exclusion.