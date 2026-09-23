# PowerSectorEmissionsComplianceDesk

## 1. Direction

A **power-sector emissions monitoring and allowance-compliance desk** for one electric generating company, reproducing EPA's Clean Air Markets (CAM) API suite and the ECMPS 2.0 reporting surface (monitoring plans, QA/certification, hourly emissions, quarterly electronic data reports) joined to the allowance ledger (accounts, holdings, transactions) and the annual/ozone-season true-up. It fills the gap for **market-based air-emissions compliance** — the one power-sector regulatory stack (40 CFR Parts 72–78 and Part 97) with no environment in the catalogue, distinct from RCRA waste custody and from voluntary building benchmarking.

## 2. Overview

The desk is the compliance system of record for a single generating company ("the designated representative's desk") that owns affected units at several facilities, each identified by an EPA/ORISPL `facility_id` (e.g. `3` = Barry). The company must **monitor** every affected unit with certified continuous monitoring systems, **report** hourly emissions quarterly to EPA, and **hold** enough allowances in each unit's compliance account by the allowance-transfer deadline (midnight March 1 following the control period; Feb 29 in leap years; next business day thereafter — 40 CFR 72.2, 73.35(a), 97.802) to cover its emissions. EPA then performs the deduction, applies FIFO (or a serial-number request submitted by the deadline), records excess emissions penalties, and rolls the position forward.

The environment joins three ledgers that must stay mutually consistent:

- **Monitoring ledger** — facility → unit → monitoring plan → monitoring systems → QA tests → certification applications.
- **Reporting ledger** — hourly emission records → apportioned summaries → quarterly emissions submissions with a designated-representative certification.
- **Allowance ledger** — allowance accounts → holdings (serial-number blocks, vintage year) → transactions → compliance obligation → deduction / excess emissions.

Every state advance is gated by a statutory clock that the desk derives on demand against `DeskProfile.today`: 45 days before a §75.4 certification deadline (electronic monitoring plan, §75.61), 21 days before initial certification tests (§75.62), 30 days after each calendar quarter (quarterly report, §75.64(a)), 4 QA operating quarters (RATA, Appendix B), and midnight March 1 (allowance transfer deadline, §73.35(a)). API behaviour follows the published CAM API limits: 1,000 requests/hour, 500 rows per page, 15-minute request timeout ([CAM API Portal](https://www.epa.gov/power-sector/cam-api-portal)).

## 3. Entities

All API-facing field names below are given in snake_case; the parenthesised name is the verbatim source field from the CAM API DTO where one was observed.

### 3.1 DeskProfile
Purpose: the desk's identity and temporal anchor; source of DR/ADR signatures and `today`.
Source: EPA/ECMPS reporting model ([ECMPS](https://www.epa.gov/power-sector/cam-api-portal)); §75.64(c) certification by the designated representative.

| field | type | constraints | default | description |
|---|---|---|---|---|
| desk_id | string | pk | — | Desk identifier, e.g. `PSECD-001`. |
| company_name | string | required | — | Owner/operator legal name, e.g. `"Alabama Power Company"` (verbatim from the `ownerOperator` DTO field). |
| designated_representative | string | required | — | Name of the DR who signs quarterly certifications (§75.64(c)). |
| alternate_designated_representative | string | — | null | ADR name. |
| responsible_official_email | string | email | — | Contact for CAMD correspondence. |
| participating_programs | string[] | enum from `program_codes` | — | Program codes the company reports under, e.g. `["ARP","CSNOX","CSSO2G2","MATS"]` — verbatim token format from `programCodeInfo`. |
| facility_ids | integer[] | ≥1 | — | Facilities in scope (CAM `facilityId`). |
| today | date | required | — | The desk's current date; every deadline is computed against it. |
| api_rate_limit_per_hour | integer | = 1000 | 1000 | CAM API published limit. |
| api_max_page_size | integer | = 500 | 500 | CAM API published page limit. |

### 3.2 Facility
Purpose: the reporting entity EPA keys on (ORISPL number); parent of units and accounts.
Source: live `GET https://api.epa.gov/easey/facilities-mgmt/facilities` (see §7.1) and §75.64(a)(1)–(3) facility information requirements.

| field | type | constraints | default | description |
|---|---|---|---|---|
| facility_record_id | integer | pk | — | CAM record key (`facilityRecordId`). |
| facility_id | integer | unique, required | — | ORISPL/EPA facility ID (`facilityId`), e.g. `3`. |
| facility_name | string | required | — | Plant name (`facilityName`), e.g. `"Barry"`. |
| state_code | string | 2 chars | — | `stateCode`, e.g. `"AL"`. |
| epa_region | integer | 1–10 | — | `epaRegion` (see §6.6). |
| county_code | string | — | null | County FIPS per §75.64(a)(1)(ii)(G). |
| latitude | number | −90..90 | null | §75.64(a)(1)(ii)(H). |
| longitude | number | −180..180 | null | §75.64(a)(1)(ii)(H). |
| source_category | string | enum | `"Electric Utility"` | `sellSourceCategory`/`buySourceCategory` token. |
| primary_sic_code | string | — | `"4911"` | §75.64(a)(1)(ii)(E). |
| airs_facility_id | string | — | null | EPA AIRS facility system ID, §75.64(a)(1)(ii)(B). |
| state_facility_id | string | — | null | §75.64(a)(1)(ii)(C). |
| owner_operator | string | pipe-delimited | — | `sellOwner`/`buyOwner`, e.g. `"Alabama Power Company (Operator)|Alabama Power Company (Owner)"`. |

### 3.3 Unit
Purpose: the affected unit (or common stack / common pipe header) that monitoring plans, QA tests, emissions and compliance obligations attach to.
Source: `facilities-mgmt` unit attributes; §75.64(a)(8)–(14) unit-level reporting; §75.19 low-mass-emissions option.

| field | type | constraints | default | description |
|---|---|---|---|---|
| unit_id | string | pk with facility_id | — | Unit identifier, e.g. `"1"`, `"5A"`, or a stack/pipe header ID. |
| facility_id | integer | fk → Facility | — | Parent facility. |
| unit_type | string | enum `unit_types` | — | Boiler/turbine/other code, e.g. `"Horizontal, dry bottom boiler"`. |
| associated_stacks | string | — | null | Stack/pipe identifiers for a unit using a common stack. |
| max_hourly_heat_input_mmbtu | number | >0 | — | Design heat input, basis for Appendix D/E methodology eligibility. |
| commercial_operation_date | date | — | null | Drives the §75.4 certification deadline. |
| lme_flag | boolean | — | false | Low-mass-emissions unit electing §75.19 methodology. |
| primary_fuel_type | string | enum `fuel_types` | — | Fuel code, e.g. `"Coal"`, `"Natural Gas"`. |
| secondary_fuel_type | string | enum `fuel_types` | null | Secondary fuel (if any). |
| so2_controls | string | — | null | Add-on SO2 control description (`so2Controls`). |
| nox_controls | string | — | null | Add-on NOx control (`noxControls`). |
| participating_programs | string[] | enum `program_codes` | — | e.g. `["ARP","CNOX","CSNOXOS"]`. |
| operating_hours_this_quarter | number | ≥0, derived | 0 | Basis for the QA-operating-quarter count (≥168 h, Appendix B). |

### 3.4 MonitoringPlan
Purpose: the unit's electronic monitoring plan; must be submitted on time and current operating conditions affirmed each quarter.
Source: `monitor-plan-mgmt`; §75.53, §75.61, §75.62, §75.64(a)(4), §75.64(b).

| field | type | constraints | default | description |
|---|---|---|---|---|
| plan_id | string | pk | — | e.g. `MP-3-1-v4`. |
| facility_id | integer | fk | — | — |
| unit_id | string | fk | — | — |
| version | integer | ≥1, monotonic | 1 | Increments on every approved update. |
| status | string | enum `draft,submitted,approved,superseded` | `draft` | Lifecycle state. |
| monitoring_methodologies | string[] | enum `methodology_codes` | — | e.g. `["CEMS_APPENDIX_B","APPENDIX_D","LME"]`. |
| submitted_date | date | — | null | Set by `submit_monitoring_plan`. |
| approved_date | date | — | null | EPA approval. |
| required_by_date | date | derived | — | 45 days before the §75.4 deadline (§75.61); or 21 days before initial certification tests (§75.62). |
| update_reason | string | enum `initial_plan,approval,change_in_operation,change_in_monitoring,annual_update` | — | §75.53(b) trigger. |
| components | MonitorComponent[] | ≥1 | — | Nested monitoring systems. |

### 3.5 MonitorComponent
Purpose: an individual monitoring system (gas CEMS, flow monitor, moisture system) whose certification status gates data validity.
Source: §75.20, §75.59 performance specifications; ECMPS QA/certification module.

| field | type | constraints | default | description |
|---|---|---|---|---|
| component_id | string | pk | — | e.g. `3-1-SO2-A`. |
| plan_id | string | fk → MonitoringPlan | — | — |
| monitoring_system_type | string | enum `monitoring_system_types` | — | `SO2 CEMS`, `NOx CEMS`, `CO2 CEMS`, `Flow monitor`, `Moisture system`, `Diluent monitor`. |
| system_identifier | string | required | — | ECMPS component/system identifier (`system_identifier` per §75.53). |
| serial_number | string | — | null | Manufacturer serial. |
| span_value | number | >0 | — | Span in the component's engineering units. |
| location | string | — | — | Stack/duct/pipe where installed. |
| certification_status | string | enum `not_certified,provisionally_certified,certified,recertification_required` | `not_certified` | Gates whether hourly data are valid or substituted. |
| last_certification_date | date | — | null | Provisional or approval date. |
| next_rata_due_date | date | derived | null | Four QA operating quarters after the last RATA (Appendix B); annually for flow monitors. |

### 3.6 QATest
Purpose: a quality-assurance/certification test result; the evidence behind a certification application and a recurring obligation.
Source: `qa-certification-mgmt`; §75.20, §75.59; ECMPS QA reporting instructions (7-day calibration error test, linearity, cycle time, RATA).

| field | type | constraints | default | description |
|---|---|---|---|---|
| test_id | string | pk | — | e.g. `QA-2026-04-RATA-3-1-SO2`. |
| facility_id | integer | fk | — | — |
| unit_id | string | fk | — | — |
| component_id | string | fk → MonitorComponent | — | Tested system. |
| test_type | string | enum `qa_test_types` | — | `7_day_calibration_error`, `daily_calibration_error`, `linearity_check`, `cycle_time`, `RATA`, `flow_RATA`, `bias_test`. |
| begin_date | date | required | — | Test start. |
| end_date | date | ≥ begin_date | — | Test end. |
| operating_days_covered | integer | ≥0 | 0 | For 7-day calibration error tests, must reach 21 consecutive unit operating days (§75.20(b)(3)(iv)(C)). |
| result_value | number | — | — | Accuracy (%) or measured deviation, per test type. |
| result_status | string | enum `pass,fail,aborted` | — | Aborted RATA/linearity results are excluded from electronic reporting (§75.64(a)(7)(xi)). |
| reporting_period | string | `YYYY-Qn` | — | Quarter whose report carries the result. |
| submit_deadline | date | derived | — | Submitted prior to or concurrent with the relevant quarterly report (§75.64(a)(5)). |
| submitted_date | date | — | null | — |

### 3.7 CertificationApplication
Purpose: the request for initial certification or recertification of a unit's monitoring systems, and the provisional-certification state that lets data flow.
Source: §75.20, §75.62; ECMPS certification module.

| field | type | constraints | default | description |
|---|---|---|---|---|
| application_id | string | pk | — | e.g. `CERT-3-1-2026`. |
| unit_id | string | fk | — | — |
| facility_id | integer | fk | — | — |
| application_type | string | enum `initial_certification,recertification` | — | §75.20(a) / §75.20(b). |
| trigger_reason | string | enum `initial_operation,replacement_or_change,denial_repeat,methodology_change` | — | Recertification is required when a replacement or change may significantly affect accuracy (EPA, *Summary of Part 75 Administrative Processes*). |
| planned_test_date | date | — | null | Date of the first certification test. |
| test_window_start / test_window_end | date | derived | — | Window the tests must fall inside; includes a 21-consecutive-operating-day 7-day calibration error test. |
| status | string | enum `planned,pending,provisionally_certified,approved,denied` | `planned` | Lifecycle. |
| submitted_date | date | — | null | Must be ≥ 21 days after the hardcopy monitoring plan submittal (§75.62). |
| sp_epa_determination_date | date | — | null | EPA notice of approval/disapproval (§75.20). |
| provisional_certification_date | date | — | null | Start of provisional certification; the first quarterly report begins with this quarter (§75.64(a)). |
| affected_component_ids | string[] | ≥1 | — | Systems tested. |
| missed_window_flag | boolean | derived | false | True when planned tests fall outside the window. |

### 3.8 HourlyEmissionRecord
Purpose: the raw monitored hour — the atomic input to every quarterly report and every ton of compliance obligation.
Source: `emissions-mgmt` (ECMPS raw reported data); §75.57–§75.59, §75.64(a)(6).

| field | type | constraints | default | description |
|---|---|---|---|---|
| record_id | string | pk | — | `facility-unit-YYYYMMDD-HH`. |
| facility_id | integer | fk | — | — |
| unit_id | string | fk | — | — |
| date | date | required | — | Reporting date. |
| hour | integer | 0–23 | — | Hour of day. |
| operating_time_minutes | integer | 0–60 | 0 | Unit/stack operating time. |
| gross_load_mw | number | ≥0 | null | Gross load. |
| heat_input_mmbtu | number | ≥0 | 0 | Heat input, mmBtu. |
| co2_mass_short_tons | number | ≥0 | 0 | CO2 mass. |
| so2_mass_lb | number | ≥0 | 0 | SO2 mass. |
| nox_rate_lb_per_mmbtu | number | ≥0 | null | NOx emission rate. |
| nox_mass_lb | number | ≥0 | null | NOx mass (required for LME units using §75.19(c)). |
| methodology | string | enum `monitored,substitute,appendix_D,appendix_E,lme` | `monitored` | Data derivation. |
| substitute_data_reason_code | string | — | null | Required when `substitute`. |
| monitoring_plan_version | integer | fk → MonitoringPlan.version | — | Plan version in force for that hour. |
| primary_fuel_type | string | enum `fuel_types` | — | Fuel burned in that hour. |

### 3.9 EmissionsSummary
Purpose: apportioned aggregates (hourly/daily/monthly/quarterly/annual/ozone-season) used for dashboards and cross-checks; the desk's aggregates come from **apportioned** data while ECMPS holds raw reported data.
Source: CAM API Portal note on CAMPD vs ECMPS; §75.64(a)(8)–(13).

| field | type | constraints | default | description |
|---|---|---|---|---|
| facility_id | integer | fk | — | — |
| unit_id | string | fk | null | Null = facility roll-up. |
| period_type | string | enum `hour,day,month,quarter,annual,ozone_season` | — | Aggregation grain. |
| year | integer | required | — | — |
| quarter | integer | 1–4, required if `quarter` | null | — |
| ozone_season | boolean | derived | false | Ozone season = May 1–Sep 30. |
| so2_mass_tons | number | rounded to nearest tenth | 0 | §75.64(a)(8). |
| nox_rate_lb_per_mmbtu | number | rounded to nearest thousandth | 0 | §75.64(a)(9). |
| nox_mass_tons | number | rounded to nearest tenth | null | §75.64(a)(13) for LME units. |
| co2_mass_tons | number | ≥0 | 0 | §75.64(a)(10). |
| heat_input_mmbtu | number | ≥0 | 0 | §75.64(a)(11). |
| operating_hours | number | ≥0 | 0 | §75.64(a)(12). |
| apportioned | boolean | = true | true | CAMPD apportioned data. |

### 3.10 EmissionsSubmission
Purpose: the quarterly electronic data report plus its designated-representative certification.
Source: §75.64(a)–(g); `emissions-mgmt`; submitted in JSON under ECMPS 2.0.

| field | type | constraints | default | description |
|---|---|---|---|---|
| submission_id | string | pk | — | e.g. `EDR-3-2026-Q1-v2`. |
| facility_id | integer | fk | — | §75.64(a)(1)(i)(A). |
| year | integer | required | — | Reporting year. |
| quarter | integer | 1–4 | — | §75.64(a)(1)(i)(B). |
| report_version | integer | ≥1 | 1 | Increments on resubmission after validation errors. |
| edr_format_version | string | required | `"ECMPS 2.0 JSON"` | §75.64(a)(1)(i)(C), §75.64(d). |
| due_date | date | derived | — | 30 days after quarter end: Apr 30 / Jul 30 / Oct 30 / Jan 30 (§75.64(a)). |
| submitted_date | date | — | null | §75.64(f) direct electronic transfer. |
| certified_by | string | required on submit | null | DR name (§75.64(c)). |
| certification_statement | string | required on submit | — | Affirms QC/QA conformance and no systematic underestimate for substitute-data hours (§75.64(c)). |
| status | string | enum `draft,submitted,accepted,rejected,late` | `draft` | Lifecycle. |
| totals | object | derived | — | SO2 tons, NOx rate, NOx mass, CO2 tons, heat input, operating hours (§75.64(a)(8)–(12)). |
| validation_errors | string[] | — | [] | e.g. missing hours, uncertified component, plan update not submitted. |
| monitoring_plan_update_included | boolean | derived | false | Required when a §75.53(b) update applies to the quarter (§75.64(a)(4)). |

### 3.11 AllowanceAccount
Purpose: a CAMD account (facility/general/compliance) whose number is the handle for every transfer and deduction.
Source: `account-mgmt`; accounts DTO and allowance DTOs (e.g. `002828FACLTY`, `055247FACLTY`, `000003FACLTY`).

| field | type | constraints | default | description |
|---|---|---|---|---|
| account_number | string | pk, pattern `NNNNNNFACLTY` | — | e.g. `002828FACLTY`. |
| account_name | string | required | — | e.g. `"Cardinal"`. |
| account_type | string | enum `account_types` | — | e.g. `"Facility Account"`. |
| facility_id | integer | fk | — | Associated facility. |
| owner_operator | string | pipe-delimited | — | `"AEP Generation Resources, Inc.|Buckeye Power, Inc."`. |
| state_code | string | 2 chars | — | — |
| epa_region | integer | 1–10 | — | — |
| source_category | string | enum | `"Electric Utility"` | — |
| program_code_info | string | derived list | — | e.g. `"ARP,CSNOX,CSSO2G2,MATS"`. |
| is_compliance_account | boolean | derived | false | Deductions for compliance come only from the source's compliance account. |

### 3.12 AllowanceHolding
Purpose: allowances held in an account, expressed as serial-number blocks by vintage year; the raw material of the true-up.
Source: `streaming-services` allowance-holdings DTO (verbatim example in §7.2).

| field | type | constraints | default | description |
|---|---|---|---|---|
| account_number | string | fk → AllowanceAccount | — | `accountNumber`. |
| account_name | string | — | — | `accountName`. |
| facility_id | integer | — | — | `facilityId`. |
| program_code_info | string | comma list | required | `programCodeInfo`, e.g. `ARP,CSNOX,CSSO2G2,MATS`. |
| vintage_year | integer | ≥1990 | — | `vintageYear` (control period the allowance is valid for). |
| start_block | integer | ≥1 | — | `startBlock`, first serial number in the block. |
| end_block | integer | ≥ start_block | — | `endBlock`, last serial number. |
| total_block | integer | = end_block − start_block + 1 | — | `totalBlock`. |
| state_code | string | 2 chars | — | `stateCode`. |
| epa_region | integer | 1–10 | — | `epaRegion`. |
| owner_operator | string | pipe-delimited | — | `ownerOperator`. |
| account_type | string | enum `account_types` | — | `accountType`. |

### 3.13 AllowanceTransaction
Purpose: the transfer ledger; a transfer only counts toward compliance if recorded in the compliance account by the allowance-transfer deadline.
Source: `streaming-services`/`account-mgmt` allowance-transactions DTO (verbatim example in §7.3); §73.34, §73.35, §97.822–97.824, §97.823.

| field | type | constraints | default | description |
|---|---|---|---|---|
| transaction_id | integer | pk | — | `transactionId`, e.g. `9883`. |
| program_code_info | string | comma list | — | `programCodeInfo`. |
| transaction_type | string | enum `transaction_types` | — | e.g. `"Private Transfer"`. |
| transaction_total | integer | >0 | — | `transactionTotal`. |
| sell_account_number / sell_account_name / sell_account_type | string | required | — | Seller (`sell*` fields). |
| sell_facility_name / sell_facility_id / sell_state / sell_epa_region / sell_source_category / sell_owner | mixed | — | — | Seller party attributes. |
| buy_account_number / buy_account_name / buy_account_type | string | required | — | Buyer (`buy*` fields). |
| buy_facility_name / buy_facility_id / buy_state / buy_epa_region / buy_source_category / buy_owner | mixed | — | — | Buyer party attributes. |
| transaction_date | date | required | — | `transactionDate`. |
| vintage_year | integer | — | — | `vintageYear`. |
| start_block / end_block / total_block | integer | consistency-checked | — | Serial block transferred. |
| status | string | enum `pending,recorded,rejected` | `pending` | Desk-side recordation state. |
| rejection_reason | string | — | null | e.g. submitted after the transfer deadline; insufficient vintage holdings. |
| recordation_date | date | — | null | Administrator recordation date (business-day window per §97.823 / §97.1023). |

### 3.14 ComplianceObligation
Purpose: the computed position for a source and program in one control period — emissions, deductible allowances, excess emissions, penalty.
Source: §73.35, §77.5, §77.6, §97.824, §97.802.

| field | type | constraints | default | description |
|---|---|---|---|---|
| obligation_id | string | pk | — | e.g. `OBL-3-ARP-2026`. |
| facility_id | integer | fk | — | Source with the compliance account. |
| compliance_account_number | string | fk → AllowanceAccount | — | Account deductions come from. |
| program_code | string | enum `program_codes` | — | e.g. `ARP`, `CSNOX`, `CSSO2G2`. |
| control_period_year | integer | required | — | Year of the control period (or ozone-season year). |
| ozone_season | boolean | derived | false | May 1–Sep 30 control period for CSAPR NOx ozone season. |
| emission_tons | number | ≥0 | — | Total SO2 or NOx tons for the control period. |
| allowances_available_for_deduction | integer | ≥0 | — | Holdings satisfying §97.824(a) (allocated/auctioned for that or a prior control period; in the compliance account as of the transfer deadline). |
| allowances_deducted | integer | ≤ available | 0 | Set by `run_compliance_deduction` / recorded deduction. |
| excess_emissions_tons | number | ≥0, derived | 0 | `max(0, emission_tons − allowances_deducted)`. |
| excess_emissions_ratio | number | enum-derived | 2 for CSAPR OS NOx / 1 for ARP SO2 offset | §97.824(d): two times the tons of excess emissions. |
| excess_penalty_usd | number | ≥0, derived | 0 | ARP SO2: `$2,000/ton × annual adjustment factor × excess tons` (§77.6). |
| allowance_transfer_deadline | date | derived | — | Midnight March 1 after the control period (Feb 29 in leap years; next business day) — §72.2, §73.35(a), §97.802. |
| status | string | enum `open,covered,excess_emissions,deficiency` | `open` | Lifecycle. |
| determined_date | date | — | null | — |

### 3.15 Deadline (obligation inventory row)
Purpose: one derived dated obligation, always computed against `DeskProfile.today`.
Source: the statutory clocks aggregated in §5.

| field | type | constraints | default | description |
|---|---|---|---|---|
| deadline_id | string | pk | — | — |
| category | string | enum `monitoring_plan,certification,qa_test,emissions_submission,allowance_transfer,excess_emissions_penalty` | — | Clock family. |
| subject | string | — | — | e.g. `Facility 3 / Unit 1 — Q1 2026 EDR`. |
| due_date | date | derived | — | Computed due date. |
| days_remaining | integer | derived | — | Negative = overdue. |
| statutory_basis | string | — | — | e.g. `40 CFR 75.64(a)`. |
| severity | string | enum `info,warning,critical,overdue` | `info` | Derived from days_remaining and category. |
| status | string | enum `open,met,waived,overdue` | `open` | — |

## 4. Tools

29 tools. Mapping to the five core use cases: **UC1** portfolio/monitoring configuration (1–13), **UC2** quarterly emissions reporting (14–18), **UC3** allowance management (19–25), **UC4** true-up and excess emissions (26–28), **UC5** obligation inventory (29).

| # | tool | use case | parameters (name: type = default) | behavior | returns | errors |
|---|---|---|---|---|---|---|
| 1 | `get_desk_profile` | UC1 | — | Reads the desk's company, DR/ADR, participating programs, in-scope facilities and `today`. | DeskProfile | `desk_not_found` |
| 2 | `get_reference_data` | UC1 | `table`: string = all | Returns the lookup tables of §6 (program codes, account types, QA test types, quarterly windows, EPA regions, units). Folds the `master-data-mgmt` API. | `{program_codes, account_types, qa_test_types, methodology_codes, monitoring_system_types, unit_types, fuel_types, quarterly_report_windows, epa_regions}` | `unknown_table` |
| 3 | `list_facilities` | UC1 | `state_code`: string = null, `program_code`: string = null, `page`: int = 1, `per_page`: int = 100 | Paginated facility discovery (mirrors `GET /facilities-mgmt/facilities`); `per_page` capped at 500. | `{items:[Facility], page, per_page}` | `invalid_paging`, `rate_limit_exceeded` |
| 4 | `get_facility` | UC1 | `facility_id`: int (req) | Full facility attributes incl. owner/operator and unit count. | Facility | `facility_not_found` |
| 5 | `list_units` | UC1 | `facility_id`: int (req), `lme_only`: bool = false | Units, stacks and common pipe headers at a facility. | `{items:[Unit]}` | `facility_not_found` |
| 6 | `get_unit` | UC1 | `facility_id`: int (req), `unit_id`: string (req) | Unit attributes + derived QA-operating-quarter count and next RATA due date. | Unit | `unit_not_found` |
| 7 | `get_monitoring_plan` | UC1 | `facility_id`: int (req), `unit_id`: string (req) | Current (and optionally historical) monitoring plan with components, status and `required_by_date`. | MonitoringPlan | `unit_not_found`, `plan_not_found` |
| 8 | `update_monitoring_plan` | UC1 | `facility_id`, `unit_id` (req); `update_reason`: string (req); `monitoring_methodologies`: string[] = null; `components`: object[] = null | Edits the draft plan version (components, spans, methodology). Rejects edits to an approved version — creates a new draft. | MonitoringPlan (draft) | `plan_approved`, `invalid_component`, `unknown_methodology` |
| 9 | `submit_monitoring_plan` | UC1 | `facility_id`, `unit_id` (req) | Submits the electronic monitoring plan. Flags late submission when run after `required_by_date` (45 days before the §75.4 deadline per §75.61; 21 days before initial certification tests per §75.62). | MonitoringPlan (status `submitted`) | `no_draft_plan`, `missing_components` |
| 10 | `list_qa_tests` | UC1 | `facility_id`: int = null, `unit_id`: string = null, `test_type`: string = null, `reporting_period`: string = null | QA/certification test ledger (the `qa-certification-mgmt` read surface). | `{items:[QATest]}` | `unit_not_found` |
| 11 | `record_qa_test` | UC1 | `facility_id`, `unit_id`, `component_id`, `test_type`, `begin_date`, `end_date`, `result_value`, `result_status` (req); `operating_days_covered`: int = 0 | Records a QA test result and recomputes `next_rata_due_date`. A `7_day_calibration_error` test with `operating_days_covered < 21` is rejected per §75.20(b)(3)(iv)(C). | QATest | `component_not_found`, `insufficient_operating_days`, `invalid_result` |
| 12 | `submit_certification_application` | UC1 | `facility_id`, `unit_id`, `application_type`, `trigger_reason`, `planned_test_date` (req); `affected_component_ids`: string[] (req) | Opens the §75.20 certification/recertification application, computes the test window, and returns provisional-certification eligibility. | CertificationApplication | `plan_not_approved`, `missing_rata`, `window_invalid` |
| 13 | `get_certification_status` | UC1 | `application_id`: string (req) | Application state, EPA determination date and whether data may be reported as valid or must be substituted. | CertificationApplication | `application_not_found` |
| 14 | `record_hourly_emissions` | UC2 | `facility_id`, `unit_id` (req); `records`: HourlyEmissionRecord[] (req) | Imports monitored hourly data (bulk upsert, `emissions-mgmt` import); validates hours against the monitoring plan version in force and flags hours under an uncertified component. | `{accepted: int, rejected: [{hour, reason}]}` | `unit_not_found`, `plan_version_mismatch`, `hour_out_of_range` |
| 15 | `list_hourly_emissions` | UC2 | `facility_id`, `unit_id` (req); `from_date`, `to_date` (req); `page`: int = 1, `per_page`: int = 500 | Raw reported hourly data (ECMPS semantics, no apportionment). | `{items:[HourlyEmissionRecord]}` | `range_too_large`, `invalid_paging` |
| 16 | `get_emissions_summary` | UC2 | `facility_id` (req); `unit_id`: string = null; `period_type`: string = quarter; `year`: int (req); `quarter`: int = null | Apportioned aggregates (CAMPD semantics) for the quarter, year, month, day or ozone season. | EmissionsSummary | `invalid_period`, `no_data` |
| 17 | `submit_quarterly_emissions_report` | UC2 | `facility_id`, `year`, `quarter`, `certified_by`, `certification_statement` (req) | Assembles the EDR, runs the four §75.64 gates (hourly completeness, plan update submitted prior/concurrent per (a)(4), daily calibration error data included per (a)(5), DR certification per (c)), then submits. Sets `late` when posts after the 30-day deadline. | EmissionsSubmission | `missing_hours`, `plan_update_required`, `certification_required`, `already_accepted` |
| 18 | `get_emissions_submission` | UC2 | `facility_id`, `year`, `quarter` (req); `report_version`: int = latest | The submission with totals and validation errors; serves as discovery for a quarter's report. | EmissionsSubmission | `submission_not_found` |
| 19 | `list_allowance_accounts` | UC3 | `facility_id`: int = null, `account_type`: string = null, `program_code`: string = null | Account discovery (`account-mgmt`). | `{items:[AllowanceAccount]}` | `facility_not_found` |
| 20 | `get_allowance_account` | UC3 | `account_number`: string (req) | Account detail plus its holdings roll-up by program and vintage. | `{account, holdings_by_program}` | `account_not_found` |
| 21 | `get_allowance_holdings` | UC3 | `account_number`: string (req); `program_code`: string = null; `vintage_year`: int = null | Serial-block holdings, the input to any compliance position. | `{items:[AllowanceHolding], total_allowances}` | `account_not_found` |
| 22 | `submit_allowance_transfer` | UC3 | `sell_account_number`, `buy_account_number`, `program_code`, `vintage_year`, `total_allowances`, `transaction_date` (req) | Submits a private transfer. Rejects when the seller's vintage holdings are insufficient or when the transfer targets a control period whose allowance-transfer deadline (March 1 / Feb 29 / next business day) has passed and therefore cannot be deducted for compliance. | AllowanceTransaction | `insufficient_holdings`, `after_transfer_deadline`, `account_mismatch`, `program_not_available` |
| 23 | `get_allowance_transfer` | UC3 | `transaction_id`: int (req) | Recordation state, recordation date and any rejection reason. | AllowanceTransaction | `transaction_not_found` |
| 24 | `list_allowance_transactions` | UC3 | `account_number`: string = null, `program_code`: string = null, `from_date`: date = null, `to_date`: date = null, `page`: int = 1, `per_page`: int = 100 | The transfer ledger, including allocations and auction awards. | `{items:[AllowanceTransaction], page, per_page}` | `invalid_paging` |
| 25 | `list_deadlines` | UC5 | `category`: string = null, `facility_id`: int = null, `from_date`: date = null, `to_date`: date = null | The dated obligation inventory: monitoring-plan submittals (45/21-day), QA/RATA windows, quarterly report windows, March-1 transfer deadlines, excess-emissions obligations — all computed against `today`. | `{items:[Deadline]}` | `invalid_category` |
| 26 | `get_compliance_obligation` | UC4 | `facility_id`, `program_code`, `control_period_year` (req); `ozone_season`: bool = false | Computes emission tons, allowances available for deduction under §97.824(a), projected deficit/surplus, and the transfer deadline. | ComplianceObligation | `program_not_participating`, `no_compliance_account` |
| 27 | `run_compliance_deduction` | UC4 | `obligation_id`: string (req); `serial_number_request`: object = null | Records EPA's deduction for the control period: FIFO when no request, or the DR's serial-number-specific selection (a request that must itself have been submitted by the allowance-transfer deadline per §97.824(c)(1)); sets `excess_emissions_tons`, the 2× ratio for CSAPR ozone-season NOx (§97.824(d)) or the §77.6 dollar penalty for ARP SO2. | ComplianceObligation | `before_transfer_deadline`, `insufficient_allowances`, `already_determined` |
| 28 | `check_compliance` | UC4/UC5 | `facility_id`: int = null | Sweep of every open obligation for the desk: overdue items, plans submitted late, reports outside the 30-day window, uncovered compliance positions, and pending excess-emissions penalties. | `{compliant: bool, findings:[{code, category, subject, statutory_basis, severity}]}` | — |
| 29 | `get_unit_audit_trail` | UC1/UC4 | `facility_id`, `unit_id` (req) | Ordered history of plan versions, QA/certification events, submissions and deductions for one unit — the recovery path when a report or obligation is disputed. | `{events:[{date, event_type, reference_id, detail}]}` | `unit_not_found` |

**Representative source operations deliberately excluded.** From `camd-services`: the prepackaged bulk-file endpoints (emissions/monitoring-plan/QA file downloads) — bulk export is out of scope for a state-advancing desk. From `master-data-mgmt`: individual lookup and data-relationship endpoints, folded into `get_reference_data`. From `streaming-services`: `…/attributes/applicable` and `…/owner-operators` metadata endpoints (thin getters). From ECMPS `monitor-plan-mgmt`/`qa-certification-mgmt`: the ECMPS *file-import* and *matching/validation* administrative endpoints, and the public read-only variants of plan/QA endpoints that duplicate the desk's own record set. Account lifecycle administration (open/close account, change ownership) is excluded as rare administrative CRUD. MATS-specific apportioned endpoints are folded into `get_emissions_summary`.

## 5. State & Rules

**Lifecycles.**
- *MonitoringPlan*: `draft → submitted → approved`; an edit after approval creates a new `draft` and marks the old plan `superseded`. A plan update required by §75.53(b) must be submitted **prior to or concurrent with** the quarterly report for the quarter in which the update is required (§75.64(a)(4)).
- *MonitorComponent*: `not_certified → provisionally_certified → certified → recertification_required`. Data from an uncertified component must be reported as substitute data.
- *QATest*: `pass → available evidence`; `aborted` RATA/linearity results due to reference-method or unrelated unit problems are excluded from electronic reporting (§75.64(a)(7)(xi)).
- *CertificationApplication*: `planned → pending → provisionally_certified → approved | denied`. A denial obliges the owner/operator to repeat the recertification tests no later than the §75.20 window after the notice (40 CFR Part 75 Subpart C).
- *EmissionsSubmission*: `draft → submitted → accepted | rejected | late`; a rejection produces a new `report_version`.
- *AllowanceTransaction*: `pending → recorded | rejected`.
- *ComplianceObligation*: `open → covered | excess_emissions | deficiency`.

**Statutory clocks (all derived against `today`).**
1. **Quarterly report — 30 days after quarter end.** "Each electronic report must be submitted to the Administrator within 30 days following the end of each calendar quarter" (§75.64(a)). Effective dates: Q1 → Apr 30, Q2 → Jul 30, Q3 → Oct 30, Q4 → Jan 30. All four quarterly reports must be submitted and certified in JSON under ECMPS 2.0 (EPA, [CAM API Portal](https://www.epa.gov/power-sector/cam-api-portal); a Q1 2024 illustration of the April 30 date is described by [VIM Technologies](https://www.vimtechnologies.com/ecmps-2-0-re-engineering/)).
2. **Certification of each quarterly report.** The designated representative must submit a certification supporting each quarterly report based on reasonable inquiry, and — for units with add-on controls — certify that controls were within the monitoring-plan parameter range and substitute values do not systematically underestimate SO2/NOx (§75.64(c)).
3. **Daily calibration error tests always reported.** "The daily calibration error test and daily interference check information … must always be included in the electronic quarterly emissions report"; all other QA/certification information not excluded is submitted prior to or concurrent with the relevant quarterly report (§75.64(a)(5)).
4. **Monitoring plan submittal — 45 days before the §75.4 deadline** for the electronic plan (§75.61), and **no later than 21 days prior to the initial certification tests** for hardcopy monitoring-plan information (§75.62).
5. **Certification tests.** Initial certification requires a 7-day calibration error test spanning **21 consecutive unit operating days** (§75.20(b)(3)(iv)(C) as cited in [eCFR §75.20](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-C/part-75/subpart-C/section-75.20)), plus RATA/linearity/cycle-time evidence, and EPA issues a notice of approval or disapproval of the application (§75.20).
6. **RATA recurrence.** At least once every **four QA operating quarters**, where a QA operating quarter has ≥168 unit operating hours; flow monitors are audited annually ([EPA Part 75 Appendix B](https://www.govinfo.gov/content/pkg/CFR-2010-title40-vol16/pdf/CFR-2010-title40-vol16-part75-appB.pdf)).
7. **Allowance transfer deadline — midnight March 1** (February 29 in a leap year), or midnight of the first business day thereafter: "the deadline by which allowances may be submitted for recordation in an affected source's compliance account for the purposes of meeting the source's Acid Rain … emissions limitation" (§72.2; §73.35(a)); for CSAPR, "for a control period before 2021, midnight of March 1 immediately after such control period" (§97.802).
8. **Recordation window.** The Administrator records a correctly submitted CSAPR allowance transfer within the subpart's prescribed business-day window (§97.823 for CSAPR NOx Ozone Season Group 2; §97.1023 for Group 3) — the desk must not treat a `pending` transfer as deductible.
9. **Deduction eligibility.** Allowances are available for deduction only if allocated or auctioned for that control period or a control period in a prior year **and held in the source's compliance account as of the allowance transfer deadline** (§97.824(a)(1)–(2)); for post-2022 ozone-season Group 2, Original vs Expanded allowances apply by state listing under §52.38(b)(2)(ii)(D)(1) (§97.824(a)(3)–(4)).
10. **Deduction order.** Absent a complete serial-number request, deductions are first-in, first-out by recordation date (§97.824(c)(2)); a serial-number-specific deduction request must be submitted by the allowance transfer deadline (§97.824(c)(1)).
11. **Excess emissions.** CSAPR NOx Ozone Season Group 2: after compliance deductions, EPA deducts **two times** the tons of excess emissions (§97.824(d)). Acid Rain SO2: "Penalty for excess emissions of sulfur dioxide = $2000/ton × annual adjustment factor × tons of excess emissions of sulfur dioxide" (40 CFR Part 77; §77.6; [eCFR Part 77](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-C/part-77)); allowance deductions to offset excess emissions are made under §77.5.
12. **Unit exclusions.** A unit in long-term cold storage (as defined in §72.2) or shutdown on the relevant §75.4 compliance date is exempt from quarterly reports until it recommences commercial operation (§75.64(a)); the desk must therefore maintain a unit-operating state and reset the report obligation on recommencement.

**Cross-entity rules.**
- An `EmissionsSubmission` may not be accepted for a quarter in which an hourly record references a `monitoring_plan_version` that is not `approved` at submission time.
- A `ComplianceObligation.emission_tons` must reconcile to the sum of accepted quarterly reports for the control period (annual/ozone-season roll-up) — a mismatch is a `check_compliance` finding.
- An `AllowanceTransaction` whose `buy_account_number` is not the facility's compliance account does not reduce that facility's obligation.
- Holdings arithmetic: for a given `(account_number, program_code_info, vintage_year)`, serial blocks must not overlap, and `total_block = end_block − start_block + 1`.
- `DeskProfile.participating_programs` must contain the program of any obligation or transfer submitted for a facility.

**Operational rules (CAM API contract).**
- Paging: `per_page` ≤ 500; default rate limit 1,000 requests/hour; 15-minute request timeout ([CAM API Portal](https://www.epa.gov/power-sector/cam-api-portal)).
- Aggregate dashboards use **apportioned** emissions (CAMPD semantics); raw hourly reads use ECMPS semantics with no apportionment ([CAM API Portal](https://www.epa.gov/power-sector/cam-api-portal)).

## 6. Reference Data

`get_reference_data` ships the following tables.

**6.1 Program codes** (tokens as they appear in `programCodeInfo`, e.g. the verbatim value `"ARP,CSNOX,CSSO2G2,MATS"`; program names from 40 CFR Part 97 subparts).

| code | program_name | cfr_basis | allowance_unit | transfer_deadline |
|---|---|---|---|---|
| ARP | Acid Rain Program (SO2) | 40 CFR Parts 72–78 | SO2 allowance (ton) | March 1 after control period |
| CSNOX | CSAPR NOx Annual Trading Program | 40 CFR 97 subpart AAAAA | NOx allowance (ton) | March 1 after control period |
| CSNOXOS | CSAPR NOx Ozone Season Trading Program | 40 CFR 97 subparts BBBBB/EEEEE/FFFFF | NOx allowance (ton) | after control period (§97.802) |
| CSSO2G1 | CSAPR SO2 Group 1 Trading Program | 40 CFR 97 subpart CCCCC | SO2 allowance (ton) | March 1 after control period |
| CSSO2G2 | CSAPR SO2 Group 2 Trading Program | 40 CFR 97 subpart DDDDD | SO2 allowance (ton) | March 1 after control period |
| TXSO2 | Texas SO2 Trading Program | 40 CFR 97 subpart GGGGG | SO2 allowance (ton) | March 1 after control period |
| NBP | NOx Budget Trading Program (historical) | 40 CFR 96 | NOx allowance (ton) | closed |
| CAIRNOX | Clean Air Interstate Rule NOx (historical) | 40 CFR 97 subparts AA–GG | NOx allowance (ton) | closed |
| CAIRSO2 | Clean Air Interstate Rule SO2 (historical) | 40 CFR 97 subparts AA–GG | SO2 allowance (ton) | closed |
| MATS | Mercury and Air Toxics Standards reporting | 40 CFR 63 subpart UUUUU | n/a (informational) | n/a |
| NSPS | New Source Performance Standards reporting | 40 CFR 60 | n/a (informational) | n/a |
| RGGI | Regional Greenhouse Gas Initiative (state program, non-CAMD) | State CO2 Budget Trading Programs | CO2 allowance (ton) | per state program |

**6.2 Account types**

| account_type | purpose | deductible_for_compliance |
|---|---|---|
| Facility Account | Facility-level holding account (`accountType` verbatim, e.g. for account `002828FACLTY`). | no |
| Compliance Account | Source's account from which EPA deducts emissions and excess emissions. | yes |
| General Account | Non-source holding account used to bank and transfer allowances. | no |
| Auction Account | Account receiving auctioned allowances. | no |

**6.3 Transaction types**

| transaction_type | meaning |
|---|---|
| Private Transfer | Holder-to-holder transfer (`"Private Transfer"` verbatim in the allowance-transactions DTO). |
| Allocation | Annual allocation recorded to the account (§73.34(c)). |
| Auction Award | Allowances recorded from a purchase/return at auction (§73.34(c)(4)). |
| Deduction for Compliance | Administrator's compliance deduction (§97.824(b)). |
| Deduction for Excess Emissions | Administrator's penalty deduction at the applicable ratio (§97.824(d)). |
| Reversal/Correction | Recordation adjustment after rejection of an incorrectly submitted transfer. |

**6.4 QA test types** (ECMPS QA & certification reporting instructions; §75.20, §75.59).

| test_type | frequency / condition | key rule |
|---|---|---|
| daily_calibration_error | Daily, and for every hour of operation | Must always be included in the quarterly emissions report (§75.64(a)(5)). |
| 7_day_calibration_error | Initial certification and recertification | Must cover 21 consecutive unit operating days (§75.20(b)(3)(iv)(C)). |
| linearity_check | For gas monitors, at certification | Aborted results excluded from electronic reporting (§75.64(a)(7)(xi)). |
| cycle_time | At certification and after changes | — |
| RATA | At least once every 4 QA operating quarters (≥168 operating hours each) | Appendix B. |
| flow_RATA | Annually for flow monitors | Appendix B. |
| bias_test | When a RATA fails the bias test | — |
| daily_interference_check | Daily for diluent/CO2 analyzers where applicable | Included with the quarterly report (§75.64(a)(5)). |

**6.5 Monitoring system types / methodologies**

| code | description |
|---|---|
| SO2 CEMS | SO2 gas monitor. |
| NOx CEMS | NOx gas monitor. |
| CO2 CEMS | CO2 monitor. |
| Flow monitor | Stack flow (Appendix A/B). |
| Moisture system | Moisture monitoring. |
| Diluent monitor | O2/CO2 diluent monitor for Appendix E/E2 calculations. |
| CEMS_APPENDIX_B | Continuous emission monitoring per Appendix B. |
| APPENDIX_D | Optional Appendix D fuel-and-unit-specific methodology. |
| APPENDIX_E | Optional Appendix E alternative methodology. |
| LME | Low-mass-emissions methodology, §75.19 (NOx mass reporting, §75.64(a)(13)). |

**6.6 EPA regions / units / other lookups**

| table | entries (10–20) |
|---|---|
| epa_region | 1 Boston(CT,ME,MA,NH,RI,VT), 2 New York(NJ,NY,PR,VI), 3 Philadelphia(DE,DC,MD,PA,VA,WV), 4 Atlanta(AL,FL,GA,KY,MS,NC,SC,TN), 5 Chicago(IL,IN,MI,MN,OH,WI), 6 Dallas(AR,LA,NM,OK,TX), 7 Kansas City(IA,KS,MO,NE), 8 Denver(CO,MT,ND,SD,UT,WY), 9 San Francisco(AZ,CA,HI,NV), 10 Seattle(AK,ID,OR,WA) |
| unit_types | Horizontal dry bottom boiler; Vertical dry bottom boiler; Tangential-fired boiler; Cyclone boiler; Fluidized bed boiler; Combined cycle combustion turbine; Simple cycle combustion turbine; Integrated gasification combined cycle; Reciprocating engine; Common stack; Common pipe header |
| fuel_types | Coal; Natural Gas; Residual Oil; Distillate Oil; Woody Biomass; Refuse-Derived Fuel; Tire-Derived Fuel; Petroleum Coke; Blast Furnace Gas; Landfill Gas; Solar (supplemental); Wind (supplemental) |
| quarterly_report_windows | Q1 → Apr 30; Q2 → Jul 30; Q3 → Oct 30; Q4 → Jan 30 (§75.64(a)) |
| measurement_units | SO2 mass (tons, nearest tenth); NOx rate (lb/mmBtu, nearest thousandth); CO2 mass (short tons); heat input (mmBtu); operating hours (count); allowance (ton, integer serial numbers) |
| source_categories | Electric Utility; Cogeneration; Industrial; Municipal Waste Combustor |
| lme_conditions | Annual SO2 ≤ 25 tons and annual NOx ≤ 100 tons (or ≤ 50 tons for certain units); ≥ 90 % of annual heat input from natural gas; qualifying units using the optional §75.19 methodology |

## 7. Response Examples

### 7.1 Facility — verbatim live CAM API response
Source: `GET https://api.epa.gov/easey/facilities-mgmt/facilities` (retrieved with a data.gov demo key; the API is documented at [CAM API Portal](https://www.epa.gov/power-sector/cam-api-portal)). This also fixes the list envelope shape (`{"items":[…]}`): the desk's `list_*` tools return the same wrapper.
```json
{"items":[{"facilityRecordId":1,"facilityId":3,"facilityName":"Barry","stateCode":"AL"}]}
```

### 7.2 Allowance holding — verbatim CAM API DTO example
Source: [cam-streaming-allowance-holdings-dto-example.json](https://raw.githubusercontent.com/api-evangelist/epa/refs/heads/main/examples/cam-streaming-allowance-holdings-dto-example.json) (EPA CAM OpenAPI artifact set).
```json
{
  "accountNumber": "000003FACLTY",
  "accountName": "Barry",
  "facilityId": 3,
  "programCodeInfo": "ARP,CSNOX,CSSO2G2,MATS",
  "vintageYear": 2016,
  "totalBlock": 10033,
  "startBlock": 266955,
  "endBlock": 276987,
  "stateCode": "AK",
  "epaRegion": 5,
  "ownerOperator": "Alabama Power Company (Operator)|Alabama Power Company (Owner)",
  "accountType": "Facility Account"
}
```

### 7.3 Allowance transaction — verbatim CAM API DTO example
Source: [cam-streaming-allowance-transactions-dto-example.json](https://raw.githubusercontent.com/api-evangelist/epa/refs/heads/main/examples/cam-streaming-allowance-transactions-dto-example.json).
```json
{
  "programCodeInfo": "ARP,CSNOX,CSSO2G2,MATS",
  "transactionId": 9883,
  "transactionTotal": 6,
  "transactionType": "Private Transfer",
  "sellAccountNumber": "002828FACLTY",
  "sellAccountName": "Cardinal",
  "sellAccountType": "Facility Account",
  "sellFacilityName": "Cardinal",
  "sellFacilityId": 2828,
  "sellState": "OH",
  "sellEpaRegion": 5,
  "sellSourceCategory": "Electric Utility",
  "sellOwner": "AEP Generation Resources, Inc.|Buckeye Power, Inc.",
  "buyAccountNumber": "055247FACLTY",
  "buyAccountName": "Darby Electric Generating Station",
  "buyAccountType": "Facility Account",
  "buyFacilityName": "Darby Electric Generating Station",
  "buyFacilityId": 55247,
  "buyState": "OH",
  "buyEpaRegion": 5,
  "buySourceCategory": "Electric Utility",
  "buyOwner": "AEP Generation Resources, Inc.",
  "transactionDate": "2014-11-24",
  "vintageYear": 2016,
  "startBlock": 266955,
  "endBlock": 276987,
  "totalBlock": 10033
}
```
The desk's own transaction object adds implementation state on top of this verbatim payload:
```json
{
  "transactionId": 9883,
  "program_code_info": "ARP,CSNOX,CSSO2G2,MATS",
  "transaction_type": "Private Transfer",
  "transaction_total": 6,
  "vintage_year": 2016,
  "sell_account_number": "002828FACLTY",
  "buy_account_number": "055247FACLTY",
  "start_block": 266955,
  "end_block": 276987,
  "status": "rejected",
  "rejection_reason": "transfer submitted after the allowance transfer deadline for the 2016 control period (40 CFR 72.2, 73.35(a))",
  "recordation_date": null
}
```

### 7.4 `get_emissions_submission` — quarterly report contract
Fields and rounding are dictated by §75.64(a)(8)–(12) (SO2 tons to the nearest tenth; NOx rate lb/mmBtu to the nearest thousandth; CO2 tons; heat input mmBtu; operating hours) inside the CAM API list/object envelope (§7.1).
```json
{
  "submission_id": "EDR-3-2026-Q1-v2",
  "facility_id": 3,
  "year": 2026,
  "quarter": 1,
  "report_version": 2,
  "edr_format_version": "ECMPS 2.0 JSON",
  "due_date": "2026-04-30",
  "submitted_date": "2026-04-28",
  "certified_by": "J. A. Whitfield, Designated Representative",
  "certification_statement": "Monitoring data were recorded in accordance with 40 CFR Part 75 quality control and quality assurance requirements; substitute values do not systematically underestimate SO2 or NOx emissions.",
  "status": "accepted",
  "totals": {
    "so2_mass_tons": 412.6,
    "nox_rate_lb_per_mmbtu": 0.084,
    "nox_mass_tons": 61.2,
    "co2_mass_tons": 741802.0,
    "heat_input_mmbtu": 6420311.0,
    "operating_hours": 1443
  },
  "monitoring_plan_update_included": true,
  "validation_errors": []
}
```

### 7.5 `get_compliance_obligation` — true-up contract
Emission-to-allowance arithmetic per §97.824(b)-(d) and §73.35(a); penalty per §77.6.
```json
{
  "obligation_id": "OBL-3-CSNOXOS-2026",
  "facility_id": 3,
  "compliance_account_number": "000003FACLTY",
  "program_code": "CSNOXOS",
  "control_period_year": 2026,
  "ozone_season": true,
  "emission_tons": 61.2,
  "allowances_available_for_deduction": 58,
  "allowances_deducted": 58,
  "excess_emissions_tons": 3.2,
  "excess_emissions_ratio": 2,
  "excess_penalty_usd": 0,
  "allowance_transfer_deadline": "2026-11-02",
  "status": "excess_emissions",
  "determined_date": null
}
```

### 7.6 `list_deadlines` — derived obligation inventory
```json
{
  "items": [
    {
      "deadline_id": "DL-3-1-PLAN-2026",
      "category": "monitoring_plan",
      "subject": "Facility 3 / Unit 1 — electronic monitoring plan submittal",
      "due_date": "2026-11-17",
      "days_remaining": 34,
      "statutory_basis": "40 CFR 75.61",
      "severity": "warning",
      "status": "open"
    },
    {
      "deadline_id": "DL-3-EDR-2026Q4",
      "category": "emissions_submission",
      "subject": "Facility 3 — Q4 2026 electronic data report",
      "due_date": "2027-01-30",
      "days_remaining": 108,
      "statutory_basis": "40 CFR 75.64(a)",
      "severity": "info",
      "status": "open"
    },
    {
      "deadline_id": "DL-3-ARP-2026-XFER",
      "category": "allowance_transfer",
      "subject": "Facility 3 — ARP compliance account allowance transfer deadline",
      "due_date": "2027-03-01",
      "days_remaining": 138,
      "statutory_basis": "40 CFR 72.2; 73.35(a)",
      "severity": "info",
      "status": "open"
    }
  ]
}
```

### 7.7 `check_compliance` — finding envelope
Message text is written against the cited rule so downstream agents can act without re-reading the CFR.
```json
{
  "compliant": false,
  "findings": [
    {
      "code": "EDR_REPORTED_LATE",
      "category": "emissions_submission",
      "subject": "Facility 3 — Q1 2026 electronic data report",
      "statutory_basis": "40 CFR 75.64(a) — report submitted 2026-05-04, 34 days after quarter end (limit 30 days)",
      "severity": "critical"
    },
    {
      "code": "COMPONENT_NOT_CERTIFIED",
      "category": "qa_test",
      "subject": "Facility 3 / Unit 1 — NOx CEMS 3-1-NOX-A",
      "statutory_basis": "40 CFR 75.20 — RATA overdue by 2 QA operating quarters; hourly data must be substituted",
      "severity": "warning"
    },
    {
      "code": "OBLIGATION_UNCOVERED",
      "category": "allowance_transfer",
      "subject": "Facility 3 — CSNOXOS 2026 ozone season, 3.2 tons short",
      "statutory_basis": "40 CFR 97.824(b) — compliance deductions cease when the compliance account is exhausted; 97.824(d) applies a 2x excess-emissions deduction",
      "severity": "overdue"
    }
  ]
}
```

## 8. Notes for the Draft/Code agents

- Anchor all dates on `DeskProfile.today`; never store derived booleans. The desks in this catalogue that age well all compute `days_remaining` on demand.
- Keep the three ledgers (monitoring / reporting / allowance) joined only through `facility_id`, `unit_id`, `account_number`, `vintage_year`, `control_period_year`. The `monitoring_plan_version` on each hourly record is the join that makes quarterly-report validation meaningful.
- Seed facilities and units with real, recognisable CAMD values (`facilityId` 3 = Barry AL, 2828 = Cardinal OH, 55247 = Darby Electric Generating Station OH) and account numbers in the observed `NNNNNNFACLTY` form so the fixtures look like the live API.
- The two highest-value failure paths to implement faithfully are (a) the four §75.64 gates on `submit_quarterly_emissions_report`, and (b) `submit_allowance_transfer` after the March 1 transfer deadline — both are recoverable (resubmission with a new `report_version`; a next-control-period transfer), which keeps the environment solvable without dead ends.