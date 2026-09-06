# CPA Prep Purchase & Firm Reimbursement Environment

## 1. Direction
A single environment covering the full candidate journey: **compare real CPA review course packages (Becker, UWorld) → purchase and activate a FAR prep package → submit the purchase for reimbursement through the firm's expense system (Expensify-style policy, report, approval, and reimbursement workflow)**. As the first environment, it fills the professional-education procurement + expense-reimbursement domain and is the natural counterpart/adjacent system to any future shopping-cart, payment, or HR environments.

## 2. Overview
The environment reproduces three real-world surfaces as one coherent flow:
1. **CPA review catalog** — authentic product/feature/pricing data for Becker (Pro, Pro+, Concierge, Advantage, single-part FAR) and UWorld (Elite-Unlimited+, Elite-Unlimited, Premier, FAR+, FAR), sourced from the vendors' public course pages ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro), [Becker courses](https://www.becker.com/cpa-review/courses), [Becker single-part](https://www.becker.com/cpa-single-part-courses), [UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/), [UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/), [UWorld price comparison](https://accounting.uworld.com/cpa-review/cpa-courses/price-comparison/)).
2. **Purchase + activation** — order creation with real discount codes (e.g., `ELITE2299`), payment via card or the vendors' real financing options (Becker Flex Pay 0% interest 6/12-month, $119 max processing fee; UWorld Affirm), then account-based activation with vendor-accurate access windows (24-month single part, 6-month FAR, StudyPass 3-year unlimited with extension-by-exam-proof).
3. **Firm reimbursement** — the [Expensify Integration Server API](https://integrations.expensify.com/) reproduced faithfully: policies with categories/tags/employees, expense creation (amounts in cents), report creation, report state machine `OPEN → SUBMITTED → APPROVED → REIMBURSED → ARCHIVED` (the API's `reportState` values, matching web statuses Open/Processing/Approved/Reimbursed/Closed), the report-status updater (`REIMBURSED` only), report export (`type=file`, `combinedReportData`), and file download.

Core resources and relations: **Vendor** has many **Products** (packages); a **Customer** (Fernando) places an **Order** for a Product; a paid Order produces an **Entitlement** (activated course access on a **VendorAccount**); the paid amount is then recorded as an **Expense** on a **Report** under the firm's **Policy**, which is submitted, approved, and reimbursed.

## 3. Entities

### Vendor
The CPA review provider. Purpose: identity and policy context for catalog products.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `vendor_id` | string | PK, enum `becker`, `uworld` | — | Provider key ([Becker](https://www.becker.com/cpa-review/courses), [UWorld](https://accounting.uworld.com/cpa-review/cpa-courses/)) |
| `name` | string | required | — | e.g., "Becker CPA Review", "UWorld Roger CPA Review" |
| `website` | string | URL | — | becker.com / accounting.uworld.com |
| `free_trial_days` | int | ≥0 | — | Becker "Try Risk Free for 14-Days" ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro)); UWorld free trial ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)) |
| `pass_guarantee_text` | string | required | — | Becker Pro/Pro+ "$1,000 Pass Guarantee ($250 per exam part)" ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro)); UWorld "up to $1,000 back ($250 per section)" ([UWorld price comparison](https://accounting.uworld.com/cpa-review/cpa-courses/price-comparison/)) |
| `financing_options` | string[] | required | — | Becker: `["Flex Pay 6-month","Flex Pay 12-month","Flex Pay 24-month"]` (0% interest, one-time non-refundable processing fee up to $119, 24-month on Advantage/Premium only) ([Becker courses](https://www.becker.com/cpa-review/courses)); UWorld: `["Affirm"]` ("Starting at $181/mo with Affirm") ([UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/)) |

### Product
A CPA review package (full 4/6-part course or single-section FAR prep). Purpose: the purchasable catalog item with features and pricing.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `product_id` | string | PK | — | Environment key, e.g., `becker-pro`, `uworld-far-plus` (maps to real product page/checkout `pid`) |
| `vendor_id` | string | FK → Vendor | — | |
| `name` | string | required | — | e.g., "Pro", "FAR+", "Elite-Unlimited" |
| `package_type` | enum | `full` \| `single_section` | — | Full 4/6-part course vs. single-exam-section review |
| `exam_sections` | string[] | required | — | Becker Pro: `["AUD","FAR","REG"]` + 1 of `["BAR","ISC","TCP"]` ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro)); UWorld FAR+: `["FAR"]` ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)) |
| `access_months` | int \| "unlimited" | 6/18/24/36/unlimited | — | Becker single-part 24-month; Becker Pro/Pro+/Concierge unlimited (deactivatable after 36 months) ([Becker getting started](https://www.becker.com/cpa-review/getting-started)); UWorld FAR 6-month, Premier 18-month, Elite/FAR+ unlimited via StudyPass 3 years ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)) |
| `list_price_cents` | int | >0 | — | Becker Pro $3,845; Pro+ $4,044; Concierge $6,349; Advantage $2,499; single part $849 ([Becker courses](https://www.becker.com/cpa-review/courses), [Becker single-part](https://www.becker.com/cpa-single-part-courses)) |
| `sale_price_cents` | int \| null | ≥0 or null | null | Becker Pro $2,499, Pro+ $2,698, Concierge $4,999 (Labor Day Sale) ([Becker courses](https://www.becker.com/cpa-review/courses)); UWorld FAR+ $799, FAR $699, Elite-Unlimited $2,299, Premier $1,999 ([UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/), [UWorld price comparison](https://accounting.uworld.com/cpa-review/cpa-courses/price-comparison/)) |
| `discount_code` | string \| null | null if no code | null | UWorld `ELITE2299` → Elite-Unlimited $2,299 ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/), cart `discountcode/ELITE2299?pid=1174`) |
| `textbooks` | enum | `print_ebook` \| `ebook_only` \| `none` | — | Becker Pro printed+digital; UWorld FAR+ "Print + eBook", FAR "eBook Only" ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)) |
| `features` | string[] | required | — | Grounded feature flags (see Reference Data) |
| `pass_guarantee` | bool | — | — | Becker Pro/Pro+ $1,000 ($250/part), Concierge full money-back; UWorld Elite-Unlimited+ $1,000 ($250/section) |
| `included_bonuses` | string[] | — | [] | e.g., Becker Pro "1-Year CPE Subscription ($799 value)", "Final Review ($599 value)", "ExamSolver ($299 value)", "5 Success Coaching + 5 one-on-one tutoring" ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro)); UWorld FAR+ "2 full FAR mock exams", "FAR Boot Camps" ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)) |

### Customer
Fernando, the candidate and firm employee. Purpose: identity across purchase and reimbursement.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `customer_id` | string | PK | — | |
| `first_name`, `last_name` | string | required | — | |
| `email` | string | email | — | Used as Expensify `employeeEmail` ([Expensify API](https://integrations.expensify.com/)) |
| `firm_name` | string | required | — | The employer whose policy reimburses (e.g., "Meridian & Co LLP") |
| `employee_id` | string | — | — | Expensify `EmployeeUserId` ([Expensify API](https://integrations.expensify.com/)) |
| `submits_to_email` | string | email | — | Manager/approver email; Expensify `submitsTo` / CSV `ManagerEmail` ([Expensify API](https://integrations.expensify.com/)) |

### VendorAccount
The account created at the vendor to access the activated course. Grounded in Becker: "Login using the same email address and password you used to create your Becker account" at cpa.becker.com ([Becker getting started](https://www.becker.com/cpa-review/getting-started)); UWorld: account login used across course/mobile app ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)).
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `account_id` | string | PK | — | |
| `vendor_id` | string | FK → Vendor | — | |
| `customer_id` | string | FK → Customer | — | |
| `email` | string | email, unique per vendor | — | Login email used for activation |
| `created_at` | datetime | — | now | |

### Order
A purchase of one Product. Purpose: advance the purchase state and produce the expense source amount.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `order_id` | string | PK | — | Reviewable under vendor MyAccount ("review your orders") ([Becker getting started](https://www.becker.com/cpa-review/getting-started)) |
| `customer_id` | string | FK → Customer | — | |
| `product_id` | string | FK → Product | — | |
| `vendor_id` | string | FK → Vendor | — | |
| `list_price_cents` | int | >0 | product list price | |
| `discount_cents` | int | ≥0 | 0 | Difference between sale/list price; sale auto-applied per vendor page ([Becker courses](https://www.becker.com/cpa-review/courses)) |
| `processing_fee_cents` | int | ≥0 | 0 | Becker Flex Pay "one-time, non-refundable processing fee (up to $199)" / up to $119 ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro), [Becker courses](https://www.becker.com/cpa-review/courses)) |
| `total_cents` | int | computed | — | `list_price - discount + processing_fee` |
| `payment_method` | enum | `card` \| `flex_pay` \| `affirm` | `card` | Vendors accept card; Becker Flex Pay; UWorld Affirm ([Becker courses](https://www.becker.com/cpa-review/courses), [UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/)) |
| `financing_plan` | string \| null | e.g. `6-month`, `12-month`, `24-month` | null | Becker Flex Pay installment plans; 24-month only Advantage/Premium; Concierge requires down payment ([Becker courses](https://www.becker.com/cpa-review/courses)) |
| `discount_code_used` | string \| null | — | null | e.g., `ELITE2299` |
| `status` | enum | `created` \| `paid` \| `cancelled` \| `refunded` | `created` | Lifecycle in State & Rules |
| `created_at`, `paid_at` | datetime | — | — | |

### Entitlement
Activated course access for one exam section. Purpose: verify the activation effect and expose access windows.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `entitlement_id` | string | PK | — | |
| `order_id` | string | FK → Order | — | |
| `vendor_account_id` | string | FK → VendorAccount | — | |
| `section` | string | enum `AUD`,`FAR`,`REG`,`BAR`,`ISC`,`TCP` | — | FAR for this environment |
| `status` | enum | `pending` \| `active` \| `expired` \| `extension_requested` | `pending` | |
| `access_start` | datetime | — | purchase date | UWorld StudyPass: "active ... for a period of three years from your purchase date" ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)) |
| `access_end` | datetime \| null | — | computed | 24 months (Becker single part), 6 months (UWorld FAR), +3 years from purchase with extension possible (StudyPass) ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)) |
| `activated_at` | datetime | — | — | |
| `extension_exam_date` | date \| null | — | null | Proof-of-registration extension target date ([UWorld StudyPass](https://accounting.uworld.com/study-pass/)) |

### Policy
The firm's expense policy (Expensify policy). Purpose: discover valid categories/tags/employees/report fields for expenses and reports.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `policy_id` | string | PK | — | Expensify `policyID`, e.g., `0123456789ABCDEF` ([Expensify API](https://integrations.expensify.com/)) |
| `name` | string | required | — | e.g., "Meridian & Co LLP Policy" |
| `output_currency` | string | ISO 4217 | `USD` | `policyList[].outputCurrency` ([Expensify API](https://integrations.expensify.com/)) |
| `plan` | enum | `team` \| `corporate` | `corporate` | `policyList[].type` ([Expensify API](https://integrations.expensify.com/)) |
| `owner` | string | email | — | `policyList[].owner` |
| `categories` | object[] | see Reference Data | — | `{name, enabled, maxExpenseAmount?, areCommentsRequired?, glCode?}` ([Expensify API](https://integrations.expensify.com/)) |
| `tags` | object[] | see Reference Data | — | `{name, glCode?, enabled?}` ([Expensify API](https://integrations.expensify.com/)) |
| `employees` | object[] | — | — | `{email, role, submitsTo}` ([Expensify API](https://integrations.expensify.com/)) |
| `tax` | object | — | default 0 | `{rates:[{rate, name, rateID}], default}` ([Expensify API](https://integrations.expensify.com/)) |

### Expense
One expense transaction (the CPA course purchase). Purpose: record the reimbursable amount in the firm's system.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `transaction_id` | string | PK | — | Expensify `transactionID` ([Expensify API](https://integrations.expensify.com/)) |
| `employee_email` | string | email | — | `employeeEmail` |
| `merchant` | string | required | — | e.g., "Becker CPA Review" |
| `amount` | int | cents, >0 | — | Expensify `amount` "in cents" ([Expensify API](https://integrations.expensify.com/)) |
| `currency` | string | ISO 4217 | `USD` | |
| `date` | date | yyyy-mm-dd | — | Expensify `created`/`date` "format yyyy-mm-dd" |
| `category` | string | must exist in policy | — | e.g., "Professional Development" |
| `tag` | string \| null | must exist in policy | null | |
| `comment` | string \| null | required if category requires | null | |
| `reimbursable` | bool | — | `true` | Expensify `reimbursable` boolean ([Expensify API](https://integrations.expensify.com/)) |
| `billable` | bool | — | `false` | |
| `report_id` | string \| null | FK → Report | null | Can be attached later via `reportID` |
| `policy_id` | string | FK → Policy | — | |
| `external_id` | string \| null | — | null | Expensify `externalID` "unique, custom string" |

### Report
Expense report holding one or more expenses. Purpose: advance the reimbursement workflow.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `report_id` | string | PK, format `R...` | — | e.g., `R006AseGxMka` ([Expensify API](https://integrations.expensify.com/)) |
| `title` | string | required | — | `report.title` |
| `policy_id` | string | FK → Policy | — | |
| `employee_email` | string | email | — | report owner |
| `status` | enum | `OPEN` \| `SUBMITTED` \| `APPROVED` \| `REIMBURSED` \| `ARCHIVED` | `OPEN` | Expensify `reportState` values; "respectively match the statuses 'Open', 'Processing', 'Approved', 'Reimbursed' and 'Closed' on the website" ([Expensify API](https://integrations.expensify.com/)) |
| `total_cents` | int | computed | — | Sum of attached expense amounts |
| `fields` | object | — | — | `report.fields` custom report fields (e.g., `reason`) |
| `created_at` | datetime | — | — | |

## 4. Tools

All 23 tools. Catalog/purchase/activation tool parameters and behavior are grounded in the vendors' public storefront behavior; reimbursement tools reproduce the Expensify Integration Server jobs exactly.

### Catalog & comparison
1. **`list_vendors`** — Discover vendors. Returns Vendor list with `vendor_id`, `name`, `free_trial_days`, `pass_guarantee_text`, `financing_options`. Serves as identifier discovery (vendor_id).
2. **`list_products`** — List CPA review packages. Params: `vendor_id` (optional), `section` (optional, e.g., `FAR`), `package_type` (optional). Returns Product rows with list/sale price, access, textbooks, features. Discovery of product_id.
3. **`get_product`** — Product detail incl. `features`, `included_bonuses`, `pass_guarantee`, `discount_code`. Params: `product_id`.
4. **`compare_products`** — Side-by-side comparison of 2–4 products: list price vs sale price, discount, access duration, textbooks, pass guarantee, feature presence matrix, included bonuses. Params: `product_ids[]` (2–4). Errors: `PRODUCT_NOT_FOUND`, `TOO_MANY_PRODUCTS`.

### Purchase
5. **`create_order`** — Create an order in status `created`. Params: `customer_id`, `product_id`, `discount_code` (optional), `payment_method` (`card`|`flex_pay`|`affirm`), `financing_plan` (optional). Behavior: validates discount code (UWorld `ELITE2299` style, single use, not combinable per Becker "promotions cannot be combined with other offers" ([Becker courses](https://www.becker.com/cpa-review/courses))); if sale price exists it is auto-applied; computes `total_cents`; rejects `flex_pay` financing of Concierge without down payment ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro)). Errors: `INVALID_DISCOUNT_CODE`, `DISCOUNT_COMBINATION_NOT_ALLOWED`, `PRODUCT_NOT_FOUND`, `CUSTOMER_NOT_FOUND`, `FINANCING_NOT_AVAILABLE`.
6. **`pay_order`** — Process payment. Params: `order_id`, `card_token` (required when `payment_method=card`), `flex_pay_plan` (e.g., `6-month`,`12-month`; adds processing fee up to $119 per [Becker courses](https://www.becker.com/cpa-review/courses)). Behavior: marks order `paid`, sets `paid_at`; adds `processing_fee_cents` for Flex Pay; rejects paying an already-paid/cancelled order. Errors: `ORDER_NOT_FOUND`, `ORDER_NOT_PAYABLE`, `PAYMENT_DECLINED`, `FLEX_PAY_PLAN_INVALID`.
7. **`get_order`** — Verify order state incl. totals, payment method, status, timestamps. Params: `order_id`.
8. **`list_orders`** — Customer order history. Params: `customer_id`, `status` (optional).
9. **`cancel_order`** — Recovery path: cancel a `created` order, or refund a `paid` order within the vendor's window (Becker "allows refunds up to 10 days from purchase" per [cpaexam.com](https://www.cpaexam.com/best-cpa-review-courses/becker-cpa-review/) and "Try Risk Free for 14-Days" [Becker Pro](https://www.becker.com/cpa-review/bundles/pro)). Params: `order_id`, `reason` (optional). Behavior: `created` → `cancelled`; `paid` → `refunded` if ≤10 days since `paid_at`; rejects refund if an active entitlement exists or window passed. Errors: `ORDER_NOT_FOUND`, `REFUND_WINDOW_EXPIRED`, `ENTITLEMENT_EXISTS`, `ORDER_NOT_CANCELLABLE`.

### Activation
10. **`create_vendor_account`** — Register the vendor account used for activation (Becker account creation/login at cpa.becker.com ([Becker getting started](https://www.becker.com/cpa-review/getting-started))). Params: `vendor_id`, `customer_id`, `email`. Behavior: creates VendorAccount; rejects duplicate email per vendor. Errors: `ACCOUNT_EXISTS`, `VENDOR_NOT_FOUND`.
11. **`activate_purchase`** — Activate a paid order's course access on a vendor account. Params: `order_id`, `vendor_account_id`. Behavior: requires order `paid`; creates Entitlement for the order's section (`FAR`); `access_start` = purchase date (StudyPass "active ... from your purchase date" ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/))); `access_end` = access_start + access window (24 months Becker single part / 6 months UWorld FAR / 3 years UWorld StudyPass unlimited; Becker unlimited packages use 36-month deactivation horizon ([Becker getting started](https://www.becker.com/cpa-review/getting-started))); sets status `active`. Errors: `ORDER_NOT_FOUND`, `ORDER_NOT_PAID`, `ACCOUNT_VENDOR_MISMATCH`, `ENTITLEMENT_EXISTS`.
12. **`get_entitlement`** — Verify activation effect: status, section, `access_start`, `access_end`. Params: `entitlement_id`.
13. **`list_entitlements`** — List a customer's entitlements by vendor/status. Params: `customer_id`, `status` (optional).
14. **`request_access_extension`** — Recovery path for expiring/expired StudyPass access. Params: `entitlement_id`, `exam_registration_date` (required). Behavior: only for UWorld unlimited entitlements; eligibility mirrors StudyPass criteria (registered to retake; extension "through your exam date" ([UWorld StudyPass](https://accounting.uworld.com/study-pass/), [UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/))); sets status `extension_requested`, extends `access_end` to `exam_registration_date`. Becker unlimited: reactivation path noted in rules. Errors: `ENTITLEMENT_NOT_FOUND`, `EXTENSION_NOT_ELIGIBLE`, `EXAM_DATE_INVALID`.

### Firm reimbursement (Expensify reproduction)
15. **`list_policies`** — Reproduces Policy List Getter (`type=get`, `inputSettings.type=policyList`). Returns `policyList` with `id`, `name`, `outputCurrency`, `type`, `owner`, `role`. Params: `user_email` (optional). Discovery of `policy_id`.
16. **`get_policy`** — Reproduces Policy Getter (`type=get`, `inputSettings.type=policy`, `fields:["categories","tags","employees","tax","reportFields"]`). Params: `policy_id`. Returns `policyInfo` (verbatim shape below). Discovery of valid `category`/`tag`/`submitsTo` inputs.
17. **`create_expense`** — Reproduces Expense Creator (`type=create`, `inputSettings.type=expenses`). Params: `employee_email`, `transaction_list[]` each `{created, currency, merchant, amount(cents), external_id?, category?, tag?, billable?, reimbursable?, comment?, report_id?, policy_id?, tax?}`. Behavior: validates category/tag exist and are enabled in the policy; enforces category `maxExpenseAmount` and `areCommentsRequired`; returns `transactionList` with `transactionID`s. Errors: `MALFORMED_DATE` (410-style "Expected format is yyyy-MM-dd"), `CATEGORY_INVALID`, `COMMENT_REQUIRED`, `MAX_AMOUNT_EXCEEDED`.
18. **`create_report`** — Reproduces Report Creator (`type=create`, `inputSettings.type=report`). Params: `policy_id`, `employee_email`, `title`, `fields` (optional), `expenses[]` (optional inline `{date, currency, merchant, amount}`). Returns `{responseCode: 200, reportName, reportID}`. Creates report in `OPEN` with expenses. Errors: `NOT_AUTHORIZED` ("Not authorized to authenticate as user ..."), `POLICY_NOT_FOUND`.
19. **`submit_report`** — Advance `OPEN → SUBMITTED` (matching web status "Processing"; the `reportState` filter supports `SUBMITTED` ([Expensify API](https://integrations.expensify.com/))). Params: `report_id`. Behavior: validates report has ≥1 expense, validates required categories/comments and per-category maxes. Errors: `REPORT_NOT_FOUND`, `REPORT_HAS_NO_EXPENSES`, `POLICY_VIOLATION`, `REPORT_NOT_SUBMITTABLE`.
20. **`approve_report`** — Manager approval `SUBMITTED → APPROVED` by the report's `submitsTo` employee (Expensify approval routing via `ManagerEmail`/`submitsTo` ([Expensify API](https://integrations.expensify.com/))); APPROVED is the required precondition for the API's only supported transition. Params: `report_id`, `approver_email`. Errors: `REPORT_NOT_FOUND`, `APPROVER_NOT_AUTHORIZED`, `REPORT_NOT_APPROVABLE`.
21. **`mark_reimbursed`** — Reproduces Report Status Updater (`type=update`, `inputSettings.type=reportStatus`, `status:"REIMBURSED"`, `paymentSource`). Params: `report_ids[]`, `payment_source` (1–100 chars, e.g., `ADP`). Behavior: only `APPROVED` reports transition; others are reported in `skippedReports`; response may be `200` or `207` partial success. Errors: `STATUS_NOT_SUPPORTED` (410, e.g., if status ≠ REIMBURSED), `REPORT_NOT_FOUND`.
22. **`export_report`** — Reproduces Report Exporter (`type=file`, `inputSettings.type=combinedReportData`). Params: `report_ids[]` (or `start_date`/`end_date`), `report_state` (optional, one of OPEN/SUBMITTED/APPROVED/REIMBURSED/ARCHIVED), `file_extension` (`csv`|`json`|`xml`|`xlsx`, default `csv`), `file_basename` (optional). Returns `{filename, responseMessage:"OK", responseCode:200}`. Discovery of filename for download.
23. **`download_file`** — Reproduces Downloader (`type=download`). Params: `file_name`, `file_system` (`integrationServer` default). Returns file content (e.g., CSV report export).

**Excluded peripheral source operations (rationale):** Expensify Policy Creator, Policy Updater (categories/tags/report fields), Expense Rules, Employee Updater, Domain Cards Getter, Reconciliation, Tag Approvers, SFTP/email `onFinish` actions — all admin/provisioning surface not needed by the candidate-reimbursement core flow; Becker/UWorld MyAccount admin endpoints, discipline-switch-by-phone ($299), Deep Dive Workshops/FAF1/ITF support-product upsells, CPE subscription management, boot-camp event registration — peripheral to compare/purchase/activate/reimburse.

## 5. State & Rules

**Order lifecycle** — `created` (payment pending) → `paid` (pay_order) → possibly `cancelled` (before payment) or `refunded` (≤10 days after `paid_at`, per Becker refund terms ([cpaexam.com](https://www.cpaexam.com/best-cpa-review-courses/becker-cpa-review/)) and 14-day risk-free offer ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro))). Refund rejected if any active entitlement exists on the order.

**Discount rules** — Sale prices are auto-applied when present (Becker Labor Day Sale: Pro $2,499, Pro+ $2,698, Concierge $4,999 ([Becker courses](https://www.becker.com/cpa-review/courses)); UWorld FAR+ $799, FAR $699 ([UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/))). Discount codes (e.g., UWorld `ELITE2299`) are single-use per order and **cannot be combined** with other offers, per Becker "These promotions cannot be combined with other offers" ([Becker courses](https://www.becker.com/cpa-review/courses)). Becker fine print: promotional pricing is "not available to students whose firm or organization pays ... directly to Becker" — in this environment Fernando pays personally and is reimbursed, so sale pricing applies.

**Financing rules** — Becker Flex Pay is 0% interest; 6/12-month plans on all CPA packages, 24-month only on Advantage/Premium; one-time non-refundable processing fee up to $119 (up to $199 per Pro page); Concierge Flex Pay requires a down payment and phone order ([Becker courses](https://www.becker.com/cpa-review/courses), [Becker Pro](https://www.becker.com/cpa-review/bundles/pro)). UWorld offers Affirm installments (e.g., Premier "Starting at $181/mo with Affirm" ([UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/))).

**Entitlement/access rules** — Access begins at purchase date, not activation date (UWorld: "active ... for a period of three years from your purchase date" ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/))). Windows: Becker single-part 24 months ([Becker single-part](https://www.becker.com/cpa-single-part-courses)); UWorld FAR 6 months ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)); UWorld FAR+/Elite-Unlimited "unlimited" via StudyPass = 3 years from purchase with extension on proof of upcoming exam registration, extended through the exam date ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/), [UWorld StudyPass](https://accounting.uworld.com/study-pass/)); Becker unlimited packages may be deactivated after 36 months and reactivated by calling Becker support (877-272-3926) ([Becker getting started](https://www.becker.com/cpa-review/getting-started)).

**Pass guarantee rules** — Becker Pro/Pro+: $1,000 pass guarantee = $250 per exam part, conditions include completing 80% of videos/MCQs/TBSs per module and scoring 50%+ on simulated/mini exams; eligible 12 months from purchase, US only ([Becker Pro](https://www.becker.com/cpa-review/bundles/pro), [UWorld price comparison](https://accounting.uworld.com/cpa-review/cpa-courses/price-comparison/)); Becker pass-guarantee policy refunds 25% of purchase price per section, up to 100%, minus shipping/Flex Pay fee ([Becker pass guarantee](https://www.becker.com/pass-guarantee-policy)). UWorld Elite-Unlimited+: up to $1,000 ($250/section), refund eligibility window ~18 months from purchase ([UWorld price comparison](https://accounting.uworld.com/cpa-review/cpa-courses/price-comparison/)).

**Report state machine (Expensify)** — `OPEN → SUBMITTED → APPROVED → REIMBURSED` and `ARCHIVED`; `reportState` values "respectively match the statuses 'Open', 'Processing', 'Approved', 'Reimbursed' and 'Closed' on the website" ([Expensify API](https://integrations.expensify.com/)). The API's Report Status Updater supports **only** marking `APPROVED` reports as `REIMBURSED`; any other reports are returned in `skippedReports` ([Expensify API](https://integrations.expensify.com/)).

**Expense/report policy rules** — Amounts are integers **in cents** ([Expensify API](https://integrations.expensify.com/)); dates are `yyyy-mm-dd` (malformed date → 410 "Expected format is yyyy-MM-dd"). Categories must exist and be enabled on the policy; categories with `areCommentsRequired=true` need a comment; categories with `maxExpenseAmount` reject expenses above the cap ([Expensify API](https://integrations.expensify.com/) Policy Getter/Updater). A report must contain ≥1 expense before submission; approval must come from the employee's `submitsTo`/`ManagerEmail` ([Expensify API](https://integrations.expensify.com/)).

**CPA exam reference rules** — Passing score is 75 on a 0–99 scale, each section 50% MCQs/50% TBSs ([NASBA](https://nasba.org/exams/cpaexam/scores/)); FAR section = 66 MCQs + 8 TBSs ([UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/)).

## 6. Reference Data

**Vendors** (source: [Becker Pro](https://www.becker.com/cpa-review/bundles/pro), [UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/)):
| vendor_id | name | free_trial_days | pass_guarantee | financing |
|---|---|---|---|---|
| `becker` | Becker CPA Review | 14 | Pro/Pro+ $1,000 ($250/part); Concierge full money-back | Flex Pay 6/12/24-month (0%) |
| `uworld` | UWorld Roger CPA Review | free trial | Elite-Unlimited+ up to $1,000 ($250/section) | Affirm |

**Products** (prices from [Becker courses](https://www.becker.com/cpa-review/courses), [Becker single-part](https://www.becker.com/cpa-single-part-courses), [UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/), [UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/), [UWorld price comparison](https://accounting.uworld.com/cpa-review/cpa-courses/price-comparison/)):
| product_id | vendor | name | type | sections | access | list | sale | textbooks | pass_guarantee |
|---|---|---|---|---|---|---|---|---|---|
| `becker-pro` | becker | Pro | full | AUD,FAR,REG + 1 discipline | unlimited | 384500 | 249900 | print_ebook | $1,000 |
| `becker-pro-plus` | becker | Pro+ | full | AUD,FAR,REG + 1 discipline | unlimited | 404400 | 269800 | print_ebook | $1,000 |
| `becker-concierge` | becker | Concierge | full | AUD,FAR,REG + all disciplines | unlimited | 634900 | 499900 | print_ebook | 100% money-back |
| `becker-advantage` | becker | Advantage | full | AUD,FAR,REG + 1 discipline | 24 months | 249900 | 249900 | print_ebook | none |
| `becker-far-single` | becker | Financial (FAR) Exam Review | single_section | FAR | 24 months | 84900 | 84900 | print_ebook | none |
| `uworld-elite-plus` | uworld | Elite-Unlimited+ | full | AUD,FAR,REG + 3 disciplines | unlimited (StudyPass) | 389900 | 229900 | print_ebook | $1,000 |
| `uworld-elite` | uworld | Elite-Unlimited | full | AUD,FAR,REG + 1 discipline | unlimited (StudyPass) | 389900 | 229900 | print_ebook | none |
| `uworld-premier` | uworld | Premier | full | AUD,FAR,REG + 1 discipline | 18 months | 349900 | 199900 | ebook_only | none |
| `uworld-far-plus` | uworld | FAR+ | single_section | FAR | unlimited (StudyPass) | 99900 | 79900 | print_ebook | none |
| `uworld-far` | uworld | FAR | single_section | FAR | 6 months | 89900 | 69900 | ebook_only | none |

**Feature flags** (used in `features`, from [Becker Pro](https://www.becker.com/cpa-review/bundles/pro), [UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/), [UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/)): `video_lectures` (Becker 1,000+/190 hrs; UWorld 1,400+), `mcq_bank` (Becker 9,500+; UWorld 9,000+), `task_based_simulations` (Becker 500+; UWorld 500+), `ai_assistant` (Becker "Newt™", UWorld "UAsk™"), `adaptive_practice` (Becker "Adapt2U"), `study_planner`, `flashcards`, `mobile_app`, `mock_exams` (Becker 2 sim + 3 mini per section; UWorld 2 full mocks per core section), `live_classes` (Becker LiveOnline; UWorld boot camps — FAR+ only), `tutoring` (Becker 5 success coaching + 5 one-on-one sessions), `cpe_subscription` (Becker 1-year; UWorld Elite+ 1-year Surgent CPE).

**Discount codes** — `ELITE2299` → Elite-Unlimited/Elite-Unlimited+ at $2,299 ([UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/), `discountcode/ELITE2299?pid=1174`); Becker sale auto-applied at checkout (no code, "Cannot be combined with other offers" ([Becker courses](https://www.becker.com/cpa-review/courses))).

**Exam sections** — Core: `AUD`, `FAR`, `REG`; Discipline: `BAR`, `ISC`, `TCP` (CPA Evolution, [Becker single-part](https://www.becker.com/cpa-single-part-courses)). FAR = 66 MCQs + 8 TBSs, 50/50 weighting, pass ≥ 75 ([UWorld courses](https://accounting.uworld.com/cpa-review/cpa-courses/), [NASBA](https://nasba.org/exams/cpaexam/scores/)).

**Firm policy — "Meridian & Co LLP" (`policy_id` e.g., `0123456789ABCDEF`)** — `corporate`, output `USD`, owner `admin@meridian-cpa.com`. Categories (Expensify shape ([Expensify API](https://integrations.expensify.com/))): `Professional Development` (maxExpenseAmount 500000, comments required), `Exam & Licensing Fees` (maxExpenseAmount 250000), `Transportation` (250000), `Meals` (100000, comments required), `Lodging` (400000), `Technology` (200000), `Office Supplies` (100000), `Other` (disabled). Tags: `CPA Program`, `Client:Acme`, `Client:Globex`. Tax: default rate 0 (`rateID` `id_TAX_OPTION_0`), plus `Standard 0%`. Employees: `fernando.ortiz@meridian-cpa.com` (role user, submitsTo `maria.lopez@meridian-cpa.com`), `maria.lopez@meridian-cpa.com` (role admin), `admin@meridian-cpa.com` (role admin, owner).

## 7. Response Examples

Verbatim Expensify shapes ([Expensify API](https://integrations.expensify.com/)):

**create_report** (Report Creator):
```json
{ "responseCode": 200, "reportName": "Name of the report", "reportID": "R006AseGxMka" }
```
Error: `{ "responseMessage": "Not authorized to authenticate as user user@domain.com", "responseCode": 500 }`

**create_expense** (Expense Creator):
```json
{ "responseCode": 200, "transactionList": [
  { "amount": 1234, "merchant": "Name Of Merchant 1", "created": "2016-01-01", "transactionID": "6720309558248016", "currency": "USD" },
  { "amount": 2211, "merchant": "Name Of Merchant 2", "created": "2016-01-31", "transactionID": "6720309558248017", "currency": "CAD" } ] }
```
Error: `{ "responseMessage": "Malformed date '16-01-01'. Expected format is yyyy-MM-dd", "responseCode": 410 }`

**mark_reimbursed** (Report Status Updater) — success:
```json
{ "responseCode": 200, "reportIDs": [ "R006AseGxMka", "R00bCluvcO4T" ] }
```
Partial success (207): `{ "responseCode": 207, "reportIDs": ["R00bCluvcO4T"], "skippedReports": [ { "reason": "Report is in status 'Open'", "reportID": "R006AseGxMka" } ], "failedReports": [ { "reason": "Internal error", "reportID": "R002bGmt16ac" } ] }`
Validation error: `{ "responseMessage": "Status 'APPROVED' is not supported", "responseCode": 410 }`

**get_policy** (Policy Getter) — `policyInfo` excerpt:
```json
{ "responseCode": 200, "policyInfo": {
  "0123456789ABCDEF": {
    "categories": [ { "name": "Professional Development", "enabled": true }, { "name": "Other", "enabled": false } ],
    "tags": [ { "glCode": "", "name": "CPA Program", "enabled": true } ],
    "tax": { "default": "id_TAX_OPTION_0", "rates": [ { "rate": 0, "name": "Standard 0%", "rateID": "id_TAX_OPTION_0" } ] },
    "employees": [ { "email": "fernando.ortiz@meridian-cpa.com", "role": "user", "submitsTo": "maria.lopez@meridian-cpa.com" },
                   { "email": "maria.lopez@meridian-cpa.com", "role": "admin" } ] } } }
```

**list_policies** (Policy List Getter):
```json
{ "policyList": [ { "outputCurrency": "USD", "owner": "admin@meridian-cpa.com", "role": "admin", "name": "Meridian & Co LLP Policy", "id": "0123456789ABCDEF", "type": "corporate" } ], "responseCode": 200 }
```

**export_report / download_file** (Report Exporter / Downloader):
```json
{ "filename": "is_reconciliation_5429137734434770049.csv", "responseMessage": "OK", "responseCode": 200 }
```
Downloaded CSV (template sample): `Merchant,Original Amount,Category,Report number,Expense number\nBecker CPA Review,84900,Exam & Licensing Fees,R001,...`

**Catalog product listing** (shaped from [Becker courses](https://www.becker.com/cpa-review/courses)/[UWorld FAR](https://accounting.uworld.com/cpa-review/cpa-courses/far/)):
```json
{ "product_id": "uworld-far-plus", "vendor_id": "uworld", "name": "FAR+", "package_type": "single_section",
  "exam_sections": ["FAR"], "access_months": "unlimited", "textbooks": "print_ebook",
  "list_price_cents": 99900, "sale_price_cents": 79900, "discount_code": null,
  "features": ["video_lectures","mcq_bank","task_based_simulations","ai_assistant","study_planner","mock_exams","flashcards","mobile_app","live_classes"],
  "pass_guarantee": false, "included_bonuses": ["2 full FAR mock exams", "FAR Boot Camps"] }
```

**compare_products** (Becker Pro vs UWorld FAR+ vs Becker FAR single, condensed):
```json
{ "comparison": [
  { "attribute": "Price (sale)", "becker-pro": "$2,499", "uworld-far-plus": "$799", "becker-far-single": "$849" },
  { "attribute": "Access", "becker-pro": "Unlimited (36-mo horizon)", "uworld-far-plus": "3-yr StudyPass", "becker-far-single": "24 months" },
  { "attribute": "MCQs", "becker-pro": "9,500+", "uworld-far-plus": "9,000+ (all sections)", "becker-far-single": "FAR library" },
  { "attribute": "Textbooks", "becker-pro": "Print + digital", "uworld-far-plus": "Print + eBook", "becker-far-single": "Print + digital" } ] }
```

**Order + entitlement lifecycle example** (grounded in [Becker Pro](https://www.becker.com/cpa-review/bundles/pro), [Becker courses](https://www.becker.com/cpa-review/courses), [UWorld StudyPass](https://accounting.uworld.com/study-pass/)):
```json
{ "order_id": "ORD-1042", "customer_id": "CUST-fernando", "product_id": "uworld-far-plus", "vendor_id": "uworld",
  "list_price_cents": 99900, "discount_cents": 20000, "processing_fee_cents": 0, "total_cents": 79900,
  "payment_method": "card", "status": "paid", "paid_at": "2026-03-02T14:05:00Z" }
```
```json
{ "entitlement_id": "ENT-778", "order_id": "ORD-1042", "section": "FAR", "status": "active",
  "access_start": "2026-03-02T14:05:00Z", "access_end": "2029-03-02T14:05:00Z", "activated_at": "2026-03-02T14:12:00Z" }
```