# 1. Direction

**MilkPoolSettlementDesk** — a dairy cooperative's (handler's) monthly **producer-settlement and Federal-milk-order pool desk** for Federal Order 1 (Northeast Marketing Area, 7 CFR Part 1001). It fills the catalogue's largest uncovered domain (**agriculture**, zero environments) with a gap no existing environment occupies: not another chain-of-custody or filing ledger, but a **regulatory price-formula and payment-settlement engine** — class/component price construction, marketwide pooling, the two-stage milk check, quality (somatic-cell) adjustment, and the Market Administrator's announcement-and-payment calendar.

# 2. Overview

A cooperative markets its members' milk into four regulated use classes. Each month it must: record every farm pickup and its lab test; classify the milk actually used at its pool plant across Classes I–IV; compute its handler's value of milk (7 CFR 1001.60); file a receipts-and-utilization report; wait for the Market Administrator's announcements (class and component prices **on or before the 5th**, advanced pricing factors **on or before the 23rd**, the producer price differential and statistical uniform price **on or before the 14th** — [7 CFR 1000.53](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.53), [7 CFR 1001.62](https://www.law.cornell.edu/cfr/text/7/1001.62)); settle its producer-settlement-fund obligation to the cent ([7 CFR 1001.71](https://www.law.cornell.edu/cfr/text/7/1001.71)); then pay each member a partial payment mid-month and a final settlement, and issue the supporting statement whose content is prescribed line-by-line ([7 CFR 1001.73](https://www.law.cornell.edu/cfr/text/7/1001.73)).

Core resources: the cooperative profile and its policy windows → producers and their farms → daily **pickups** → **lab samples/tests** (component, somatic cell, drug residue) → **plant utilization** by class → **price announcements** from the order → the **market pool** computation → **settlements** and **payments** → filed **handler reports** → a derived **deadline** inventory and compliance audit.

# 3. Entities

## CooperativeProfile (single row)
*Purpose:* the authenticated handler identity plus every policy window the desk's clocks are derived from.
*Lifecycle:* read once by `get_cooperative_profile`; `today` drives every `days_remaining`; never mutated.
- `cooperative_id` (string, required) — e.g. `COOP-33`.
- `legal_name` (string) — e.g. "Champlain Valley Milk Producers Cooperative".
- `order_number` (string, default `"1"`) — FMMO order number ([7 CFR Part 1001 = Order 1 Northeast](https://www.law.cornell.edu/cfr/text/7/1001.13)).
- `order_name` (string, default `"Northeast Marketing Area"`).
- `cfr_part` (string, default `"7 CFR Part 1001"`).
- `market_administrator_name` (string, default `"Milk Market Administrator, Northeast Marketing Area"`).
- `handler_type` (string, default `"cooperative_association"`) — the co-op is a handler that also performs marketing services for its members ([7 CFR 1000.86(b)](https://www.law.cornell.edu/cfr/text/7/1000.86)).
- `fsa_plant_numbers` (list[string]) — USDA plant numbers of the co-op's pool plants.
- `grade_a_permits` (list[string]) — state Grade A permit numbers.
- `membership_agreement_reference` (string) — the marketing contract authorizing cooperative deductions ([7 CFR 1000.86(b)](https://www.law.cornell.edu/cfr/text/7/1000.86)).
- `pool_plant_ids` (list[string]).
- `today` (string, default `"2025-09-05"`) — simulated current date; basis of all clocks.
- `policy_windows` (dict) — see §5; includes `class_component_announcement_day: 5`, `advanced_price_announcement_day: 23`, `ppd_announcement_day: 14`, `ppd_rollover_business_days: 2`, `receipts_utilization_report_day: 10`, `producer_payroll_report_day: 20`, `psf_receipt_days_after_announcement: 2`, `producer_partial_payment_day: 26`, `producer_final_payment_days_after_psf: 1`, `marketing_service_assessment_max_cents_per_cwt: 7`, `national_promotion_cents_per_cwt: 15`, `qualified_program_credit_max_cents_per_cwt: 10`, `scc_standard_thousands: 350`, `scc_regulatory_limit_thousands: 750`, `scc_adjustment_factor: 0.0005`, `overage_tolerance_pct: 0.5`, `diversion_limit_pct_sep_nov: 80`, `diversion_limit_pct_other_months: 90`, `drug_residue_negative_loads_for_reinstatement: 3`.

## OrderParameters
*Purpose:* the verbatim statutory constants of the pricing formulas, exposed read-only so a settlement can be reconciled against the regulation.
*Lifecycle:* read through `get_reference_data(table="base_pricing_factors")`; never written.
- `grade_fat_factor` (number, default `0.965`) — Class I–IV price = 0.965 × skim price + 3.5 × butterfat price ([7 CFR 1000.50(a),(d),(h),(j)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.50)).
- `butterfat_cwt_factor` (number, default `3.5`).
- `class3_protein_factor` (number, default `3.30`), `class3_other_solids_factor` (number, default `6.00`) — Class III skim milk price = protein price × 3.30 + other solids price × 6.00.
- `class4_nonfat_solids_factor` (number, default `9.30`).
- `class2_skim_adder` (number, default `0.70`), `class2_butterfat_adder` (number, default `0.007`).
- `butterfat_make_allowance` (0.2272), `butterfat_multiplier` (1.211); `nfdm_make_allowance` (0.2393), `nfdm_multiplier` (0.99); `cheese_make_allowance` (0.2519), `protein_multipliers` ([1.383, 1.589, 1.17]), `protein_butterfat_factor` (0.91); `dry_whey_make_allowance` (0.2668), `dry_whey_multiplier` (1.03) — all verbatim from 7 CFR 1000.50(l)–(o) (2025 make-allowance amendments, [90 FR 6603](https://www.federalregister.gov/documents/2025/01/17/2025-00563/milk-in-the-northeast-and-other-marketing-areas-uniform-pricing-formula-provisions)).
- `scc_adjustment_factor` (0.0005), `scc_standard_thousands` (350) — "Multiply 0.0005 by the weighted average price computed pursuant to paragraph (n)(1) … Subtract the somatic cell count of the milk (reported in thousands) from 350" ([7 CFR 1000.50(p)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.50)).
- `reconstituted_milk_deduction_per_cwt` (1.00) ([7 CFR 1001.60(j)](https://www.law.cornell.edu/cfr/text/7/1001.60)).

## Producer (member/patron)
*Purpose:* the settlement counterparty — owns payroll identity, location adjustment, authorized deductions, quality status and every settlement.
*Lifecycle:* discovered by `list_producers`, read by `get_producer`; advanced by pickups, lab tests, exclusions, suspensions and settlements; never deleted.
- `producer_id` (string; env id e.g. `PR-0142`), `payroll_number` (string, e.g. `"0142"`) — both appear on the required statement ([7 CFR 1001.73(e)(1)](https://www.law.cornell.edu/cfr/text/7/1001.73)).
- `name`, `farm_business_name` (string).
- `address` (dict: line1, city, state, postal_code) — statement field (e).
- `grade_a_identifier` (string, e.g. `"NY-A-11427"`) — "Grade A identifier assigned by a duly constituted regulatory agency" (e)(1).
- `producer_status` (string: `active|suspended|pending_reinstatement|withdrawn`, default `active`).
- `member_type` (string: `member|nonmember_authorized_collect`, default `member`) — non-members are included only where the Market Administrator determines they authorized the co-op to collect payment ([7 CFR 1001.73(b)(1)](https://www.law.cornell.edu/cfr/text/7/1001.73)).
- `membership_agreement_reference` (string) — deduction authority.
- `hauling_zone` (string), `hauling_rate_cents_per_cwt` (number).
- `farms` (list[Farm]).
- `deduction_authorizations` (list[dict]: code, rate, basis `per_cwt|per_lb|flat`, agreement_reference, effective_date) — "proper deductions authorized in writing by the producer" ([7 CFR 1001.73(a)(1)](https://www.law.cornell.edu/cfr/text/7/1001.73)).
- `first_15_days_cwt` (number, derived) — base of the partial payment.
- `month_avg_scc_thousands` (number, derived), `quality_hold` (dict: `hold_code`, `started_date`, `negative_loads_since_hold`, `required_negative_loads`, `reinstatement_status`).
- `discontinued_shipments_before_23rd` (boolean, derived) — when true no partial payment is owed that month ([7 CFR 1001.73(a)(1)](https://www.law.cornell.edu/cfr/text/7/1001.73)).

## Farm
*Purpose:* the pickup location that fixes pricing/diversion location and hauling.
*Lifecycle:* read inside `get_producer` and `list_pickups`; referenced by every pickup and lab sample.
- `farm_id` (string, e.g. `FM-0142-01`), `producer_id` (string).
- `farm_name`, `county`, `state` (string) — "All milk received pursuant to this paragraph shall be priced at the location of the plant where it is first physically received" ([7 CFR 1001.13(a)](https://www.law.cornell.edu/cfr/text/7/1001.13)).
- `grade_a_permit_number` (string).
- `location_adjustment_cents_per_cwt` (number) — the Class I location adjustment for the farm/plant location ([7 CFR 1001.75](https://www.law.cornell.edu/cfr/text/7/1001.75)); seeded per county from the order's Class I differential table ([7 CFR 1000.52](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.52)).
- `hauling_zone` (string), `hauling_rate_cents_per_cwt` (number).
- `pickup_schedule` (string, e.g. `daily|every_other_day`), `tank_capacity_gallons` (integer), `active` (boolean, default `true`).

## Pickup
*Purpose:* one farm tanker pickup — the atomic quantity the whole desk prices.
*Lifecycle:* created by `record_pickup`, corrected by `update_pickup`, removed from producer milk by `exclude_load`; consumed by `get_producer_month_test`, `compute_market_pool`, `compute_producer_settlement`.
- `pickup_id` (string, e.g. `PK-2025-08-0142-27`), `producer_id`, `farm_id`.
- `pickup_date` (date, required) — "Any milk which is picked up from the producer's farm … but which is not received at a plant until the following month shall be considered as having been received by the handler during the month in which it is picked up at the farm" ([7 CFR 1001.13(a)](https://www.law.cornell.edu/cfr/text/7/1001.13)).
- `received_date` (date, nullable) — plant receipt date; may differ from `pickup_date`.
- `route_id`, `truck_id`, `driver_name`, `weight_ticket_number` (string).
- `pounds` (number, required, > 0) — milk weight used for the cwt calculation.
- `temperature_f` (number).
- `sample_id` (string, nullable) — links to the load sample.
- `load_status` (string: `pooled|diverted|excluded|pending`, default `pooled`).
- `exclusion_code` (string, nullable) — from `exclusion_codes`.
- `diversion_plant_id` (string, nullable), `diversion_price_location` (string, nullable) — "Diverted milk shall be priced at the location of the plant to which diverted" ([7 CFR 1001.13(d)(3)](https://www.law.cornell.edu/cfr/text/7/1001.13)).
- `pool_month` (string `YYYY-MM`, derived), `adjustment` (dict: adjusted_by, adjusted_date, reason).

## LabSample / LabTest
*Purpose:* the evidence that turns pounds into component pounds and drives quality state (SCC, drug residue).
*Lifecycle:* created by `record_lab_test`; listed by `list_lab_tests`; aggregated by `get_producer_month_test`; superseded by `record_retest_result`.
- `sample_id` (string), `pickup_id` (string, nullable for composites), `producer_id`, `farm_id`.
- `sample_date` (date), `tested_date` (date).
- `sample_type` (string: `tanker_load|producer_composite|split_retained|ma_verification`).
- `lab` (string: `cooperative_lab|market_administrator_lab`) — orders operate their own laboratories and the Market Administrator's lab verifies component tests ([7 CFR Part 1000 general provisions, ecfr.gov](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000); [CRS R45044](https://www.everycrsreport.com/reports/R45044.html)).
- `butterfat_pct`, `protein_pct`, `other_solids_pct`, `nonfat_solids_pct` (number).
- `somatic_cell_count` (integer, cells/mL), `somatic_cell_count_thousands` (number, derived).
- `standard_plate_count`, `preliminary_incubation_count` (integer).
- `drug_residue_result` (string: `negative|positive|not_tested`) — every bulk load is tested before the milk enters the food chain ([NMDRD reporting program, FDA](https://www.fda.gov/animal-veterinary/compliance-enforcement/questions-and-answers-2012-milk-drug-residue-sampling-survey)).
- `result_status` (string: `preliminary|official|superseded`), `superseded_by` (string, nullable).
- `producer_notified_date` (date), `retest` (dict: requested_date, reason, split_sample_available, request_status).

## ProducerMonthTest (derived aggregate)
*Purpose:* the producer's month-average test — the pricing input and the gate that blocks settlement while incomplete.
*Lifecycle:* recomputed from pooled pickups' samples; can be forced to the Market Administrator's official result by `record_retest_result`.
- `producer_id`, `month` (string), `pounds_sampled` (number), `samples_used` (integer), `samples_expected` (integer).
- `weighted_butterfat_pct`, `weighted_protein_pct`, `weighted_other_solids_pct`, `weighted_nonfat_solids_pct` (number).
- `butterfat_pounds`, `protein_pounds`, `other_solids_pounds` (number).
- `month_avg_scc_thousands` (number), `drug_residue_loads_tested` (integer), `drug_residue_positives` (integer).
- `test_status` (string: `incomplete|complete|verified|disputed`, default `incomplete`), `official_source` (string), `missing_samples` (list[dict]).

## QualityHold
*Purpose:* the dated state that suspends a producer's payment eligibility after a drug-residue positive until consecutive negative loads restore it.
*Lifecycle:* opened by `exclude_load` with `exclusion_code=drug_residue_positive`; advanced by each subsequent `record_lab_test` with `drug_residue_result=negative`; cleared automatically when `negative_loads_since_hold >= policy_windows.drug_residue_negative_loads_for_reinstatement`.
- `hold_id`, `producer_id`, `farm_id`, `hold_code` (`drug_residue_positive|scc_above_limit|state_hold|grade_a_suspended`), `started_date`, `cause_load_id`, `negative_loads_since_hold`, `required_negative_loads`, `reinstatement_status` (`open|testing|cleared`), `cleared_date`.

## PoolPlant
*Purpose:* the regulated plant whose utilization is classified.
*Lifecycle:* read through `get_plant_utilization`; never mutated.
- `plant_id` (e.g. `PL-101`), `plant_name`, `fsa_plant_number`, `city`, `state`, `county`, `pool_status` (`pool_plant|partially_regulated|nonpool`, default `pool_plant`), `location_adjustment_cents_per_cwt`, `reconstitutes_milk` (boolean, default false).

## PlantUtilization
*Purpose:* the daily/lot classification of every pound into Class I–IV that §1001.60 turns into value.
*Lifecycle:* written by `record_plant_utilization`, read by `get_plant_utilization`; must balance with producer-milk receipts before the pool computes.
- `utilization_id` (string), `plant_id`, `utilization_date` (date), `month` (derived).
- `class` (string: `I|II|III|IV`).
- `product_pounds` (number), `pounds_of_skim_milk`, `pounds_of_butterfat`, `pounds_of_protein`, `pounds_of_other_solids`, `pounds_of_nonfat_solids` (number) — "Product pounds, pounds of butterfat, pounds of protein, and pounds of nonfat solids other than protein (other solids)" ([7 CFR 1001.30(a)(1)](https://www.law.cornell.edu/cfr/text/7/1001.30)).
- `source` (string: `producer_milk|other_pool_plant|other_source_milk|inventory_begin|inventory_end`).
- `receipts_cwt` (number, nullable) — hundredweight of producer milk received on that date.
- `overage_pounds` (number, nullable) — skim/butterfat overage ([7 CFR 1001.60(e)](https://www.law.cornell.edu/cfr/text/7/1001.60)).

## PriceAnnouncement
*Purpose:* the Market Administrator's published prices — the only legal source of every rate the settlement uses.
*Lifecycle:* pre-seeded with a scheduled `announced_date`; flips to `announced` on (or before) its statutory day as `today` advances; read by `list_price_announcements`/`get_price_announcement`; consumed by `compute_market_pool` and `compute_producer_settlement`.
- `announcement_id` (e.g. `ANN-2025-08-CLASS`), `order_number`, `month` (string, the month the prices apply to), `kind` (`advanced|class_component|producer_prices`), `announced_date` (date), `scheduled_date` (date), `status` (`scheduled|announced`).
- `class_i_price`, `class_i_skim_price`, `class_i_butterfat_price`, `class_i_base_price`, `class_i_differential`, `class_i_esl_adjustment` — the "prices and pricing factors for the following month" announced "On or before the 23rd day" ([7 CFR 1000.53(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.53)).
- `advanced_class_iii_skim_price`, `advanced_class_iv_skim_price`, `advanced_butterfat_price`, `class_ii_skim_price`, `class_ii_nonfat_solids_price` ([7 CFR 1000.50(q)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.50)).
- `class_ii_price`, `class_ii_butterfat_price`, `class_iii_price`, `class_iii_skim_price`, `class_iv_price`, `class_iv_skim_price`, `butterfat_price`, `nonfat_solids_price`, `protein_price`, `other_solids_price`, `somatic_cell_adjustment_rate` — the eleven prices announced "On or before the 5th day of the month … for the preceding month" ([7 CFR 1000.53(a)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.53)).
- `producer_price_differential`, `statistical_uniform_price`, `average_butterfat_pct`, `average_protein_pct`, `average_nonfat_solids_pct`, `average_other_solids_pct` ([7 CFR 1001.62(a)–(g)](https://www.law.cornell.edu/cfr/text/7/1001.62)).
- `survey_prices` (dict: butter, block_cheese_40lb, dry_whey, nonfat_dry_milk, weekly_weeks_used) — the AMS survey prices the formulas are built on.

## MarketPool
*Purpose:* the month's handler-value and pool computation, and the co-op's producer-settlement-fund obligation.
*Lifecycle:* created by `compute_market_pool`; read by `get_market_pool`; must be `computed` before any settlement; invalidated (status `stale`) when utilization, tests or pickups change afterwards.
- `pool_id` (e.g. `POOL-2025-08`), `month`, `order_number`, `announcement_ids` (list).
- `class_values` (dict `{I,II,III,IV}`) — per 7 CFR 1001.60(a)–(d).
- `overage_value`, `location_adjustment_net`, `esl_adjustment`, `reconstituted_milk_deduction` (number) — per 7 CFR 1001.60(e)–(j).
- `handler_value_of_milk` (number) — the sum required by 7 CFR 1001.71(a).
- `producer_milk_cwt`, `producer_butterfat_pounds`, `producer_protein_pounds`, `producer_other_solids_pounds` (number).
- `value_of_producer_milk` (number) — 7 CFR 1001.71(b)(1)–(3).
- `psf_settlement_amount` (number), `psf_direction` (`pay_to_fund|receive_from_fund`), `psf_due_date` (date).
- `somatic_cell_adjustment` (dict: rate, market_avg_scc_thousands, amount) — "Somatic Cell Adjustment ‑ Classes II, III and IV" appears inside the published statistical uniform price computation ([Upper Midwest statistical uniform price sheet, Sept 2025](https://www.fmmaclev.com/Price_Announcements/Statistical_Uniform/UP202509.pdf)).
- `uniform_price`, `producer_price_differential` (number, echoed from the announcement the desk prices against).
- `included_in_pool` (boolean), `exclusion_reason` (string, nullable) — a handler that has not paid its preceding month's fund obligation is excluded from the PPD computation ([7 CFR 1001.61](https://www.law.cornell.edu/cfr/text/7/1001.61)).
- `status` (`draft|computed|stale`), `computed_date`, `notes`.

## ProducerSettlement
*Purpose:* one producer's milk check for one month, computed to the cent from the order's components.
*Lifecycle:* created by `compute_producer_settlement`; lines verified by `get_settlement`; payment status advanced by `record_payment`; statement rendered by `get_producer_statement`.
- `settlement_id` (e.g. `STL-2025-08-0142`), `producer_id`, `month`.
- `pounds` (number), `cwt` (number, derived = pounds/100), `butterfat_pounds`, `protein_pounds`, `other_solids_pounds`.
- `lines` (list[dict]: code, basis, rate, amount) — codes: `ppd_cwt`, `butterfat`, `protein`, `other_solids`, `somatic_cell_adjustment` (7 CFR 1001.73(a)(2)(i)–(iv) plus the order's SCC quality adjustment).
- `gross_value` (number).
- `deductions` (list[dict]: code, description, basis, rate, amount, agreement_reference) and `total_deductions` (number).
- `prior_period_error` (number, default 0) — "Add or subtract for errors made in previous payments to the producer" (7 CFR 1001.73(a)(2)(v)(C)).
- `partial_payment` (dict: cwt, rate_basis, rate, amount, due_date, paid_date, status) — "not less than the lowest announced class price for the preceding month" (7 CFR 1001.73(a)(1)).
- `final_payment` (dict: amount, due_date, paid_date, status).
- `net_payable` (number), `status` (`draft|computed|partial_paid|final_paid|adjusted`).
- `excluded_load_ids` (list[string]), `statement` (dict: statement_id, issued_date, delivery_method).

## Payment
*Purpose:* every dated money movement the desk owes or receives, including the producer-settlement fund.
*Lifecycle:* created by `record_payment` and `record_psf_transaction`; listed with the settlement/report it belongs to; drives lateness findings in `check_order_compliance`.
- `payment_id`, `kind` (`producer_partial|producer_final|psf_payment|psf_receipt|coop_marketing_service_remittance|promotion_assessment_remittance`).
- `settlement_id` (nullable), `pool_id` (nullable), `producer_id` (nullable).
- `amount` (number), `due_date` (date), `paid_date` (date, nullable), `status` (`scheduled|paid|late`), `method` (`ach|check|wire`), `confirmation_reference` (string), `note` (string).

## HandlerReport
*Purpose:* what the co-op filed with the Market Administrator, and whether it was excluded from the pool for non-payment.
*Lifecycle:* prepared and filed by `file_receipts_utilization_report`; read by `list_handler_reports`; a late or rejected report is a compliance finding.
- `report_id` (e.g. `R&U-2025-08`), `kind` (`receipts_utilization|producer_payroll|nmdr_drug_residue`).
- `month`, `due_date` (date, 10th day of the following month for Order 1 per [7 CFR 1001.30](https://www.law.cornell.edu/cfr/text/7/1001.30); the Marked-Administrator calendars publish the same class of dates per order, e.g. 9th day under [§1051.30](https://www.cafmmo.com/order/reporting-and-payment-dates/)), `filed_date` (date), `status` (`pending|filed|late|rejected`).
- `receipts` (dict: producer_milk_cwt, butterfat_pounds, protein_pounds, other_solids_pounds, other_source_milk_pounds, inventory_begin_pounds, inventory_end_pounds).
- `utilization` (list[dict]: class, pounds_of_skim_milk, pounds_of_butterfat, pounds_of_protein, pounds_of_other_solids).
- `payroll_summary` (dict: producer_count, total_cwt, total_gross, total_deductions, total_net).
- `validation_errors` (list[dict]), `confirmation_number` (string).

## Deadline (derived)
*Purpose:* the dated inventory of every clock in the desk.
*Lifecycle:* computed by `list_deadlines` from ledger state plus `CooperativeProfile.today`; never stored.
- `deadline_id`, `category` (from `deadline_categories`), `entity_ref`, `obligation`, `regulation` (citation string), `basis_date`, `due_date`, `days_remaining`, `status` (`SCHEDULED|DUE_SOON|OVERDUE|MET`).

## ReferenceTable
*Purpose:* the controlled lists every mutation validates against.
*Lifecycle:* read by `get_reference_data`.
- `table`, `code`, `description`, `attributes` (dict).

# 4. Tools

## Discovery and configuration (4)

**`get_cooperative_profile`** — *Use case: load identity, the simulated date and every window the clocks are computed from.* No parameters; no state change. Returns `CooperativeProfile` with `today` and the full `policy_windows` dict. Never refuses.

**`get_reference_data`** — *Use case: resolve valid codes before writing.* Parameters `table` (string, default null = all tables), `query` (string, default null), `limit` (integer, default 50). Read-only. Refuses `404 UNKNOWN_TABLE`.

**`list_producers`** — *Use case: find the member to settle or to test.* Parameters `status` (string, default null), `missing_tests_for_month` (string `YYYY-MM`, default null), `quality_hold` (boolean, default false), `hauling_zone` (string, default null), `limit` (integer, default 50), `cursor` (string, default null). Read-only, paginated, `as_of` = today. Rows: producer_id, name, payroll_number, status, farms count, cwt this month, month test status, hold status, settlement status.

**`get_producer`** — *Use case: one producer's aggregate — farms, deduction authorizations, quality hold, month test and settlement history.* Parameters `producer_id` (required), `month` (string, default current). Read-only. Refuses `404 PRODUCER_NOT_FOUND`.

## Volume and quality capture (6)

**`list_pickups`** — *Use case: daily work queue and reconciliation of received pounds.* Parameters `producer_id` (default null), `farm_id` (default null), `month` (default current), `load_status` (default null), `include_excluded` (boolean, default true), `limit` (default 100), `cursor`. Read-only; returns `total_pounds`, `pooled_pounds`, `excluded_pounds` plus rows.

**`record_pickup`** — *Use case: advance the month's raw volume.* Parameters `farm_id` (required), `pickup_date` (required), `pounds` (required, > 0), `received_date` (default null), `route_id`, `truck_id`, `driver_name`, `weight_ticket_number`, `temperature_f`, `sample_id` (all optional). Behavior: creates a `Pickup` in `pooled` status, attributes it to `pool_month` = month of `pickup_date` ([7 CFR 1001.13(a)](https://www.law.cornell.edu/cfr/text/7/1001.13)), marks any computed pool for that month `stale`. Refusals: `409 FARM_INACTIVE`, `409 DUPLICATE_PICKUP` (same farm+date+ticket), `422 INVALID_POUNDS`, `409 PRODUCER_SUSPENDED`.

**`update_pickup`** — *Recovery: correct a mis-weighed or mis-dated load without deleting audit history.* Parameters `pickup_id` (required), `pounds`, `pickup_date`, `received_date`, `temperature_f`, `sample_id`, `reason` (optional). Behavior: rewrites the row, writes the `adjustment` block, staleness-propagates to the month's pool and any computed settlement. Refusals: `404 PICKUP_NOT_FOUND`, `409 POOL_ALREADY_PAID` (a settlement whose final payment is recorded cannot be re-based; a correction must go through the next month's `prior_period_error`).

**`exclude_load`** — *Use case and recovery: remove a load from producer milk (drug residue, not merchantable, over-diversion, other pool).* Parameters `pickup_id` (required), `exclusion_code` (required, from `exclusion_codes`), `reason` (string), `open_quality_hold` (boolean, default false). Behavior: sets `load_status=excluded`, writes `exclusion_code`; on `drug_residue_positive` with `open_quality_hold=true` opens a `QualityHold` on the producer; excluded pounds drop out of the producer's cwt and thus out of the settlement (no pay). Refusals: `404 PICKUP_NOT_FOUND`, `422 UNKNOWN_EXCLUSION_CODE`, `409 LOAD_ALREADY_EXCLUDED`.

**`record_lab_test`** — *Use case: turn pounds into component pounds and advance quality state.* Parameters `producer_id` (required), `pickup_id` (default null), `sample_date` (required), `sample_type` (default `tanker_load`), `lab` (default `cooperative_lab`), `butterfat_pct`, `protein_pct`, `other_solids_pct`, `nonfat_solids_pct`, `somatic_cell_count`, `standard_plate_count`, `preliminary_incubation_count`, `drug_residue_result` (default `not_tested`), `producer_notified_date`. Behavior: creates the sample; a `negative` result increments every open `QualityHold.negative_loads_since_hold` on the producer and clears the hold when the configured consecutive-negative count is reached; marks the producer's month test and any monthly pool `stale`. Refusals: `404 PRODUCER_NOT_FOUND`, `422 INVALID_PERCENTAGE` (component percentages outside 0–100), `422 INVALID_SCC`.

**`list_lab_tests`** — *Use case: audit which samples exist for a producer/load/month, and which are superseded.* Parameters `producer_id`, `pickup_id`, `month`, `lab`, `result_status`, `limit` (default 100). Read-only.

**`get_producer_month_test`** — *Use case: verify the month-average test is complete and is the official one before pricing.* Parameters `producer_id` (required), `month` (required). Read-only; returns `ProducerMonthTest` with `test_status`, `samples_used` vs `samples_expected`, weighted component percentages, component pounds, month-average SCC and `missing_samples`. Refuses `404 PRODUCER_NOT_FOUND`.

**`request_component_retest`** — *Recovery: challenge a component or somatic-cell test through the Market Administrator's laboratory.* Parameters `producer_id` (required), `month` (required), `disputed_basis` (`butterfat|protein|other_solids|nonfat_solids|somatic_cell_count`), `reason` (string), `requested_date` (default today). Behavior: sets the month test to `disputed`, records the retest request, and creates the `COMPONENT_RETEST_WINDOW` deadline; blocks `compute_producer_settlement` for that producer until resolved. Refusals: `409 NO_TEST_ON_FILE`, `409 RETEST_ALREADY_REQUESTED`, `409 RETEST_WINDOW_CLOSED` (order labs' retained samples are held for a limited period).

**`record_retest_result`** — *Recovery, continued: install the Market Administrator's official result, which overrides the co-op test for pricing.* Parameters `producer_id`, `month`, `sample_id` (required), `butterfat_pct`, `protein_pct`, `other_solids_pct`, `nonfat_solids_pct`, `somatic_cell_count`, `result_status` (default `official`). Behavior: supersedes the prior sample (`superseded_by`), marks the month test `verified` with `official_source=market_administrator_lab`, staleness-propagates. Refusals: `404 SAMPLE_NOT_FOUND`, `409 RETEST_NOT_REQUESTED`.

## Pricing and pooling (5)

**`list_price_announcements`** — *Use case: see which of the month's announcements are published and which are still scheduled — the desk's principal clock.* Parameters `month` (default current), `kind` (default null), `status` (default null), `order_number` (default `"1"`). Read-only; rows carry `kind`, `scheduled_date`, `announced_date`, `status`. Refuses `422 INVALID_MONTH`.

**`get_price_announcement`** — *Use case: obtain the exact rates the settlement will multiply pounds by.* Parameters `month` (required), `kind` (required: `advanced|class_component|producer_prices`). Read-only; returns the full announcement with survey prices. Refuses `404 ANNOUNCEMENT_NOT_FOUND`, `409 PRICE_NOT_YET_ANNOUNCED` (announcement is still `scheduled` relative to `today`, e.g. asking for producer prices on the 5th — due on or before the 14th per 7 CFR 1001.62).

**`get_plant_utilization`** — *Use case: verify class balances before pooling.* Parameters `plant_id` (default null = all pool plants), `month` (required), `class` (default null), `group_by` (`day|class|source`, default `class`). Read-only; returns totals per class/source, `receipts_cwt`, `overage_pounds`, and `unclassified_cwt` (what still has to be recorded).

**`record_plant_utilization`** — *Use case: classify the month's milk into Classes I–IV — the input the pool cannot be computed without.* Parameters `plant_id` (required), `utilization_date` (required), `class` (required), `product_pounds`, `pounds_of_skim_milk`, `pounds_of_butterfat`, `pounds_of_protein`, `pounds_of_other_solids`, `pounds_of_nonfat_solids`, `source` (default `producer_milk`), `receipts_cwt` (default null), `overage_pounds` (default null). Behavior: appends a utilization row per [7 CFR 1001.30(a)(1)–(4)](https://www.law.cornell.edu/cfr/text/7/1001.30); recomputes unclassified balance; marks the month's pool `stale`. Refusals: `404 PLANT_NOT_FOUND`, `422 UNKNOWN_CLASS`, `422 COMPONENT_BALANCE_OUT_OF_TOLERANCE` (records would push overage/loss beyond `policy_windows.overage_tolerance_pct`).

**`compute_market_pool`** — *Use case: produce the month's handler value, uniform price/PDP basis and the co-op's producer-settlement-fund obligation.* Parameters `month` (required), `plant_ids` (list, default = all pool plants), `computed_date` (default today). Behavior: requires the `class_component` announcement (`409 PRICE_NOT_ANNOUNCED` before the 5th) and every producer month test complete (`409 TESTS_INCOMPLETE` with the offending producers) and full classification (`409 UTILIZATION_UNCLASSIFIED`); then computes class values per [7 CFR 1001.60(a)–(d)](https://www.law.cornell.edu/cfr/text/7/1001.60), overage, location adjustments, ESL adjuster, reconstituted-milk deduction, `handler_value_of_milk`, and the fund obligation as the excess of (a) over (b)(1)–(3) of [7 CFR 1001.71](https://www.law.cornell.edu/cfr/text/7/1001.71); sets `included_in_pool=false` with `exclusion_reason=UNPAID_PRIOR_FUND_OBLIGATION` when the prior month's fund payment was not made ([7 CFR 1001.61](https://www.law.cornell.edu/cfr/text/7/1001.61)); writes `psf_due_date` = PPD announcement date + `psf_receipt_days_after_announcement` (2 days per 7 CFR 1001.71; the published calendars land on the 16th for the 14th-day announcement, [CAFMMO](https://www.cafmmo.com/order/reporting-and-payment-dates/)); stores a `MarketPool`. Re-running a `computed` pool recomputes and re-flags dependent settlements `adjusted`.

**`get_market_pool`** — *Use case: verify a computed pool and hand its PPD to settlement.* Parameters `pool_id` or `month` (one required), `include_lines` (boolean, default true). Read-only. Refuses `404 POOL_NOT_FOUND`.

## Settlement and payment (7)

**`compute_producer_settlement`** — *Use case: price one member's month.* Parameters `producer_id` (required), `month` (required), `as_of` (default today). Behavior: requires a `computed` pool (`409 POOL_NOT_COMPUTED`), a complete/verified month test (`409 TEST_INCOMPLETE`, `409 TEST_DISPUTED`), and at least one pooled pickup (`409 NO_POOLED_MILK`); computes PPD line = cwt × adjusted PPD ([7 CFR 1001.75](https://www.law.cornell.edu/cfr/text/7/1001.75)), butterfat/protein/other-solids lines, and the somatic-cell quality line (rate = 0.0005 × weighted average 40-lb block cheese price, applied as rate × (350 − producer month-average SCC in thousands) per cwt — [7 CFR 1000.50(p)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.50)); then subtracts deductions authorized in writing ([7 CFR 1001.73(a)(2)(v)](https://www.law.cornell.edu/cfr/text/7/1001.73)) and computes the partial-payment basis for first-15-days milk at no less than the lowest announced class price of the preceding month. Returns the settlement in `computed` status. Refuses `409 PRODUCER_SUSPENDED_QUALITY_HOLD` while a hold is open.

**`list_settlements`** — *Use case: the month's payment queue.* Parameters `month` (required), `status` (default null), `producer_id` (default null), `overdue_only` (boolean, default false), `limit` (default 50). Read-only; rows carry cwt, net_payable, partial/final dates and `days_to_final_due`.

**`get_settlement`** — *Use case: verify every line of a computed check.* Parameters `settlement_id` (required), `include_lines` (boolean, default true), `include_payments` (boolean, default true). Read-only. Refuses `404 SETTLEMENT_NOT_FOUND`.

**`get_producer_statement`** — *Use case: issue the supporting statement the order requires with the payment.* Parameters `settlement_id` (required), `format` (`json|text`, default `json`). Read-only; returns the statement populated with every element mandated by [7 CFR 1001.73(e)(1)–(7)](https://www.law.cornell.edu/cfr/text/7/1001.73): name, address, Grade A identifier, payroll number; month and dates of receipt with daily and total pounds; total butterfat, protein and other solids; the minimum rate(s); the rate actually used if different; each deduction (amount or rate, and nature); and the net payment. Refuses `404 SETTLEMENT_NOT_FOUND`, `409 SETTLEMENT_NOT_COMPUTED`.

**`record_payment`** — *Use case: make the partial payment in-month and the final payment in the following month.* Parameters `settlement_id` (required), `kind` (`partial|final`), `amount` (required), `paid_date` (default today), `method` (default `ach`), `confirmation_reference`. Behavior: for `partial`, validates against the first-15-days cwt × lowest announced class price of the preceding month (422 `PARTIAL_PAYMENT_BELOW_MINIMUM`), sets `due_date` = the 26th of the delivery month ([7 CFR 1001.73(a)(1)](https://www.law.cornell.edu/cfr/text/7/1001.73)) and suppresses the obligation entirely when `discontinued_shipments_before_23rd` is true; for `final`, sets `due_date` = the day after the fund payment date, i.e. PPD announcement + 5 days (the 19th for a 14th-day announcement, [CAFMMO](https://www.cafmmo.com/order/reporting-and-payment-dates/)), and requires `amount` = `net_payable` − partial paid ± recorded prior-period errors. Advances settlement status to `partial_paid` / `final_paid`, writes a `Payment` row with `status=late` when `paid_date > due_date`. Refusals: `404 SETTLEMENT_NOT_FOUND`, `409 PARTIAL_ALREADY_PAID`, `422 PAYMENT_AMOUNT_MISMATCH`, `422 ORDER_NOT_POOLED`.

**`record_psf_transaction`** — *Use case: settle the co-op's own obligation to or from the producer-settlement fund.* Parameters `pool_id` (required), `kind` (`psf_payment|psf_receipt`), `amount`, `date` (default today), `method`, `confirmation_reference`. Behavior: writes the `Payment`, and when `date > psf_due_date` records lateness which `check_order_compliance` reports and which excludes the handler from the following month's PPD computation until full payment ([7 CFR 1001.61](https://www.law.cornell.edu/cfr/text/7/1001.61)). Refuses `404 POOL_NOT_FOUND`, `422 AMOUNT_MISMATCH` (amount must equal `psf_settlement_amount` for the recorded direction).

**`list_producer_payments`** — *Use case: audit partial vs final payments and deduction remittances for a month.* Parameters `month`, `producer_id` (default null), `kind` (default null), `status` (default null), `limit` (default 100). Read-only.

## Filing, clocks and compliance (4)

**`file_receipts_utilization_report`** — *Use case: file the monthly report the pool depends on.* Parameters `month` (required), `kind` (`receipts_utilization|producer_payroll|nmdr_drug_residue`, default `receipts_utilization`), `filed_date` (default today), `confirm` (must be true). Behavior: requires the month's pickups, tests and utilization to balance (`409 COMPONENT_BALANCE_OUT_OF_TOLERANCE`), builds the report body per [7 CFR 1001.30](https://www.law.cornell.edu/cfr/text/7/1001.30), sets `due_date` = the 10th day after month end, `status=late` when filed after it, assigns a confirmation number and returns `validation_errors` (empty only on a clean report). A month whose report is unfiled and unpaid blocks pool inclusion next month. Refuses `409 REPORT_ALREADY_FILED` (that report is amended by re-filing with a correction note).

**`list_handler_reports`** — *Use case: see what is filed, late or rejected.* Parameters `month`, `kind` (default null), `status` (default null). Read-only.

**`list_deadlines`** — *Use case: prioritise the day's work across announcements, filings, fund and producer payments, deductions, retests and holds.* Parameters `month` (default current), `category` (default null), `entity_ref` (default null), `horizon_days` (default 30), `include_overdue` (boolean, default true). Read-only, never mutates; computes `days_remaining` from `today` and applies the §1000.90 rollover (a required date falling on a Saturday, Sunday or national holiday moves to the next business day — [CAFMMO](https://www.cafmmo.com/order/reporting-and-payment-dates/)). Returns rows plus `overdue_count`, `due_soon_count`.

**`check_order_compliance`** — *Use case: the audit a Market Administrator would raise.* Parameters `month` (default current), `producer_id` (default null). Read-only. Violations: `R&U_REPORT_MISSED`, `PRODUCER_PAYROLL_REPORT_MISSED`, `PSF_OBLIGATION_UNPAID` / `PSF_PAYMENT_LATE`, `PARTIAL_PAYMENT_MISSED_26TH`, `FINAL_PAYMENT_MISSED`, `PRODUCER_STATEMENT_NOT_ISSUED`, `POOL_EXCLUDED_FOR_NONPAYMENT`, `MONTH_TEST_INCOMPLETE`, `UTILIZATION_UNCLASSIFIED`, `OVER_DIVERSION_LIMIT` (>80% Sep–Nov, >90% otherwise — [7 CFR 1001.13(d)(2)](https://www.law.cornell.edu/cfr/text/7/1001.13)), `DRUG_RESIDUE_POSITIVE_LOAD`, `SCC_ABOVE_REGULATORY_LIMIT` (>750,000 cells/mL, federal limit — [FMMO Central Market Summary Bulletin](https://www.fmmacentral.com/PDFdata/msb202008.pdf)), `QUALITY_HOLD_OPEN_OVER_LIMIT`, `PROMOTION_ASSESSMENT_NOT_REMITTED`, `MARKETING_SERVICE_DEDUCTION_OVER_CAP` (>7 ¢/cwt for the fund assessment — [7 CFR 1000.86(a)](https://www.law.cornell.edu/cfr/text/7/1000.86)), `NMDRD_REPORT_MISSED`. Warnings: `PARTIAL_PAYMENT_DUE_SOON`, `PPD_ANNOUNCEMENT_PENDING`, `RETEST_WINDOW_CLOSING`, `SCC_ADJUSTMENT_NEGATIVE`, `AVERAGE_TEST_BELOW_ORDER_AVERAGE`.

**Excluded source operations (peripheral or redundant).** Handler-side CRUD aliases for every entity (create/get/update/delete on plants, farms, samples) are collapsed into the capture tools above. The orders' administrative machinery — pool-plant reclassification and §1000.9(c) handler determinations, diversion-percentage revisions by the Market Administrator ([7 CFR 1001.13(d)(5)](https://www.law.cornell.edu/cfr/text/7/1001.13)), hearing/exhibit dockets for pricing amendments, and Market Administrator audit-finding issuance — is out of scope because the desk is a regulated handler, not the regulator. Read-only mirrors of individual order PDFs, monthly newsletters and statistical bulletins are replaced by the two announcement tools; per-day plant reading is replaced by `group_by` on `get_plant_utilization`.

# 5. State & Rules

## 5.1 Monthly lifecycle (per month, per order)
`OPEN → PICKUPS_CAPTURED → TESTS_COMPLETE → PRICES_ANNOUNCED → POOL_COMPUTED → SETTLEMENTS_COMPUTED → PARTIAL_PAID → FINAL_PAID → CLOSED`
Gates: no pool without the class/component announcement and complete classification; no settlement without a computed pool, a complete/verified producer test and at least one pooled load; no final payment before the fund payment date; a settled month is immutable except through next month's `prior_period_error` line ([7 CFR 1001.73(a)(2)(v)(C)](https://www.law.cornell.edu/cfr/text/7/1001.73)).

## 5.2 Statutory announcement clocks (driven by `today`)
- Advanced prices and pricing factors (Class I price, Class I skim, Class I butterfat, Class II skim, Class II nonfat solids, advanced Class III/IV skim, advanced butterfat) — "On or before the 23rd day of the month … for the following month" ([7 CFR 1000.53(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.53)).
- Eleven class/component prices including the somatic cell adjustment rate — "On or before the 5th day of the month … for the preceding month" ([7 CFR 1000.53(a)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.53)).
- PPD, protein/nonfat/other-solids/butterfat prices, average component content and the statistical uniform price — "On or before the 14th day after the end of the month"; up to **two additional business days** when the 14th falls on a Saturday, Sunday or national holiday ([7 CFR 1001.62](https://www.law.cornell.edu/cfr/text/7/1001.62)).
- Any required payment date falling on a Saturday, Sunday or national holiday moves to the next open business day ([7 CFR 1000.90](https://www.cafmmo.com/order/reporting-and-payment-dates/)).

## 5.3 Price construction rules (all arithmetic must be exact and testable)
- Butterfat price = (AMS AA butter survey price − 0.2272) × 1.211; nonfat solids price = (AMS NFDM survey price − 0.2393) × 0.99; other solids price = (AMS dry whey survey price − 0.2668) × 1.03 ([7 CFR 1000.50(l),(m),(o)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.50)).
- Protein price = (block cheese − 0.2519) × 1.383 + [((block cheese − 0.2519) × 1.589 − 0.91 × butterfat price) × 1.17] (7 CFR 1000.50(n)).
- Class III skim = protein × 3.30 + other solids × 6.00; Class IV skim = nonfat solids × 9.30; each class price = 0.965 × skim + 3.5 × butterfat; Class II skim = advanced Class IV skim + 0.70 and Class II butterfat = butterfat + 0.007; Class I skim = adjusted Class I differential + the higher advanced pricing factor, and Class I butterfat = differential/100 + advanced butterfat price.
- Somatic cell adjustment per hundredweight = 0.0005 × weighted average block cheese price (rounded to the 5th decimal) × (350 − SCC in thousands) (7 CFR 1000.50(p)); the federal regulatory SCC limit is 750,000 cells/mL and "price adjustments are made on a per hundredweight basis for every 1,000 SCC variation from the 350,000 standard" ([FMMO Central Market Summary Bulletin](https://www.fmmacentral.com/PDFdata/msb202008.pdf)). The adjustment is applied to Classes II, III and IV milk ([Upper Midwest statistical uniform price sheet](https://www.fmmaclev.com/Price_Announcements/Statistical_Uniform/UP202509.pdf)).

## 5.4 Pooling and fund rules
- The handler's value of milk is the sum of class values plus overage, location adjustments, the Class I ESL adjuster, minus the $1.00-per-cwt reconstituted-milk deduction ([7 CFR 1001.60](https://www.law.cornell.edu/cfr/text/7/1001.60)).
- The fund obligation is (a) the month's value of milk minus (b) producer-milk cwt × adjusted PPD + component pounds × component prices + the §1001.60(h) pounds × adjusted PPD ([7 CFR 1001.71](https://www.law.cornell.edu/cfr/text/7/1001.71)); payment must reach the Market Administrator **no later than two days after the PPD/uniform-price announcement**.
- A handler that has not made its preceding month's fund payment is **excluded from the PPD computation** until full payment ([7 CFR 1001.61](https://www.law.cornell.edu/cfr/text/7/1001.61)); the desk must surface this as `POOL_EXCLUDED_FOR_NONPAYMENT` and per-order data must still be reported.
- The PPD is derived by combining class values across included handlers, subtracting producer-milk component values, adding negative location adjustments and subtracting positive ones, adding at least half the unobligated fund balance, dividing by producer-milk cwt plus §1001.60(h) cwt, and subtracting not less than 4 nor more than 5 cents ([7 CFR 1001.61(a)–(f)](https://www.law.cornell.edu/cfr/text/7/1001.61)). Because the marketwide pool is computed by the Market Administrator, the desk prices settlements against the announced PPD and reconciles its own handler value against it.

## 5.5 Producer-milk eligibility (what may be priced at all)
- Included: milk received at a pool plant directly from a producer or from a §1000.9(c) handler; milk picked up in a month but not received at a plant until the following month counts in the **month of pickup**; diverted milk priced at the diversion plant's location ([7 CFR 1001.13(a),(c),(d)(3)](https://www.law.cornell.edu/cfr/text/7/1001.13)).
- Diverted to nonpool plants: not more than **80%** of producer milk in each of September–November and **90%** in January–August and December; any excess is not producer milk (7 CFR 1001.13(d)(2),(4)).
- Excluded entirely: milk subject to another government entity's marketwide equalization pool (7 CFR 1001.13(e)); loads excluded under the order's quality rules (drug-residue positive, not merchantable, adulterated, abused temperature, state hold) are never paid for.
- A load excluded for drug residue opens a `QualityHold`; the producer's dairies must produce the configured number of consecutive negative loads (default 3) before `reinstatement_status` becomes `cleared` and settlement resumes.

## 5.6 Payment rules
- **Partial payment:** for each producer who has not discontinued shipments as of the 23rd, payment for milk received during the first 15 days must be received by the producer **on or before the 26th day of the month** at **not less than the lowest announced class price for the preceding month**, less written-authorized deductions ([7 CFR 1001.73(a)(1)](https://www.law.cornell.edu/cfr/text/7/1001.73)).
- **Final payment:** during the following month, received **no later than the day after the Market Administrator's required payment date** under §1001.72 — i.e. the 19th when the PPD is announced on the 14th ([7 CFR 1001.73(a)(2)](https://www.law.cornell.edu/cfr/text/7/1001.73); [published calendars](https://www.cafmmo.com/order/reporting-and-payment-dates/)).
- **Cooperative associations** are paid one day before producers are paid, with a partial payment equal to cwt × lowest announced class price for the preceding month (7 CFR 1001.73(b)).
- **Deductions:** the marketing-service deduction for producers whose services are performed by the co-op is paid to the association **on or before the 15th day after month end, accompanied by a statement showing the amount of deductions and the amount of milk for which the deduction was computed, for each producer** ([7 CFR 1000.86(b)](https://www.law.cornell.edu/cfr/text/7/1000.86)); where the Market Administrator performs those services, the handler deducts at most **7 cents per hundredweight** and remits it to the Market Administrator on the fund receipt date (7 CFR 1000.86(a)).
- **Promotion assessment:** 15 cents per hundredweight of milk for commercial use is collected from the producer and remitted (with a credit of up to 10 cents for participation in a qualified program) ([7 CFR 1150.152(a)(1),(c)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1150/subpart-ECFR600855c2e286215/subject-group-ECFR64f986b2e1f8c35/section-1150.152)).
- **Statement:** every payment must be accompanied by a retainable supporting statement showing (1) name, address, Grade A identifier and payroll number; (2) month and dates of receipt including daily and total pounds; (3) total butterfat, protein and other solids; (4) the minimum rate(s); (5) the rate used if different; (6) the amount or rate and nature of each deduction; (7) the net payment (7 CFR 1001.73(e)).

## 5.7 Reporting and testing rules
- Receipts and utilization report must reach the Market Administrator **on or before the 10th day after the end of the month**, in the prescribed detail: product pounds, butterfat, protein and other solids in producer-milk receipts and receipts from §1000.9(c) handlers; fluid product pounds and butterfat in receipts from other pool plants, other-source milk and beginning/end inventories; and the utilization/disposition of all milk ([7 CFR 1001.30](https://www.law.cornell.edu/cfr/text/7/1001.30)). Publisher calendars for other orders state the same class of dates (9th day, payroll reports 20th day — [CAFMMO Order 51](https://www.cafmmo.com/order/reporting-and-payment-dates/)).
- Each handler must permit the Market Administrator to weigh, sample and test its milk, and to audit its reports, books and records ([7 CFR Part 1000 general provisions](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000)); Market Administrators operate laboratories to verify producer-milk components ([CRS R45044](https://www.everycrsreport.com/reports/R45044.html)). Component and somatic-cell results therefore carry a three-state authority: `preliminary` (co-op lab) → `official` (co-op lab, undisputed) → `verified` (Market Administrator's result, which governs pricing and resolves a `disputed` month test).
- Drug-residue testing of bulk loads is reported through the National Milk Drug Residue Database program ([NMDRD reporting instructions](https://www.pa.gov/content/dam/copapwp-pagov/en/pda/documents/consumer_protection/foodsafety/milk_and_dairy_product_permitting/documents/nmdrd%20reporting%20instructions.pdf); [FDA summary](https://www.fda.gov/animal-veterinary/compliance-enforcement/questions-and-answers-2012-milk-drug-residue-sampling-survey)).

## 5.8 Temporal seeding
Ship `today = 2025-09-05`, with July 2025 fully closed (settled and paid) and August 2025 in `TESTS_COMPLETE`/report-due state: August's class and component prices are announced on/before the 5th, August's PPD is still `scheduled` for the 14th, and the August receipts-and-utilization report is due the 10th. Seed the advanced announcements for July–October 2025 — including the Class I base price of **$18.82 per hundredweight for July 2025** ([AMS Announcement of Advanced Prices and Pricing Factors](https://esmis.nal.usda.gov/sites/default/release-files/ms35t8620/4q77hp55k/2r36wx38q/DYMADVANCEDPRICES.PDF)) — and derive every other figure with the §1000.50 formulas from seeded AMS survey prices so all arithmetic reconciles.

# 6. Reference Data

**`fmmo_orders`** (11 rows; order_number, name, cfr_part): 1 Northeast/7 CFR 1001; 5 Appalachian/1005; 6 Florida/1006; 7 Southeast/1007; 30 Upper Midwest/1030; 32 Central/1032; 33 Mideast/1033; 51 California/1051; 124 Pacific Northwest/1124; 126 Southwest/1126; 131 Arizona/1131.

**`product_classes`** (12 rows; class, example_products, priced_components):
I — fluid milk products: whole, 2%, 1%, skim fluid milk; flavoured fluid milk; cultured buttermilk — priced on Class I skim price + Class I butterfat price.
I — fluid cream products — Class I skim/butterfat.
II — yogurt, ice cream and frozen desserts, cottage cheese, sour cream — Class II nonfat solids + Class II butterfat price.
II — fluid cream products not in Class I — as above.
III — cheddar, mozzarella and other hard cheeses, cream cheese — protein price + other solids price + butterfat price.
III — cheese by-products priced in Class III — protein/other solids/butterfat.
IV — butter — butterfat price (+ nonfat solids price for the skim).
IV — nonfat dry milk, dry milk powders — nonfat solids price.
IV — evaporated/condensed milk and other Class IV products — nonfat solids + butterfat.
IV — reconstituted milk made from nonfat/fluid concentrates — subject to the $1.00/cwt deduction.
II–IV — producer milk components used in manufacturing — SCC adjustment applied.
(Class assignment follows the orders' classification provisions; class family descriptions follow [CRS R45044](https://www.everycrsreport.com/reports/R45044.html) and [7 CFR 1001.60](https://www.law.cornell.edu/cfr/text/7/1001.60).)

**`deduction_codes`** (16 rows; code, name, basis, cap, remit_to, requires_written_authorization):
`hauling` (per cwt, no cap, cooperative, yes), `cooperative_marketing_service` (per cwt, agreement-based, cooperative, yes — [7 CFR 1000.86(b)](https://www.law.cornell.edu/cfr/text/7/1000.86)), `marketing_service_assessment` (per cwt, **7 ¢ max**, Market Administrator, no — 7 CFR 1000.86(a)), `national_promotion` (**15 ¢/cwt**, Dairy Board, no — [7 CFR 1150.152](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1150/subpart-ECFR600855c2e286215/subject-group-ECFR64f986b2e1f8c35/section-1150.152)), `qualified_program_credit` (**up to 10 ¢/cwt credit**, n/a, no — §1150.152(c)), `state_promotion` (per cwt, state board, no), `cooperative_dues` (per cwt, cooperative, yes), `capital_retain` (per cwt, cooperative, yes), `equity_redemption` (flat, cooperative, yes), `lab_testing_fee` (per cwt or flat, cooperative, yes), `quality_testing_fee` (per load, cooperative, yes), `advance_repayment` (flat, cooperative, yes), `prior_period_error` (flat, n/a, no — 7 CFR 1001.73(a)(2)(v)(C)), `feed_supply_netting` (flat, cooperative, yes), `hauling_adjustment_zone` (per cwt differential, cooperative, yes), `balancing_charge` (per cwt, cooperative, yes).

**`exclusion_codes`** (14 rows; code, description, regulation_basis): `drug_residue_positive`; `not_merchantable`; `adulterated_or_water_added`; `temperature_abuse`; `over_diversion_limit` ([7 CFR 1001.13(d)(2)](https://www.law.cornell.edu/cfr/text/7/1001.13)); `other_federal_pool` (7 CFR 1001.13(e)); `grade_a_permit_lapsed`; `state_regulatory_hold`; `spilled_or_transport_loss`; `tanker_failure_dumped`; `producer_not_pooled`; `diverted_nonpool_ineligible`; `farm_testing_positive_beta_lactam`; `unapproved_farm_addition`.

**`sample_types`** (6): `tanker_load`, `producer_composite`, `split_retained`, `ma_verification`, `bulk_tanker_check`, `reserve_inventory_check`.
**`labs`** (3): `cooperative_lab`, `market_administrator_lab`, `third_party_certified_lab`.
**`payment_kinds`** (6): `producer_partial`, `producer_final`, `psf_payment`, `psf_receipt`, `coop_marketing_service_remittance`, `promotion_assessment_remittance`.
**`producer_statuses`** (4): `active`, `suspended`, `pending_reinstatement`, `withdrawn`.
**`pickup_statuses`** (4): `pooled`, `diverted`, `excluded`, `pending`.
**`settlement_statuses`** (5): `draft`, `computed`, `partial_paid`, `final_paid`, `adjusted`.
**`report_statuses`** (4): `pending`, `filed`, `late`, `rejected`.
**`hold_codes`** (4): `drug_residue_positive`, `scc_above_limit`, `state_hold`, `grade_a_suspended`.
**`deadline_categories`** (15 rows; category, obligation, regulation): `ADVANCED_PRICE_ANNOUNCEMENT` (7 CFR 1000.53(b), 23rd); `CLASS_COMPONENT_PRICE_ANNOUNCEMENT` (7 CFR 1000.53(a), 5th); `RECEIPTS_UTILIZATION_REPORT` (7 CFR 1001.30, 10th day after month end); `PRODUCER_PAYROLL_REPORT` (order's payroll-report provision; published calendars: 20th day); `PPD_ANNOUNCEMENT` (7 CFR 1001.62, 14th + 2 business days); `PSF_RECEIPT` (7 CFR 1001.71, 2 days after announcement); `PSF_PAYMENT` (7 CFR 1001.72/1001.73(a)(2), day after the fund date); `PRODUCER_PARTIAL_PAYMENT` (7 CFR 1001.73(a)(1), 26th of delivery month); `PRODUCER_FINAL_PAYMENT` (7 CFR 1001.73(a)(2), following month); `MARKETING_SERVICE_REMITTANCE` (7 CFR 1000.86(b), 15th day after month end); `PROMOTION_ASSESSMENT_REMITTANCE` (7 CFR 1150.152); `PRODUCER_STATEMENT_ISSUANCE` (7 CFR 1001.73(e)); `COMPONENT_RETEST_WINDOW`; `REINSTATEMENT_TEST` (policy window); `NMDRD_REPORT`.

**`class_i_differential_zones`** (12+ rows; state, county, plant_id, class_i_differential_cents_per_cwt) — the co-op's marketing-area counties, with the differential column seeded at seed time from the order's Class I differential table ([7 CFR 1000.52](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-X/part-1000/subpart-G/section-1000.52)); the table ships with `source_note` recording that the values are order-provision data, and the environment must not invent differentials for counties outside the co-op's area.

**`base_pricing_factors`** (20 rows, all verbatim from 7 CFR 1000.50): `grade_fat_factor` 0.965; `butterfat_cwt_factor` 3.5; `class3_protein_factor` 3.30; `class3_other_solids_factor` 6.00; `class4_nonfat_solids_factor` 9.30; `class2_skim_adder` 0.70; `class2_butterfat_adder` 0.007; `butterfat_make_allowance` 0.2272; `butterfat_multiplier` 1.211; `nfdm_make_allowance` 0.2393; `nfdm_multiplier` 0.99; `cheese_make_allowance` 0.2519; `protein_multiplier_a` 1.383; `protein_multiplier_b` 1.589; `protein_butterfat_factor` 0.91; `protein_multiplier_c` 1.17; `dry_whey_make_allowance` 0.2668; `dry_whey_multiplier` 1.03; `scc_adjustment_factor` 0.0005; `scc_standard_thousands` 350; `reconstituted_milk_deduction_per_cwt` 1.00; `overage_tolerance_pct` 0.5; `diversion_limit_pct_sep_nov` 80; `diversion_limit_pct_other_months` 90.

# 7. Response Examples

All shapes below are the contracts the Draft/Code agents should reproduce; quoted clauses are verbatim regulation, and numeric values are seeded to reconcile with the §1000.50 formulas (see §5.8).

**7.1 `get_cooperative_profile` → success**
```json
{
  "cooperative_id": "COOP-33",
  "legal_name": "Champlain Valley Milk Producers Cooperative",
  "order_number": "1",
  "order_name": "Northeast Marketing Area",
  "cfr_part": "7 CFR Part 1001",
  "market_administrator_name": "Milk Market Administrator, Northeast Marketing Area",
  "handler_type": "cooperative_association",
  "fsa_plant_numbers": ["36-0421", "36-0422"],
  "grade_a_permits": ["NY-A-10047"],
  "membership_agreement_reference": "MA-2024-01 Cooperative Marketing Agreement",
  "pool_plant_ids": ["PL-101", "PL-102"],
  "today": "2025-09-05",
  "policy_windows": {
    "class_component_announcement_day": 5,
    "advanced_price_announcement_day": 23,
    "ppd_announcement_day": 14,
    "ppd_rollover_business_days": 2,
    "receipts_utilization_report_day": 10,
    "producer_payroll_report_day": 20,
    "psf_receipt_days_after_announcement": 2,
    "psf_payment_days_after_announcement": 4,
    "producer_partial_payment_day": 26,
    "producer_final_payment_days_after_psf": 1,
    "marketing_service_assessment_max_cents_per_cwt": 7,
    "national_promotion_cents_per_cwt": 15,
    "qualified_program_credit_max_cents_per_cwt": 10,
    "scc_standard_thousands": 350,
    "scc_regulatory_limit_thousands": 750,
    "scc_adjustment_factor": 0.0005,
    "overage_tolerance_pct": 0.5,
    "diversion_limit_pct_sep_nov": 80,
    "diversion_limit_pct_other_months": 90,
    "drug_residue_negative_loads_for_reinstatement": 3
  }
}
```
Source: fields and days from 7 CFR 1000.53, 1000.90, 1001.30, 1001.62, 1001.71, 1001.73, 1000.86, 1150.152 and the published Market Administrator date calendars.

**7.2 `get_price_announcement` → class/component (August 2025)**
```json
{
  "announcement_id": "ANN-2025-08-CLASS",
  "order_number": "1",
  "month": "2025-08",
  "kind": "class_component",
  "scheduled_date": "2025-09-05",
  "announced_date": "2025-09-05",
  "status": "announced",
  "survey_prices": {
    "butter_per_lb": 2.4899,
    "block_cheese_40lb_per_lb": 1.8000,
    "dry_whey_per_lb": 0.5500,
    "nonfat_dry_milk_per_lb": 1.2000,
    "weekly_weeks_used": 5
  },
  "class_ii_price": 18.61,
  "class_ii_butterfat_price": 2.7471,
  "class_iii_price": 17.98,
  "class_iii_skim_milk_price": 8.69,
  "class_iv_price": 18.13,
  "class_iv_skim_milk_price": 8.85,
  "butterfat_price": 2.7401,
  "nonfat_solids_price": 0.9511,
  "protein_price": 2.1017,
  "other_solids_price": 0.2917,
  "somatic_cell_adjustment_rate": 0.00090
}
```
Field list is exactly the eleven prices of 7 CFR 1000.53(a): "the Class II price; the Class II butterfat price; the Class III price; the Class III skim milk price; the Class IV price; the Class IV skim milk price; the butterfat price; the nonfat solids price; the protein price; the other solids price; and the somatic cell adjustment rate." The rate 0.00090 is the real published value for a 0.0005 × $1.80 block-cheese price ([Upper Midwest statistical uniform price sheet](https://www.fmmaclev.com/Price_Announcements/Statistical_Uniform/UP202509.pdf)).

**7.3 `get_price_announcement` → producer prices (as it will appear on the 14th)**
```json
{
  "announcement_id": "ANN-2025-08-PPD",
  "month": "2025-08",
  "kind": "producer_prices",
  "scheduled_date": "2025-09-14",
  "announced_date": null,
  "status": "scheduled",
  "producer_price_differential": null,
  "statistical_uniform_price": null,
  "average_butterfat_pct": null,
  "average_protein_pct": null,
  "average_nonfat_solids_pct": null,
  "average_other_solids_pct": null
}
```
`get_price_announcement` called for this kind while `status` is `scheduled` must refuse with `409 PRICE_NOT_YET_ANNOUNCED` — the announcement is due "On or before the 14th day after the end of the month" and carries exactly the seven items of 7 CFR 1001.62(a)–(g), including "The statistical uniform price for milk containing 3.5 percent butterfat computed by combining the Class III price and the producer price differential."

**7.4 `compute_market_pool` → success (August 2025, excerpt)**
```json
{
  "pool_id": "POOL-2025-08",
  "month": "2025-08",
  "order_number": "1",
  "announcement_ids": ["ANN-2025-08-CLASS", "ANN-2025-08-PPD"],
  "class_values": {"I": 331402.55, "II": 118220.10, "III": 402116.88, "IV": 96210.42},
  "overage_value": 412.60,
  "location_adjustment_net": -1884.15,
  "esl_adjustment": 0.0,
  "reconstituted_milk_deduction": 0.0,
  "handler_value_of_milk": 946477.40,
  "producer_milk_cwt": 42180.0,
  "producer_butterfat_pounds": 1612480.0,
  "producer_protein_pounds": 1307580.0,
  "producer_other_solids_pounds": 2404260.0,
  "value_of_producer_milk": 931204.66,
  "somatic_cell_adjustment": {"rate": 0.00090, "market_avg_scc_thousands": 192, "amount": -5989.56},
  "psf_settlement_amount": 15272.74,
  "psf_direction": "pay_to_fund",
  "psf_due_date": "2025-09-16",
  "uniform_price": 18.40,
  "producer_price_differential": 0.42,
  "included_in_pool": true,
  "exclusion_reason": null,
  "status": "computed",
  "computed_date": "2025-09-15"
}
```
`handler_value_of_milk` is the §1001.71(a) total; `value_of_producer_milk` is §1001.71(b)(1)–(3); the difference is the fund obligation, whose receipt date is "no later than two days after the announcement of the producer price differential and the statistical uniform price pursuant to § 1001.62" (7 CFR 1001.71). `psf_due_date` of the 14th-plus-two-days (2025-09-16) matches the published calendar's 16th.

**7.5 `compute_producer_settlement` → success**
```json
{
  "settlement_id": "STL-2025-08-0142",
  "producer_id": "PR-0142",
  "month": "2025-08",
  "pounds": 500000,
  "cwt": 5000.0,
  "butterfat_pounds": 19000.0,
  "protein_pounds": 15500.0,
  "other_solids_pounds": 28500.0,
  "month_avg_scc_thousands": 192,
  "lines": [
    {"code": "ppd_cwt", "basis": "cwt", "rate": 0.42, "amount": 2100.00},
    {"code": "butterfat", "basis": "pounds", "rate": 2.7401, "amount": 52061.90},
    {"code": "protein", "basis": "pounds", "rate": 2.1017, "amount": 32576.35},
    {"code": "other_solids", "basis": "pounds", "rate": 0.2917, "amount": 8313.45},
    {"code": "somatic_cell_adjustment", "basis": "cwt", "rate": 0.14, "amount": 700.00}
  ],
  "gross_value": 95751.70,
  "deductions": [
    {"code": "hauling", "description": "Farm pickup, zone 2", "basis": "cwt", "rate": 0.35, "amount": 1750.00, "agreement_reference": "MA-2024-01 §4.2"},
    {"code": "cooperative_marketing_service", "description": "Marketing services performed by the association", "basis": "cwt", "rate": 0.10, "amount": 500.00, "agreement_reference": "MA-2024-01 §5.1"},
    {"code": "national_promotion", "description": "Dairy promotion and research assessment", "basis": "cwt", "rate": 0.15, "amount": 750.00, "agreement_reference": null},
    {"code": "lab_testing_fee", "description": "Component and SCC testing", "basis": "cwt", "rate": 0.02, "amount": 100.00, "agreement_reference": "MA-2024-01 §6.4"}
  ],
  "total_deductions": 3100.00,
  "prior_period_error": 0.0,
  "somatic_cell_adjustment": {"rate": 0.00090, "standard_thousands": 350, "producer_scc_thousands": 192, "cents_per_cwt": 0.14},
  "partial_payment": {"cwt_basis": 2450.0, "rate_basis": "lowest announced class price, prior month (Class IV)", "rate": 17.55, "amount": 42997.50, "due_date": "2025-08-26", "paid_date": "2025-08-26", "status": "paid"},
  "final_payment": {"amount": 49654.20, "due_date": "2025-09-19", "paid_date": null, "status": "scheduled"},
  "net_payable": 92651.70,
  "status": "partial_paid",
  "excluded_load_ids": []
}
```
Line structure follows 7 CFR 1001.73(a)(2)(i)–(iv) plus the order's somatic cell quality adjustment; the deduction set follows (a)(2)(v)(B)–(D); `partial_payment.rate_basis` and `due_date` follow (a)(1) ("on or before the 26th day of the month … not less than the lowest announced class price for the preceding month"); `final_payment.due_date` follows (a)(2) ("no later than the day after the required date of payment by the Market Administrator").

**7.6 `get_producer_statement` → success (mandated content)**
```json
{
  "statement_id": "STMT-2025-08-0142",
  "settlement_id": "STL-2025-08-0142",
  "producer": {
    "name": "Glenn R. Aucoin",
    "address": {"line1": "1442 Ridge Road", "city": "Enosburg Falls", "state": "VT", "postal_code": "05450"},
    "grade_a_identifier": "VT-A-2214",
    "payroll_number": "0142"
  },
  "month": "2025-08",
  "receipts": {
    "dates_received": ["2025-08-01", "2025-08-03", "2025-08-05"],
    "daily_pounds": [21450, 20880, 21610],
    "days_received": 15,
    "total_pounds": 500000
  },
  "components": {"butterfat_pounds": 19000.0, "protein_pounds": 15500.0, "other_solids_pounds": 28500.0, "month_avg_scc_thousands": 192},
  "minimum_rates": {
    "ppd": 0.42, "butterfat_price": 2.7401, "protein_price": 2.1017, "other_solids_price": 0.2917,
    "somatic_cell_adjustment_rate": 0.00090, "statistical_uniform_price": 18.40
  },
  "rate_used": {"ppd": 0.42, "note": "Announced producer price differential (7 CFR 1001.62)"},
  "deductions": [
    {"nature": "hauling", "rate_basis": "per cwt", "rate": 0.35, "amount": 1750.00},
    {"nature": "cooperative marketing service", "rate_basis": "per cwt", "rate": 0.10, "amount": 500.00},
    {"nature": "national promotion assessment", "rate_basis": "per cwt", "rate": 0.15, "amount": 750.00},
    {"nature": "lab testing fee", "rate_basis": "per cwt", "rate": 0.02, "amount": 100.00}
  ],
  "partial_payment": 42997.50,
  "net_amount_of_payment": 92651.70,
  "final_payment_due_date": "2025-09-19",
  "issued_date": "2025-09-19",
  "retainable": true
}
```
Every element answers one clause of 7 CFR 1001.73(e): (1) "name, address, Grade A identifier … and the payroll number"; (2) "the month and dates that milk was received from the producer, including the daily and total pounds"; (3) "the total pounds of butterfat, protein, and other solids"; (4) "the minimum rate or rates at which payment to the producer is required"; (5) "the rate used in making payment if the rate is other than the applicable minimum rate"; (6) "the amount, or rate per hundredweight, or rate per pound of component, and the nature of each deduction claimed"; (7) "the net amount of payment."

**7.7 `exclude_load` → success**
```json
{
  "pickup_id": "PK-2025-08-0142-27",
  "producer_id": "PR-0142",
  "load_status": "excluded",
  "exclusion_code": "drug_residue_positive",
  "reason": "Beta-lactam positive on tanker screening; load diverted from the food chain",
  "excluded_pounds": 19840,
  "producer_month_cwt_after_exclusion": 4801.6,
  "quality_hold": {
    "hold_id": "QH-2025-0142",
    "hold_code": "drug_residue_positive",
    "started_date": "2025-08-27",
    "negative_loads_since_hold": 0,
    "required_negative_loads": 3,
    "reinstatement_status": "open"
  },
  "pool_marked_stale": true
}
```

**7.8 `record_payment` → refusal**
```json
{
  "error": "PARTIAL_PAYMENT_BELOW_MINIMUM",
  "message": "Partial payment of $41,650.00 is below the minimum for milk received during the first 15 days: the lowest announced class price for the preceding month was $17.55 per cwt on 2,450.0 cwt.",
  "param": "amount",
  "regulation": "7 CFR 1001.73(a)(1)",
  "settlement_id": "STL-2025-08-0142"
}
```

**7.9 `list_deadlines` → success (excerpt, as of 2025-09-05)**
```json
{
  "as_of": "2025-09-05",
  "deadlines": [
    {"deadline_id": "DL-0041", "category": "RECEIPTS_UTILIZATION_REPORT", "entity_ref": "R&U-2025-08", "obligation": "File the August receipts and utilization report", "regulation": "7 CFR 1001.30", "basis_date": "2025-08-31", "due_date": "2025-09-10", "days_remaining": 5, "status": "DUE_SOON"},
    {"deadline_id": "DL-0042", "category": "PPD_ANNOUNCEMENT", "entity_ref": "ANN-2025-08-PPD", "obligation": "Market Administrator announces the producer price differential and statistical uniform price", "regulation": "7 CFR 1001.62", "basis_date": "2025-08-31", "due_date": "2025-09-14", "days_remaining": 9, "status": "SCHEDULED"},
    {"deadline_id": "DL-0043", "category": "PSF_RECEIPT", "entity_ref": "POOL-2025-08", "obligation": "Funds must reach the Market Administrator for the producer-settlement fund obligation", "regulation": "7 CFR 1001.71", "basis_date": "2025-09-14", "due_date": "2025-09-16", "days_remaining": 11, "status": "SCHEDULED"},
    {"deadline_id": "DL-0044", "category": "PRODUCER_FINAL_PAYMENT", "entity_ref": "STL-2025-07-0142", "obligation": "Final settlement payment received by producer PR-0142 for July milk", "regulation": "7 CFR 1001.73(a)(2)", "basis_date": "2025-08-18", "due_date": "2025-08-19", "days_remaining": -17, "status": "MET"},
    {"deadline_id": "DL-0045", "category": "MARKETING_SERVICE_REMITTANCE", "entity_ref": "PROM-2025-08", "obligation": "Pay marketing-service deductions to the cooperative association with the per-producer statement", "regulation": "7 CFR 1000.86(b)", "basis_date": "2025-08-31", "due_date": "2025-09-15", "days_remaining": 10, "status": "SCHEDULED"},
    {"deadline_id": "DL-0046", "category": "REINSTATEMENT_TEST", "entity_ref": "QH-2025-0142", "obligation": "Collect consecutive negative drug-residue loads before the producer is reinstated (0 of 3)", "regulation": "policy_windows.drug_residue_negative_loads_for_reinstatement", "basis_date": "2025-08-27", "due_date": "2025-09-26", "days_remaining": 21, "status": "SCHEDULED"}
  ],
  "overdue_count": 0,
  "due_soon_count": 1
}
```

**7.10 `check_order_compliance` → success (excerpt)**
```json
{
  "as_of": "2025-09-05",
  "scope": {"month": "2025-08", "producer_id": null},
  "violations": [
    {"code": "SCC_ABOVE_REGULATORY_LIMIT", "entity_ref": "PR-0219", "message": "August producer milk average somatic cell count was 812,000 cells/mL, above the federal limit of 750,000.", "regulation": "Federal SCC regulatory limit (750,000 cells/mL)"},
    {"code": "DRUG_RESIDUE_POSITIVE_LOAD", "entity_ref": "PK-2025-08-0142-27", "message": "Tanker load tested beta-lactam positive and was excluded from producer milk; no payment is due for 19,840 pounds.", "regulation": "7 CFR 1001.13 (producer milk) / National Milk Drug Residue Database program"}
  ],
  "warnings": [
    {"code": "PPD_ANNOUNCEMENT_PENDING", "entity_ref": "ANN-2025-08-PPD", "message": "August producer price differential is still scheduled; settlements cannot be finalized before 2025-09-14.", "regulation": "7 CFR 1001.62"},
    {"code": "PARTIAL_PAYMENT_DUE_SOON", "entity_ref": "PR-0142", "message": "Partial payment for milk received 2025-08-01 to 2025-08-15 is due to reach the producer by 2025-08-26.", "regulation": "7 CFR 1001.73(a)(1)"},
    {"code": "SCC_ADJUSTMENT_NEGATIVE", "entity_ref": "PR-0301", "message": "Producer month-average SCC of 412,000 gives a negative somatic cell adjustment of $0.03 per cwt.", "regulation": "7 CFR 1000.50(p)"}
  ]
}
```

**7.11 `get_reference_data` → success (excerpt)**
```json
{
  "tables": [
    {"table": "base_pricing_factors", "rows": [
      {"code": "class3_protein_factor", "description": "Class III skim milk price = protein price x 3.30", "attributes": {"value": 3.30, "regulation": "7 CFR 1000.50(i)"}},
      {"code": "scc_adjustment_factor", "description": "Multiply 0.0005 by the weighted average block cheese price", "attributes": {"value": 0.0005, "regulation": "7 CFR 1000.50(p)(1)"}},
      {"code": "scc_standard_thousands", "description": "Subtract the somatic cell count of the milk (reported in thousands) from 350", "attributes": {"value": 350, "regulation": "7 CFR 1000.50(p)(2)"}}
    ]},
    {"table": "deduction_codes", "rows": [
      {"code": "marketing_service_assessment", "description": "Marketing-service deduction where the Market Administrator performs the services", "attributes": {"max_cents_per_cwt": 7, "remit_to": "market_administrator", "regulation": "7 CFR 1000.86(a)"}},
      {"code": "cooperative_marketing_service", "description": "Deductions authorized by the membership agreement where the cooperative performs the services", "attributes": {"remit_to": "cooperative_association", "statement_required": true, "regulation": "7 CFR 1000.86(b)"}},
      {"code": "national_promotion", "description": "Dairy promotion and research assessment collected on milk marketed for commercial use", "attributes": {"cents_per_cwt": 15, "credit_max_cents_per_cwt": 10, "regulation": "7 CFR 1150.152(a)(1),(c)"}}
    ]},
    {"table": "deadline_categories", "rows": [
      {"code": "CLASS_COMPONENT_PRICE_ANNOUNCEMENT", "description": "Eleven class, component and somatic-cell prices for the preceding month", "attributes": {"day_of_following_month": 5, "regulation": "7 CFR 1000.53(a)"}},
      {"code": "ADVANCED_PRICE_ANNOUNCEMENT", "description": "Class I and Class II skim/nonfat-solids prices and advanced pricing factors for the following month", "attributes": {"day_of_month": 23, "regulation": "7 CFR 1000.53(b)"}},
      {"code": "PRODUCER_PARTIAL_PAYMENT", "description": "Partial payment for milk received during the first 15 days of the month", "attributes": {"day_of_month": 26, "regulation": "7 CFR 1001.73(a)(1)"}}
    ]}
  ]
}
```