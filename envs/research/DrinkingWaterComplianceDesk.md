# DrinkingWaterComplianceDesk — Research Report

## 1. Direction

**DrinkingWaterComplianceDesk** is the Safe Drinking Water Act compliance system of record for one mid-size municipal surface-water utility (Riverton Water Department, PWS ID `PA1460055`, ~151,800 people served through 60,000 metered connections). It fills the gap left by the catalogue's other environmental desks: those model *discharge* (NPDES), *air/hazardous* (EPCRA, RCRA e-Manifest), *energy* (CAA/ARD) compliance, and *permits* — none models the **finished-water, primacy-agency reporting side**: sampling sites, SDWA monitoring periods and schedules, lab results, MCL/action-level determinations, sanitary assessments, violations and Tier 1/2/3 public notice clocks (40 CFR Part 141).

## 2. Overview

The desk owns the full SDWA monitoring-and-enforcement loop for a single community water system: the state-approved **monitoring plan** (which SamplingSites are sampled, how often, for which rule), the **sample collections** and the **contract-laboratory results** that flow from it, the **compliance determinations** computed from those results (90th percentile lead/copper, locational running annual averages for TTHM/HAA5, monthly coliform percent-positive, MRDL annual averages, minimum-residual treatment technique), the **exceedances** those determinations raise together with the dated obligations they trigger (24-hour repeat sampling, Level 1/Level 2 coliform assessments, 60-day lead public education, corrosion-control/WQP steps), the **violations** of SDWIS type (MCL / MRDL / TT / MON / RPT / PN / OTH), the **public notices** required by the Public Notification Rule, the **service-line lead inventory**, and the annual **Consumer Confidence Report**. Everything is dated from the desk clock (`DeskProfile.today`, default `2026-05-20`); counterparties (the primacy agency, the certified contract labs, the state's e-reporting portal) are records in desk state, so every workflow completes without an external service.

Field naming follows the **SDWIS data dictionary** conventions (PWSID, VIOLATION_TYPE_CODE, COMPLIANCE_PERIOD_BEGIN_DATE…) rendered in snake_case; the rule machinery follows 40 CFR Part 141 (NPDWRs), Subpart I (Lead and Copper Rule), Subpart Y (Revised Total Coliform Rule), Subparts L/U/V (Stage 1 & 2 DBPR), Subpart Q (Public Notification Rule) and Subpart O (Consumer Confidence Report Rule), with Subpart C (SWTR/IESWTR) minimum-residual and turbidity treatment techniques and 40 CFR 141.31 state reporting. SDWIS/SDWIS Prime data element definitions and the EPA *Public Notification Handbook*, *Lead and Copper Rule 90th-percentile calculation* guidance, *Revised Total Coliform Rule* guidance, and the *Lead and Copper Rule Revisions / Improvements* preambles are the named reference documents.

## 3. Entities

### 3.1 DeskProfile (single record — `get_desk_profile`)
Purpose: the desk's clock, the regulatory identity of the system, and the derived period summary.

| field | type | constraints / default | description |
|---|---|---|---|
| desk_id | string | default `"DWCD-01"` | desk identifier |
| utility_name | string | default `"Riverton Water Department"` | operator |
| pws_id | string | immutable, pattern `^[A-Z]{2}\d{7}$`, default `"PA1460055"` | SDWIS public water system ID (state prefix + 7 digits; leading digit 1 = community water system) |
| pws_name | string | — | SDWIS PWS_NAME |
| system_type_code | enum | `CWS` | community water system |
| primary_source_type | enum | `SW` \| `GW` \| `GWUDI` — default `SW` | drives the DBPR/SWTR monitoring and PN tier tables |
| source_water | string | — | "Cedar Creek / Riverton Reservoir" |
| treatment_summary | list[string] | — | conventional filtration, free-chlorine disinfection, orthophosphate corrosion control, fluoridation |
| population_served | integer | >0, default 151800 | sets every monitoring-requirement lookup |
| service_connections | integer | >0, default 60000 | metered accounts |
| today | date | default `2026-05-20` | **the simulated clock; every deadline is derived from it** |
| timezone | string | default `America/New_York` | local time for collection windows and 24-hour clocks |
| primacy_agency | object | `{agency_code:"PA", name:"Pennsylvania Department of Environmental Protection", program:"Safe Drinking Water Program", epa_region:"EPA Region 3", e_reporting_portal:"PA DEP Drinking Water Electronic Reporting (DWER)"}` | the agency the desk answers to |
| operator_in_charge | object | `{name, certification_number, class, expires_on}` | certified operator requirement |
| current_periods | list | derived | per rule: period begin/end, required count, valid count, days remaining |
| ccr_status | object | derived | report year, delivery due date (July 1), certification due date (Oct 1), status |
| sanitary_survey | object | derived | last survey, next due, outstanding significant deficiencies |
| service_line_inventory | object | derived | as-of date, totals by material class, annual update due, annual notice cycle |

### 3.2 SamplingSite
Purpose: the state-approved sampling point roster (coliform distribution sites, DBP distribution sites, LCR residential taps, entry points, source water, residual sites).

| field | type | constraints / default | description |
|---|---|---|---|
| site_id | string | PK, `SS-####` | desk identifier |
| site_code | string | unique, e.g. `RT-0042`, `LCR-0131`, `EP-01` | state-assigned site code |
| site_name | string | required | e.g. "Maple Ave & 3rd St hydrant", "1247 Birch Ln kitchen tap (Tier 1)" |
| site_type | enum | `distribution` \| `entry_point` \| `source_water` \| `treated_water_tap` \| `residential_tap` \| `school_or_childcare` \| `storage_tank` \| `commercial` | SDWIS sample-point classification |
| monitoring_purposes | list[enum] | required, non-empty; `total_coliform`,`e_coli`,`chlorine_residual`,`tthm`,`haa5`,`lead`,`copper`,`nitrate`,`turbidity` | which analyses this site serves |
| coliform_rotation_group | enum | `A`–`D` \| null | rotation group for the 170 routine coliform samples/month |
| routine_frequency | enum | `monthly` \| `quarterly` \| `as_scheduled`, default `monthly` | monitoring cadence |
| lcr_tier | enum | `1` \| `2` \| `3` \| null | Tier 1 = lead service line/lead plumbing; Tier 2 = copper with lead solder post-1982; Tier 3 = other (§141.86(a) site-selection hierarchy) |
| service_line_id | string | FK → ServiceLine, required when `lcr_tier` set | ties the tap to the LCR inventory |
| service_address_id | string | external shared key, nullable | the billing system's service-address key (read-only reference) |
| meter_id | string | external shared key, nullable | the field-services meter key (read-only reference) |
| address_line1 / city / state / postal_code | string | required | — |
| latitude / longitude | number | −90..90 / −180..180 | — |
| premise_contact_name / premise_contact_phone | string | nullable | needed to arrange LCR first-draw taps |
| status | enum | `active` \| `inactive` \| `pending_state_approval`, default `pending_state_approval` | only state-approved active sites may host compliance samples |
| state_approval_date | date | required when status becomes `active` | — |
| last_sampled_date | date | derived | — |
| samples_collected_ytd | integer | derived | — |
| created_at / updated_at | datetime | — | audit |

### 3.3 SampleCollection
Purpose: one physical sample, from planning to laboratory result — the unit of monitoring compliance.

| field | type | constraints / default | description |
|---|---|---|---|
| sample_id | string | PK, `SC-<year>-######` | desk identifier |
| site_id | string | FK, required | — |
| rule_code | enum | `RTCR` \| `LCR` \| `DBPR` \| `SWTR` \| `NITRATE` | which rule the sample serves |
| analysis_suite | list[string] | required | contaminant codes requested, e.g. `["TC","EC","CL2F"]` |
| sample_type | enum | `routine` \| `repeat` \| `confirmation` \| `follow_up` \| `split` \| `duplicate` \| `source_water` \| `quality_control` | split/duplicate samples are excluded from compliance counts |
| purpose | enum | `routine_monitoring` \| `repeat_after_positive` \| `confirmation` \| `al_followup` \| `wqp_monitoring` \| `assessment_followup` \| `ccr_data` | — |
| collection_date / collection_time | date / time | required on collection | local time |
| collected_by | string | FK → ReferenceData.operators | must be a certified operator |
| collector_certification_number | string | required | validated against operator roster |
| due_by | datetime | derived for repeats | e.g. notification + 24 h (§141.857) |
| trigger_sample_id | string | FK, nullable | the positive routine sample that caused a repeat |
| linked_routine_sample_id | string | FK, nullable | for confirmation samples |
| status | enum | `planned` \| `collected` \| `in_transit` \| `received_by_lab` \| `resulted` \| `invalidated` \| `cancelled` | state machine |
| shipped_date | date | nullable | — |
| lab_id | string | FK → ReferenceData.laboratories | certified contract lab |
| lab_received_datetime | datetime | nullable | drives the 30-hour coliform holding check |
| holding_time_deadline | datetime | derived (collection + 30 h for coliform; method-specific otherwise) | — |
| field_measurements | object | `{chlorine_residual_mg_l, ph, water_temperature_c, ambient_temperature_c}` | — |
| bottle_type / preservation_notes | string | nullable | — |
| invalidation | object | `{reason_code, reason_note, invalidated_by, invalidated_at, state_approval_reference}` | populated by `invalidate_sample` |
| created_at / updated_at | datetime | — | — |

### 3.4 LabResult
Purpose: one analyte result on one sample, as reported by the certified laboratory.

| field | type | constraints / default | description |
|---|---|---|---|
| result_id | string | PK, `LR-<year>-######` | — |
| sample_id | string | FK, required | — |
| lab_id | string | FK, required | must be certified for the analyte/method |
| lab_sample_number | string | unique per lab, required | lab accession number |
| contaminant_code | enum | see ReferenceData.contaminants | `TC`,`EC`,`PB`,`CU`,`TTHM`,`HAA5`,`CL2F`,`NO3`,`TURB`,`F`,… |
| analytical_method_code | string | FK → analytical_methods | e.g. `SM_9223B`, `EPA_200.8` |
| result_value | number | nullable for qualitative | — |
| result_text | enum | `Present` \| `Absent` \| `TNTC` \| null | coliform/microbiological results |
| unit | enum | `mg/L` \| `MPN/100mL` \| `CFU/100mL` \| `NTU` \| `pCi/L` \| `%` | — |
| qualifier | enum | null \| `ND` \| `detected` \| `estimated` \| `J` | — |
| method_detection_limit / reporting_level | number | nullable | — |
| analysis_date / received_date | date | required | holding-time validation |
| result_status | enum | `preliminary` \| `final` \| `amended`, default `final` | only `final` results count for compliance |
| amendment_reason | string | required when amended | — |
| compliance_flags | list[string] | derived | `acute_mcl_trigger`, `triggers_repeat_sampling`, `single_sample_above_mcl`, `distribution_residual_below_minimum`, `within_limit` |
| created_at | datetime | — | — |

### 3.5 ComplianceDetermination
Purpose: the rule computation for a system or a site over a compliance period; the only source of exceedances.

| field | type | constraints / default | description |
|---|---|---|---|
| determination_id | string | PK, `CD-<period>-<rule>[-<site>]` | — |
| rule_code / contaminant_code | enum | required | — |
| determination_type | enum | `ninety_percentile` \| `locational_running_annual_average` \| `coliform_monthly_percent_positive` \| `e_coli_mcl` \| `disinfectant_running_annual_average` \| `minimum_residual_percent_below` \| `monitoring_completeness` | the eight supported computations |
| period_begin_date / period_end_date | date | required | monthly (RTCR), quarterly (DBPR), six-month (LCR), annual (MRDL) |
| site_id | string | FK, nullable | null for system-wide determinations (coliform %, MRDL) |
| required_sample_count / valid_sample_count | integer | — | monitoring completeness |
| sample_count / positive_count | integer | — | coliform |
| computed_value | number | — | 90th percentile, LRAA, % positive, RAA, % below minimum |
| unit | string | — | `mg/L`, `%`, `MPN/100mL` |
| threshold_value / threshold_type | number / enum | `MCL` \| `AL` \| `MRDL` \| `TT` \| `none` | — |
| exceedance | boolean | derived | true when the value crosses the threshold |
| computation_note | string | required | e.g. `"100 valid results sorted ascending; rank = round(0.9 × 100) = 90th value (11th highest)"` |
| input_result_ids | list[string] | required | full traceability |
| monitoring_status | enum | `complete` \| `shortfall` | shortfall → MON violation path |
| status | enum | `preliminary` \| `final` | preliminary only with `allow_partial=true` |
| state_report_due_date / state_reported_date | date | derived | e.g. LCR period report within 10 days of period end |
| computed_at | datetime | — | — |

### 3.6 Exceedance
Purpose: an analytical threshold crossing plus the dated obligations it triggers.

| field | type | constraints / default | description |
|---|---|---|---|
| exceedance_id | string | PK, `EXC-<year>-####` | — |
| rule_code / contaminant_code | enum | required | — |
| exceedance_type | enum | `action_level` \| `mcl` \| `mrdl` \| `treatment_technique` \| `monitoring` \| `reporting` | — |
| determination_id | string | FK, required | — |
| period_begin_date / period_end_date | date | required | — |
| site_id | string | FK, nullable | for site-specific LRAA/AL |
| detected_date | date | required | period end or sample date |
| value / threshold_value / unit | number / number / string | required | — |
| health_based / acute | boolean | derived from ReferenceData.contaminants | acute drives Tier 1 |
| pn_tier | enum | `1` \| `2` \| `3` | derived |
| obligations | list[object] | `{obligation_id, obligation_type, description, due_date, statutory_basis, status: open\|completed\|overdue, completed_date}` | the desk's dated work items |
| status | enum | `open` \| `obligations_in_progress` \| `returned_to_compliance` \| `closed`, default `open` | — |
| violation_id | string | FK, nullable | set when a formal violation is recorded |
| created_at / updated_at | datetime | — | — |

### 3.7 ColiformAssessment (with nested SanitaryDefect)
Purpose: RTCR Level 1 / Level 2 assessments and their corrective actions (§141.858).

| field | type | constraints / default | description |
|---|---|---|---|
| assessment_id | string | PK, `ASM-<year>-####` | — |
| assessment_type | enum | `level_1` \| `level_2` | validated against the 12-month trigger history |
| rule_code | enum | `RTCR` | — |
| trigger_exceedance_id | string | FK, required | — |
| trigger_reason | enum | `total_coliform_mcl` \| `e_coli_mcl` \| `failure_to_take_repeats` | — |
| due_date | date | trigger detected_date + 30 days | completion + submission window |
| conducted_date | date | ≤ due_date | — |
| conducted_by | string | — | Level 1: system personnel; Level 2: state or state-approved third party |
| conductor_qualification | string | — | — |
| findings_summary | string | required | — |
| sanitary_defects | list[object] | `{defect_id, description, location, defect_type: cross_connection\|storage_tank_intrusion\|treatment_deficiency\|pressure_loss\|main_break\|monitoring_deficiency\|sampling_site_problem\|other, significant: boolean, corrective_action_plan, due_date, completed_date, status, verification_note}` | due_date defaults to conducted_date + 90 days |
| submitted_to_state_date | date | ≤ due_date | — |
| status | enum | `due` \| `completed` \| `submitted` \| `closed` | — |

### 3.8 Violation
Purpose: the SDWIS-shaped violation register.

| field | type | constraints / default | description |
|---|---|---|---|
| violation_id | string | PK, `VIO-<year>-####` | — |
| sdwis_violation_id | string | nullable | state-assigned ID from SDWIS |
| rule_code / contaminant_code | enum | contaminant nullable for TT/PN | — |
| violation_type_code | enum | `MCL` \| `MRDL` \| `TT` \| `MON` \| `RPT` \| `PN` \| `OTH` | SDWIS VIOLATION_TYPE_CODE |
| violation_category | enum | `health_based` \| `monitoring_reporting` \| `other` | SDWIS category |
| health_based / acute | boolean | derived | — |
| pn_tier | enum | `1` \| `2` \| `3` | derived from ReferenceData.public_notice_tiers |
| compliance_period_begin_date / compliance_period_end_date | date | required | SDWIS COMPLIANCE_PERIOD_* |
| violation_begin_date / detected_date | date | required | — |
| source | enum | `self_identified` \| `state_issued` | — |
| description | string | required | — |
| exceedance_id | string | FK, nullable | — |
| pn_required / pn_due_date / pn_completed_date | boolean / date / date | derived | — |
| pn_notice_ids | list[string] | derived | — |
| state_notified_date | date | nullable | 24-hour notifications |
| corrective_actions | list[object] | `{description, due_date, completed_date, status}` | — |
| return_to_compliance_date / resolution_note | date / string | nullable | set by `resolve_violation` |
| status | enum | `open` \| `pn_pending` \| `corrective_action_pending` \| `returned_to_compliance` \| `closed` | — |

### 3.9 PublicNotice
Purpose: the notice ledger for Tier 1/2/3 notices and LCR lead public education.

| field | type | constraints / default | description |
|---|---|---|---|
| notice_id | string | PK, `PN-<year>-####` | — |
| notice_type | enum | `tier_1` \| `tier_2` \| `tier_3` \| `lead_public_education` | — |
| tier | enum | `1` \| `2` \| `3` \| null | null for lead public education |
| rule_code / contaminant_code | enum | required | — |
| violation_id / exceedance_id | string | at least one required | — |
| issued_date | date | required | — |
| issued_by | string | required | — |
| delivery_methods | list[enum] | required, non-empty | `radio_tv_broadcast`,`newspaper`,`direct_mail`,`bill_insert`,`hand_delivery`,`posting`,`website`,`social_media`,`email`,`public_meeting` |
| languages | list[string] | default `["en"]` | required-language rule (§141.205) |
| content | object | required | `{headline, situation, health_effects, actions_taken, what_customers_should_do, for_more_information, required_language_included}` |
| state_notified_date | date | within 24 h for Tier 1 | — |
| certification_due_date / certification_submitted_date / certification_method | date / date / enum | due = issued_date + 10 days (§141.31(d)) | — |
| repeat_due_date / repeat_count / last_repeat_date | date / integer / date | repeat every 3 months while the violation persists | — |
| pn_late | boolean | derived | late issuance raises a PN violation |
| status | enum | `issued` \| `certified` \| `closed` \| `late` | — |

### 3.10 ServiceLine (LCR/LCRR inventory)
Purpose: the lead service line inventory and customer-notification ledger (LCRR; LCRI from 2027).

| field | type | constraints / default | description |
|---|---|---|---|
| service_line_id | string | PK, `SL-######` | — |
| service_address_id / meter_id | string | external shared keys | read-only references to billing/field-services state |
| address_line1 / city / postal_code | string | required | — |
| occupancy_type | enum | `residential` \| `commercial` \| `school` \| `childcare_facility` \| `other` | — |
| customer_name | string | — | premise owner/occupant of record |
| utility_side_material_code / customer_side_material_code | enum | `LEAD` \| `GALV` \| `COPPER` \| `PLASTIC` \| `OTHER` \| `UNK` | — |
| lsl_status | enum | `lead` \| `galvanized_requiring_replacement` \| `non_lead` \| `lead_status_unknown` | LCRR classification |
| evidence_source | enum | `records_review` \| `visual_inspection` \| `excavated` \| `tap_sample_results` \| `statistical_prediction` \| `customer_report` | required to move out of `lead_status_unknown` |
| evidence_date / verified_by | date / string | required with evidence_source | — |
| replacement_required / replacement_scheduled_date / replacement_completed_date / replacement_method / cost_borne_by | boolean / date / date / enum(`full`,`partial`) / enum | — | full replacement only under LCRI (compliance from 2027-11-01) |
| notification | object | `{identification_notice_date, last_annual_notice_date, disturbance_notice_dates[], replacement_notice_date}` | LCRR notification ledger |
| status | enum | `active` \| `lead_replaced` \| `retired` | — |
| created_at / updated_at | datetime | — | — |

### 3.11 ConsumerConfidenceReport
| field | type | constraints / default | description |
|---|---|---|---|
| ccr_id | string | PK, `CCR-<report_year>` | — |
| pws_id / report_year | string / integer | required | — |
| delivery_due_date / certification_due_date | date | July 1 of report_year+1 / October 1 of report_year+1 (§141.152; certification per §141.155) | — |
| detected_contaminants | list[object] | `{contaminant_code, contaminant_name, rule_code, range_low, range_high, unit, mcl, mclg, mrdl, al, typical_source, violation_flag, health_effects}` | built from the year's final lab results |
| violations_summary | list[object] | the year's violations | — |
| special_statements | object | `{lead_statement, arsenic_statement, nitrate_statement, fluoride_statement}` | mandatory language (§141.154) |
| delivery_methods / delivered_date / posted_online_date | list / date / date | — | — |
| certification_submitted_date / certified_to | date / list[string] | state + EPA | — |
| status | enum | `not_started` \| `generated` \| `delivered` \| `certified` | — |

### 3.12 StateReport
| field | type | constraints / default | description |
|---|---|---|---|
| report_id | string | PK, `RPT-<year>-####` | — |
| report_type | enum | `coliform_monthly_summary` \| `dbp_quarterly_results` \| `lcr_monitoring_period_report` \| `swtr_monthly_operational_report` \| `service_line_inventory_update` | reference-data driven |
| rule_code | enum | required | — |
| period_begin_date / period_end_date / due_date | date | due_date derived from reference data | — |
| submitted_date / submission_method / acknowledgement_reference | date / enum(`state_e_reporting_portal`,`email`,`mail`) / string | — | — |
| status | enum | `due` \| `submitted_on_time` \| `submitted_late` | late submission raises an RPT violation |

### 3.13 Deadline (derived, never stored)
`{deadline_id, category, rule_code, title, due_date, days_remaining, status: open|due_soon|overdue|completed, related_entity_type, related_entity_id, statutory_basis, priority}` — categories: `monitoring`, `sampling`, `laboratory`, `reporting`, `public_notice`, `assessment`, `corrective_action`, `certification`, `ccr`, `service_line_notification`, `sanitary_survey`.

## 4. Tools (30 — at the ceiling; single-record getters and peripheral surfaces excluded)

House conventions: all list tools accept `limit` (default 50, max 200) and `offset`; every tool returns the error envelope of §7 on failure.

| # | tool | core use case | parameters (name, type, default) | behaviour & returns | errors |
|---|---|---|---|---|---|
| 1 | `get_desk_profile` | discover the clock, PWS identity, current periods, derived obligation state | — | returns DeskProfile with `current_periods`, `ccr_status`, `sanitary_survey`, `service_line_inventory` | — |
| 2 | `get_reference_data` | discover all coded values | `table` (string, optional: `contaminants`,`monitoring_requirements`,`obligation_rules`,`public_notice_tiers`,`violation_types`,`laboratories`,`operators`,`analytical_methods`,`invalidation_reasons`,`delivery_methods`,`sample_types`,`state_reporting_requirements`) | returns the named table or all tables | `UNKNOWN_REFERENCE_TABLE` |
| 3 | `get_monitoring_status` | the period worklist: what is required, what is outstanding | `rule_code` (enum, optional), `period_begin_date`/`period_end_date` (date, optional), `as_of_date` (date, default today), `include_samples` (bool, default true) | per rule: period, required/valid/scheduled/in-transit/invalidated counts, days remaining, sites used, open repeat windows, positives, percent positive, MCL projection, latest determination, next deadlines, and the sample list | `RULE_NOT_FOUND` |
| 4 | `list_sampling_sites` | find site IDs to sample or amend | `rule_code` (optional), `site_type` (optional), `monitoring_purpose` (optional), `lcr_tier` (optional), `status` (optional), `limit`, `offset` | paginated site roster | — |
| 5 | `create_sampling_site` | add a site (new subdivision, school, re-read point) | `site_code` (string, required), `site_name`, `site_type`, `monitoring_purposes` (list), `address_line1`, `city`, `state`, `postal_code`, `latitude`, `longitude`, `premise_contact_name`, `premise_contact_phone`, `service_line_id`, `state_approval_reference` (string, optional) | creates in `pending_state_approval` unless a state approval reference is supplied; pending sites cannot host compliance samples | `SITE_CODE_DUPLICATE`, `INVALID_COORDINATES`, `SERVICE_LINE_NOT_FOUND` |
| 6 | `update_sampling_site` | amend roster (tier, purposes, status, rename) | `site_id` (required), `site_name`, `monitoring_purposes`, `coliform_rotation_group`, `lcr_tier`, `routine_frequency`, `status`, `notes` | validates Tier 1 requires a lead/GRR service line; deactivated sites keep history but cannot receive new samples | `SITE_NOT_FOUND`, `TIER1_REQUIRES_LEAD_SERVICE_LINE`, `STATE_APPROVAL_REQUIRED` |
| 7 | `schedule_sample_collection` | plan the month's routine samples | `site_id`, `rule_code`, `analysis_suite` (list), `sample_type` (default `routine`), `purpose` (default `routine_monitoring`), `planned_collection_date`, `planned_time_window`, `assigned_collector`, `notes` | creates a `planned` sample; enforces one routine coliform sample per site per calendar month without a state waiver; returns the sample and its period position ("sample 113 of 170 for 2026-05") | `SITE_NOT_FOUND`, `SITE_NOT_ACTIVE`, `RULE_NOT_APPLICABLE_TO_SITE`, `DUPLICATE_SITE_SAMPLE`, `PERIOD_CLOSED`, `COLLECTOR_CERTIFICATION_EXPIRED` |
| 8 | `record_sample_collection` | record the physical collection | `sample_id` (required), `collection_date`, `collection_time`, `collected_by`, `collector_certification_number`, `field_measurements`, `shipped_date`, `lab_id`, `lab_received_datetime`, `notes` | moves `planned → collected → in_transit/received_by_lab`; computes `holding_time_deadline`; validates collector certification at collection time | `SAMPLE_NOT_FOUND`, `SAMPLE_NOT_PLANNED`, `COLLECTOR_CERTIFICATION_EXPIRED`, `HOLDING_TIME_EXCEEDED` |
| 9 | `record_lab_result` | ingest laboratory results (single or a lab batch) | `lab_id` (required), `received_date`, `results` (list of `{sample_id | lab_sample_number, contaminant_code, analytical_method_code, result_value, result_text, unit, qualifier, method_detection_limit, reporting_level, analysis_date, result_status, amendment_reason}`), `lab_report_reference` | validates lab certification for the analyte/method and the coliform 30-hour window; sets sample `resulted`; sets `compliance_flags`; **side effects**: coliform `Present` → repeat-sampling obligation (24 h); E. coli `Present` → acute MCL violation path with Tier 1 PN, state notification, repeat sampling and a Level 1/Level 2 assessment obligation; TTHM/HAA5 → quarter tally and LRAA recompute; Pb/Cu → period tally; chlorine < 0.2 mg/L → minimum-residual TT tally; duplicate analyte on a sample → conflict | `SAMPLE_NOT_FOUND`, `SAMPLE_NOT_IN_RESULTABLE_STATE`, `LAB_NOT_CERTIFIED_FOR_ANALYTE`, `HOLDING_TIME_EXCEEDED`, `DUPLICATE_ANALYTE_RESULT`, `INVALID_UNIT_FOR_CONTAMINANT` |
| 10 | `list_sample_collections` | discover sample IDs, statuses and results | `rule_code`, `sample_type`, `status`, `site_id`, `collection_date_from`/`collection_date_to`, `positive_only` (bool), `limit`, `offset` | paginated samples with results summary and compliance flags | — |
| 11 | `invalidate_sample` | cancel/void a sample (broken bottle, holding time, lab QC failure) — necessary recovery path | `sample_id`, `reason_code` (enum), `reason_note`, `state_approval_reference` (required when the sample carries a positive coliform/E. coli result) | status → `invalidated`; excluded from determinations; raises a period shortfall flag; a cancelled repeat leaves the repeat obligation open | `SAMPLE_NOT_FOUND`, `SAMPLE_ALREADY_RESULTED_STATE_FINAL` (allowed only with reason + audit), `STATE_APPROVAL_REQUIRED`, `INVALID_REASON_CODE` |
| 12 | `schedule_repeat_samples` | 24-hour repeat sampling after a positive routine sample | `trigger_sample_id`, `upstream_site_id` (optional), `downstream_site_id` (optional), `due_by` (datetime, default notification + 24 h) | creates the same-site repeat plus upstream/downstream sites within 5 service connections; validates the trigger is a routine positive with no repeats yet | `SAMPLE_NOT_FOUND`, `SAMPLE_NOT_POSITIVE`, `REPEATS_ALREADY_SCHEDULED`, `INSUFFICIENT_NEARBY_SITES` |
| 13 | `compute_compliance_determination` | run the period computation and open exceedances | `rule_code`, `period_begin_date`, `period_end_date`, `contaminant_code` (optional), `site_id` (optional), `allow_partial` (bool, default false) | performs 90th percentile (rank = round(0.9 × n), ascending), per-site LRAA (mean of last 4 quarters), monthly percent-positive coliform, E. coli MCL test, disinfectant RAA, minimum-residual percent-below, and monitoring completeness; stores the determination, opens exceedances with obligations, sets `state_report_due_date` | `PERIOD_NOT_CLOSED`, `INSUFFICIENT_SAMPLES`, `RULE_NOT_FOUND`, `DUPLICATE_FINAL_DETERMINATION` |
| 14 | `list_exceedances` | get the open exceedance register with obligations | `rule_code`, `contaminant_code`, `exceedance_type`, `status`, `detected_from`/`detected_to`, `limit`, `offset` | paginated exceedances, each with its obligation list and days remaining | — |
| 15 | `complete_coliform_assessment` | discharge the 30-day Level 1/2 assessment obligation | `trigger_exceedance_id`, `assessment_type` (`level_1`\|`level_2`, validated against the 12-month history), `conducted_date`, `conducted_by`, `conductor_qualification`, `findings_summary`, `sanitary_defects` (list), `submitted_to_state_date` | creates the assessment, assigns each defect a `due_date` of conducted_date + 90 days, marks the exceedance obligation complete, flags `ASSESSMENT_OVERDUE` when late (which raises a TT violation) | `EXCEEDANCE_NOT_FOUND`, `ASSESSMENT_TYPE_MISMATCH`, `ASSESSMENT_ALREADY_COMPLETED`, `CONDUCTOR_NOT_QUALIFIED_FOR_LEVEL_2` |
| 16 | `resolve_sanitary_defect` | close out a corrective action | `defect_id`, `correction_description`, `completed_date`, `verification_note`, `evidence_reference` | marks the defect corrected; if completed after due_date, opens a TT violation (uncorrected significant deficiency, Tier 2 PN) | `DEFECT_NOT_FOUND`, `DEFECT_ALREADY_RESOLVED`, `CORRECTIVE_ACTION_REQUIRED` |
| 17 | `record_violation` | register a violation (self-identified or issued by the state) | `violation_type_code`, `rule_code`, `contaminant_code`, `compliance_period_begin_date`, `compliance_period_end_date`, `violation_begin_date`, `detected_date`, `source` (default `self_identified`), `description`, `health_based` (optional override), `acute` (optional override), `tier` (optional override), `sdwis_violation_id` | derives category, health-based/acute, PN tier, `pn_due_date`, repeat due date; appends obligations to the linked exceedance | `INVALID_VIOLATION_TYPE`, `INVALID_TIER`, `PERIOD_REQUIRED`, `EXCEEDANCE_NOT_FOUND` |
| 18 | `list_violations` | violation register for the compliance gate and CCR | `rule_code`, `violation_type_code`, `health_based`, `status`, `detected_from`/`detected_to`, `limit`, `offset` | paginated violations with PN status and resolution dates | — |
| 19 | `resolve_violation` | return to compliance / close | `violation_id`, `return_to_compliance_date`, `resolution_note` | requires all PN obligations satisfied and, for monitoring violations, that the missed monitoring has been completed; sets `returned_to_compliance`, then `closed` | `VIOLATION_NOT_FOUND`, `OPEN_OBLIGATIONS`, `RESOLUTION_BEFORE_DETECTION` |
| 20 | `issue_public_notice` | discharge a PN obligation (Tier 1/2/3 or lead public education) | `notice_type`, `tier` (validated against the violation), `violation_id`/`exceedance_id`, `contaminant_code`, `content` (object), `delivery_methods` (list), `issued_date`, `languages`, `issued_by` | validates required content and languages; computes certification due date (+10 days) and repeat due date (+3 months while the violation persists); flags `PN_LATE` and raises a PN violation when the statutory window is missed; for `lead_public_education` enforces the 60-day window from the end of the monitoring period | `VIOLATION_NOT_FOUND`, `EXCEEDANCE_NOT_FOUND`, `TIER_MISMATCH`, `NOTICE_CONTENT_INCOMPLETE`, `MISSING_REQUIRED_LANGUAGE` |
| 21 | `certify_public_notice` | submit the 10-day certification to the primacy agency | `notice_id`, `certification_date`, `certification_method`, `submitted_to` | marks certified; late certification raises a PN violation | `NOTICE_NOT_FOUND`, `NOTICE_NOT_ISSUED`, `CERTIFICATION_ALREADY_RECORDED` |
| 22 | `list_public_notices` | notice ledger and outstanding notice windows | `notice_type`, `tier`, `violation_id`, `status`, `issued_from`/`issued_to`, `limit`, `offset` | paginated notices with certification and repeat status | — |
| 23 | `list_service_lines` | LCR inventory discovery | `lsl_status`, `occupancy_type`, `postal_code`, `notification_due` (bool), `limit`, `offset` | paginated service-line records plus material-class totals | — |
| 24 | `record_service_line_material` | reclassify a service line on evidence (LCRR inventory accuracy) | `service_line_id`, `utility_side_material_code`, `customer_side_material_code`, `lsl_status`, `evidence_source`, `evidence_date`, `verified_by`, `replacement_scheduled_date`, `notes` | updates the classification; a new `lead` identification creates a 30-day customer-notification obligation; `non_lead` requires a non-prediction evidence source when moving out of `unknown` | `SERVICE_LINE_NOT_FOUND`, `EVIDENCE_SOURCE_REQUIRED`, `INVALID_STATUS_TRANSITION` |
| 25 | `notify_service_line_customer` | discharge LCRR customer-notification duties | `service_line_id`, `notification_type` (`identification_notice`,`annual_lsl_notice`,`unknown_status_notice`,`disturbance_notice_24h`,`replacement_planned_notice`,`replacement_completed_notice`), `notification_date`, `method`, `language`, `notes` | validates the window (identification within 30 days of classification; disturbance within 24 hours of the disturbance date; annual once per calendar year per premise); updates the notification ledger used by the inventory compliance check | `SERVICE_LINE_NOT_FOUND`, `NOTIFICATION_WINDOW_MISSED`, `NOTIFICATION_ALREADY_RECORDED_THIS_CYCLE` |
| 26 | `generate_consumer_confidence_report` | build the annual CCR detected-contaminant table | `report_year` (integer) | assembles final results for the calendar year, MCL/MCLG/AL/ranges, violation summary and mandatory statements; stores a `generated` CCR | `NO_MONITORING_DATA`, `CCR_ALREADY_GENERATED`, `REPORT_YEAR_IN_FUTURE` |
| 27 | `deliver_consumer_confidence_report` | deliver by July 1 and set the Oct 1 certification clock | `ccr_id`, `delivery_methods`, `delivered_date`, `posted_online_date`, `copies_available_upon_request` | marks delivered; late delivery raises a violation (Tier 3) and records the state notification | `CCR_NOT_FOUND`, `CCR_NOT_GENERATED`, `CCR_ALREADY_DELIVERED`, `DELIVERY_METHOD_REQUIRED` |
| 28 | `submit_compliance_report` | file periodic reports with the primacy agency | `report_type`, `period_begin_date`, `period_end_date`, `submitted_date`, `submission_method`, `attachment_reference`, `notes` | creates the report, computes its due date from reference data, marks `submitted_on_time`/`submitted_late`; late reports raise an RPT violation with a Tier 3 PN obligation | `REPORT_TYPE_NOT_FOUND`, `PERIOD_OVERLAP`, `PERIOD_NOT_CLOSED` |
| 29 | `list_deadlines` | the dated obligation inventory | `category`, `rule_code`, `status`, `due_before`, `limit`, `offset` | derived deadline register across all categories with `days_remaining` and `statutory_basis` | — |
| 30 | `check_compliance` | the compliance gate and audit | `as_of_date` (default today) | returns overall status (`compliant`/`at_risk`/`non_compliant`), open violations, open exceedances with obligations, overdue items, items due within 7/30 days, monitoring shortfalls with risk, unreported reports, PN/assessment/CCR status, inventory notification completeness, and a row-per-check result list | — |

**Representative source operations excluded as redundant or peripheral:** single-record getters (`get_sampling_site`, `get_sample_collection`, `get_exceedance`, `get_public_notice`, `get_consumer_confidence_report`), aggregate listings (`list_lab_results`, `list_compliance_determinations`, `list_consumer_confidence_reports`, `list_state_reports`), SDWIS PWS-inventory maintenance (facilities, entry points, treatment plants), the state sanitary-survey intake surface (surveys arrive as deadlines plus recorded defects in assessments), formal enforcement-order administration, UCMR 5 unregulated-contaminant monitoring, secondary-standard (SMCL) monitoring, cross-connection/backflow program records, and the SWTR turbidity/LT2ESWTR sub-ledgers beyond the minimum-residual determination.

## 5. State & Rules

**SampleCollection state machine.** `planned → collected → in_transit → received_by_lab → resulted`; `planned`/`collected` → `cancelled` or `invalidated` (terminal). A lab result may only be recorded against a `collected`/`in_transit`/`received_by_lab` sample. Coliform samples must be analysed within **30 hours** of collection (RTCR; formerly 40 CFR 141.21(f)) — later receipt invalidates the sample for compliance. Lead/copper tap samples must be 1-litre first-draw samples after ≥6 hours stagnation without aerator cleaning (§141.86(b)).

**RTCR rules (40 CFR 141 Subpart Y).** Routine monitoring frequency comes from the population table (§141.854, Table 1): a system serving 151,800 people must collect **170 routine samples per month** (band 130,001–220,000). Routine samples must be representative of the distribution system and rotated (a site may not host more than one routine coliform sample per calendar month without state approval). Any total-coliform-positive routine sample requires **at least three repeat samples within 24 hours** (same site, one within five service connections upstream, one downstream, §141.857); a positive repeat triggers further repeats. **MCL determination:** with ≥40 routine samples/month, a total coliform MCL is violated when positive routine + repeat samples exceed **5 %** of samples in the month; with <40 samples/month, two or more positives in a month violate. Failure to take every required repeat sample is itself an MCL violation (total coliform or E. coli, depending on the trigger). **E. coli MCL** is violated by E. coli in any routine or repeat sample, by total coliform in a repeat following an E. coli-positive routine, or by total coliform in a routine following an E. coli-positive repeat — acute, health-based, Tier 1. **Assessments (§141.858):** a Level 1 assessment is triggered by a total coliform or E. coli MCL violation; a Level 2 assessment by a second MCL violation (or second repeat-monitoring failure) within 12 months, by a state order after a Level 1, or by an MCL violation within 12 months of a Level 1; both must be completed and submitted within **30 days**; identified sanitary defects must be corrected within a state-approved timeframe, modelled as **90 days**.

**LCR rules (§§141.80–141.91).** Population >100,000 → **6-month monitoring at 100 sites** (§141.86 table), periods 1 Jan–30 Jun and 1 Jul–31 Dec. The **90th percentile** is the sample value at rank `round(0.9 × n)` in ascending order (100 samples → 90th value, the 11th highest). Action levels: **lead 0.015 mg/L, copper 1.3 mg/L**. A lead AL exceedance triggers public education to all bill-paying customers within **60 days** (§141.85), water-quality-parameter monitoring and corrosion-control treatment (§§141.81, 141.87), and — after corrosion control — a lead service line replacement programme (7 %/year under the LCR; full replacement within 10 years under the LCRI from 1 Nov 2027). Results must be reported to the state within **10 days** of the end of the monitoring period (§141.90). The LCRR service-line inventory (initial deadline 16 Oct 2024) requires each line to be classified, classification changes supported by evidence, and owners/occupants of lead, galvanized-requiring-replacement and unknown lines notified — within **30 days** of identification, **annually** thereafter, and within **24 hours** before any disturbance.

**Stage 2 DBPR rules (§§141.130–141.135).** Quarterly TTHM/HAA5 monitoring at the state-approved distribution sites (the desk ships the approved site plan; the site-count table is data-driven). Compliance is by **locational running annual average** — the mean of the last four quarterly results at each site; **TTHM MCL 0.080 mg/L**, **HAA5 MCL 0.060 mg/L**; an LRAA above the MCL at any site is a health-based violation. After four consecutive quarters with TTHM ≤ 0.040 and HAA5 ≤ 0.030 mg/L the system may move to reduced (annual) monitoring; any LRAA above an MCL forces a return to quarterly. Results are reported to the state within 10 days after the end of the month in which they are received.

**Disinfectant/residual rules.** Free-chlorine **MRDL 4.0 mg/L as a running annual average** of monthly averages (§141.65); the SWTR/IESWTR treatment technique requires a **detectable distribution residual of at least 0.2 mg/L in at least 95 % of monthly measurements** (§141.72) — more than 5 % below minimum in a month is a TT violation.

**Violation, PN and reporting clocks.** Violation → tier from the PN reference table: E. coli MCL and nitrate/nitrite MCL → **Tier 1, notice within 24 hours** (+ state notification within 24 hours); MCL/MRDL/TT violations (TTHM, HAA5, coliform MCL, lead/copper TT, uncorrected significant deficiency, failed assessment) → **Tier 2, 30 days**; monitoring, reporting and CCR violations → **Tier 3, within 12 months**. Lead AL exceedance adds the 60-day public-education notice. Tier 1 and Tier 2 notices must be **repeated at least every three months while the violation persists**; every notice must be **certified to the state within 10 days** of completion (§141.31(d)). Missing a window raises a PN violation; a violation may only be closed after all PN obligations and the missed monitoring are cleared. The CCR must be delivered to customers by **1 July** covering the prior calendar year and certified to the state (and EPA) by **1 October**; late or incomplete CCRs are violations (§§141.151–141.155). Sanitary surveys are due on a 3-year cycle for a system this size (next due 18 Sep 2027); a significant deficiency that is not corrected becomes a TT violation.

**Clock-derived windows at the shipped default `today = 2026-05-20`:** RTCR period 2026-05-01 → 2026-05-31 (170 required); repeat-sampling windows open from the notification timestamp + 24 h; LCR period 2026-01-01 → 2026-06-30 (100 sites), state report due 2026-07-10; DBPR quarter 2026-04-01 → 2026-06-30; CCR-2025 delivery due 2026-07-01 and certification due 2026-10-01; LCRR annual inventory update 2026-10-16; sanitary survey window closes 2027-09-18; LCRI lead AL of 0.010 mg/L begins 2027-11-01.

**Cross-entity rules.** Exceedances may only be created by `compute_compliance_determination` (or immediately by an acute E. coli result); a violation must reference an exceedance or a state-issued finding; a violation cannot be resolved with open obligations; an exceedance cannot be closed until its obligations are complete; invalidated samples never count toward any determination and create a monitoring shortfall if the period ends short; split and duplicate samples never count; a determination cannot be final before its period ends; exceedances are never deleted, only closed.

## 6. Reference Data

**contaminants (20).** `TC` total coliform (RTCR; MCL ">5 % of monthly routine+repeat samples positive", MCLG 0, not acute, tier 2); `EC` E. coli (MCL 0, acute, tier 1); `PB` lead (LCR AL 0.015 mg/L, MCLG 0, tier 2); `CU` copper (LCR AL 1.3 mg/L, MCLG 1.3, tier 2); `TTHM` total trihalomethanes (MCL 0.080 mg/L LRAA, MCLG 0, tier 2); `HAA5` haloacetic acids (MCL 0.060 mg/L LRAA, MCLG 0, tier 2); `CL2F` free chlorine (MRDL 4.0 mg/L RAA; TT minimum 0.2 mg/L, tier 2); `NO3` nitrate as N (MCL 10 mg/L, acute, tier 1); `NO2` nitrite as N (MCL 1.0 mg/L, acute, tier 1); `AS` arsenic (0.010 mg/L, tier 2); `F` fluoride (MCL 4.0, SMCL 2.0 mg/L, tier 2); `TURB` turbidity (SWTR TT: ≤0.3 NTU in 95 % of monthly CFE measurements, never >1 NTU, tier 2); `RA226_228` combined radium (5 pCi/L, tier 2); `GA` gross alpha (15 pCi/L, tier 2); `U` uranium (0.030 mg/L, tier 2); `ATZ` atrazine (0.003 mg/L, tier 2); `TCE` trichloroethylene (0.005 mg/L, tier 2); `PCE` tetrachloroethylene (0.005 mg/L, tier 2); `2,4-D` (0.07 mg/L, tier 2); `GLY` glyphosate (0.7 mg/L, tier 2).

**monitoring_requirements (sample rows; each row: rule, contaminant(s), population band, frequency, required count).** RTCR monthly routine coliform samples (40 CFR 141.854 Table 1): ≤1,000 → 1; 1,001–2,500 → 2; 2,501–3,300 → 3; 3,301–4,100 → 4; 4,101–4,900 → 5; 5,801–6,700 → 7; 8,501–9,400 → 10; 9,401–10,300 → 11; 10,301–11,100 → 12; 50,001–59,000 → 70; 59,001–70,000 → 80; 70,001–83,000 → 90; 83,001–96,000 → 100; 96,001–130,000 → 110; **130,001–220,000 → 170 (the desk's row)**; 220,001–320,000 → 250; 320,001–450,000 → 330; 450,001–600,000 → 430; 600,001–780,000 → 550; 780,001–970,000 → 670. LCR tap samples, 6-month (population >50,000): >100,000 → 100 sites; 50,001–100,000 → 60; 10,001–50,000 → 40; 3,301–10,000 → 20; 501–3,300 → 10; 101–500 → 5. LCR frequency rows: >50,000 → 6-month; 3,301–50,000 → annual; ≤3,300 → annual or reduced (triennial/9-year). DBPR TTHM/HAA5: surface-water systems 10,001–25,000 → 2 sites quarterly; 25,001–50,000 → 3; 50,001–100,000 → 4; **100,001–500,000 → 4 state-approved sites quarterly (the desk's row)**; >500,000 → 6; reduced annual monitoring permitted after four clean quarters. MRDL/residual rows: ≥10,000 → residual measured at least at every coliform site and daily at entry points; SWTR TT minimum 0.2 mg/L in ≥95 % of measurements. Nitrate (surface water): quarterly. Turbidity: continuous CFE monitoring with monthly percentile reporting.

**obligation_rules (18).** Routine coliform positive → repeat samples **24 h** (141.857); failure to take repeats → MCL violation (141.859); coliform MCL / E. coli MCL → Level 1 assessment **30 days** (141.858(b)); second MCL or repeat failure within 12 months → Level 2 assessment **30 days**; sanitary defect correction **90 days** (state-approved schedule); lead AL exceedance → public education **60 days** and annually thereafter (141.85); lead AL follow-up → WQP monitoring plan **6 months**, CCT per state schedule (141.81, 141.87); LCR results report **10 days** after period end (141.90); DBPR results report **10 days** after month end (141.134/141.31); coliform monthly summary **10 days** after month end (141.860); SWTR monthly operational report **10 days** after month end (141.31); 24-hour state notification for acute/waterborne emergencies (141.31(d)); PN Tier 1 **24 h**, Tier 2 **30 days**, Tier 3 **1 year** (141.202–141.204); PN repeat **every 3 months** while persisting; PN certification **10 days** (141.31(d)); CCR delivery **July 1** and certification **October 1** (141.152, 141.155); LCRR notification **30 days** from identification / **24 h** before disturbance / annually; sanitary survey **3 years**.

**public_notice_tiers (15).** E. coli MCL → 1/24 h; nitrate or nitrite MCL → 1/24 h; waterborne-emergency order → 1/24 h; total coliform MCL → 2/30 d; TTHM or HAA5 LRAA MCL → 2/30 d; MRDL violation → 2/30 d; lead/copper TT (CCT, WQP, LSLR) → 2/30 d; failed Level 1/2 assessment → 2/30 d; uncorrected significant deficiency → 2/30 d; SWTR minimum-residual TT → 2/30 d; turbidity TT → 2/30 d; monitoring violations (MON) → 3/1 y; reporting violations (RPT) → 3/1 y; incomplete CCR → 3/1 y; failure to provide required PN → 3/1 y (re-notice).

**violation_types (8).** `MCL` (health-based) · `MRDL` (health-based) · `TT` (health-based) · `MON` (monitoring/reporting) · `RPT` (reporting) · `PN` (public notice) · `OTH` (other) · `CCR` (report/certification, mapped to category "other").

**laboratories (4).** `LAB-PA-014` Keystone Environmental Laboratories (PA DEP cert. 68-0142, expires 2027-04-30; accredited: total coliform/E. coli SM 9223B, Pb/Cu EPA 200.8, TTHM EPA 524.2, HAA5 EPA 552.3, nitrate EPA 300.0; 5-day turnaround); `LAB-PA-027` Cedar Analytical Services (cert. 68-0271, expires 2026-12-31; Pb/Cu, nitrate, residual chlorine); `LAB-PA-031` Delaware Valley Water Labs (cert. 68-0318, expires 2027-08-15; TTHM/HAA5, radionuclides); `LAB-PA-042` Susquehanna Microbiology (cert. 68-0425, expires 2026-08-31; total coliform/E. coli only).

**operators (6).** `OP-101` D. Whitfield (PA-DEP Class A surface water, cert. PA-DEP-DS-44812, expires 2027-03-31); `OP-102` M. Ruiz (Class B, PA-DEP-DS-50119, expires 2026-06-15 — a near-term expiry branch); `OP-103` T. Nkemelu (Class A, PA-DEP-DS-46710, expires 2028-01-31); `OP-104` J. Sarno (Class C distribution, PA-DEP-DS-51224, expires 2026-11-30); `OP-105` A. Boyd (Class B, PA-DEP-DS-47990, expires 2027-09-30); `OP-106` R. Lindqvist (Class D, PA-DEP-DS-53001, expires 2026-05-31).

**analytical_methods (12).** `SM_9223B` Colilert (TC/EC, MPN/100 mL); `SM_9222` membrane filtration (TC/EC, CFU/100 mL); `EPA_200.8` ICP-MS (Pb/Cu, mg/L); `SM_3113B` graphite furnace AA (Pb/Cu); `EPA_524.2` GC/MS purge-and-trap (TTHM); `EPA_552.3` GC/ECD (HAA5); `SM_4500_CL_G` DPD colorimetric (free chlorine, mg/L); `EPA_300.0` ion chromatography (nitrate, mg/L); `SM_2130_B` nephelometric turbidity (NTU); `EPA_200.7` ICP-AES (metals); `EPA_537` LC-MS/MS (herbicides); `SM_7500_RA` radiochemical (gross alpha, radium, pCi/L).

**invalidation_reasons (8).** `container_broken`, `holding_time_exceeded`, `lab_qc_failure`, `temperature_exceeded`, `protocol_deviation` (e.g. non-first-draw LCR sample), `sampling_error`, `sample_not_analyzed`, `duplicate_not_required`.

**delivery_methods (10).** `radio_tv_broadcast`, `newspaper`, `direct_mail`, `bill_insert`, `hand_delivery`, `posting`, `website`, `social_media`, `email`, `public_meeting`.

**sample_types (9).** `routine`, `repeat`, `confirmation`, `follow_up`, `split`, `duplicate`, `source_water`, `quality_control`, `special`.

**state_reporting_requirements (5).** `coliform_monthly_summary` (monthly, due 10 days after month end); `dbp_quarterly_results` (quarterly, due 10 days after the month results are received); `lcr_monitoring_period_report` (per 6-month period, due 10 days after period end); `swtr_monthly_operational_report` (monthly, due 10 days after month end); `service_line_inventory_update` (annual, due 16 October).

## 7. Response Examples

Conventions: `snake_case` fields named after SDWIS data elements where the standard defines them; dates `YYYY-MM-DD`; timestamps ISO-8601 with `-04:00` local offset; concentrations in `mg/L` unless stated; IDs as shown. Lists return `{"data":[…],"page":{"limit":50,"offset":0,"total":214,"has_more":true}}`.

**`get_desk_profile` — 200**
```json
{
  "desk_id": "DWCD-01",
  "utility_name": "Riverton Water Department",
  "pws_id": "PA1460055",
  "pws_name": "Riverton Water Dept — Cedar Creek Surface Water Treatment Plant",
  "system_type_code": "CWS",
  "primary_source_type": "SW",
  "source_water": "Cedar Creek / Riverton Reservoir",
  "population_served": 151800,
  "service_connections": 60000,
  "today": "2026-05-20",
  "timezone": "America/New_York",
  "primacy_agency": {
    "agency_code": "PA",
    "name": "Pennsylvania Department of Environmental Protection",
    "program": "Safe Drinking Water Program",
    "epa_region": "EPA Region 3",
    "e_reporting_portal": "PA DEP Drinking Water Electronic Reporting (DWER)"
  },
  "operator_in_charge": {"name": "D. Whitfield", "certification_number": "PA-DEP-DS-44812", "class": "Class A — Surface Water Treatment", "expires_on": "2027-03-31"},
  "current_periods": [
    {"rule_code": "RTCR", "period_begin_date": "2026-05-01", "period_end_date": "2026-05-31", "required_sample_count": 170, "valid_sample_count": 112, "days_remaining": 11},
    {"rule_code": "LCR",  "period_begin_date": "2026-01-01", "period_end_date": "2026-06-30", "required_sample_count": 100, "valid_sample_count": 62},
    {"rule_code": "DBPR", "period_begin_date": "2026-04-01", "period_end_date": "2026-06-30", "required_site_count": 4, "valid_sample_count": 3}
  ],
  "ccr_status": {"ccr_id": "CCR-2025", "report_year": 2025, "delivery_due_date": "2026-07-01", "certification_due_date": "2026-10-01", "status": "generated", "delivered_date": null},
  "sanitary_survey": {"last_survey_date": "2024-09-18", "next_survey_due_date": "2027-09-18", "outstanding_significant_deficiencies": 0},
  "service_line_inventory": {
    "as_of_date": "2026-04-16", "total_service_lines": 60000,
    "lead": 1184, "galvanized_requiring_replacement": 642, "non_lead": 54931, "lead_status_unknown": 3243,
    "annual_inventory_update_due": "2026-10-16", "annual_notice_cycle_last_completed": "2025-09-25"
  }
}
```

**`get_monitoring_status` (`rule_code=RTCR`) — 200**
```json
{
  "rule_code": "RTCR",
  "contaminant_group": "total_coliform_e_coli",
  "period_begin_date": "2026-05-01",
  "period_end_date": "2026-05-31",
  "as_of_date": "2026-05-20",
  "days_remaining": 11,
  "required_sample_count": 170,
  "valid_sample_count": 112,
  "scheduled_not_collected": 21,
  "in_transit_or_at_lab": 9,
  "invalidated_count": 2,
  "monitoring_status": "in_progress",
  "sites_used_this_period": 112,
  "positive_samples": 1,
  "percent_positive_to_date": 0.89,
  "mcl_projection": {
    "method": "coliform_monthly_percent_positive",
    "positives": 1, "samples_counted": 112, "threshold_percent": 5.0,
    "projected_violation": false,
    "note": "40 CFR 141.859: with ≥40 routine samples per month, the MCL is violated when routine+repeat positives exceed 5%."
  },
  "open_repeat_windows": [
    {"sample_id": "SC-2026-047102", "trigger_result_id": "LR-2026-118390", "due_by": "2026-05-20T14:30:00-04:00", "hours_remaining": 6, "repeats_created": 3, "status": "open"}
  ],
  "current_determination": null,
  "next_deadlines": [
    {"title": "RTCR monthly monitoring period ends", "due_date": "2026-05-31", "statutory_basis": "40 CFR 141.854"},
    {"title": "Coliform monthly summary report due to PA DEP", "due_date": "2026-06-10", "statutory_basis": "40 CFR 141.860"}
  ],
  "samples": [
    {"sample_id": "SC-2026-047118", "site_id": "SS-0042", "site_code": "RT-0042", "site_name": "Maple Ave & 3rd St hydrant",
     "sample_type": "routine", "purpose": "routine_monitoring", "collection_date": "2026-05-20", "status": "received_by_lab",
     "results_summary": "pending", "positives": 0},
    {"sample_id": "SC-2026-047102", "site_id": "SS-0131", "site_code": "RT-0131", "site_name": "Chestnut St standpipe",
     "sample_type": "routine", "purpose": "routine_monitoring", "collection_date": "2026-05-19", "status": "resulted",
     "results_summary": "TC Present (23 MPN/100mL), EC Absent", "positives": 1}
  ]
}
```

**`list_sampling_sites` — 200**
```json
{
  "data": [
    {"site_id": "SS-0042", "site_code": "RT-0042", "site_name": "Maple Ave & 3rd St hydrant", "site_type": "distribution",
     "monitoring_purposes": ["total_coliform", "e_coli", "chlorine_residual"], "coliform_rotation_group": "A",
     "lcr_tier": null, "service_line_id": null, "service_address_id": null, "meter_id": null,
     "status": "active", "state_approval_date": "2021-07-14", "last_sampled_date": "2026-05-20", "samples_collected_ytd": 5},
    {"site_id": "SS-0131", "site_code": "LCR-0131", "site_name": "1247 Birch Ln kitchen tap", "site_type": "residential_tap",
     "monitoring_purposes": ["lead", "copper"], "coliform_rotation_group": null, "lcr_tier": 1,
     "service_line_id": "SL-000123", "service_address_id": "SA-4471", "meter_id": "MTR-887123",
     "status": "active", "state_approval_date": "2021-07-14", "last_sampled_date": "2026-03-04", "samples_collected_ytd": 1}
  ],
  "page": {"limit": 50, "offset": 0, "total": 214, "has_more": true}
}
```

**`record_lab_result` (E. coli positive) — 201**
```json
{
  "result": {
    "result_id": "LR-2026-118442", "sample_id": "SC-2026-047118", "lab_id": "LAB-PA-042",
    "lab_sample_number": "RIV-26-11842", "contaminant_code": "EC", "analytical_method_code": "SM_9223B",
    "result_text": "Present", "result_value": 1, "unit": "MPN/100mL", "qualifier": "detected",
    "analysis_date": "2026-05-20", "received_date": "2026-05-20", "result_status": "final",
    "compliance_flags": ["acute_mcl_trigger", "triggers_repeat_sampling"]

  },
  "sample_status": "resulted",
  "side_effects": {
    "repeat_sampling_required": true,
    "repeat_sample_due_by": "2026-05-21T09:15:00-04:00",
    "deadline_hours": 24,
    "state_notification_required_by": "2026-05-21",
    "exceedance_created": {
      "exceedance_id": "EXC-2026-0011", "rule_code": "RTCR", "contaminant_code": "EC",
      "exceedance_type": "mcl", "acute": true, "health_based": true, "pn_tier": 1,
      "detected_date": "2026-05-20", "value": 1, "unit": "MPN/100mL", "status": "open"
    },
    "obligations": [
      {"obligation_type": "repeat_sampling", "due_date": "2026-05-21", "statutory_basis": "40 CFR 141.857", "status": "open"},
      {"obligation_type": "state_notification_24h", "due_date": "2026-05-21", "statutory_basis": "40 CFR 141.31(d)", "status": "open"},
      {"obligation_type": "public_notice_tier_1", "due_date": "2026-05-21", "statutory_basis": "40 CFR 141.202", "status": "open"},
      {"obligation_type": "coliform_assessment_level_1", "due_date": "2026-06-19", "statutory_basis": "40 CFR 141.858(b)", "status": "open"}
    ],
    "assessment_type_required": "level_1",
    "violation_id": null
  }
}
```

**`compute_compliance_determination` (LCR lead, preview) — 200**
```json
{
  "determination": {
    "determination_id": "CD-2026H1-LCR-PB", "rule_code": "LCR", "determination_type": "ninety_percentile",
    "contaminant_code": "PB", "period_begin_date": "2026-01-01", "period_end_date": "2026-06-30", "site_id": null,
    "required_sample_count": 100, "valid_sample_count": 62, "sample_count": 62,
    "computed_value": 0.021, "unit": "mg/L", "threshold_value": 0.015, "threshold_type": "action_level",
    "exceedance": true,
    "computation_note": "62 valid first-draw results sorted ascending; rank = round(0.9 × 62) = 56th value; result 0.021 mg/L exceeds the lead action level of 0.015 mg/L",
    "input_result_ids": ["LR-2026-114401", "LR-2026-114402"],
    "status": "preliminary",
    "monitoring_status": "shortfall",
    "state_report_due_date": "2026-07-10",
    "note": "period is open; this is a preview computed with allow_partial=true and will be recomputed at period end"
  },
  "exceedance_created": {
    "exceedance_id": "EXC-2026-0031", "exceedance_type": "action_level", "contaminant_code": "PB",
    "health_based": true, "acute": false, "pn_tier": 2, "detected_date": "2026-06-30",
    "obligations": [
      {"obligation_type": "lead_public_education", "due_date": "2026-08-29", "statutory_basis": "40 CFR 141.85(a)(1)", "status": "open"},
      {"obligation_type": "public_notice_tier_2", "due_date": "2026-07-30", "statutory_basis": "40 CFR 141.203", "status": "open"},
      {"obligation_type": "wqp_monitoring_plan", "due_date": "2026-12-30", "statutory_basis": "40 CFR 141.87", "status": "open"},
      {"obligation_type": "state_report", "due_date": "2026-07-10", "statutory_basis": "40 CFR 141.90", "status": "open"}
    ]
  },
  "monitoring_violation_created": {
    "violation_id": "VIO-2026-0006", "violation_type_code": "MON", "violation_category": "monitoring_reporting",
    "pn_tier": 3, "pn_due_date": "2027-06-30", "compliance_period_begin_date": "2026-01-01", "compliance_period_end_date": "2026-06-30"
  }
}
```

**`issue_public_notice` — 201**
```json
{
  "notice_id": "PN-2026-0004",
  "notice_type": "tier_2",
  "tier": 2,
  "rule_code": "LCR",
  "contaminant_code": "PB",
  "violation_id": "VIO-2026-0005",
  "exceedance_id": "EXC-2026-0031",
  "issued_date": "2026-07-28",
  "issued_by": "D. Whitfield",
  "delivery_methods": ["newspaper", "direct_mail", "bill_insert", "website"],
  "languages": ["en", "es"],
  "content": {
    "headline": "IMPORTANT INFORMATION ABOUT LEAD IN YOUR DRINKING WATER",
    "situation": "Riverton Water Department found elevated lead levels at customer taps during the January–June 2026 monitoring period.",
    "health_effects": "Lead can cause serious health problems, especially for pregnant women and young children…",
    "actions_taken": "Corrosion control treatment, water quality parameter monitoring and a lead service line replacement program are being implemented.",
    "what_customers_should_do": "Run your water before use, use cold water for drinking and cooking…",
    "for_more_information": "Riverton Water Department, (555) 555-0134, water@rivertonpa.gov",
    "required_language_included": true
  },
  "state_notified_date": "2026-07-28",
  "certification_due_date": "2026-08-07",
  "certification_submitted_date": null,
  "repeat_due_date": "2026-10-28",
  "repeat_count": 0,
  "pn_late": false,
  "status": "issued"
}
```

**`check_compliance` — 200**
```json
{
  "as_of_date": "2026-05-20",
  "overall_status": "at_risk",
  "open_violations": [
    {"violation_id": "VIO-2026-0007", "violation_type_code": "MCL", "contaminant_code": "EC", "health_based": true,
     "acute": true, "pn_tier": 1, "compliance_period_begin_date": "2026-05-01", "compliance_period_end_date": "2026-05-31",
     "detected_date": "2026-05-20", "pn_required": true, "pn_due_date": "2026-05-21", "status": "pn_pending"}
  ],
  "open_exceedances": [
    {"exceedance_id": "EXC-2026-0011", "contaminant_code": "EC", "exceedance_type": "mcl",
     "obligations_open": 4, "next_obligation": {"obligation_type": "repeat_sampling", "due_date": "2026-05-21"}}
  ],
  "overdue_items": [
    {"deadline_id": "DL-RTCR-REPEAT-047102", "category": "sampling", "title": "Repeat samples for SC-2026-047102",
     "due_date": "2026-05-20", "status": "overdue", "statutory_basis": "40 CFR 141.857"}
  ],
  "due_within_7_days": [
    {"deadline_id": "DL-PN-T1-EXC-0011", "category": "public_notice", "title": "Tier 1 public notice (E. coli MCL)", "due_date": "2026-05-21"},
    {"deadline_id": "DL-STATE-NOTIFY-EXC-0011", "category": "reporting", "title": "24-hour notification to PA DEP", "due_date": "2026-05-21"}
  ],
  "monitoring_shortfalls": [
    {"rule_code": "RTCR", "period_end_date": "2026-05-31", "required_sample_count": 170, "valid_sample_count": 112,
     "shortfall": 58, "days_remaining": 11, "risk": "high"},
    {"rule_code": "LCR", "period_end_date": "2026-06-30", "required_sample_count": 100, "valid_sample_count": 62,
     "shortfall": 38, "days_remaining": 41, "risk": "medium"}
  ],
  "unreported_state_reports": [
    {"report_type": "lcr_monitoring_period_report", "period_end_date": "2026-06-30", "due_date": "2026-07-10", "status": "due"}
  ],
  "assessment_status": [
    {"assessment_id": "ASM-2026-0003", "assessment_type": "level_1", "due_date": "2026-06-19", "status": "due", "significant_defects_open": 0}
  ],
  "service_line_inventory": {"annual_update_due": "2026-10-16", "notification_completeness_percent": 81.4, "premises_without_annual_notice": 347},
  "ccr_status": {"ccr_id": "CCR-2025", "delivery_due_date": "2026-07-01", "status": "generated", "days_remaining": 42, "certification_due_date": "2026-10-01"},
  "checks": [
    {"check_code": "RTCR_MONITORING_COMPLETE", "status": "fail", "detail": "112 of 170 routine coliform samples collected for 2026-05"},
    {"check_code": "RTCR_REPEAT_SAMPLES_TAKEN", "status": "fail", "detail": "3 repeat samples due 2026-05-20T14:30:00-04:00 are not yet collected"},
    {"check_code": "LCR_SITE_TIER_SELECTION", "status": "pass", "detail": "62 of 62 period samples collected at Tier 1/Tier 2 sites"},
    {"check_code": "PN_WINDOWS_MET", "status": "fail", "detail": "Tier 1 notice for VIO-2026-0007 due 2026-05-21"},
    {"check_code": "LAB_CERTIFICATION_CURRENT", "status": "pass", "detail": "all contract labs certified through 2026-08-31 or later"},
    {"check_code": "OPERATOR_CERTIFICATION_CURRENT", "status": "warn", "detail": "OP-106 (R. Lindqvist) certification expires 2026-05-31"}
  ]
}
```

**Error envelope — 422 and 409**
```json
{
  "error": {
    "code": "HOLDING_TIME_EXCEEDED",
    "message": "Total coliform sample SC-2026-047090 was received by the laboratory 41 hours after collection; the 30-hour analysis window required by 40 CFR 141.854 was exceeded and the result cannot be used for compliance.",
    "details": [
      {"field": "lab_received_datetime", "value": "2026-05-18T21:40:00-04:00", "constraint": "collection_datetime + 30 hours"}
    ],
    "remedy": "Invalidate the sample with reason_code=holding_time_exceeded and collect a replacement routine sample within the 2026-05 monitoring period.",
    "request_id": "req_8f14c2a7d0"
  }
}
```
```json
{
  "error": {
    "code": "REPEATS_ALREADY_SCHEDULED",
    "message": "Repeat samples already exist for trigger sample SC-2026-047102 (SC-2026-047103, SC-2026-047104, SC-2026-047105).",
    "details": [{"field": "trigger_sample_id", "value": "SC-2026-047102"}],
    "remedy": "Record results for the existing repeat samples, or invalidate them before rescheduling.",
    "request_id": "req_2b77e1c934"
  }
}
```