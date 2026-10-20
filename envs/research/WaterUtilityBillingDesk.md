## 1. Direction

**WaterUtilityBillingDesk** — the meter-to-cash customer-billing desk of a single mid-size municipal water utility (~60,000 metered accounts, ~21 billing cycles): service addresses and meters, rate classes, meter reads, bill generation, payments and reversals, adjustments, late fees, payment plans, ten-day termination notices and medical/hardship holds.

The gap it fills: the catalogue has consumer **bank** servicing (`DepositAccountServicingCore`), **card** servicing (`ConsumerCreditCardServicingDesk`), **property** management (`PropertyManagementDesk`) and **payables** (`PayablesDesk`), but no **municipal utility revenue/commodity billing** system — nobody bills a metered *commodity* from a validated meter read, applies a fixed-charge/inclining-block tariff, and then runs the regulated delinquency→notice→protection→termination→restoration ladder that utility billing operators live in.

## 2. Overview

The desk owns the revenue cycle of one water utility: **Customer** → **ServiceAddress (premise)** → **Account** (the billing agreement at a premise, carrying a rate class) → **MeterRead** → **Bill** (`Bill` + charge lines) → **FinancialTransaction** ledger (bills, payments, adjustments, penalties, deposits) → the delinquency ladder (**ShutoffNotice**, **HardshipHold**, **PaymentPlan**) → outbound **ServiceOrder** requests to the field-services department (final read, re-read, meter test, shutoff, restoration) whose results come back as records. Reference layer: **UtilityProfile** (clock + jurisdictional parameters), **RateClass** (fixed charge + inclining-block commodity tiers + surcharges), **Meter**/premise projections, and shipped lookup tables.

Modelled on the Oracle Utilities Customer Care and Billing / Customer to Meter (CC&B / C2M) object model — Person, Account, Premise, Service Point, Device, Read, Bill, Financial Transaction, Payment Event, Adjustment, Service Order (*Oracle Utilities CC&B Object Model* and *C2M REST API* documentation) — with SAP IS-U billing-class semantics (Contract Account → Installation → Meter Reading → Billing Document, *SAP IS-U Billing documentation*), rate design from *AWWA M1, Water Rates and Charges*, and the regulated termination/medical-protection/winter-moratorium and payment-plan regime of a state utility commission (52 Pa. Code Chapters 56 and 14; N.J.A.C. 14:3-3A; Wis. Admin. Code PSC 185), with low-income assistance per LIHEAP/LIHWAP conventions (*ACF LIHEAP*, *HHS/ACF LIHWAP program guidance*). Every parameter is shipped as data in `UtilityProfile`, so the numeric windows are configurable per jurisdiction rather than hard-coded.

## 3. Entities

### 3.1 UtilityProfile (singleton)
Purpose: identity, the single clock `today` every derived date is computed against (sibling-environment convention, e.g. `BankProfile.today`, `DeskProfile.today`), and every jurisdictional window/limit as a parameter (modelled on the "adjustment/termination parameter" concept in Oracle CC&B and the per-state utility rules cited in §5).

| field | type | constraints | default | description |
|---|---|---|---|---|
| utility_id | string | PK, e.g. `WU-MILL-001` | — | Utility identifier |
| utility_name | string | — | `Millbrook Water Authority` | Legal name printed on bills |
| psc_jurisdiction | string | state code | `PA` | Commission whose termination rules apply |
| currency | string | ISO 4217 | `USD` | All money is USD, 2 decimals |
| uom_default | string | enum | `CCF` | Billing unit (hundred cubic feet) |
| today | date | ISO `YYYY-MM-DD` | `2026-02-21` | The simulated clock |
| business_day_calendar | object | — | — | Holiday list + weekend definition used for deadline math |
| billing_cycle_count | int | 1–31 | `21` | Number of read/bill routes |
| bill_due_days | int | ≥1 | `21` | Days from bill date to due date |
| late_fee_rate_percent | decimal | 0–2.0 | `1.5` | Monthly penalty on the delinquent balance |
| late_fee_grace_days | int | ≥0 | `21` | Days after due date before the penalty is assessed |
| late_fee_minimum | decimal | ≥0 | `2.00` | Penalty floor |
| notice_days_before_termination | int | ≥10 | `10` | Written notice lead time |
| prohibited_termination_weekdays | array | — | `["SATURDAY","SUNDAY","FRIDAY"]` | Days service may not be shut off |
| prohibited_termination_before_holiday | bool | — | `true` | No termination the day before a holiday |
| minimum_arrearage_for_notice | decimal | ≥0 | `50.00` | Arrearage floor before a notice may issue |
| medical_protection_days | int | ≥1 | `30` | Days protected per medical certification |
| medical_protection_max_days | int | ≥0 | `90` | Cumulative protection cap |
| moratorium_start / moratorium_end | date (`MM-DD`) | — | `12-01` / `03-31` | Winter moratorium window for protected classes |
| moratorium_basis | array | — | `["LIHEAP_ENROLLED","CRT_RECIPIENT"]` | Who the moratorium covers |
| reconnect_fee | decimal | ≥0 | `45.00` | Restoration charge |
| returned_payment_fee | decimal | ≥0 | `25.00` | Dishonoured-payment charge |
| deposit_residential_multiplier | decimal | ≥0 | `2.0` | Residential deposit = multiplier × average monthly bill |
| deposit_commercial_months | int | ≥0 | `2` | Non-residential deposit = months of average bill |
| deposit_interest_rate_percent | decimal | ≥0 | `1.0` | Annual interest credited on held deposits |
| max_consecutive_estimated_reads | int | 0–3 | `2` | Third period must be an actual read |
| high_read_review_percent | int | ≥100 | `200` | Usage over this % of trailing average flags review |
| budget_billing_trueup_month | int | 1–12 | `4` | Month the budget-billing true-up settles |
| plan_min_down_payment_percent | int | 0–100 | `25` | Minimum down payment on an installment plan |
| plan_max_installments | int | ≥1 | `24` | Maximum plan term |
| adjustment_auto_approval_limit | decimal | ≥0 | `500.00` | Adjustments above this need a supervisor code |
| final_bill_refund_days | int | ≥0 | `30` | Days to refund a credit balance after close |
| estimated_charge_for_unread | decimal | ≥0 | `12.00` | Default CCF assumed for an off-cycle final estimate |

### 3.2 Customer
Counterparty master (CC&B `Person`). One customer may hold several accounts (landlord with multiple premises).

| field | type | constraints | default | description |
|---|---|---|---|---|
| customer_id | string | PK, `C-` + 8 digits | — | e.g. `C-10048217` |
| customer_type | string | enum `account_type` | `RESIDENTIAL` | Drives deposit and protection rules |
| first_name / last_name | string | — | — | Person name |
| organization_name | string | nullable | — | For commercial/municipal accounts |
| display_name | string | derived | — | Name used on bills and notices |
| email | string | nullable | — | e-Bill delivery |
| phone_primary | string | masked | — | `(570) 555-0134` |
| mailing_address | object | — | — | `{line1,line2,city,state,postal_code}` |
| language_preference | string | enum | `EN` | Notice language (EN/ES) |
| tax_id_masked | string | nullable | — | `***-**-4417` |
| liheap_enrolled | bool | — | `false` | Low-income energy/water assistance enrolment |
| lifeline_protected | bool | — | `false` | Third-party-notification / protected class flag |
| third_party_notify | object | nullable | — | `{name, address, phone}` third-party notice recipient |
| paperless | bool | — | `false` | Suppress printed bill |
| status | string | `ACTIVE`/`INACTIVE` | `ACTIVE` | — |
| created_at | datetime | ISO 8601 UTC | now | — |

### 3.3 ServiceAddress (premise / service point)
Shared identifier family with the field-services department (premise and meter ids are the interchange keys).

| field | type | constraints | default | description |
|---|---|---|---|---|
| premise_id | string | PK, 10 digits | — | e.g. `5312004127` |
| address_line1 / address_line2 | string | — | — | — |
| city / state / postal_code | string | — | — | — |
| service_area | string | enum | `DIST_2` | Pressure zone/district |
| route_code | string | e.g. `R-07A` | — | Meter-reading route |
| billing_cycle | int | 1–21 | — | Read/bill cycle |
| premise_type | string | enum `premise_type` | `SINGLE_FAMILY` | Drives default rate class |
| unit_number | string | nullable | — | For multi-family |
| owner_customer_id | string | FK Customer | — | Property owner (liable if landlord agreement) |
| occupancy | string | `OWNER_OCCUPIED`/`TENANT`/`VACANT` | — | Tenant/landlord liability |
| service_status | string | `ACTIVE`/`SUSPENDED`/`INACTIVE`/`VACANT` | `ACTIVE` | Water service state |
| fire_service_flag | bool | — | `false` | Private fire line |
| irrigation_only_flag | bool | — | `false` | Seasonal/irrigation service |
| critical_customer_flag | bool | — | `false` | Hospital/school/nursing home — extra notice rules |
| meter_id | string | FK Meter | — | Currently installed meter |
| latitude / longitude | decimal | — | — | — |

### 3.4 Meter (read-only projection of the field-services meter inventory)
Owned by `MeterFieldServiceDesk`; mirrored here so billing completes self-contained (only reads, install date and size matter for rating).

| field | type | constraints | default | description |
|---|---|---|---|---|
| meter_id | string | PK, `M-` + 7 digits | — | e.g. `M-4471902` |
| meter_number | string | unique | — | Printed on the meter body |
| premise_id | string | FK ServiceAddress | — | Where installed |
| size_inches | decimal | 0.625/1/2/3/4/6 | — | Service size (drives minimum charge) |
| meter_type | string | `POSITIVE_DISPLACEMENT`/`COMPOUND`/`TURBINE`/`ULTRASONIC` | — | — |
| uom | string | enum `uom_code` | `CCF` | Register unit |
| multiplier | int | ≥1 | `1` | Register multiplier applied to the read |
| install_date | date | — | — | — |
| last_test_date | date | — | — | Accuracy test (field-services duty) |
| amr_enabled | bool | — | `true` | AMI/AMR — reads arrive as `AMI` source |
| status | string | `IN_SERVICE`/`OUT_OF_SERVICE`/`FAULTY`/`REMOVED` | `IN_SERVICE` | Faulty blocks billing from reads |
| owner_department | string | — | `MeterFieldServiceDesk` | Provenance marker |

### 3.5 RateClassReference (rate schedule)
AWWA M1 rate design: fixed customer charge + inclining-block commodity charge + explicit surcharges; tiers are effective-dated (tariff change) and the account stores the class assigned.

| field | type | constraints | default | description |
|---|---|---|---|---|
| rate_class_id | string | PK | — | `RC-RES1` |
| name | string | — | — | `RES-1 Residential General Service` |
| customer_class | string | enum `account_type` | `RESIDENTIAL` | Eligible account types |
| uom | string | enum `uom_code` | `CCF` | — |
| effective_date / expiration_date | date | — | — | Tariff window |
| status | string | `ACTIVE`/`SUPERSEDED`/`PENDING` | `ACTIVE` | — |
| fixed_charge | decimal | ≥0 | `14.75` | Monthly customer charge |
| tiers | array | ≥1 tier | see RD-2 | `[{tier, from_units, to_units(null=∞), rate_per_unit}]` |
| minimum_bill | decimal | ≥0 | `18.00` | Floor applied after rating |
| fire_protection_charge | decimal | ≥0 | `0.00` | Private fire line charge |
| surcharges | array | — | see RD-2 | `[{code, description, basis: PERCENT_OF_COMMODITY|PER_ACCOUNT|PER_UNIT, value}]` |
| budget_billing_eligible | bool | — | `true` | May enrol in levelized billing |
| deposit_multiplier_override | decimal | nullable | — | Overrides the profile multiplier |
| seasonal_periods | array | nullable | — | e.g. irrigation surcharge Jun–Sep |

### 3.6 Account
The core record and primary state machine (CC&B Account + Service Agreement collapsed into one operator-facing object).

| field | type | constraints | default | description |
|---|---|---|---|---|
| account_id | string | PK, 10 digits | — | e.g. `1000248730` |
| customer_id | string | FK Customer | — | Billing party |
| premise_id | string | FK ServiceAddress | — | Service location |
| rate_class_id | string | FK RateClassReference | — | Assigned tariff |
| account_type | string | enum `account_type` | `RESIDENTIAL` | — |
| service_status | string | `PENDING`/`ACTIVE`/`SUSPENDED`/`CLOSED` | `PENDING` | Lifecycle state |
| landlord_agreement | bool | — | `false` | Owner liable for tenant usage |
| start_date | date | — | — | Service start / move-in |
| stop_date | date | nullable | — | Service end / move-out |
| billing_cycle | int | 1–21 | premise cycle | Read/bill cycle |
| deposit_required | bool | — | derived | Assessment at opening |
| deposit_held | decimal | ≥0 | `0.00` | Deposit on hand |
| deposit_interest_accrued | decimal | ≥0 | `0.00` | — |
| autopay | object | — | `{enabled:false}` | `{enabled, method, masked_account, day}` |
| budget_billing | object | — | `{enrolled:false}` | `{enrolled, levelized_amount, enrolled_date, trueup_month}` |
| paperless | bool | — | `false` | — |
| tax_exempt | bool | — | `false` | Municipal accounts |
| mailing_address | object | nullable | — | Overrides premise address |
| notes | string | nullable | — | — |
| last_bill_id | string | nullable | — | — |
| last_bill_date | date | nullable | — | — |
| next_read_date | date | nullable | derived | — |
| delinquency_stage | string | enum `delinquency_stage` | `CURRENT` | Drives ladder actions |
| open_notice_id | string | nullable | — | Active ShutoffNotice |
| active_hold_ids | array | — | `[]` | Active HardshipHolds |
| active_plan_id | string | nullable | — | Active PaymentPlan |
| created_at / updated_at | datetime | ISO 8601 UTC | now | — |

### 3.7 MeterRead
The commodity quantity that billing consumes; validated on entry (CC&B `Read`/`Measuring Component` semantics).

| field | type | constraints | default | description |
|---|---|---|---|---|
| read_id | string | PK, `RD-` + 10 digits | — | e.g. `RD-6000987654` |
| meter_id | string | FK Meter | — | — |
| premise_id | string | FK ServiceAddress | — | — |
| account_id | string | FK Account | — | — |
| read_date | date | ≤ today+1 | — | — |
| read_source | string | enum `read_source` | — | `AMI`/`FIELD`/`CUSTOMER`/`ESTIMATE`/`OFF_CYCLE` |
| read_type | string | enum `read_type` | `ACTUAL` | ACTUAL/ESTIMATED/CUSTOMER/FINAL/OFF_CYCLE |
| prior_reading / current_reading | int | current ≥ prior unless rollover | — | Register values |
| usage | int | ≥0 | derived | `(current−prior) × multiplier` |
| uom | string | enum `uom_code` | `CCF` | — |
| multiplier | int | ≥1 | `1` | Copied from Meter |
| validation | object | — | `{}` | `{high_read:bool, low_read:bool, zero_use:bool, rollover:bool, messages:[]}` |
| status | string | `VALIDATED`/`PENDING_REVIEW`/`BILLED`/`VOID`/`REJECTED` | `VALIDATED` | — |
| service_order_id | string | nullable | — | Set when produced by a field order |
| estimated_of_read_id | string | nullable | — | Links an estimate to the read it replaces |
| created_at | datetime | ISO 8601 UTC | now | — |

### 3.8 Bill
Immutable once FINAL; only `status` and the reversal link change afterwards.

| field | type | constraints | default | description |
|---|---|---|---|---|
| bill_id | string | PK, `BL-` + 10 digits | — | e.g. `BL-4009812345` |
| account_id | string | FK Account | — | — |
| bill_type | string | `REGULAR`/`FINAL`/`OFF_CYCLE`/`REBILL`/`PENALTY`/`BUDGET_TRUEUP` | `REGULAR` | — |
| status | string | `DRAFT`/`FINAL`/`VOID`/`REBILLED` | `DRAFT` | — |
| bill_date | date | ≤ today | today | — |
| due_date | date | bill_date + `bill_due_days` | derived | — |
| period_start / period_end | date | ordered, ≤ today | — | Service period |
| days | int | ≥1 | derived | — |
| read | object | — | — | `{read_id, read_date, read_type, read_source, prior_reading, current_reading, usage, uom, estimated}` |
| rate_class_id | string | FK | account's class | — |
| charge_lines | array | ≥1 | — | `[{line_number, charge_code, description, quantity, unit, rate, amount}]` |
| usage_total / usage_uom | decimal/string | — | derived | Total billed quantity |
| subtotal | decimal | ≥0 | derived | Sum of charge lines |
| minimum_bill_applied | bool | — | `false` | True when minimum_bill lifts the subtotal |
| previous_balance | decimal | — | `0.00` | Arrears carried onto the bill |
| payments_applied | decimal | — | `0.00` | — |
| late_fee | decimal | ≥0 | `0.00` | — |
| adjustments | decimal | signed | `0.00` | — |
| total_due | decimal | — | derived | `subtotal + previous_balance − payments_applied + late_fee + adjustments` |
| amount_due_now | decimal | ≥0 | derived | Arrears-excluded current amount (some tariffs) |
| currency | string | `USD` | `USD` | — |
| void_reason_code / void_note | string | required on void | — | — |
| rebill_of_bill_id | string | nullable | — | Link for a corrected bill |
| rendered_date | date | nullable | — | Print/e-delivery date |
| created_at | datetime | ISO 8601 UTC | now | — |

### 3.9 FinancialTransaction (account ledger)
The single audit ledger; every money movement posts here (CC&B `Financial Transaction`).

| field | type | constraints | default | description |
|---|---|---|---|---|
| transaction_id | string | PK, `FT-` + 8 digits | — | `FT-88014522` |
| account_id | string | FK Account | — | — |
| ft_type | string | enum `transaction_type` | — | `BILL`/`PAYMENT`/`ADJUSTMENT`/`LATE_FEE`/`DEPOSIT`/`DEPOSIT_INTEREST`/`RETURNED_PAYMENT`/`NSF_FEE`/`RECONNECT_FEE`/`MISC_CHARGE`/`REFUND`/`WRITE_OFF`/`BUDGET_TRUEUP` |
| amount | decimal | signed | — | Positive = charge, negative = credit |
| currency | string | `USD` | `USD` | — |
| posting_date / effective_date | date | — | today | — |
| due_date | date | nullable | — | Bills and penalty items |
| status | string | `POSTED`/`REVERSED`/`PENDING` | `POSTED` | — |
| open_amount | decimal | ≥0 | — | Unapplied/unpaid remainder |
| aging_bucket | string | enum `aging_bucket` | — | Computed at read time |
| reference | object | — | — | `{bill_id, payment_id, adjustment_id, plan_id, notice_id, service_order_id}` |
| description | string | — | — | Customer-facing text |
| reversed_by_transaction_id | string | nullable | — | — |
| created_by | string | — | `desk_operator` | — |

### 3.10 Payment
| field | type | constraints | default | description |
|---|---|---|---|---|
| payment_id | string | PK, `PMT-` + 10 digits | — | `PMT-7000123456` |
| account_id | string | FK Account | — | — |
| amount | decimal | >0 | — | — |
| payment_date | date | ≤ today | today | Tender date |
| posted_date | date | — | today | — |
| method | string | enum `payment_method` | — | ACH/CARD/CASH/CHECK/… |
| channel | string | `COUNTER`/`MAIL`/`ONLINE`/`IVR`/`KIOSK`/`AUTOPAY`/`LOCKBOX` | — | — |
| check_number | string | nullable | — | — |
| masked_account | string | nullable | — | `****4417` |
| confirmation_number | string | — | generated | — |
| status | string | `SETTLED`/`PENDING`/`RETURNED`/`REVERSED` | `SETTLED` | — |
| applications | array | — | — | `[{bill_id, transaction_id, amount_applied}]` |
| unapplied_amount | decimal | ≥0 | `0.00` | Credit on account |
| return_code / return_reason | string | nullable | — | `R01` insufficient funds, `R09` uncollected |
| reversed_by_payment_id | string | nullable | — | — |
| created_at | datetime | ISO 8601 UTC | now | — |

### 3.11 Adjustment
Credits/debits with a controlled reason catalogue and a supervisor-approval gate.

| field | type | constraints | default | description |
|---|---|---|---|---|
| adjustment_id | string | PK, `ADJ-` + 7 digits | — | `ADJ-0005521` |
| account_id | string | FK Account | — | — |
| adjustment_type | string | `CREDIT`/`DEBIT` | — | — |
| amount | decimal | >0 | — | Sign is applied from `adjustment_type` |
| reason_code | string | enum `adjustment_reason` | — | See RD-3 |
| reason_note | string | required for most codes | — | Free text on the bill/ledger |
| effective_date | date | ≤ today | today | — |
| related_bill_id | string | nullable | — | Leak/high-bill adjustments |
| related_service_order_id | string | nullable | — | Meter-error adjustments |
| approver_code | string | nullable | — | Required above `adjustment_auto_approval_limit`; validated against the supervisor roster |
| status | string | `POSTED`/`PENDING_APPROVAL`/`DENIED`/`REVERSED` | — | — |
| created_at | datetime | ISO 8601 UTC | now | — |

### 3.12 ShutoffNotice
| field | type | constraints | default | description |
|---|---|---|---|---|
| notice_id | string | PK, `NTC-YYYY-` + 6 digits | — | `NTC-2026-000418` |
| account_id | string | FK Account | — | — |
| notice_type | string | enum `notice_type` | `TEN_DAY` | — |
| issue_date | date | = today | today | — |
| delivery_method | string | `FIRST_CLASS_MAIL`/`CERTIFIED_MAIL`/`PERSONAL_SERVICE`/`POSTED` | `FIRST_CLASS_MAIL` | — |
| served_date | date | nullable | — | Actual delivery |
| amount_due_at_issue | decimal | ≥ `minimum_arrearage_for_notice` | — | — |
| cutoff_date | date | ≥ issue_date + notice days; never prohibited day | derived | Earliest lawful termination date |
| hearing_rights_deadline | date | nullable | derived | Customer's right to contest |
| status | string | `ISSUED`/`SERVED`/`PAID_IN_FULL`/`CANCELLED`/`SUPPRESSED`/`SHUT_OFF`/`VOID` | `ISSUED` | — |
| protection_check | object | — | — | `{checked_at, protected:bool, reasons:[]}` |
| service_order_id | string | nullable | — | Field order executing the shutoff |
| cancellation_reason | string | nullable | — | — |
| regulatory_citation | string | — | from profile | e.g. `52 Pa. Code § 56.11` |

### 3.13 HardshipHold (medical / protected-status hold)
| field | type | constraints | default | description |
|---|---|---|---|---|
| hold_id | string | PK, `HLD-` + 6 digits | — | `HLD-000273` |
| account_id | string | FK Account | — | — |
| hold_type | string | enum `hold_type` | — | MEDICAL_CERTIFICATION/HARDSHIP/LIHEAP/LIHWAP/BANKRUPTCY/DISPUTE/WEATHER_MORATORIUM/ACTIVE_DUTY |
| reason | string | required | — | — |
| certifying_provider | object | nullable | — | `{name, license_number, npi, phone}` — medical holds only |
| certification_date | date | ≤ today | — | — |
| start_date / expiry_date | date | expiry > start | start=today | `expiry = start + medical_protection_days` |
| cumulative_days_used | int | ≤ `medical_protection_max_days` | `0` | Cumulative protection across renewed certifications |
| documentation_ref | string | nullable | — | Scanned certification reference |
| status | string | `ACTIVE`/`EXPIRED`/`RELEASED` | `ACTIVE` | — |
| release_reason | string | nullable | — | — |
| related_notice_id | string | nullable | — | Notice suppressed by this hold |

### 3.14 PaymentPlan
| field | type | constraints | default | description |
|---|---|---|---|---|
| plan_id | string | PK, `PLAN-` + 6 digits | — | `PLAN-000918` |
| account_id | string | FK Account | — | — |
| plan_type | string | `INSTALLMENT_ARREARS`/`DEFERRED_PAYMENT`/`BUDGET_BILLING`/`MEDICAL_PLAN` | — | — |
| status | string | `ACTIVE`/`COMPLETED`/`DEFAULTED`/`CANCELLED` | `ACTIVE` | — |
| arrearage_amount | decimal | >0 | — | Debt being amortised |
| down_payment | decimal | ≥ `plan_min_down_payment_percent` × arrearage | — | — |
| down_payment_paid_date | date | nullable | — | — |
| installment_amount | decimal | >0 | derived | — |
| installment_count | int | 1–`plan_max_installments` | — | — |
| installments_paid | int | ≥0 | `0` | — |
| frequency | string | `MONTHLY`/`SEMI_MONTHLY`/`WEEKLY` | `MONTHLY` | — |
| first_due_date / next_due_date | date | — | — | — |
| missed_installments | int | ≥0 | `0` | Default at 2 consecutive misses |
| default_date | date | nullable | — | — |
| installment_schedule | array | length = count | — | `[{number, due_date, amount, status, paid_date, payment_id}]` |
| created_at | datetime | ISO 8601 UTC | now | — |

### 3.15 ServiceOrderRequest (outbound to the field-services department)
The only cross-department hand-off; results return as updates plus spans of created MeterReads or account state changes.

| field | type | constraints | default | description |
|---|---|---|---|---|
| service_order_id | string | PK, `SO-` + 6 digits | — | `SO-0001342` |
| account_id | string | FK Account | — | — |
| premise_id | string | FK ServiceAddress | — | — |
| meter_id | string | FK Meter | — | — |
| order_type | string | enum `service_order_type` | — | FINAL_READ/METER_REREAD/METER_TEST/METER_SWAP/LEAK_INVESTIGATION/SHUT_OFF/RESTORE_SERVICE/AMR_REPAIR |
| priority | string | `ROUTINE`/`URGENT`/`EMERGENCY` | `ROUTINE` | — |
| reason | string | required | — | — |
| related_notice_id | string | nullable | — | Required for SHUT_OFF |
| requested_date | date | = today | today | — |
| scheduled_date | date | nullable | derived (next route day) | — |
| status | string | `REQUESTED`/`SCHEDULED`/`IN_PROGRESS`/`COMPLETED`/`CANCELLED` | `REQUESTED` | — |
| crew_id | string | nullable | — | — |
| completion_date | date | nullable | — | — |
| result_code | string | nullable | — | enum `service_order_result` |
| completion_notes | string | nullable | — | — |
| resulting_read_id | string | nullable | — | — |
| resulting_meter_id | string | nullable | — | Set on meter swap |
| billable_charges | array | — | `[]` | `[{charge_code, description, amount}]` posted to the next bill |

### 3.16 Deadline (derived, never stored)
`{deadline_id, category, entity_type, entity_id, obligation, basis_date, due_date, days_remaining, status: UPCOMING|DUE_TODAY|OVERDUE|SATISFIED, consequence, rule}`.

## 4. Tools (30)

Names are snake_case; every tool returns the desk's JSON conventions (§7).

**Bootstrap / reference**
1. `get_utility_profile()` — *UC0*: returns `UtilityProfile` including `today`, the holiday calendar and every window/limit. No params. Every downstream date reads from this. Errors: none.
2. `get_reference_data(table=None)` — discovery of controlled vocabularies (`PD-1..PD-n`) for building valid payloads: `account_type`, `premise_type`, `read_source`, `read_type`, `payment_method`, `adjustment_reason`, `hold_type`, `notice_type`, `service_order_type`, `transaction_type`, `aging_bucket`, `delinquency_stage`, `billing_cycle`, `service_order_result`, `deadline_type`, `holiday_calendar`, `supervisor_roster`, `uom_code`. Errors: `UNKNOWN_REFERENCE_TABLE`.
3. `list_rate_classes(customer_class, uom, effective_on, status)` — tariff discovery for assignment and for verifying a tier structure before billing. Returns rate classes with tiers and surcharges. Errors: `INVALID_DATE`.

**Counterparty / premises**
4. `search_service_addresses(address_query, route_code, billing_cycle, premise_type, meter_id, include_inactive, page, page_size)` — find premise ids (the shared key with field services) for account creation, notices and service orders. Returns paged `premises[]`. Errors: `INVALID_PAGE`.
5. `get_customer(customer_id, query, include_accounts)` — read a customer and (optionally) their account summary; also serves as a name/address search when `query` is given. Errors: `CUSTOMER_NOT_FOUND`.
6. `create_customer(customer_type, first_name, last_name, organization_name, email, phone_primary, mailing_address, language_preference, tax_id_masked, liheap_enrolled, third_party_notify)` — onboard a new billing party; returns `customer_id`. Errors: `DUPLICATE_CUSTOMER`, `VALIDATION_ERROR`.

**Account lifecycle**
7. `search_accounts(customer_id, address_query, account_number, service_status, billing_cycle, delinquency_stage, balance_due_min, page, page_size)` — the operator work queue (delinquency runs, cycle runs). Returns paged accounts with a live balance/delinquency summary. Errors: `INVALID_PAGE`.
8. `get_account(account_id, include)` — full read-back: account, customer, premise, meter, rate class, deposit, balance/aging, delinquency + protections, last bill/payment, active plan, open notice, active holds, `recent_reads[]` (last 12), `recent_transactions[]`. The verification path after every mutation. Errors: `ACCOUNT_NOT_FOUND`.
9. `create_account(customer_id, premise_id, rate_class_id, account_type, start_date, landlord_agreement, autopay, budget_billing, deposit_waived)` — open service; validates the premise is not already actively billed, assigns the premise's route/cycle, assesses deposit (deposit = multiplier × trailing-average bill, or waived for good credit/landlord agreement), posts any deposit transaction, sets `service_status=PENDING` and emits the first-read deadline. Errors: `PREMISE_ALREADY_BILLED`, `CUSTOMER_NOT_FOUND`, `RATE_CLASS_INELIGIBLE`, `PREMISE_NOT_FOUND`.
10. `update_account(account_id, rate_class_id, mailing_address, autopay, budget_billing, paperless, language_preference, landlord_agreement, tax_exempt, notes)` — amend an active account (tariff change, autopay enrolment, budget-billing enrolment with levelized amount = trailing 12-month average, mailing-address correction). Errors: `ACCOUNT_CLOSED`, `RATE_CLASS_INELIGIBLE`, `PLAN_ACTIVE_CONFLICT` (budget billing cannot co-exist with an arrears installment plan).
11. `close_account(account_id, stop_date, close_reason, final_read_id, forwarding_address, apply_deposit)` — end service: requires/orders a FINAL read (or estimates at `estimated_charge_for_unread`), suppresses any open shutoff notice, issues the FINAL `Bill` applying the held deposit and any credit balance, opens the `final_bill_refund_days` refund clock, sets `service_status=CLOSED`. Errors: `ACCOUNT_ALREADY_CLOSED`, `OPEN_SERVICE_ORDER_EXISTS`, `NO_VALID_FINAL_READ`.

**Reads & billing**
12. `record_meter_read(meter_id, premise_id, read_date, current_reading, read_source, read_type, service_order_id, note)` — validate and accept a read: sequence check against the prior read, rollover detection, high/low/zero-use flags against the trailing 12-month average (`high_read_review_percent`), reject a duplicate read for the same date, cap consecutive estimates at `max_consecutive_estimated_reads`, compute `usage = (current − prior) × multiplier`. Errors: `READ_OUT_OF_SEQUENCE`, `DUPLICATE_READ`, `HIGH_READ_REQUIRES_REVIEW`, `ESTIMATE_LIMIT_REACHED`, `METER_NOT_IN_SERVICE`, `METER_NOT_FOUND`.
13. `generate_bill(account_id, bill_type, period_start, period_end, read_id, use_estimate, dry_run)` — the meter-to-cash core: select the validated read covering the period (or an estimate), rate it against the account's `RateClass` (fixed charge + tiers + surcharges + `minimum_bill`), carry previous balance, apply unapplied payments/credits, add any late fee, produce `charge_lines`, a `due_date` and a `FINAL` bill plus its `BILL` financial transaction; sets the read `status=BILLED` and updates `delinquency_stage`. `dry_run=true` returns the computed bill without posting. Errors: `ACCOUNT_NOT_ACTIVE`, `BILL_PERIOD_OVERLAP`, `NO_VALID_READ`, `READ_ALREADY_BILLED`, `METER_NOT_IN_SERVICE`.
14. `get_bill(bill_id, account_id, status, include_charge_lines)` — read one bill, or list an account's bills when `account_id` is supplied together with optional `status`. Returns the bill with its charge lines, read, and void/rebill links. Errors: `BILL_NOT_FOUND`.
15. `void_bill(bill_id, reason_code, reason_note, rebill)` — reversal path: void a bill whose transaction has no payment applied (payments must be reversed or transferred first), release its read for rebilling, post the reversing transaction; with `rebill=true` immediately regenerates a corrected bill linked by `rebill_of_bill_id`. Errors: `BILL_NOT_VOIDABLE`, `PAYMENT_APPLIED_TO_BILL`, `BILL_ALREADY_VOID`.

**Money**
16. `record_payment(account_id, amount, method, channel, payment_date, check_number, masked_account, apply_to_bill_ids, source)` — post funds, allocate oldest-charge-first across open charges (or to the specified bills), spill the excess to `unapplied_amount` as an account credit, cancel any open shutoff notice paid in full, and advance `delinquency_stage`. Errors: `ACCOUNT_NOT_FOUND`, `INVALID_PAYMENT_METHOD`, `AMOUNT_EXCEEDS_OPEN_BALANCE` (only when `apply_to_bill_ids` is explicit and over-allocated), `ACCOUNT_CLOSED`.
17. `reverse_payment(payment_id, reason_code, return_code, effective_date, reinstate_notice)` — recovery for returned/dishonoured payments: reverse the applications, restore the balances and aging, post the `returned_payment_fee`, and (default) restore the previously cancelled shutoff notice with a recomputed cutoff date. Errors: `PAYMENT_NOT_FOUND`, `PAYMENT_ALREADY_REVERSED`, `PAYMENT_NOT_REVERSIBLE`.
18. `create_adjustment(account_id, adjustment_type, amount, reason_code, reason_note, effective_date, related_bill_id, related_service_order_id, approver_code)` — post a credit/debit (leak adjustment, high-bill review, metering error, goodwill, deposit applied, rebate); above `adjustment_auto_approval_limit` an `approver_code` from the shipped supervisor roster with sufficient limit is required; posts the ledger transaction and reduces the open balance. Errors: `ADJUSTMENT_APPROVAL_REQUIRED`, `INVALID_APPROVER`, `APPROVAL_LIMIT_EXCEEDED`, `REASON_NOTE_REQUIRED`.
19. `list_account_transactions(account_id, from_date, to_date, ft_type, status, include_reversed, page, page_size)` — the ledger verification path (bills, payments, adjustments, penalties, deposits) with aging buckets and running totals. Errors: `ACCOUNT_NOT_FOUND`, `INVALID_DATE_RANGE`.

**Delinquency ladder**
20. `get_account_balance(account_id, as_of_date)` — derived delinquency view: current charges, past due, aging buckets, unapplied credits, deposit held, total due, due date, days past due, `delinquency_stage`, `shutoff_eligible` with the full list of protective reasons (active hold, moratorium, LIHEAP/LIHWAP, bankruptcy, dispute, critical-customer flag, arrearage below the minimum), and the next lawful cutoff date. Errors: `ACCOUNT_NOT_FOUND`.
21. `assess_late_fees(billing_cycle, account_ids, as_of_date, dry_run)` — the penalty run: for every account with a balance past due beyond `late_fee_grace_days`, compute `late_fee_rate_percent` × delinquent balance (floor `late_fee_minimum`, and never assessed while a bankruptcy or dispute hold is active), post a `LATE_FEE` transaction and a `PENALTY` bill, advance `delinquency_stage`. Returns `{assessed, total_assessed, skipped:[{account_id, reason}]}`. Errors: `INVALID_CYCLE`.
22. `issue_shutoff_notice(account_id, notice_type, delivery_method, amount_due, hearing_rights, override_reason)` — issue the regulated written notice, but only after the protection check: arrearage ≥ `minimum_arrearage_for_notice`, no active HardshipHold, not in the moratorium window for a protected class, no bankruptcy/dispute stay, no open payment plan in good standing. Computes `cutoff_date` as the first day that is neither a prohibited weekday nor a holiday nor the day before a holiday, sets `status=ISSUED`, files the service order deadline and the hearing-rights deadline. Errors: `ACCOUNT_PROTECTED`, `ARREARAGE_BELOW_MINIMUM`, `NOTICE_ALREADY_OPEN`, `ACCOUNT_NOT_ACTIVE`.
23. `cancel_shutoff_notice(notice_id, cancellation_reason, cancel_date, note)` — recovery/cure path: cancel on full payment, plan enrolment, hold placement, error, or bankruptcy filing; clears the account's `open_notice_id` and cancels the pending shutoff service order. Errors: `NOTICE_NOT_FOUND`, `NOTICE_ALREADY_CLOSED`, `INVALID_CANCELLATION_REASON`.
24. `place_hardship_hold(account_id, hold_type, reason, certifying_provider, certification_date, duration_days, documentation_ref, notice_id)` — record a medical certification, hardship, LIHEAP/LIHWAP enrolment, bankruptcy stay or winter-moratorium protection; validates the provider licence format for `MEDICAL_CERTIFICATION`, enforces the cumulative `medical_protection_max_days` cap, suppresses/cancels the referenced open notice, and blocks notice issuance until expiry. Errors: `INVALID_HOLD_TYPE`, `PROVIDER_LICENCE_REQUIRED`, `PROTECTION_CAP_REACHED`, `HOLD_ALREADY_ACTIVE`.
25. `release_hardship_hold(hold_id, release_reason, release_date)` — end a hold early or mark it expired; the account becomes eligible for a new notice on the next day that is not a prohibited day. Errors: `HOLD_NOT_FOUND`, `HOLD_ALREADY_RELEASED`.
26. `create_payment_plan(account_id, plan_type, arrearage_amount, down_payment, installment_count, frequency, first_due_date, notes)` — establish an amortisation agreement: validate down payment ≥ `plan_min_down_payment_percent`, term ≤ `plan_max_installments`, no active plan, no bankruptcy; generate the installment schedule, cancel any open shutoff notice, set `active_plan_id`, and (for `BUDGET_BILLING`) set the levelized amount from the trailing 12-month average. Returns the plan with its schedule. Errors: `PLAN_ALREADY_ACTIVE`, `DOWN_PAYMENT_TOO_LOW`, `TERM_TOO_LONG`, `ARREARAGE_NOT_FOUND`.

**Field hand-off**
27. `request_service_order(account_id, order_type, priority, requested_date, reason, related_notice_id, related_bill_id, notes)` — the only cross-department call: create the outbound work request (final read, re-read, meter test, meter swap, leak investigation, shutoff, restoration, AMR repair). A `SHUT_OFF` requires a `SERVED` notice whose `cutoff_date ≤ requested_date`; a `FINAL_READ` requires `stop_date`. Returns the order with a scheduled window. Errors: `NOTICE_NOT_SERVED`, `CUTOFF_DATE_NOT_REACHED`, `OPEN_ORDER_EXISTS`, `INVALID_ORDER_TYPE`.
28. `record_service_order_result(service_order_id, status, completion_date, crew_id, result_code, completion_notes, reading, meter_id, billable_charges)` — ingest the field result: a completed read creates the linked `MeterRead`; a meter swap rebinds `Meter` to the premise and posts the swap fee; a completed `SHUT_OFF` sets the premise `service_status=SUSPENDED` and the notice `status=SHUT_OFF`; a `RESTORE_SERVICE` sets `ACTIVE`, requires the arrears settled or a plan/hold in place, and posts `reconnect_fee` as a billable charge. Errors: `SERVICE_ORDER_NOT_FOUND`, `INVALID_STATUS_TRANSITION`, `RESTORATION_NOT_AUTHORIZED`, `READ_OUT_OF_SEQUENCE`.

**Audit**
29. `list_deadlines(category, account_id, entity_type, entity_id, due_from, due_to, horizon_days, include_overdue, as_of)` — derived dated-obligation inventory computed on demand against `UtilityProfile.today`: bill due dates, penalty assessment dates, notice cutoff dates, hold expiries, plan installment due/default dates, final-bill refund dates, deposit-refund eligibility, budget-billing true-up, service-order appointments, data deadlines (`deadline_type` in RD-13). Never stored. Errors: `INVALID_HORIZON`.
30. `check_billing_compliance(account_id, as_of_date, horizon_days)` — audit gate returning `violations[]` (termination executed before the notice period elapsed or on a prohibited day; notice issued on a protected account; hold not respected; penalty assessed beyond the grace window or during a stay; payment applied before the statutory posting window; estimated read beyond the cap; plan instalment schedule broken without defaulting the plan; deposit not refunded within the window after close) and `warnings[]` (aging imbalance between the ledger and open charges, unapplied credits older than 90 days, bills left in `DRAFT`, open notice past cutoff with no service order), each with `rule`, `consequence` and `remedy`. Errors: `ACCOUNT_NOT_FOUND`.

**Representative source operations excluded as redundant or peripheral:** CC&B/C2M Person and Premise administration endpoints beyond the customer/premise search we expose; Device/Meter test and AMR-management operations (field-services responsibility); tariff/rate-case filing and rate approval workflow; write-off, bad-debt and collection-agency referral; deposit interest accrual batch; general-ledger/financial-interface posting; IVR/web self-service and hosted-payment-gateway endpoints; canned reporting/analytics endpoints; and the CC&B `GetPersonBySSN`, `C1-BillingCycle` and batch-COBOL control endpoints.

## 5. State & Rules

**Clocks.** Everything derives from `UtilityProfile.today` (sibling convention: `BankProfile.today`, `DeskProfile.today`). No stored due dates are trusted where they can be derived; `list_deadlines` recomputes them. Date arithmetic uses the shipped `business_day_calendar` (weekends + holidays).

**Account lifecycle.** `PENDING` (opened, awaiting first read) → `ACTIVE` → `SUSPENDED` (water off for non-payment; the account stays `ACTIVE` for billing purposes and arrears keep ageing) → `ACTIVE` (restored) → `CLOSED` (final bill issued, deposit applied, refund clock started). Only one account may be actively billed at a premise at a time. Changing `rate_class_id` takes effect at the next bill date, never retroactively. Closing suppresses open notices and blocks new charges except the final bill and the refund.

**Bill lifecycle.** `DRAFT` → `FINAL` (charge lines and totals frozen) → `VOID` (only while no payment is applied to it; the read returns to `VALIDATED` and may be rebilled) or `REBILLED` (a corrected bill references the voided one). One `REGULAR` bill per account per service period; overlapping periods are rejected. `FINAL`/`PENALTY`/`BUDGET_TRUEUP` bills all post a ledger transaction.

**Read & rating rules.** `usage = (current_reading − prior_reading) × multiplier`; a shot meter (`current < prior` and no `FEWER_DIGITS` rollover) is rejected. `high_read` when usage > `high_read_review_percent`% of the trailing 12-bill average → the read enters `PENDING_REVIEW` and cannot be billed until released or replaced by a re-read. `zero_use` on two consecutive periods triggers a leak-investigation service order. Estimates are permitted; a third consecutive estimate is refused until an actual read exists. A read already `BILLED` cannot be billed twice.

**Rating.** `subtotal = fixed_charge + Σ(tier quantity × tier rate) + Σ surcharges + fire_protection_charge`, floored at `minimum_bill`. Tier quantities are apportioned block-by-block across the usage (e.g. 12 CCF = 6 at tier 1 + 6 at tier 2). `PERCENT_OF_COMMODITY` surcharges apply to the commodity (tier) total only.

**Payment application.** Oldest open charge first (CC&B payment-event allocation convention); explicit bill targeting is honoured when supplied; excess becomes an unapplied credit and is not refunded until the account closes. A returned payment (R01/R09) reverses the applications, restores balances and aging, adds `returned_payment_fee`, and — if it had cancelled a shutoff notice — reinstates the notice with a recomputed cutoff date.

**Delinquency ladder** (day offsets anchored on the bill's `due_date`):

| stage | trigger | operator action | deadline opened |
|---|---|---|---|
| `CURRENT` | due_date not passed | — | bill due date |
| `PAST_DUE` | due_date passed | — | — |
| `PENALTY_ASSESSED` | due_date + `late_fee_grace_days` | run `assess_late_fees` | penalty posting |
| `NOTICE_READY` | past due > grace and arrearage ≥ `minimum_arrearage_for_notice` and not protected | `issue_shutoff_notice` | notice issue deadline |
| `NOTICE_ISSUED` | notice `ISSUED` | `request_service_order(SHUT_OFF)` after `cutoff_date` | cutoff date |
| `SHUT_OFF` | field order completed | `RESTRICTED` service | restoration eligibility |
| `RESTORED` | arrears settled or plan/hold in place | restore order | — |

**Termination protections (enforced in `issue_shutoff_notice` and again in `check_billing_compliance`).** No notice where: an `ACTIVE` HardshipHold exists; the customer is `liheap_enrolled`/`lifeline_protected` (or CRT/LIHWAP) inside the `moratorium_start`→`moratorium_end` window; a bankruptcy stay or formal billing dispute is open; the arrearage is below `minimum_arrearage_for_notice`; or a plan is in good standing. The notice must state the amount, the cutoff date, the right to contest it (`hearing_rights_deadline`), and available assistance, and is delivered by `delivery_method`. No termination may be executed on `prohibited_termination_weekdays` (default Friday, Saturday, Sunday), on a holiday, or on the day before a holiday — `cutoff_date` is advanced until it is lawful. Non-payment protection requires the account to be tenant-occupied with a landlord agreement on file (liability shift).

**Medical/hardship holds.** A medical certification requires a provider name and licence number, protects for `medical_protection_days` per certification, and is renewable only while `cumulative_days_used < medical_protection_max_days`. A hold flags the account `protected` for the whole window; an expired hold is superseded automatically, and a new notice may issue on the next lawful day. `BANKRUPTCY` and `DISPUTE` holds also suspend late-fee assessment.

**Payment plans.** Require arrearage > 0, down payment ≥ `plan_min_down_payment_percent` of the arrearage, term ≤ `plan_max_installments`, and no other active plan. Instalments fall due on the schedule dates; two consecutive missed instalments default the plan (`status=DEFAULTED`, full arrearage immediately due, notice ladder resumes). Successful completion sets `COMPLETED` and clears the ladder. `BUDGET_BILLING` plans set a levelized monthly amount from the trailing 12-month average and settle the difference in `budget_billing_trueup_month`.

**Deposits.** Assessed at `create_account` for new customers/commercial accounts (multiplier × trailing average bill, or `deposit_commercial_months`), accrues interest at `deposit_interest_rate_percent` annually, becomes refund-eligible after 12 months of on-time payment, and is applied to the final bill on closure with the residual refunded within `final_bill_refund_days`.

**Cross-entity rules.** A bill cannot be generated without a validated read covering its period (or an explicit estimate); a `SHUT_OFF` order requires a `SERVED` notice past its cutoff date; restoration requires the arrears settled or a plan/hold in place; a credit balance cannot be refunded while the account is open; a closed account accepts no new charges or reads.

## 6. Reference Data

**RD-1 `account_type` / `premise_type` / `uom_code`**
`RESIDENTIAL`, `RESIDENTIAL_LOW_INCOME`, `MULTI_FAMILY_MASTER`, `COMMERCIAL`, `INDUSTRIAL`, `MUNICIPAL`, `IRRIGATION`, `CONSTRUCTION_TEMPORARY`; premises: `SINGLE_FAMILY`, `MULTI_FAMILY`, `COMMERCIAL`, `INDUSTRIAL`, `MUNICIPAL`, `IRRIGATION`, `FIRE_LINE`, `VACANT_LOT`; UOM: `CCF` (hundred cubic feet, default), `GAL`, `KGAL`, `MG` (million gallons).

**RD-2 `rate_class` (12)**
| id | name | fixed | tiers (CCF) | surcharges |
|---|---|---|---|---|
| RC-RES1 | RES-1 Residential General | 14.75 | 6 @ 3.42, 20 @ 4.11, ∞ @ 5.06 | STORMWATER $8.50/account, STATE_ASSESSMENT 2.5% commodity |
| RC-RES2 | RES-2 Low-Income Assist | 9.50 | 6 @ 2.55, 14 @ 3.30, ∞ @ 4.75 | STORMWATER $8.50/account |
| RC-RES3 | RES-3 Multi-Family Master Metered | 22.00 | 30 @ 3.05, ∞ @ 3.85 | STORMWATER $4.25/unit |
| RC-RES4 | RES-4 Residential Seasonal/Irrigation-Only | 18.00 | 10 @ 3.90, ∞ @ 4.85 | Irrigation surcharge Jun 1–Sep 30 |
| RC-COM1 | COM-1 Commercial Small (≤1″) | 24.50 | 10 @ 3.65, ∞ @ 4.45 | STORMWATER per impervious area |
| RC-COM2 | COM-2 Commercial Large (≥2″) | 68.00 | 40 @ 3.20, ∞ @ 4.05 | Demand/size charge |
| RC-IND1 | IND-1 Industrial | 145.00 | 100 @ 2.95, ∞ @ 3.60 | State assessment 2.5% |
| RC-MUN1 | MUN-1 Municipal/Public Authority | 32.00 | 50 @ 2.80, ∞ @ 3.35 | Tax-exempt |
| RC-CON1 | CON-1 Construction/Temporary | 45.00 | 15 @ 5.25, ∞ @ 6.10 | — |
| RC-FIR1 | FIR-1 Private Fire Protection | 12.00 | 0 usage | Fire service charge |
| RC-WHL1 | WHL-1 Wholesale Resale | 210.00 | 250 @ 2.40, ∞ @ 2.90 | — |
| RC-IRR1 | IRR-1 Irrigation (metered, seasonal) | 26.00 | 25 @ 3.45, ∞ @ 4.30 | Seasonal surcharge |

**RD-3 `adjustment_reason` (18)** — `LEAK_ADJUSTMENT`, `HIGH_BILL_REVIEW`, `METER_ERROR`, `BILLING_ERROR`, `ESTIMATE_TRUED_UP`, `TIME_OF_SERVICE_ERROR`, `WRONG_RATE_CLASS`, `GOODWILL_CREDIT`, `LOW_INCOME_ASSISTANCE`, `LIHWAP_BENEFIT`, `DEPOSIT_APPLIED`, `DEPOSIT_INTEREST`, `DEPOSIT_REFUND`, `NSF_REVERSAL`, `COURTESY_CREDIT`, `REBATE`, `PENALTY_REVERSAL`, `BANKRUPTCY_WRITE_OFF`.

**RD-4 `payment_method` (9)** — `ACH`, `CREDIT_CARD`, `DEBIT_CARD`, `CASH`, `CHECK`, `MONEY_ORDER`, `CASHIER_CHECK`, `RETURNED_CHECK_REPLACEMENT`, `THIRD_PARTY_ASSISTANCE` (LIHWAP/charity payment).

**RD-5 `hold_type` (8)** — `MEDICAL_CERTIFICATION`, `HARDSHIP`, `LIHEAP_ENROLLED`, `LIHWAP_ENROLLED`, `BANKRUPTCY`, `DISPUTE`, `WEATHER_MORATORIUM`, `ACTIVE_DUTY`.

**RD-6 `notice_type` (7)** — `COURTESY_REMINDER`, `DELINQUENCY`, `TEN_DAY`, `FINAL_NOTICE`, `DOOR_POSTING`, `FIELD_DISCONNECT_REQUEST`, `RESTORATION_NOTICE`.

**RD-7 `service_order_type` (12)** — `FINAL_READ`, `METER_REREAD`, `METER_TEST`, `METER_SWAP`, `METER_SET`, `METER_PULL`, `LEAK_INVESTIGATION`, `SHUT_OFF`, `RESTORE_SERVICE`, `AMR_REPAIR`, `PRESSURE_CHECK`, `CROSS_CONNECTION_CHECK`.

**RD-8 `read_source` (6) / `read_type` (6) / `service_order_result` (8)** — `AMI`, `AMR_DRIVE_BY`, `FIELD`, `CUSTOMER`, `ESTIMATE`, `OFF_CYCLE`; `ACTUAL`, `ESTIMATED`, `CUSTOMER`, `FINAL`, `OFF_CYCLE`, `ADJUSTED`; results: `READ_OBTAINED`, `METER_ACCESS_DENIED`, `METER_SWAPPED`, `METER_DEFECTIVE`, `LEAK_FOUND`, `NO_LEAK_FOUND`, `SERVICE_DISCONNECTED`, `SERVICE_RESTORED`.

**RD-9 `transaction_type` (15)** — `BILL`, `PAYMENT`, `ADJUSTMENT`, `LATE_FEE`, `DEPOSIT`, `DEPOSIT_INTEREST`, `DEPOSIT_APPLIED`, `RETURNED_PAYMENT`, `NSF_FEE`, `RECONNECT_FEE`, `METER_TEST_FEE`, `METER_SWAP_FEE`, `REFUND`, `BUDGET_TRUEUP`, `WRITE_OFF`.

**RD-10 `aging_bucket` (6)** — `CREDIT`, `CURRENT`, `DAYS_1_30`, `DAYS_31_60`, `DAYS_61_90`, `DAYS_OVER_90`.

**RD-11 `delinquency_stage` (7)** — `CURRENT`, `PAST_DUE`, `PENALTY_ASSESSED`, `NOTICE_READY`, `NOTICE_ISSUED`, `SUSPENDED`, `RESTORED` (see §5 ladder for day offsets).

**RD-12 `billing_cycle` (21)** — cycle 1–21, each `{cycle, route_codes[], read_start_day, read_end_day, bill_date, due_date}`. Cycles are monthly and staggered across the month; e.g. `{cycle: 7, route_codes: ["R-07A","R-07B"], read_start_day: 15, read_end_day: 20, bill_date: "20th", due_date: "+21 days"}`, `{cycle: 12, route_codes:["R-12A"], read_start_day: 1, read_end_day: 5, bill_date:"5th", due_date:"+21 days"}`. Accounts inherit the cycle from their premise route.

**RD-13 `deadline_type` (13)** — `FIRST_READ_DUE`, `BILL_DUE`, `PENALTY_ASSESSMENT`, `DELINQUENCY_NOTICE`, `NOTICE_CUTOFF`, `HEARING_RIGHTS`, `HOLD_EXPIRY`, `PLAN_INSTALLMENT_DUE`, `PLAN_DEFAULT`, `FINAL_BILL_REFUND`, `DEPOSIT_REFUND_ELIGIBLE`, `BUDGET_TRUEUP`, `SERVICE_ORDER_APPOINTMENT`.

**RD-14 `holiday_calendar` (2026, 11 entries)** — Jan 1 New Year's Day, Jan 19 Martin Luther King Jr. Day, Feb 16 Presidents' Day, May 25 Memorial Day, Jul 3 observed Independence Day, Jul 4 Independence Day, Sep 7 Labor Day, Oct 12 Columbus Day, Nov 11 Veterans Day, Nov 26 Thanksgiving, Dec 25 Christmas. Saturdays/Sundays are non-business days; a holiday falling on a weekend is observed on the adjacent weekday for deadline math.

**RD-15 `supervisor_roster` (5)** — `{code: "SUP-1042", name: "R. Alvarez", title: "Billing Supervisor", limit_usd: 500.00}`, `SUP-1187` M. Okafor 1,500.00, `SUP-1223` J. Lindqvist 5,000.00, `SUP-1301` P. Nkemelu 5,000.00, `SUP-1355` D. Whitfield (Revenue Manager) 25,000.00.

**RD-16 `error_code`** — `ACCOUNT_NOT_FOUND`, `ACCOUNT_NOT_ACTIVE`, `ACCOUNT_ALREADY_CLOSED`, `PREMISE_NOT_FOUND`, `PREMISE_ALREADY_BILLED`, `CUSTOMER_NOT_FOUND`, `DUPLICATE_CUSTOMER`, `METER_NOT_FOUND`, `METER_NOT_IN_SERVICE`, `READ_OUT_OF_SEQUENCE`, `DUPLICATE_READ`, `HIGH_READ_REQUIRES_REVIEW`, `ESTIMATE_LIMIT_REACHED`, `NO_VALID_READ`, `READ_ALREADY_BILLED`, `BILL_PERIOD_OVERLAP`, `BILL_NOT_FOUND`, `BILL_NOT_VOIDABLE`, `PAYMENT_APPLIED_TO_BILL`, `PAYMENT_NOT_REVERSIBLE`, `ADJUSTMENT_APPROVAL_REQUIRED`, `INVALID_APPROVER`, `APPROVAL_LIMIT_EXCEEDED`, `ACCOUNT_PROTECTED`, `ARREARAGE_BELOW_MINIMUM`, `NOTICE_NOT_FOUND`, `NOTICE_ALREADY_CLOSED`, `NOTICE_NOT_SERVED`, `CUTOFF_DATE_NOT_REACHED`, `HOLD_NOT_FOUND`, `PROTECTION_CAP_REACHED`, `PROVIDER_LICENCE_REQUIRED`, `PLAN_ALREADY_ACTIVE`, `DOWN_PAYMENT_TOO_LOW`, `SERVICE_ORDER_NOT_FOUND`, `INVALID_STATUS_TRANSITION`, `RESTORATION_NOT_AUTHORIZED`, `RATE_CLASS_INELIGIBLE`, `VALIDATION_ERROR`.

## 7. Response Examples

Money is USD with 2 decimals; usage is integer CCF; dates are `YYYY-MM-DD`; timestamps are ISO 8601 UTC. Envelopes follow the desk's sibling-environment conventions; each field maps to its Oracle CC&B/C2M SDO or SAP IS-U counterpart (noted once per shape).

**7.1 `get_utility_profile` — success**
```json
{
  "utility_id": "WU-MILL-001",
  "utility_name": "Millbrook Water Authority",
  "psc_jurisdiction": "PA",
  "currency": "USD",
  "uom_default": "CCF",
  "today": "2026-02-21",
  "billing_cycle_count": 21,
  "bill_due_days": 21,
  "late_fee_rate_percent": 1.5,
  "late_fee_grace_days": 21,
  "late_fee_minimum": 2.00,
  "notice_days_before_termination": 10,
  "prohibited_termination_weekdays": ["FRIDAY", "SATURDAY", "SUNDAY"],
  "prohibited_termination_before_holiday": true,
  "minimum_arrearage_for_notice": 50.00,
  "medical_protection_days": 30,
  "medical_protection_max_days": 90,
  "moratorium": {"start": "12-01", "end": "03-31", "basis": ["LIHEAP_ENROLLED", "LIHWAP_ENROLLED"]},
  "reconnect_fee": 45.00,
  "returned_payment_fee": 25.00,
  "deposit_residential_multiplier": 2.0,
  "deposit_commercial_months": 2,
  "deposit_interest_rate_percent": 1.0,
  "max_consecutive_estimated_reads": 2,
  "high_read_review_percent": 200,
  "budget_billing_trueup_month": 4,
  "plan_min_down_payment_percent": 25,
  "plan_max_installments": 24,
  "adjustment_auto_approval_limit": 500.00,
  "final_bill_refund_days": 30,
  "business_day_calendar": {"weekend": ["SATURDAY", "SUNDAY"], "holidays": ["2026-05-25", "2026-07-03", "2026-07-04"]},
  "regulatory_reference": "52 Pa. Code Ch. 56 (termination, medical protection), Ch. 14 (winter moratorium, payment plans)"
}
```

**7.2 `get_account` — success (abridged; CC&B Account + Premise + Service Agreement + Payment Event projection)**
```json
{
  "account_id": "1000248730",
  "account_number": "1000248730",
  "account_type": "RESIDENTIAL",
  "service_status": "ACTIVE",
  "start_date": "2019-06-14",
  "billing_cycle": 7,
  "currency": "USD",
  "customer": {"customer_id": "C-10048217", "display_name": "Dana R. Whitfield", "customer_type": "RESIDENTIAL", "liheap_enrolled": false, "lifeline_protected": true},
  "premise": {"premise_id": "5312004127", "address_line1": "418 Ashbury Lane", "city": "Millbrook", "state": "PA", "postal_code": "17041", "route_code": "R-07A", "billing_cycle": 7, "premise_type": "SINGLE_FAMILY", "occupancy": "OWNER_OCCUPIED", "service_status": "ACTIVE", "critical_customer_flag": false},
  "meter": {"meter_id": "M-4471902", "meter_number": "4471902", "size_inches": 0.625, "meter_type": "POSITIVE_DISPLACEMENT", "uom": "CCF", "multiplier": 1, "amr_enabled": true, "status": "IN_SERVICE"},
  "rate_class": {"rate_class_id": "RC-RES1", "name": "RES-1 Residential General Service", "effective_date": "2026-01-01", "fixed_charge": 14.75},
  "deposit": {"deposit_required": false, "deposit_held": 0.00, "deposit_interest_accrued": 0.00},
  "autopay": {"enabled": true, "method": "ACH", "masked_account": "****4417"},
  "budget_billing": {"enrolled": false, "levelized_amount": null},
  "balance": {
    "current_charges": 69.56,
    "past_due": 0.00,
    "unapplied_credit": 0.00,
    "total_due": 69.56,
    "due_date": "2026-03-13",
    "days_past_due": 0,
    "aging": {"CREDIT": 0.00, "CURRENT": 69.56, "DAYS_1_30": 0.00, "DAYS_31_60": 0.00, "DAYS_61_90": 0.00, "DAYS_OVER_90": 0.00}
  },
  "delinquency": {"stage": "CURRENT", "shutoff_eligible": false, "protective_reasons": []},
  "last_bill": {"bill_id": "BL-4009812345", "bill_date": "2026-02-20", "total_due": 69.56, "status": "FINAL"},
  "last_payment": {"payment_id": "PMT-7000123456", "payment_date": "2026-01-09", "amount": 62.18, "method": "ACH", "status": "SETTLED"},
  "active_plan_id": null,
  "open_notice_id": null,
  "active_hold_ids": [],
  "recent_reads": [
    {"read_id": "RD-6000987654", "read_date": "2026-02-18", "read_source": "AMI", "read_type": "ACTUAL", "prior_reading": 1477, "current_reading": 1489, "usage": 12, "uom": "CCF", "status": "BILLED"},
    {"read_id": "RD-6000941188", "read_date": "2026-01-19", "read_source": "AMI", "read_type": "ACTUAL", "prior_reading": 1467, "current_reading": 1477, "usage": 10, "uom": "CCF", "status": "BILLED"}
  ]
}
```

**7.3 `generate_bill` — success (meter-to-cash core; UPC/RU/SA billing analogue)**
```json
{
  "bill_id": "BL-4009812345",
  "account_id": "1000248730",
  "bill_type": "REGULAR",
  "status": "FINAL",
  "bill_date": "2026-02-20",
  "due_date": "2026-03-13",
  "rate_class_id": "RC-RES1",
  "service_period": {"start_date": "2026-01-19", "end_date": "2026-02-18", "days": 31},
  "read": {"read_id": "RD-6000987654", "read_date": "2026-02-18", "read_source": "AMI", "read_type": "ACTUAL", "prior_reading": 1477, "current_reading": 1489, "usage": 12, "uom": "CCF", "estimated": false},
  "charge_lines": [
    {"line_number": 1, "charge_code": "SVC_CHARGE", "description": "Customer charge - 31 days", "quantity": 1, "unit": "MONTH", "rate": 14.75, "amount": 14.75},
    {"line_number": 2, "charge_code": "COMM_TIER_1", "description": "Water usage - first 6 CCF", "quantity": 6, "unit": "CCF", "rate": 3.42, "amount": 20.52},
    {"line_number": 3, "charge_code": "COMM_TIER_2", "description": "Water usage - next 20 CCF", "quantity": 6, "unit": "CCF", "rate": 4.11, "amount": 24.66},
    {"line_number": 4, "charge_code": "STORMWATER", "description": "Storm water management fee", "quantity": 1, "unit": "ACCOUNT", "rate": 8.50, "amount": 8.50},
    {"line_number": 5, "charge_code": "STATE_ASSESSMENT", "description": "State regulatory assessment (2.5% of commodity)", "quantity": 45.18, "unit": "USD", "rate": 0.025, "amount": 1.13}
  ],
  "usage_total": 12,
  "usage_uom": "CCF",
  "subtotal": 69.56,
  "minimum_bill_applied": false,
  "previous_balance": 0.00,
  "payments_applied": 0.00,
  "late_fee": 0.00,
  "adjustments": 0.00,
  "total_due": 69.56,
  "amount_due_now": 69.56,
  "currency": "USD",
  "delinquency_stage": "CURRENT",
  "ledger_transaction_id": "FT-88014522",
  "rebill_of_bill_id": null,
  "created_at": "2026-02-20T06:14:22Z"
}
```

**7.4 `list_account_transactions` — list/pagination envelope**
```json
{
  "account_id": "1000248730",
  "as_of_date": "2026-02-21",
  "currency": "USD",
  "transactions": [
    {"transaction_id": "FT-88014522", "ft_type": "BILL", "bill_id": "BL-4009812345", "description": "Water bill 01/19/2026 - 02/18/2026", "amount": 69.56, "posting_date": "2026-02-20", "due_date": "2026-03-13", "status": "POSTED", "aging_bucket": "CURRENT", "open_amount": 69.56},
    {"transaction_id": "FT-88011209", "ft_type": "PAYMENT", "payment_id": "PMT-7000123456", "description": "ACH payment - thank you", "amount": -62.18, "posting_date": "2026-01-09", "due_date": null, "status": "POSTED", "open_amount": 0.00},
    {"transaction_id": "FT-88009877", "ft_type": "BILL", "bill_id": "BL-4009344811", "description": "Water bill 12/18/2025 - 01/18/2026", "amount": 62.18, "posting_date": "2026-01-05", "due_date": "2026-01-26", "status": "POSTED", "aging_bucket": "DAYS_1_30", "open_amount": 0.00},
    {"transaction_id": "FT-87994210", "ft_type": "LATE_FEE", "bill_id": "BL-4009002774", "description": "Late payment charge (1.5%)", "amount": 2.31, "posting_date": "2025-12-17", "due_date": "2025-12-17", "status": "POSTED", "open_amount": 0.00},
    {"transaction_id": "FT-87988114", "ft_type": "ADJUSTMENT", "adjustment_id": "ADJ-0005521", "description": "Leak adjustment - underground line repair", "amount": -34.10, "posting_date": "2025-11-21", "status": "POSTED", "open_amount": 0.00}
  ],
  "totals": {"charges": 415.22, "payments": -372.11, "adjustments": -34.10, "late_fees": 2.31},
  "page": 1,
  "page_size": 25,
  "total": 41,
  "has_more": true
}
```

**7.5 `record_payment` — success (payment event + allocation)**
```json
{
  "payment_id": "PMT-7000198442",
  "account_id": "1000248730",
  "amount": 69.56,
  "currency": "USD",
  "method": "ACH",
  "channel": "AUTOPAY",
  "payment_date": "2026-03-06",
  "posted_date": "2026-03-06",
  "confirmation_number": "CNF-20260306-004184",
  "status": "SETTLED",
  "applications": [
    {"bill_id": "BL-4009812345", "transaction_id": "FT-88014522", "amount_applied": 69.56}
  ],
  "unapplied_amount": 0.00,
  "account_effect": {
    "previous_total_due": 69.56,
    "new_total_due": 0.00,
    "new_past_due": 0.00,
    "delinquency_stage": "CURRENT",
    "shutoff_notice_cancelled": null
  },
  "created_at": "2026-03-06T11:02:44Z"
}
```

**7.6 `get_account_balance` — success, delinquent account (drives the notice ladder)**
```json
{
  "account_id": "1000388114",
  "as_of_date": "2026-02-21",
  "customer_id": "C-10071990",
  "service_status": "ACTIVE",
  "current_charges": 41.29,
  "past_due": 101.01,
  "unapplied_credit": 0.00,
  "total_due": 142.30,
  "due_date": "2026-01-26",
  "days_past_due": 26,
  "aging": {"CREDIT": 0.00, "CURRENT": 41.29, "DAYS_1_30": 101.01, "DAYS_31_60": 0.00, "DAYS_61_90": 0.00, "DAYS_OVER_90": 0.00},
  "delinquency_stage": "PENALTY_ASSESSED",
  "late_fee_last_assessed": {"date": "2026-02-16", "amount": 2.16},
  "deposit_held": 150.00,
  "shutoff_eligible": false,
  "protective_reasons": [
    {"type": "MORATORIUM_WINDOW", "basis": "LIHEAP_ENROLLED", "window_end": "2026-03-31", "citation": "52 Pa. Code Ch. 14 winter moratorium"}
  ],
  "next_lawful_cutoff_date": "2026-04-01",
  "open_notice_id": null,
  "active_hold_ids": [],
  "active_plan_id": null
}
```

**7.7 `issue_shutoff_notice` — protected-account error**
```json
{
  "error": {
    "code": "ACCOUNT_PROTECTED",
    "message": "A ten-day notice cannot be issued for account 4009211887: an active medical certification hold protects service through 2026-03-12.",
    "details": {
      "account_id": "4009211887",
      "amount_due": 88.14,
      "protective_reasons": [
        {"type": "MEDICAL_CERTIFICATION", "hold_id": "HLD-000273", "start_date": "2026-02-10", "expiry_date": "2026-03-12", "certifying_provider": {"name": "L. Ferrante, MD", "license_number": "PA-MD-448211"}}
      ],
      "earliest_lawful_notice_date": "2026-03-13",
      "regulatory_reference": "52 Pa. Code § 56.15 (medical emergency protection)"
    },
    "request_id": "req_01HZX8N4K2Q7",
    "timestamp": "2026-02-21T14:02:11Z"
  }
}
```

**7.8 `record_meter_read` — validation error (high read held for review)**
```json
{
  "error": {
    "code": "HIGH_READ_REQUIRES_REVIEW",
    "message": "Read of 1593 on meter M-4471902 is 313% of the trailing 12-read average (104 CCF); billing is blocked until the read is released or replaced by a re-read.",
    "details": {
      "meter_id": "M-4471902",
      "premise_id": "5312004127",
      "read_date": "2026-02-18",
      "prior_reading": 1489,
      "current_reading": 1593,
      "usage": 104,
      "uom": "CCF",
      "trailing_12_average_ccf": 33.2,
      "threshold_percent": 200,
      "suggested_action": "request_service_order(order_type=\"METER_REREAD\")"
    },
    "request_id": "req_01HZX9C1M8R4",
    "timestamp": "2026-02-21T14:07:55Z"
  }
}
```

**7.9 `create_payment_plan` — success**
```json
{
  "plan_id": "PLAN-000918",
  "account_id": "1000388114",
  "plan_type": "INSTALLMENT_ARREARS",
  "status": "ACTIVE",
  "arrearage_amount": 142.30,
  "down_payment": 40.00,
  "down_payment_paid_date": "2026-02-24",
  "installment_amount": 34.08,
  "installment_count": 3,
  "frequency": "MONTHLY",
  "first_due_date": "2026-03-25",
  "next_due_date": "2026-03-25",
  "installment_schedule": [
    {"number": 1, "due_date": "2026-03-25", "amount": 34.08, "status": "PENDING", "paid_date": null, "payment_id": null},
    {"number": 2, "due_date": "2026-04-25", "amount": 34.08, "status": "PENDING", "paid_date": null, "payment_id": null},
    {"number": 3, "due_date": "2026-05-25", "amount": 34.11, "status": "PENDING", "paid_date": null, "payment_id": null}
  ],
  "shutoff_notice_cancelled": "NTC-2026-000418",
  "delinquency_stage": "CURRENT",
  "created_at": "2026-02-24T09:41:03Z"
}
```

**7.10 `list_deadlines` — derived obligations**
```json
{
  "as_of_date": "2026-02-21",
  "horizon_days": 45,
  "deadlines": [
    {"deadline_id": "DL-2026-011842", "category": "BILL_DUE", "entity_type": "BILL", "entity_id": "BL-4009812345", "account_id": "1000248730", "obligation": "Water bill due (net 21 days)", "basis_date": "2026-02-20", "due_date": "2026-03-13", "days_remaining": 20, "status": "UPCOMING", "consequence": "Late fee of 1.5% if unpaid after 2026-04-03", "rule": "UtilityProfile.bill_due_days"},
    {"deadline_id": "DL-2026-011856", "category": "NOTICE_CUTOFF", "entity_type": "SHUTOFF_NOTICE", "entity_id": "NTC-2026-000418", "account_id": "1000388114", "obligation": "Earliest lawful termination date (10-day notice)", "basis_date": "2026-02-20", "due_date": "2026-03-02", "days_remaining": 9, "status": "UPCOMING", "consequence": "Service may be shut off on/after this date", "rule": "52 Pa. Code § 56.11; prohibited weekdays and holidays skipped"},
    {"deadline_id": "DL-2026-011901", "category": "HOLD_EXPIRY", "entity_type": "HARDSHIP_HOLD", "entity_id": "HLD-000273", "account_id": "4009211887", "obligation": "Medical certification protection expires", "basis_date": "2026-02-10", "due_date": "2026-03-12", "days_remaining": 19, "status": "UPCOMING", "consequence": "Notice may issue on 2026-03-13", "rule": "UtilityProfile.medical_protection_days"},
    {"deadline_id": "DL-2026-011934", "category": "PLAN_INSTALLMENT_DUE", "entity_type": "PAYMENT_PLAN", "entity_id": "PLAN-000918", "account_id": "1000388114", "obligation": "Installment 1 of 3 due", "basis_date": "2026-02-24", "due_date": "2026-03-25", "days_remaining": 32, "status": "UPCOMING", "consequence": "Two consecutive misses default the plan and resume the ladder", "rule": "UtilityProfile.plan_max_installments"},
    {"deadline_id": "DL-2026-011640", "category": "FINAL_BILL_REFUND", "entity_type": "ACCOUNT", "entity_id": "1000211948", "account_id": "1000211948", "obligation": "Refund credit balance after final bill", "basis_date": "2026-02-02", "due_date": "2026-03-04", "days_remaining": 11, "status": "UPCOMING", "consequence": "Unclaimed credits reportable; audit violation", "rule": "UtilityProfile.final_bill_refund_days"}
  ],
  "counts": {"UPCOMING": 5, "DUE_TODAY": 0, "OVERDUE": 0, "SATISFIED": 0}
}
```

**7.11 `check_billing_compliance` — violations and warnings**
```json
{
  "as_of_date": "2026-02-21",
  "horizon_days": 30,
  "scope": "ALL",
  "violations": [
    {"code": "TERMINATION_NOTICE_PERIOD_SHORT", "severity": "HIGH", "entity_type": "SHUTOFF_NOTICE", "entity_id": "NTC-2026-000391", "account_id": "4009150217", "detail": "Cutoff date 2026-02-13 is 7 days after issue date 2026-02-06; 10 days required.", "rule": "52 Pa. Code § 56.11; UtilityProfile.notice_days_before_termination", "consequence": "Improper termination; service must be restored at no charge and the notice reissued", "remedy": "cancel_shutoff_notice + issue_shutoff_notice"},
    {"code": "NOTICE_ISSUED_ON_PROTECTED_ACCOUNT", "severity": "HIGH", "entity_type": "SHUTOFF_NOTICE", "entity_id": "NTC-2026-000404", "account_id": "4009174433", "detail": "Account holds LIHWAP_ENROLLED protection inside the moratorium window (2025-12-01..2026-03-31).", "rule": "52 Pa. Code Ch. 14 winter moratorium", "consequence": "Notice void ab initio", "remedy": "cancel_shutoff_notice(cancellation_reason=\"PROTECTED_ACCOUNT\")"},
    {"code": "CUTOFF_DATE_ON_PROHIBITED_DAY", "severity": "MEDIUM", "entity_type": "SHUTOFF_NOTICE", "entity_id": "NTC-2026-000412", "account_id": "4009191660", "detail": "Cutoff date 2026-02-27 is a Friday.", "rule": "UtilityProfile.prohibited_termination_weekdays", "consequence": "Field termination must not be executed that day", "remedy": "cancel_shutoff_notice then reissue with recomputed cutoff"}
  ],
  "warnings": [
    {"code": "ESTIMATED_READ_LIMIT_NEAR", "entity_type": "ACCOUNT", "entity_id": "1000427781", "detail": "2 consecutive estimated reads; a third will be refused until an actual read is obtained.", "rule": "UtilityProfile.max_consecutive_estimated_reads", "remedy": "request_service_order(order_type=\"METER_REREAD\")"},
    {"code": "BILL_LEFT_IN_DRAFT", "entity_type": "BILL", "entity_id": "BL-4009812999", "account_id": "1000441120", "detail": "Draft bill for period 2026-01-08..2026-02-07 not finalised after 10 days.", "rule": "Billing cycle close", "remedy": "generate_bill"},
    {"code": "UNAPPLIED_CREDIT_AGING", "entity_type": "ACCOUNT", "entity_id": "1000399514", "detail": "Unapplied credit of 18.44 held 96 days.", "rule": "Credit-balance handling", "remedy": "create_adjustment or refund on account closure"},
    {"code": "DEPOSIT_REFUND_DUE", "entity_type": "ACCOUNT", "entity_id": "1000211948", "detail": "Deposit of 150.00 held 14 months with no late payments; refund eligible.", "rule": "Deposit handling policy", "remedy": "close_account / deposit refund"}
  ],
  "counts": {"violations": 3, "warnings": 4},
  "checked_at": "2026-02-21T14:20:06Z"
}
```