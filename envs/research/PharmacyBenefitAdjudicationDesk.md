# PharmacyBenefitAdjudicationDesk

## 1. Direction

**PharmacyBenefitAdjudicationDesk** — a pharmacy benefit manager's real-time point-of-sale claim-adjudication, benefit-accumulator, drug prior-authorization and Part D reporting desk, reproducing the NCPDP Telecommunication Standard vD.0 transaction contract and the 42 CFR Part 423 Subpart M clocks.
**Gap filled:** every health-domain desk in the catalogue owns *medical* claim exchange (HIPAA X12 837/277/835 in `MedicalClaimClearinghouse`, HL7 Da Vinci PAS prior authorization in `PayerPriorAuthorizationDesk`) or *wholesale* drug custody (DSCSA/EPCIS in `WholesaleDrugTraceabilityDesk`). Nothing owns the **pharmacy benefit layer**: the D.0 real-time adjudication transaction, the member benefit accumulator (deductible/TrOOP) that determines the price of a claim, formulary/quantity/refill-too-soon/DUR edits, drug prior authorization and formulary/tiering exceptions, or the Part D PDE and pharmacy price-concession obligations that flow from each paid claim.

## 2. Overview

The desk is the system of record for one PBM's adjudication operations over a portfolio of benefit plans identified by a BIN/PCN pair (NCPDP D.0 Transaction Header Segment, fields 101-A1/104-A4). It owns the **plan → benefit design → formulary → member accumulator** reference layer, the **pharmacy network and prescriber** counterparty registry, the **claim** (the central state machine: received → paid / rejected / duplicate / captured → reversed, resubmitted, or cancelled), the **prior authorization and Part D coverage-determination/appeal** ledgers, and the two financial-reporting ledgers that hang off every Part D paid claim — **PDE submission** to CMS (within 7 calendar days) and **pharmacy price-concession reconciliation / remittance**. Counterparties (pharmacies, prescribers, members, CMS, the plan's P&T committee) are records in desk state whose responses arrive as updated records or inbound transactions; all clocks derive from `desk_profile.today` and the desk's holiday calendar, and every workflow completes with this environment alone.

## 3. Entities

Field names are snake_case. NCPDP field identifiers in `()` are the wire provenance; amounts are decimal dollars in tool responses and are transmitted on the wire as NCPDP amount fields with an **implied decimal point of two places** (NCPDP D.0 Data Dictionary) — the response blocks below show both.

### 3.1 `desk_profile` (singleton)
| field | type | constraints / default | description |
|---|---|---|---|
| desk_id | string | default `PBM-DESK-001` | Desk identity |
| processor_name | string | default `NorthbridgeRx Pharmacy Benefit Services` | PBM legal/operating name |
| bin | string(6) | default `610014` | Issuer BIN the desk answers to (101-A1) |
| processor_control_numbers | array<string> | ≥1, default `["PBMADJ01","PBMADJ02","PBMMEDD"]` | Accepted PCNs (104-A4) |
| today | date | default `2025-03-10` | **Sole clock** for every derived deadline |
| holiday_calendar | array<date> | federal holidays of `today`'s year | Business-day base for desk-side operational notices |
| default_plan_year | integer | default `2025` | Plan year used when a transaction does not identify one |
| part_d_contracts | array<{contract_id, pbp_code, plan_year}> | e.g. `S5601 / 000 / 2025` | CMS Part D contract + PBP the desk reports under |
| pharmacy_help_desk_number | string | default `1-800-555-0142` | Counterparty contact surfaced in reject messages |
| edit_stack_version | string | default `EDITS-2025.02` | Version of the adjudication edit sequence |
| coverage_determination_extension_policy | object | `{standard_days: 14, expedited_hours: 72}` | Extension limits applied per 42 CFR 423.568(c) |
| reversal_window_days | integer | default `60` | Desk-configurable window in which a paid claim may be reversed |

### 3.2 `plan`
| field | type | constraints / default | description |
|---|---|---|---|
| plan_id | string | PK, e.g. `PLN-MEDD-0001` | Plan record |
| plan_name | string | | e.g. `NorthbridgeRx Standard PDP 2025` |
| plan_type | enum | `commercial` \| `medicare_part_d` \| `medicaid_ffs` \| `exchange` \| `egwp` | Drives which clock set and benefit model applies |
| group_id | string | e.g. `GRP-4410` | Group the member's card carries (301-C1) |
| bin / pcn | string(6) / string | (101-A1)/(104-A4) | Routing identity |
| plan_year | integer | 2024–2026 shipped | Benefit year |
| contract_id / pbp_code | string / string | Part D only, e.g. `S5601` / `000` | CMS contract and plan benefit package |
| benefit_design_id | string | FK | Active benefit design |
| effective_date / termination_date | date | | Plan availability window |
| retail_days_supply_limit | integer | default `30` | POS retail day-supply cap (405-D5) |
| mail_order_days_supply_limit | integer | default `90` | Mail/specialty cap |
| refill_too_soon_percent | number | default `80.0` | Percent of prior days supply that must elapse |
| duplicate_edit_same_day_only | bool | default `true` | Duplicate detection scope |
| other_insurance_required | bool | default `true` on Part D | Whether a COB segment must accompany the claim |
| pde_reporting_enabled | bool | default `true` on Part D | Whether paid claims must become PDE records |
| status | enum | `active` \| `terminated` | |

### 3.3 `benefit_design`
| field | type | constraints / default | description |
|---|---|---|---|
| benefit_design_id | string | PK | |
| plan_id / plan_year | string / integer | FK | |
| model | enum | `defined_standard_partd_2025` \| `defined_standard_partd_2026` \| `commercial_deductible_copay` \| `medicaid_no_cost_share` | Cost-share model |
| deductible_amount | money | 2025 Part D: `590.00`; 2026: `615.00` (CMS annual benefit-parameter notice) | Annual deductible |
| out_of_pocket_threshold | money | 2025: `2000.00`; 2026: `2100.00` (IRA §11201 redesign; 42 CFR 423.100 "annual out-of-pocket threshold") | TrOOP cap that ends member cost sharing |
| catastrophic_member_cost_share | money | `0.00` | Post-cap cost sharing for covered drugs under the redesign |
| brand_manufacturer_discount_percent | number | `10.0` in `initial_coverage` for Part D brands | Manufacturer discount program, counts toward the OOP threshold |
| phase_rules | array<coverage_phase_rule> | see 3.3.1 | Ordered phases |
| tier_rules | array<tier_rule> | see 3.3.2 | Tier cost sharing |
| prior_authorization_required_tiers | array<integer> | default `[4,5]` | Tiers where PA is mandatory |
| step_therapy_required | bool | default `true` | Whether step therapy applies to non-preferred tiers |
| lics_cost_sharing | array<lics_rule> | LICS 1–4 | Low-income cost-sharing overrides (42 CFR 423.780) |
| effective_date / termination_date | date | | |

**3.3.1 `coverage_phase_rule`:** `phase` (`deductible` \| `initial_coverage` \| `coverage_gap` *(legacy designs only; eliminated from the Part D defined standard benefit for 2025)* \| `catastrophic`), `sequence`, `enters_when_out_of_pocket_reaches` (money), `applies_to_tiers` (array), `member_cost_share_override`.
**3.3.2 `tier_rule`:** `tier`, `tier_name`, `member_cost_type` (`copay` \| `coinsurance_percent`), `cost_share_by_phase` (`{deductible, initial_coverage, coverage_gap, catastrophic}`), `deductible_applies` (bool), `days_supply_limit`, `quantity_limit_required` (bool).

### 3.4 `formulary_entry`
| field | type | constraints / default | description |
|---|---|---|---|
| formulary_entry_id | string | PK | |
| benefit_design_id | string | FK | |
| ndc_11 | string(11) | e.g. `00093314098` | Product/Service ID (407-D7) |
| ndc_10 / labeler | string | e.g. `00093-3140` / `Teva` | Convenience identifiers |
| drug_name / generic_name / brand_name | string | e.g. `Amlodipine 10 mg tablet` | |
| is_brand | bool | | Brand vs generic (drives MAC and DAW edits) |
| tier | integer | 1–5 | Formulary tier |
| drug_type | enum | `generic` \| `brand` \| `specialty` \| `biosimilar` \| `vaccine` | |
| protected_class | string \| null | `antidepressant` \| `antipsychotic` \| `anticonvulsant` \| `hiv_aids` \| `immunosuppressant` \| `antineoplastic` | USP protected classes (42 CFR 423.120(b)(2)) |
| prior_authorization_required | bool | default false | Gates `75 Prior Authorization Required` |
| step_therapy_required | bool | default false | |
| step_therapy_alternatives | array<ndc_11> | | Drugs that must be tried first |
| quantity_limit / quantity_limit_unit / quantity_limit_per_days | number / enum(`EA`,`ML`,`GM`) / integer | e.g. `30 / EA / 30` | Quantity edit |
| days_supply_limit | integer | default 30 | |
| specialty_pharmacy_required | bool | default false | Specialty network gate |
| maintenance_drug | bool | default false | 90-day / mail eligibility |
| controlled_schedule | string \| null | `II`–`V` | |
| coverage_status | enum | `covered` \| `non_formulary` \| `excluded` \| `part_d_excluded` | Gates `70 Product/Service Not Covered` |
| effective_date / termination_date | date | | |

### 3.5 `member` (keyed by `member_id` + `person_code`)
| field | type | constraints / default | description |
|---|---|---|---|
| member_id | string(≤20) | e.g. `C4410001234` | Cardholder ID (312-CC) |
| person_code | string(2) | default `01` | Family member index (313-CD) |
| relationship_code | enum | `1` cardholder \| `2` spouse \| `3` child \| `4` other (306-C6) | |
| first_name / last_name / date_of_birth / gender | string / string / date / enum(`M`,`F`,`U`) | DOB transmitted CCYYMMDD (401-D1 family) | |
| group_id / plan_id / bin / pcn | string | FK | Coverage routing |
| coverage_effective_date / coverage_termination_date | date | | Eligibility window |
| lics_level | enum(1,2,3,4) \| null | Part D only | Low-income cost-sharing level |
| dual_eligible | bool | | Medicare/Medicaid dual |
| hospice / nursing_facility_resident | bool | | Benefit-exclusion gates |
| medicare_beneficiary_id | string(11) | e.g. `1EG4-TE5-MK73` | MBI |
| other_insurance | array<{payer_id, payer_name, payer_sequence, coverage_type, effective_date, termination_date, cob_required}> | | COB driver |
| mail_order_eligible / maintenance_90_day_eligible | bool | | |
| state / zip | string | | |
| status | enum | `active` \| `terminated` \| `suspended` | |

### 3.6 `member_accumulator` (one per member + person_code + plan_year)
| field | type | description |
|---|---|---|
| accumulator_id | string | PK |
| member_id / person_code / plan_id / plan_year | | Key |
| current_phase | enum `deductible` \| `initial_coverage` \| `coverage_gap` \| `catastrophic` | Phase reached |
| deductible_applied / deductible_remaining | money | |
| troop_applied | money | True out-of-pocket (member cost share + applicable manufacturer discount), 42 CFR 423.100 |
| out_of_pocket_threshold / out_of_pocket_remaining | money | |
| catastrophic_effective_date | date \| null | Date the cap was reached |
| total_drug_cost_ytd / plan_paid_ytd | money | |
| lics_level_in_effect | enum \| null | |
| last_fill_history | array<{prescription_reference_number, pharmacy_id, last_fill_date, last_days_supply, last_quantity, fill_number, last_ndc_11}> | Powers refill-too-soon and duplicate edits |
| last_claim_date | date | |
| pde_reported_through | date | PDE coverage watermark |

### 3.7 `pharmacy`
| field | type | constraints / default | description |
|---|---|---|---|
| pharmacy_id | string(7) | e.g. `1234567` | NCPDP provider ID |
| npi | string(10) | e.g. `1234567893` | NPI (45 CFR Part 162) |
| service_provider_id_qualifier | string(2) | default `01` (NPI) | 202-B2 |
| store_name / chain_name / chain_code | string | e.g. `Bayside Drug #214` / `Bayside` / `AKQ` | |
| pharmacy_type | enum | `retail` \| `chain` \| `mail` \| `specialty` \| `long_term_care` \| `home_infusion` \| `indian_health_service` \| `federal` | Gates specialty and mail edits |
| address / city / state / zip | string | | |
| network_status | enum | `in_network` \| `out_of_network` \| `terminated` | Network edit; out-of-network still pays in the 42 CFR 423.124 circumstances |
| contract_effective_date / contract_termination_date | date | | Date-of-service gating |
| cost_basis_type | enum | `awp_discount` \| `nadac` \| `wac_acquisition` \| `mac` | Drives 423-DN |
| cost_basis_percent | number | e.g. `15.0` (AWP minus 15%) | |
| dispensing_fee / generic_dispensing_fee / specialty_dispensing_fee / ninety_day_dispensing_fee | money | e.g. `1.25 / 1.50 / 3.00 / 2.00` | Contracted fees |
| usual_and_customary_pricing | bool | default true | Payment capped by submitted U&C (426-DQ) |
| specialty_accredited | bool | | URAC/ACHC |
| contract_340b | bool | default false | 340B contract pharmacy |
| credentialing_expires_on | date | | |
| status | enum | `active` \| `suspended` \| `terminated` | |

### 3.8 `prescriber`
| field | type | constraints / default | description |
|---|---|---|---|
| prescriber_id | string | e.g. `1234567893` (NPI) or `AB1234563` (DEA) | 411-DB |
| prescriber_id_qualifier | enum | `01` NPI \| `08` DEA \| `12` state license (466-EZ) | |
| npi / dea_number / state_license_number / license_state | string | | |
| first_name / last_name / credential / specialty | string | e.g. `MD`, `NP`, `Internal Medicine` | |
| practice_name / address / city / state / zip / phone | string | | |
| in_network | bool | | |
| controlled_substance_authorized | bool | | Gates scheduled-drug claims |
| epcs_enabled | bool | | |
| status | enum | `active` \| `inactive` | |

### 3.9 `claim` (central state machine; one row per NCPDP transaction)
Submitted/request side (D.0 Claim, Patient, Pricing, COB and DUR/PPS segments):
`claim_id`, `transaction_code` (`B1` billing, `B2` reversal, `E1` eligibility, `N1`/`N2` information reporting, `P1` PA request, `P2` PA reversal, `P3` PA inquiry), `version_release` (`D0`), `transaction_count`, `bin`, `pcn`, `member_id` (312-CC), `person_code` (313-CD), `relationship_code` (306-C6), `date_of_birth`, `group_id`, `service_provider_id` (201-B1), `service_provider_id_qualifier` (202-B2), `pharmacy_id`, `prescriber_id` (411-DB), `prescriber_id_qualifier` (466-EZ), `date_of_service` (401-D1, CCYYMMDD), `date_prescription_written` (414-DE), `prescription_reference_number` (402-D2), `fill_number` (403-D3), `product_service_id` (407-D7 NDC-11), `product_service_id_qualifier` (436-E1, `03`), `quantity_dispensed` (442-E7), `days_supply` (405-D5), `quantity_prescribed` (460-ET), `compound_code` (406-D6), `dispense_as_written` (408-D8, 0–9 DAW), `prescription_origin_code` (419-DJ, 0–5), `submission_clarification_codes` (array ≤4, 420-DK), `ingredient_cost_submitted` (409-D9), `dispensing_fee_submitted` (412-DC), `usual_and_customary_charge_submitted` (426-DQ), `gross_amount_due_submitted` (430-DU), `patient_paid_amount_submitted` (433-DX), `other_payers` (array<{other_payer_id, other_payer_id_qualifier, benefit_type, amount_paid}>), `dur_pss` (array ≤3 of `{reason_for_service_code (439-E4), professional_service_code (440-E5), result_of_service_code (441-E6)}`), `authorization_number_submitted` (503-F3), `received_at`.

Adjudication/response side: `adjudicated_at`, `adjudication_status` (`received` \| `paid` \| `rejected` \| `duplicate` \| `captured` \| `approved` \| `reversed` \| `cancelled`), `transaction_response_status` (112-AN: `P`,`R`,`D`,`A`,`C`), `reject_count` (510-FA), `reject_codes` (511-FB…514-FE), `pricing_response` (`418-DJ` ingredient cost paid, `420-DK` dispensing fee paid, `521-FL` incentive amount paid, `426-DQ` U&C, `430-DU` gross amount due, `505-F5` patient pay amount, `509-F9` total amount paid, `517-FH` amount applied to periodic deductible, `518-FI` amount of copay, `519-FJ` amount applied to benefit maximum, `520-FK` amount exceeding benefit maximum, `423-DN` basis of cost determination), `coverage_phase_applied`, `member_accumulator_after`, `additional_message_information` (504-F4 / 526-FQ pair), `authorization_number_returned` (503-F3), `reversal` ({reversal_id, original_claim_id, reversal_date, reversal_reason, status}) when `transaction_code = B2`, `original_claim_id` (on B2), `resubmission_of_claim_id` (on a corrected B1), `resolution_of_reject_code`, `pde` ({pde_id, submitted_at, cms_status, adjustment_of_pde_id}).

### 3.10 `prior_authorization`
`pa_id`, `authorization_number` (503-F3 value, e.g. `A0009123456`), `member_id`, `person_code`, `plan_id`, `ndc_11`, `pa_type` (`prior_authorization` \| `step_therapy` \| `quantity_limit` \| `formulary_exception` \| `tiering_exception` \| `non_formulary`), `request_source` (`prescriber` \| `pharmacy` \| `member`), `prescriber_id` + qualifier, `request_date`, `requested_quantity`, `requested_days_supply`, `requested_fills`, `expedited` (bool — Part D expedited handling, 72 hours), `step_therapy_tried` (array), `diagnosis_codes` (array), `clinical_information`, `supporting_documentation_received` (bool), `status` (`submitted` \| `pended` \| `approved` \| `denied` \| `expired` \| `cancelled`), `criteria_met` (array), `approved_quantity`, `approved_days_supply`, `approved_fills`, `fills_used`, `effective_date`, `expiration_date`, `decision_due_date` (7 calendar days standard / 72 hours expedited by inheriting the Part D coverage-determination clock, 42 CFR 423.568), `decision_date`, `reviewer_id`, `denial_reason_code`, `denial_notice_sent_date`, `appeal` ({level, coverage_determination_id}).

### 3.11 `coverage_determination`
Part D formal request and appeal ledger (statutory clocks apply only to `plan_type = medicare_part_d`):
`coverage_determination_id`, `request_type` (`coverage_determination` \| `exception` \| `redetermination` \| `reconsideration` \| `grievance`), `level` (1 plan, 2 plan redetermination, 3 IRE reconsideration), `member_id`, `person_code`, `plan_id`, `contract_id`, `ndc_11`, `related_pa_id`, `received_date`, `received_via` (`oral` \| `written` \| `portal` \| `fax`), `expedited` (bool), `expedited_supported` (bool), `prescriber_support_statement_received` (bool), `supporting_information`, `status` (`received` \| `pended` \| `approved` \| `denied` \| `partially_approved` \| `withdrawn` \| `dismissed`), `decision_due_date` (standard 7 calendar days / expedited 72 hours, 42 CFR 423.568; 7 calendar days / 72 hours for a redetermination, 42 CFR 423.590; grievance 30 calendar days, 42 CFR 423.564), `extension_used`, `extension_due_date`, `decision_date`, `decision`, `denial_reason`, `notice_type`, `notice_sent_date`, `notice_delivery_method`, `reviewer_id`, `appealed_to_level`, `closed_date`.

### 3.12 `pde_record`
`pde_id`, `claim_id`, `member_id`, `person_code`, `contract_id`, `pbp_code`, `plan_year`, `pde_date`, `ndc_11`, `quantity_dispensed`, `days_supply`, `dispensing_status_code`, `drug_coverage_status_code`, `ingredient_cost_paid`, `dispensing_fee_paid`, `total_amount_paid`, `patient_pay_amount`, `low_income_cost_share_level`, `manufacturer_discount_amount`, `gross_drug_cost_above_oop_threshold` (bool), `troop_basis_reported`, `prescriber_id` + qualifier, `submission_date`, `submission_batch_id`, `due_date` (adjudication date + 7 calendar days), `cms_status` (`pending` \| `accepted` \| `rejected`), `cms_error_text`, `reversal_of_pde_id`, `reversed` (bool).

### 3.13 `pharmacy_remittance`
`remittance_id`, `pharmacy_id`, `period_start`, `period_end`, `claims_paid_count`, `ingredient_cost_total`, `dispensing_fee_total`, `incentive_total`, `gross_paid`, `price_concession_reduction`, `net_paid`, `claim_ids` (sample), `payment_method` (`eft` \| `check` \| `ncpdp_batch`), `payment_date`, `payment_reference`, `status` (`draft` \| `approved` \| `paid`).

### 3.14 `price_concession_reconciliation`
`reconciliation_id`, `pharmacy_id`, `plan_id`, `quarter` (e.g. `2025-Q1`), `period_start`, `period_end`, `pos_concessions_reflected`, `retrospective_concessions`, `total_concessions`, `claims_count`, `total_ingredient_cost`, `total_dispensing_fee`, `amount_due_to_plan`, `amount_due_to_pharmacy`, `reconciliation_due_date`, `status` (`draft` \| `finalized` \| `paid` \| `disputed`), `remittance_id`.

### 3.15 `desk_event` (append-only)
`event_id`, `event_type` (e.g. `claim.received`, `claim.adjudicated`, `claim.reversed`, `pa.decided`, `pde.submitted`, `reconciliation.finalized`), `subject_type`, `subject_id`, `occurred_at`, `actor`, `payload`.

## 4. Tools

29 tools. Sources: NCPDP Telecommunication Standard Implementation Guide vD.0 (transaction/segment structure), NCPDP External Code List (code tables), 42 CFR Part 423 Subpart M (Part D clocks), CMS PDE data-submission requirements, CMS CY2023 final rule (87 FR 27704 — price concessions in the negotiated price), and the CMS annual Part D benefit-parameter notice.

**Discovery / reference**
1. `get_desk_profile()` → `desk_profile`. Use case: obtain `today`, BIN/PCN routing, contract IDs, extension policy before any dated derivation.
2. `get_reference_data(table?, filter?)` → code tables of §6 (reject codes, DAW, DUR, transaction codes, 112-AN statuses, basis-of-cost codes, qualifiers, tiers, phases, LICS, denial reasons, units, SCC). Use case: resolve an enum before authoring a receive/adjudicate/decide call.
3. `list_plans(plan_type?, plan_year?, group_id?, status?, limit?, offset?)` → list envelope of plans.
4. `get_plan(plan_id, include_benefit_design=true)` → plan + benefit design (phase rules, tier rules, thresholds, LICS). Use case: know the cost-share math before adjudicating or deciding an exception.
5. `search_drugs(ndc_11?, drug_name?, generic_name?, plan_id, tier?, prior_authorization_required?, specialty_only?, covered?, limit?)` → formulary entries. Use case: resolve the NDC and its edit profile; verify a drug is covered on the date of service.
6. `search_members(member_id?, last_name?, date_of_birth?, group_id?, plan_id?, state?, limit?)` → member summaries with `member_id`/`person_code` (the identifiers every other tool requires).
7. `get_member(member_id, person_code?)` → member(s), coverage dates, other insurance, LICS, and the current `member_accumulator`, phase and TrOOP position.
8. `get_pharmacy(pharmacy_id?, npi?)` → network status, contract term dates, cost basis, dispensing fees, credentialing expiry, 340B flag.

**Eligibility and claim lifecycle**
9. `check_member_eligibility(member_id, person_code, pharmacy_id?, date_of_service, ndc_11?)` → D.0 E1-style eligibility response (plan/group, coverage window, COB list, current phase, deductible/TrOOP remaining, LICS, whether the drug would require PA). Read-only; writes a `desk_event`.
10. `receive_pharmacy_claim(transaction_code="B1", bin, pcn, pharmacy_id, member_id, person_code, date_of_service, prescription_reference_number, fill_number, product_service_id, quantity_dispensed, days_supply, prescriber_id, prescriber_id_qualifier="01", date_prescription_written?, quantity_prescribed?, compound_code?, dispense_as_written?, prescription_origin_code?, submission_clarification_codes?, ingredient_cost_submitted?, dispensing_fee_submitted?, usual_and_customary_charge_submitted?, gross_amount_due_submitted?, patient_paid_amount_submitted?, other_payers?, dur_pss?, authorization_number_submitted?, received_at?)` → the claim in `received` status, with format validation only (BIN/PCN routable, version, required segments, amount formatting). Errors: `unknown_bin`, `unknown_pcn`, `invalid_transaction_code`, `duplicate_reference` (same Rx+fill+date already received and not yet adjudicated).
11. `adjudicate_claim(claim_id)` → the D.0 transaction response. Runs the ordered edit stack (§5.2), prices the claim, mutates accumulators on payment, and sets `paid`/`rejected`/`duplicate`. Errors: `claim_not_adjudicable` (already adjudicated or cancelled).
12. `get_claim(claim_id)` → full claim: submitted segments, response block, DUR/PPS, other payers, accumulator snapshot after the claim, PDE link, reversal link, event history.
13. `list_claims(status?, member_id?, pharmacy_id?, plan_id?, transaction_code?, ndc_11?, date_of_service_from?, date_of_service_to?, received_from?, limit?, offset?)` → paginated work queue.
14. `reverse_claim(claim_id, reversal_date?, reversal_reason?)` → creates the B2 reversal record, sets the original claim to `reversed`, restores deductible/TrOOP accumulators, sets `pde.reversal_required`. Errors: `claim_not_reversible` (never paid), `already_reversed`, `reversal_window_expired`.
15. `resubmit_corrected_claim(claim_id, corrections{quantity_dispensed?, days_supply?, dispense_as_written?, submission_clarification_codes?, other_payers?, authorization_number_submitted?, patient_paid_amount_submitted?}, resubmission_reason)` → a new B1 in `received`, linked via `resubmission_of_claim_id`, echoing the prior reject codes on the record; the operator then calls `adjudicate_claim`. Errors: `no_rejectable_state`, `missing_correction`.
16. `cancel_claim(claim_id, reason)` → voids a claim that is `received` (or an unmatched `P1` PA request); errors `claim_already_adjudicated` otherwise.

**Prior authorization and Part D determinations**
17. `submit_prior_authorization(member_id, person_code, plan_id, ndc_11, prescriber_id, prescriber_id_qualifier, pa_type, request_source, requested_quantity, requested_days_supply, requested_fills, step_therapy_tried?, diagnosis_codes?, clinical_information?, expedited=false, request_date?)` → PA in `submitted` (criteria complete) or `pended` (supporting documentation missing), with `decision_due_date` inherited from the plan's clock set.
18. `decide_prior_authorization(pa_id, decision, criteria_met?, approved_quantity?, approved_days_supply?, approved_fills?, effective_date?, expiration_date?, denial_reason_code?, reviewer_id?, decided_at?)` → approval issues `authorization_number` (503-F3) and an expiration; denial sets `denial_notice_sent_date` obligation and opens the appeal path. Errors: `pa_not_decidable`, `invalid_effective_window`.
19. `get_prior_authorization(pa_id? | authorization_number?)` → PA record with fills used, remaining fills, expiry and appeal linkage.
20. `list_prior_authorizations(status?, member_id?, prescriber_id?, plan_id?, ndc_11?, due_before?, expires_before?, limit?, offset?)`.
21. `submit_coverage_determination(request_type, level, member_id, person_code, plan_id, ndc_11, received_via, expedited=false, related_pa_id?, prescriber_id?, prescriber_support_statement_received?, supporting_information?, received_date?)` → level 1/2/3 request with `decision_due_date` derived (7 calendar days standard, 72 hours expedited; grievance 30 calendar days).
22. `record_coverage_determination_decision(coverage_determination_id, decision, rationale, denial_reason?, notice_type?, notice_sent_date?, extension_days?, reviewer_id?, decided_at?)` → sets the decision, computes within-timeframe compliance, and on approval issues or extends the authorization.
23. `request_redetermination(coverage_determination_id, filing_party, rationale, expedited=false, received_date?)` → level-2 appeal record with its own 7-calendar-day / 72-hour clock (`423.590`), linked to the level-1 decision and notice.

**Part D reporting, pharmacy settlement and compliance**
24. `submit_pde_batch(plan_id?, contract_id?, claim_ids?, as_of_date?)` → generates PDE records for paid Part D claims not yet reported, submits them, and returns per-record `cms_status` with `cms_error_text`; flags late records against the 7-calendar-day due date.
25. `run_price_concession_reconciliation(pharmacy_id, plan_id, quarter)` → statement of point-of-sale concessions already reflected in the negotiated price versus retrospective concessions, net amount due either way, and `reconciliation_due_date`.
26. `generate_pharmacy_remittance(pharmacy_id, period_start, period_end)` → draft remittance summing paid claims, ingredient cost, dispensing fees, incentives and the price-concession reduction.
27. `record_pharmacy_payment(remittance_id, payment_date, payment_method, payment_reference)` → settles the remittance, links the reconciliation, appends events.
28. `list_deadlines(category?, subject_id?, due_from?, due_to?, status?, limit?)` → derived inventory (PDE submission/reversal, coverage determination and redetermination decisions, grievance responses, PA expirations and remaining fills, next-eligible refill dates, member coverage terminations, pharmacy contract/credentialing expiries, DIR quarter ends, remittance cycles).
29. `check_compliance(plan_id?, pharmacy_id?, member_id?, horizon_days=30, include_ok=false)` → rule sweep returning findings with authority and remediation tool.

**Representative source operations deliberately excluded** as redundant or peripheral: N2/P2/P4 information-reporting and PA reversals (folded into reversal/accumulator restore), B3 rebill (removed in D.0), batch/file submission of claims (Batch Standard 1.2 — the desk works online transactions), NCPDP formulary-file distribution, pharmacy directory export, member premium billing and late-enrollment penalty, MTM (CMS Part D Benefit Manual ch. 7), Part D premium/TrOOP reporting files separate from the PDE (PDEs carry TrOOP), prescriber directory search (prescribers are validated inside adjudication), and the Medicare Prescription Payment Plan (member-facing, out of scope for an adjudication desk).

## 5. State & Rules

### 5.1 Lifecycles
- **Claim:** `received` → adjudicated as `paid` (112-AN `P`), `rejected` (`R`), `duplicate` (`D`), or `captured`/`approved` (`C`/`A`, used for eligibility and information-reporting transactions). `paid` → `reversed` (B2 claim record with `original_claim_id`). `rejected` → superseded by a corrected B1 linked through `resubmission_of_claim_id`. `received` → `cancelled`.
- **Prior authorization:** `submitted` → `pended` → `approved` (authorization number + effective/expiration window + authorized fills) → `expired` when `today > expiration_date`, or `denied` → appeal via `coverage_determination` level 1/2/3. Claims may cite an authorization only while it is `approved`, in date window, and within `approved_fills`/quantity.
- **Coverage determination:** `received` → `pended` (supporting information outstanding; decision clock still runs) → `approved`/`denied`/`partially_approved` → `closed`; level 2 redetermination and level 3 reconsideration open as new records linked to the prior level.
- **PDE:** `pending` → `accepted` or `rejected` (with error text) → adjustment/reversal PDE linked by `reversal_of_pde_id`.
- **Remittance / reconciliation:** `draft` → `approved` → `paid`; reconciliation `draft` → `finalized` → `paid`/`disputed`.

### 5.2 Adjudication edit stack (executed in this order; the first blocking edit group determines `reject_codes`)
1. **Routing/format** — BIN (101-A1), PCN (104-A4), version `D0`, required segments, date format CCYYMMDD (401-D1), amount implied-decimal formatting. Reject `01`/`03`/`04`.
2. **Pharmacy** — `network_status = in_network` (or a 42 CFR 423.124 out-of-network circumstance recorded on the claim), `date_of_service` within the network contract window, `credentialing_expires_on >= date_of_service`, provider ID qualifier valid (`202-B2 = 01`). Reject `40`.
3. **Prescriber** — `prescriber_id`/qualifier resolvable, status `active`, `controlled_substance_authorized` for schedule II–V. Reject "M/I Prescriber ID".
4. **Member eligibility** — member `status = active`, `coverage_effective_date <= date_of_service <= coverage_termination_date`, group/plan/BIN/PCN match, `person_code` valid, not `hospice` for a non-hospice benefit, plan `status = active`. Rejects `07`, `56`, `65`. Part D drugs may not be paid for a `part_d_excluded` indication.
5. **Drug coverage** — NDC present on the formulary for `date_of_service`, `coverage_status = covered`; specialty claims require a `specialty_pharmacy_required` pharmacy; `days_supply` within retail (30) or mail (90) limit. Rejects `70`, `76`.
6. **Quantity, refill, duplicate** — `quantity_dispensed` ≤ `quantity_limit` per `quantity_limit_per_days`, or a valid quantity-limit exception via `submission_clarification_codes`; same `prescription_reference_number`: reject `79 Refill Too Soon` when elapsed days < `refill_too_soon_percent` × prior `days_supply` (override permitted only with a documented SCC / lost-stolen-destroyed, dose change or vacation-supply authorization), suppress a `fill_number` lower than the highest paid fill; same member + Rx + `fill_number` + `date_of_service` + NDC as a paid claim → 112-AN `D` (duplicate) referencing the original claim. Rejects `76`, `79`.
7. **Prior authorization / step therapy / quantity-limit UM** — `prior_authorization_required`, `step_therapy_required` or a quantity-limit edit without an `authorization_number_submitted` that resolves to an approved, unexpired, unexhausted `prior_authorization` → reject `75`. Protected-class drugs (42 CFR 423.120(b)(2)) may not be excluded, and UM edits must offer the exceptions path (42 CFR 423.578).
8. **DUR/PPS** — the desk raises conflicts (drug–drug interaction, therapeutic duplication, high dose, drug–age, pregnancy, drug–sex); an unresolved conflict rejects the claim with `88 DUR Reject Error`, and the pharmacy resolves it by returning the conflict group with a `result_of_service_code` (`1A`/`1B` filled, … / `2A`/`2B` not filled) and a `professional_service_code`, or via `submission_clarification_codes`. Conflicts raised and resolved in the same transaction do not reject.
9. **Coordination of benefits** — when the member's `other_insurance` shows a primary payer with `cob_required`, the claim must carry `other_payers` with `amount_paid`/`patient_paid_amount_submitted` (433-DX); missing COB → reject. The plan adjudicates as secondary and the patient-pay amount is the residual after the other payer.
10. **Pricing** — ingredient cost = cost basis (`cost_basis_type`/`cost_basis_percent`) or MAC for generics, whichever is lower; plus the contracted dispensing fee (`dispensing_fee`, `generic_dispensing_fee`, `specialty_dispensing_fee`, `ninety_day_dispensing_fee`), minus any `521-FL` generic incentive credit; total paid may not exceed the submitted U&C charge (426-DQ). `423-DN` records the basis used.
11. **Cost share and accumulators** — apply the tier/phase rule: `deductible` phase (member pays the negotiated price until `deductible_amount`, unless the tier is deductible-exempt), `initial_coverage` (tier copay or coinsurance; Part D brands also accrue the 10% manufacturer discount that counts toward the OOP threshold), `catastrophic` (member cost share `0.00` once `troop_applied >= out_of_pocket_threshold`). LICS levels override cost sharing (42 CFR 423.780). Then update `member_accumulator`: `deductible_applied`, `troop_applied`, `total_drug_cost_ytd`, `plan_paid_ytd`, `current_phase`, `catastrophic_effective_date`, and append the fill to `last_fill_history`. **Reversal restores all of these to the pre-claim snapshot.**

### 5.3 Temporal rules (all measured from `desk_profile.today`, default 2025-03-10; Part D clocks are **calendar** days)
- **PDE submission — 7 calendar days** from `adjudicated_at`; the same 7-day window applies to PDE adjustments and reversals (CMS Part D PDE data-submission requirement; 42 CFR 423.322; CMS Prescription Drug Benefit Manual ch. 18). Late PDEs are `check_compliance` violations with remediation `submit_pde_batch`.
- **Level 1 coverage determination — 7 calendar days standard, 72 hours expedited**, extendable by up to 14 calendar days standard / 72 hours expedited when justified and documented (42 CFR 423.568).
- **Level 2 redetermination — 7 calendar days / 72 hours** (42 CFR 423.590); **level 3 IRE reconsideration — 7 calendar days / 72 hours** (42 CFR 423.600).
- **Grievance — 30 calendar days** (42 CFR 423.564).
- **Drug prior authorization** inherits the level-1 clock for Part D plans; for commercial plans the desk uses its plan-configured `decision_due_date` (default 2 business days, holiday calendar applied). PA approvals ship with an expiration (default 180 days) and an authorized fill count.
- **Refill-too-soon next eligible date** = prior `last_fill_date` + `refill_too_soon_percent` × prior `days_supply`; surfaced as a forward-looking deadline per (member, Rx).
- **Accumulator reset** on 1 January of `plan_year`; `deductible_applied`, `troop_applied`, `catastrophic_effective_date` and `pde_reported_through` reset, and a new `member_accumulator` row is created.
- **Plan-year benefit parameters** (shipped): CY2025 defined standard benefit — deductible `590.00`, out-of-pocket/TrOOP threshold `2,000.00`, coverage gap eliminated, catastrophic member cost share `0.00` (CMS annual Part D benefit-parameter notice; IRA §11201). CY2026 parameters ship as a second design (`615.00` / `2,100.00`).
- **Price concessions** must be reflected in the negotiated price at point of sale for CY2024 onward (CMS CY2023 final rule, 87 FR 27704); any remaining retrospective amounts reconcile quarterly, statement due at quarter close + 30 days (desk-configurable).
- **Reversal window** 60 calendar days after adjudication (`desk_profile.reversal_window_days`).
- **Member coverage termination, pharmacy contract termination and credentialing expiry** are gating dates, not merely warnings: a claim dated after any of them cannot pay.
- **PA expiration** gates later claims: a claim dated after `expiration_date` or exceeding `approved_fills` rejects `75` even if the authorization number is quoted.

### 5.4 Cross-entity rules
- A `paid` Part D claim with `pde_reporting_enabled` must produce exactly one `pde_record`; a reversed claim requires a reversal PDE (or pre-submission suppression). A PDE may never exist for a claim that is not `paid`.
- Reference-side referral is validated at adjudication time (pharmacy network status at `date_of_service`, member coverage window, formulary `effective_date`/`termination_date`) — never at record-creation time.
- `coverage_determination` level 2 must reference a level 1 record for the same member and NDC; a level 1 approval supersedes the related PA denial and issues a new authorization number.
- `price_concession_reconciliation.amount_due_to_plan` carries onto the next `pharmacy_remittance` as `price_concession_reduction`; a reconciliation cannot be `finalized` twice for the same pharmacy/quarter.
- `check_compliance` findings must cite an authority and a remediation tool: late PDE → `submit_pde_batch`; late coverage determination → `record_coverage_determination_decision`; claim paid on an expired PA → `reverse_claim`; claim paid to a terminated pharmacy or after member coverage termination → `reverse_claim`; missing COB on a paid secondary claim → `reverse_claim` + `resubmit_corrected_claim`.

## 6. Reference Data

Every table is a **subset of the named authoritative list** and should be reconciled against the current release before production; descriptions are the desk's operational gloss. Sources: NCPDP External Code List and D.0 appendices (reject codes, DAW, DUR/PPS, qualifiers, compound, origin codes); 42 CFR Part 423 (Part D); CMS PDE data dictionary.

| table | entries |
|---|---|
| `transaction_codes` | `B1` billing · `B2` reversal · `E1` eligibility verification · `N1` information reporting · `N2` information-reporting reversal · `P1` prior-authorization request · `P2` prior-authorization request reversal · `P3` prior-authorization inquiry · `P4` prior-authorization request reversal (no response) |
| `transaction_response_status_codes` (112-AN) | `P` paid · `R` rejected · `D` duplicate of a previously adjudicated claim · `A` approved (eligibility / information reporting) · `C` captured |
| `reject_codes` | `01` M/I BIN · `03` M/I Version/Release Number · `04` M/I Processor Control Number · `05` M/I Service Provider ID Qualifier · `07` M/I Cardholder ID · `25` M/I Prescription/Service Reference Number · `28` M/I Date Prescription Written · `29` M/I Date of Service · `40` pharmacy not contracted / not in network · `56` non-matched cardholder ID · `65` patient not covered on date of service · `70` Product/Service Not Covered · `75` Prior Authorization Required · `76` Plan Limitations Exceeded (quantity / days supply) · `79` Refill Too Soon · `88` DUR Reject Error · `90` host payer unavailable · `99` reserved / host-assigned |
| `daw_codes` (408-D8) | `0` no product selection indicated · `1` substitution not allowed by prescriber · `2` substitution allowed, patient requested brand · `3` substitution allowed, pharmacist selected product · `4` substitution allowed, generic not in stock · `5` substitution allowed, brand dispensed as generic · `6` override · `7` substitution not allowed, brand mandated by law · `8` substitution allowed, generic not available in marketplace · `9` other |
| `prescription_origin_codes` (419-DJ) | `0` not known · `1` written · `2` telephone · `3` electronic · `4` facsimile · `5` pharmacy |
| `dur_reason_for_service_codes` (439-E4) | `DD` drug–drug interaction · `TD` therapeutic duplication · `ER` early refill · `HD` high dose · `PA` drug–age conflict · `PG` drug–pregnancy conflict · `SX` drug–sex conflict · `MN` insufficient quantity dispensed · `CS` drug–disease conflict · `AT` additional reason (full list per External Code List) |
| `dur_result_of_service_codes` (441-E6) | `1A` filled as is, false positive · `1B` filled prescription as is · `1C` filled with different dose · `1D` filled with different directions · `1E` filled with different drug · `1F` filled with different quantity · `1G` filled with different drug and dose · `2A` prescription not filled · `2B` prescription not filled, prescriber consulted · `3A` additional result (per External Code List) |
| `basis_of_cost_determination_codes` (423-DN) | `01` AWP · `02` local wholesaler · `03` direct · `04` EAC (estimated acquisition cost) · `05` acquisition · `06` MAC (maximum allowable cost) · `08` NADAC |
| `prescriber_id_qualifiers` (466-EZ) | `01` NPI · `08` DEA · `12` state license number |
| `service_provider_id_qualifiers` (202-B2) | `01` NPI (default) · `02` plan-assigned provider identifier |
| `relationship_codes` (306-C6) | `1` cardholder · `2` spouse · `3` child · `4` other |
| `pharmacy_types` | retail · chain · mail · specialty · long_term_care · home_infusion · indian_health_service · federal |
| `coverage_phases` | deductible · initial_coverage · coverage_gap (legacy designs) · catastrophic |
| `formulary_tiers` | `1` generic (default copay 10.00) · `2` preferred brand (35.00) · `3` non-preferred brand (60.00) · `4` preferred specialty (25% coinsurance) · `5` non-preferred specialty (25% coinsurance, PA withheld until approved) |
| `lics_levels` | `1` full-benefit dual eligible, institutionalized — no deductible, minimal copays, no cost sharing in catastrophic · `2` other full-benefit dual eligible — no deductible, minimal copays · `3` income ≤135% FPL — no deductible, reduced coinsurance with copay caps · `4` income 135–150% FPL — reduced coinsurance with higher caps (exact CY amounts per the CMS annual LIS parameter notice; 42 CFR 423.780) |
| `coverage_determination_request_types` | coverage_determination · exception · formulary_exception · tiering_exception · redetermination · reconsideration · grievance |
| `pa_types` | prior_authorization · step_therapy · quantity_limit · formulary_exception · tiering_exception · non_formulary |
| `denial_reason_codes` | STEP_THERAPY_NOT_MET · DIAGNOSIS_NOT_SUPPORTED · NON_FORMULARY_NO_EXCEPTION · QUANTITY_EXCEEDS_LIMIT · AGE_RESTRICTION · PRESCRIBER_NOT_AUTHORIZED · NOT_A_PART_D_DRUG · NOT_MEDICALLY_NECESSARY · LACK_OF_SUPPORTING_INFORMATION · EXCLUDED_BY_PLAN · LICS_INELIGIBLE · DUPLICATE_REQUEST |
| `units_of_measure` | `EA` each · `ML` milliliter · `GM` gram · `CC` cubic centimeter |
| `compound_codes` (406-D6) | `0` not a compound · `1` compound (all ingredients covered) · `2` compound (not all ingredients covered) |
| `submission_clarification_codes` (420-DK) | desk-honored subset only: long-term-care dispensing · compound prescription processing · home-infusion dispensing · documented refill-too-soon override · delayed billing (load full values from the External Code List) |
| `dispensing_status_codes` (PDE) | `00` full fill · `P` partial fill · `O` other (per the CMS PDE data dictionary) |

## 7. Response Examples

Amount convention: NCPDP amount fields are transmitted with **two implied decimal places**; the desk returns decimal dollars in decoded keys and the raw wire values under the field-ID keys. Claim-level rejections are **successful tool responses** (`transaction_response_status: "R"`), not tool errors — only transport/desk-contract failures use the error envelope.

**7.1 `get_desk_profile`**
```json
{
  "desk_id": "PBM-DESK-001",
  "processor_name": "NorthbridgeRx Pharmacy Benefit Services",
  "bin": "610014",
  "processor_control_numbers": ["PBMADJ01", "PBMADJ02", "PBMMEDD"],
  "today": "2025-03-10",
  "default_plan_year": 2025,
  "part_d_contracts": [{"contract_id": "S5601", "pbp_code": "000", "plan_year": 2025}],
  "pharmacy_help_desk_number": "1-800-555-0142",
  "edit_stack_version": "EDITS-2025.02",
  "reversal_window_days": 60,
  "coverage_determination_extension_policy": {"standard_days": 14, "expedited_hours": 72},
  "holiday_calendar": ["2025-01-01","2025-01-20","2025-02-17","2025-05-26","2025-06-19","2025-07-04","2025-09-01","2025-10-13","2025-11-11","2025-11-27","2025-12-25"]
}
```

**7.2 `adjudicate_claim` — paid (Part D, tier 2 brand, initial coverage phase)**
```json
{
  "claim_id": "CLM-2025-0004821",
  "transaction_code": "B1",
  "version_release": "D0",
  "adjudication_status": "paid",
  "transaction_response_status": "P",
  "reject_count": "0",
  "date_of_service": "2025-03-10",
  "member_id": "C4410001234",
  "person_code": "01",
  "service_provider_id": "1234567",
  "prescription_reference_number": "7782110933441",
  "fill_number": 3,
  "product_service_id": "00093314098",
  "coverage_phase_applied": "initial_coverage",
  "pricing_response": {
    "418-DJ": "004011", "420-DK": "000112", "521-FL": "000000",
    "426-DQ": "006800", "430-DU": "006123", "505-F5": "002000",
    "509-F9": "004123", "517-FH": "000000", "518-FI": "002000",
    "520-FK": "000000", "423-DN": "04"
  },
  "amounts": {
    "ingredient_cost_paid": 40.11, "dispensing_fee_paid": 1.12,
    "total_amount_paid": 41.23, "patient_pay_amount": 20.00,
    "usual_and_customary_charge": 68.00, "gross_amount_due": 61.23,
    "amount_of_copay": 20.00, "amount_applied_to_periodic_deductible": 0.00
  },
  "member_accumulator_after": {
    "current_phase": "initial_coverage",
    "deductible_applied": 590.00, "deductible_remaining": 0.00,
    "troop_applied": 742.50, "out_of_pocket_remaining": 1257.50,
    "total_drug_cost_ytd": 3114.80, "plan_paid_ytd": 2372.30
  },
  "pde": {"pde_id": "PDE-0004821", "submitted_at": null, "cms_status": "pending", "due_date": "2025-03-17"},
  "additional_message_information": [
    {"504-F4": "M0", "526-FQ": ["CLAIM PAID PER NETWORK CONTRACT"]}
  ],
  "adjudicated_at": "2025-03-10T14:22:41Z"
}
```

**7.3 `adjudicate_claim` — rejected (refill too soon + prior authorization required)**
```json
{
  "claim_id": "CLM-2025-0004822",
  "adjudication_status": "rejected",
  "transaction_response_status": "R",
  "reject_count": "2",
  "reject_codes": [
    {"code": "79", "description": "Refill Too Soon"},
    {"code": "75", "description": "Prior Authorization Required"}
  ],
  "amounts": {"total_amount_paid": 0.00, "patient_pay_amount": 0.00},
  "member_accumulator_after": {
    "current_phase": "initial_coverage", "deductible_applied": 590.00,
    "troop_applied": 742.50, "out_of_pocket_remaining": 1257.50
  },
  "additional_message_information": [
    {"504-F4": "79", "526-FQ": ["REFILL TOO SOON - LAST FILL 02/14/2025 QTY 30 DAYS SUPPLY; NEXT ELIGIBLE FILL DATE 03/18/2025"]},
    {"504-F4": "75", "526-FQ": ["PRIOR AUTHORIZATION REQUIRED FOR NDC 00093314098 - SUBMIT P1 OR CALL 1-800-555-0142"]}
  ],
  "deadlines": [
    {"category": "refill_eligible", "subject_type": "member", "subject_id": "C4410001234/01/7782110933441", "due_date": "2025-03-18"}
  ],
  "adjudicated_at": "2025-03-10T14:24:07Z"
}
```

**7.4 `adjudicate_claim` — duplicate**
```json
{
  "claim_id": "CLM-2025-0004823",
  "adjudication_status": "duplicate",
  "transaction_response_status": "D",
  "duplicate_of_claim_id": "CLM-2025-0004790",
  "additional_message_information": [
    {"504-F4": "D", "526-FQ": ["DUPLICATE OF CLAIM CLM-2025-0004790 PAID 03/10/2025 FOR RX 7782110933441 FILL 3"]}
  ],
  "adjudicated_at": "2025-03-10T14:25:12Z"
}
```

**7.5 `check_member_eligibility` (E1 response)**
```json
{
  "member_id": "C4410001234",
  "person_code": "01",
  "date_of_service": "2025-03-10",
  "transaction_response_status": "A",
  "plan": {"plan_id": "PLN-MEDD-0001", "plan_name": "NorthbridgeRx Standard PDP 2025", "plan_type": "medicare_part_d", "group_id": "GRP-4410", "contract_id": "S5601", "pbp_code": "000"},
  "coverage": {"status": "active", "effective_date": "2025-01-01", "termination_date": "2025-12-31", "other_insurance": [{"payer_id": "PARTB", "payer_name": "Medicare Part B", "payer_sequence": "secondary"}]},
  "benefit_state": {"current_phase": "initial_coverage", "deductible_applied": 590.00, "deductible_remaining": 0.00, "troop_applied": 742.50, "out_of_pocket_remaining": 1257.50, "lics_level": null},
  "drug_check": {"ndc_11": "00093314098", "covered": true, "tier": 2, "prior_authorization_required": false, "quantity_limit": "30 EA per 30 days"}
}
```

**7.6 `decide_prior_authorization` — approved**
```json
{
  "pa_id": "PA-2025-000912",
  "authorization_number": "A0009123456",
  "status": "approved",
  "member_id": "C4410001234",
  "person_code": "01",
  "ndc_11": "00093314098",
  "pa_type": "prior_authorization",
  "approved_quantity": 90,
  "approved_days_supply": 90,
  "approved_fills": 3,
  "fills_used": 0,
  "effective_date": "2025-03-10",
  "expiration_date": "2025-09-06",
  "criteria_met": ["diagnosis_supported", "step_therapy_completed"],
  "reviewer_id": "RPH-204",
  "decision_date": "2025-03-10",
  "decision_due_date": "2025-03-12",
  "within_timeframe": true,
  "notice": {"notice_type": "approval", "notice_sent_date": "2025-03-10", "notice_delivery_method": "portal"}
}
```

**7.7 `list_claims` — paginated list envelope**
```json
{
  "claims": [
    {"claim_id": "CLM-2025-0004821", "transaction_code": "B1", "adjudication_status": "paid", "date_of_service": "2025-03-10", "member_id": "C4410001234", "person_code": "01", "pharmacy_id": "1234567", "product_service_id": "00093314098", "patient_pay_amount": 20.00, "total_amount_paid": 41.23, "next_obligation": {"category": "pde_submission", "due_date": "2025-03-17"}},
    {"claim_id": "CLM-2025-0004822", "transaction_code": "B1", "adjudication_status": "rejected", "date_of_service": "2025-03-10", "member_id": "C4410001234", "person_code": "01", "pharmacy_id": "1234567", "product_service_id": "00093314098", "reject_codes": ["79", "75"], "total_amount_paid": 0.00}
  ],
  "pagination": {"total": 412, "limit": 25, "offset": 0, "has_more": true, "next_offset": 25}
}
```

**7.8 `submit_pde_batch`**
```json
{
  "batch_id": "PDE-BATCH-2025-03-10-001",
  "contract_id": "S5601",
  "submitted_at": "2025-03-10T17:40:02Z",
  "records_submitted": 128,
  "accepted": 126,
  "rejected": 2,
  "late_records": 1,
  "rejections": [
    {"pde_id": "PDE-0004820", "claim_id": "CLM-2025-0004712", "due_date": "2025-03-07", "days_late": 3, "cms_status": "rejected", "cms_error_text": "PDE DATE PRECEDES PLAN YEAR / NDC NOT PAYABLE"},
    {"pde_id": "PDE-0004699", "claim_id": "CLM-2025-0004699", "due_date": "2025-03-09", "days_late": 1, "cms_status": "rejected", "cms_error_text": "DUPLICATE PDE"}
  ]
}
```

**7.9 Error envelope (tool-contract failure, not a claim rejection)**
```json
{
  "error": {
    "type": "invalid_request_error",
    "code": "unknown_pcn",
    "message": "Processor control number 'PBMADJ09' is not configured for BIN 610014.",
    "param": "pcn",
    "request_id": "req_8f21c0a4"
  }
}
```
```json
{
  "error": {
    "type": "conflict_error",
    "code": "claim_not_reversible",
    "message": "Claim CLM-2025-0004822 has adjudication_status 'rejected' and cannot be reversed; use resubmit_corrected_claim.",
    "param": "claim_id",
    "request_id": "req_8f21c0b1"
  }
}
```
```json
{
  "error": {
    "type": "invalid_request_error",
    "code": "missing_correction",
    "message": "A corrected claim must change at least one submitted field (quantity, days supply, DAW, submission clarification code, other payer amount, or authorization number).",
    "param": "corrections",
    "request_id": "req_8f21c0c7"
  }
}
```

**7.10 `list_deadlines` and `check_compliance`**
```json
{
  "deadlines": [
    {"deadline_id": "DL-2025-019844", "category": "pde_submission", "subject_type": "claim", "subject_id": "CLM-2025-0004821", "obligation": "Part D PDE submission", "basis_date": "2025-03-10", "due_date": "2025-03-17", "days_remaining": 7, "status": "open", "authority": "42 CFR 423.322; CMS PDE data submission requirement (7 calendar days)"},
    {"deadline_id": "DL-2025-019845", "category": "coverage_determination_decision", "subject_type": "coverage_determination", "subject_id": "CD-2025-00077", "obligation": "Expedited coverage determination decision", "basis_date": "2025-03-10", "due_date": "2025-03-13", "days_remaining": 3, "status": "open", "authority": "42 CFR 423.568 (72 hours expedited)"},
    {"deadline_id": "DL-2025-019846", "category": "pa_expiration", "subject_type": "prior_authorization", "subject_id": "PA-2025-000912", "obligation": "Prior authorization expiry", "basis_date": "2025-03-10", "due_date": "2025-09-06", "days_remaining": 180, "status": "open", "authority": "plan authorization terms"}
  ]
}
```
```json
{
  "findings": [
    {"finding_id": "F-2025-0007", "severity": "violation", "rule": "pde_late_submission", "subject_type": "claim", "subject_id": "CLM-2025-0004712", "detail": "PDE not submitted; due 2025-03-07, 3 calendar days late", "authority": "CMS PDE data submission requirement (7 calendar days)", "remediation": "submit_pde_batch"},
    {"finding_id": "F-2025-0008", "severity": "at_risk", "rule": "coverage_determination_decision_due", "subject_type": "coverage_determination", "subject_id": "CD-2025-00077", "detail": "Expedited decision due 2025-03-13T14:00:00Z; still in 'received'", "authority": "42 CFR 423.568", "remediation": "record_coverage_determination_decision"},
    {"finding_id": "F-2025-0009", "severity": "violation", "rule": "claim_paid_on_expired_authorization", "subject_type": "claim", "subject_id": "CLM-2025-0004402", "detail": "Claim paid on PA-2025-000311 (expired 2025-02-28)", "authority": "plan authorization terms", "remediation": "reverse_claim"}
  ]
}
```