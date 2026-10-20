**1. Direction**

The **NPDES Permit Compliance Desk** — a single industrial discharge facility operator's in-house permit compliance desk for the Clean Water Act National Pollutant Discharge Elimination System (NPDES) program. It fills the environment-domain gap left by the RCRA **HazardousWasteManifestDesk** (which covers solid/hazardous waste only): there is no water-pollution counterpart anywhere in the catalogue, yet water-discharge permitting is the other half of a US EPA-regulated facility's compliance desk. It is a self-contained, statutorily-clocked operator workspace: permits, effluent limits, lab sampling, Discharge Monitoring Reports, compliance schedules, enforcement responses, and an interactive stormwater general-permit coverage all live in desk state with no external EPA/CDX/NetDMR call.

**2. Overview**

The desk models **one industrial wastewater discharge facility** holding an NPDES **individual permit** (40 CFR Part 122) for its process outfalls plus **stormwater coverage** under the EPA 2021 **Multi-Sector General Permit** (MSGP). The operator activities are: (1) receive and read an issued individual permit (outfalls, technology- and water-quality-based effluent limits, compliance schedule); (2) record laboratory sample results for each outfall/parameter; (3) assemble and electronically file **Discharge Monitoring Reports (DMRs)** by each permit's prescribed deadline (electronic submission per 40 CFR Part 127), flagging every exceedance; (4) track the permit's **compliance schedule milestones** and report unauthorized discharges/bypasses/upsets (24-hour and 5-day notifications under 40 CFR 122.41); (5) respond to inbound **enforcement actions** (NOV, administrative compliance orders) and record **CWA §505 citizen-suit notices** (60-day clock); (6) apply for permit **renewal** in advance of the 5-year expiry (40 CFR 122.46/122.21); and (7) run the stormwater coverage (NOI, quarterly benchmark monitoring, January 30 Annual Report, Notice of Termination). A derived **Deadline** inventory and a `check_compliance` audit sweep tie every clock together against `FacilityProfile.today`.

**3. Entities** (fields in snake_case)

**FacilityProfile** — the operator's identity, the single simulated clock and every policy constant the desk derives clocks from.
`facility_id`, `facility_name`, `npdes_pd_id` (permit number, e.g. `VA0001234`), `permit_type`, `authorized_state`, `epa_region`, `is_major`, `mailing_address`, `facility_address`, `contact_name`, `contact_email`, `netdmr_user` (e-signature identity for DMRs), `electronic_reporting_enabled` (bool), `today`, `policy_windows` (dict: `electronic_dmr_due_day`, `renewal_advance_days=180`, `comment_days=30`, `bypass_24h_hours`, `bypass_5d_days`, `citizen_suit_60d_days`, `msgp_annual_report_due_month_day="01-30"`).

**DischargePermit** — the root aggregate; the individual permit (process outfalls) or the MSGP stormwater coverage. `permit_id`, `permit_number`, `permit_type` (`individual`|`stormwater_msgp`), `permit_status` (`proposed`|`final_issued`|`renewal_pending`|`administratively_continued`|`terminated`), `issuing_authority` (`epa`|`state`), `issue_date`, `effective_date`, `expiration_date`, `term_years` (default 5), `receiving_water`, `renewed_by`, `status_reason`, `outfalls[]`, `limits[]`, `compliance_schedule[]`.

**Outfall** — one discharge point. `outfall_id`, `permit_id`, `outfall_number` (`OUT001`..), `receiving_water`, `design_flow_mgd`, `lat`, `lon`, `status`, `monitoring_requirements[]`.

**EffluentLimit** — one limit on an outfall. `limit_id`, `permit_id`, `outfall_id`, `parameter_code` (EPA 5-digit), `parameter_name`, `limit_type` (`daily_max`|`monthly_avg`|`30d_avg`|`7d_avg`|`annual_avg`|`instant_min`|`instant_max`), `limit_value`, `limit_units`, `basis` (`technology_elg`|`water_quality_rp`|`production_based`), `elg_cfr_citation` (e.g. `40 CFR 437`), `monitoring_frequency` (`daily`|`weekly`|`monthly`|`quarterly`|`semiannual`|`annual`|`continuous`), `sample_type` (`composite`|`grab`), `monitoring_location`, `active`, `superseded_by`.

**SampleMeasurement** — one laboratory result. `sample_id`, `outfall_id`, `parameter_code`, `sample_date`, `measured_value`, `measured_units`, `lab`, `method_code`, `result_qualifier`, `reportable` (bool), `superseded_by`, `notes`.

**DischargeMonitoringReport (DMR)** — the filing aggregate for one reporting period. `dmr_id`, `permit_id`, `reporting_period_type` (`monthly`|`quarterly`|`semiannual`|`annual`), `reporting_period_start`, `reporting_period_end`, `due_date`, `no_discharge` (bool), `limit_comparisons[]`, `exceedances[]`, `status` (`draft`|`prepared`|`submitted`|`certified`|`late`|`certified_late`), `submitted_date`, `signed_by`, `electronic_system` (`netdmr`), `confirmation_id`, `digital_signature`.

**Exceedance** — a detected violation of an effluent limit on a DMR. `exceedance_id`, `dmr_id`, `parameter_code`, `limit_type`, `limit_value`, `measured_value`, `exceedance_date`, `reported` (bool), `report_deadline`, `report_submitted`.

**ComplianceScheduleMilestone** — a dated permit action item. `milestone_id`, `permit_id`, `action_type`, `description`, `due_date`, `status` (`not_due`|`pending`|`overdue`|`completed`), `completed_date`, `enforcement_flag`.

**DischargeReport** — a noncompliance notification (bypass/upset/unauthorized discharge). `report_id`, `outfall_id`, `report_type` (`bypass`|`upset`|`unauthorized_discharge|noncompliance_notice`), `occurrence_date_time`, `discovery_date_time`, `24h_deadline`, `5d_deadline`, `verbal_notified` (bool), `written_report_submitted` (bool), `status`.

**EnforcementAction** — an inbound agency action with a response clock. `enforcement_id`, `permit_id`, `action_type` (`notice_of_violation`|`administrative_compliance_order`|`administrative_penalty`|`field_citation`|`emergency_action`), `issued_by`, `issued_date`, `response_due_date`, `description`, `penalty_amount_usd`, `status` (`open`|`responded`|`settled`|`resolved`), `response_submitted`.

**CitizenSuitNotice** — a CWA §505 pre-suit notice. `notice_id`, `permit_id`, `claimant`, `notice_date`, `sixty_day_deadline`, `suit_filed` (bool), `status`.

**PermitRenewal** — the renewal application lifecycle. `renewal_id`, `permit_id`, `application_due_date` (effective→expiry minus 180 d), `application_submitted_date`, `application_status` (`not_due`|`due`|`submitted`|`draft_permit_noticed`|`final_decision`), `draft_public_notice_date`, `comment_period_end`, `final_decision_date`, `renewed_permit_id`.

**StormwaterCoverage** — the MSGP coverage record. `coverage_id`, `permit_id`, `noi_submitted_date`, `coverage_effective_date`, `benchmark_quarters[]`, `annual_report_year`, `annual_report_due` (Jan 30), `annual_report_submitted`, `not_date`, `status` (`active`|`terminated`).

**Deadline** — derived, never stored. `deadline_id`, `category`, `subject_type`, `subject_id`, `obligation`, `basis`, `due_date`, `days_remaining`, `status`.

**ReferenceTable** — control vocabularies (pollutants/units, limit types, frequencies, basis, action types, report types, deadline rules) + the ELG citation list.

**4. Tools** (29)

1. `get_facility_profile` — discovery: identity, today, policy_windows.
2. `get_reference_data` — lookup parameters/units, limit types, frequencies, basis, action types, report types, deadline rules. Params: table, query, limit.
3. `list_permits` — discovery of the individual and stormwater permits. Params: permit_type, permit_status, status.
4. `get_permit` — full aggregate (outfalls, limits, compliance schedule). Params: permit_id.
5. `receive_permit_issuance` — record a newly-issued final individual permit: effective/expiration dates (term 5 y), outfalls, effluent limits, compliance schedule. Params: permit_id? actually intake creates permit. Params: permit_number, effective_date, expiration_date, receiving_water, outfalls[], limits[], compliance_schedule[], is_major.
6. `add_compliance_schedule_milestone` — add a dated milestone to a permit (used when permit modifies schedule). Params: permit_id, action_type, description, due_date.
7. `record_sample_measurement` — enter a lab result. Params: outfall_id, parameter_code, sample_date, measured_value, measured_units, lab, method_code, result_qualifier.
8. `list_sample_measurements` — query recorded data. Params: outfall_id, parameter_code, from_date, to_date, limit.
9. `prepare_dmr` — assemble a reporting period's DMR: fetch samples, compute average/maximum per limit, compare vs limits, mark exceedances, produce draft. Params: permit_id, reporting_period_type, reporting_period_end (period derived).
10. `submit_dmr` — certify and file electronically by due date; sets submitted/certified status, warning if late. Params: dmr_id, signed_by, submitted_date.
11. `get_dmr` — read a DMR aggregate. Params: dmr_id.
12. `list_dmrs` — obligations queue. Params: permit_id, status, overdue_only, due_before.
13. `record_exceedance_report` — self-report an exceedance (noncompliance notice). Params: exceedance_id, reported_date, notes.
14. `report_unauthorized_discharge` — record bypass/upset/unauthorized discharge, open 24h & 5d clocks. Params: outfall_id, report_type, occurrence_date_time, discovery_date_time.
15. `list_discharge_reports` — discovery of the above. Params: report_type, status.
16. `complete_compliance_milestone` — mark a milestone completed (or late); flags enforcement. Params: milestone_id, completed_date.
17. `list_compliance_milestones` — queue. Params: permit_id, status.
18. `record_enforcement_action` — intake an inbound NOV/ACO/penalty with response due. Params: permit_id, action_type, issued_by, issued_date, response_due_date, description, penalty_amount_usd.
19. `respond_to_enforcement_action` — file response by deadline. Params: enforcement_id, response_text, submitted_date.
20. `list_enforcement_actions` — queue. Params: permit_id, status.
21. `record_citizen_suit_notice` — record §505 notice, open 60-day clock. Params: permit_id, claimant, notice_date.
22. `submit_renewal_application` — file renewal app by the 180-day clock; publishes draft for 30-day comment. Params: permit_id, submitted_date, confirm.
23. `list_renewals` — renewal queue. Params: permit_id, application_status.
24. `apply_stormwater_coverage` — NOI for MSGP coverage. Params: noi_submitted_date, noe_confirmation.
25. `record_stormwater_benchmark` — quarterly benchmark sampling result. Params: coverage_id, quarter, parameter_code, result, units, compliant.
26. `submit_stormwater_annual_report` — file by Jan 30. Params: coverage_id, report_year, submitted_date.
27. `record_notice_of_termination` — NOT/walk-away; closes coverage. Params: coverage_id, not_date, reason.
28. `list_deadlines` — the derived dated inventory. Params: category, subject_type, subject_id, horizon_days, include_overdue.
29. `check_compliance` — recompute all clocks and cross-check DMR status, exceedance reporting, milestone lateness, enforcement responses, renewal advance, stormwater annual report; return violations/warnings with basis. Params: permit_id, as_of.

**Representative excluded source operations** (peripheral to the operator's desk, intentionally not reproduced): EPA's *Fact Sheet* and draft-permit public-comment docketing for third parties (the operator only consumes the final permit), NPDES *Form 1/2A-2F* application fields beyond the renewal submission, NetDMR/ECHO read-side reporting, administrative existence of the permit's *state authorization* transfer workflow (`40 CFR 122.62` facility transfer), and the vast read-side of the *CWA §308 information requests* (folded into `record_enforcement_action`). These are either outside a facility's own workflow or thin getters.

**5. State & Rules**

- **Permit lifecycle (individual):** own → receive issuance (status `final_issued`, term = 5 years, 40 CFR 122.46(a)) → at 180 days before `expiration_date` the renewal clock opens (40 CFR 122.21(d)); if not renewed before expiry, permit becomes `administratively_continued` and renewal is mandatory; renewal drafts are publicly noticed ≥ 30 days (40 CFR 124.10). Renewal produces a new `DischargePermit` linked via `renewed_by`.
- **DMR obligation:** every permitted outfall with a monitoring frequency produces a DMR for its reporting period; `due_date` derived from `policy_windows.electronic_dmr_due_day` (commonly the 15th of the month following a monthly period) — filed by electronic DMR (40 CFR Part 127, via `netdmr`). `prepare_dmr` computes a parameter's average (multi-sample) and maximum in the period, compares each to the matching `EffluentLimit`, and flags an `Exceedance` for any limit violated. `submit_dmr` is only valid from state `prepared`; late submission sets status `certified_late`.
- **Exceedance reporting:** any DMR exceedance auto-opens a noncompliance notice duty (`40 CFR 122.41`); `record_exceedance_report` closes it.
- **Unauthorized discharge / bypass / upset (40 CFR 122.41(m),(n)):** verbal notification **within 24 hours** of knowledge, written notice **within 5 days**. `report_unauthorized_discharge` opens both clocks; each becomes overdue when `FacilityProfile.today` passes it.
- **Compliance schedule:** each milestone `due_date` is compared to `today`; completing late sets `enforcement_flag=true` and surfaces a warning in `check_compliance` (major-process/schedule noncompliance under `40 CFR 122.41(l)` reporting).
- **Enforcement:** inbound NOV/ACO/penalty with `response_due_date`; missing it drives `status=overdue` and `check_compliance` violation. A CWA §505 notice opens a strict **60-day** window to the earliest of: curing the violation, a diligent-prosecution bar, or `suit_filed`.
- **Stormwater MSGP:** coverage active after NOI; quarterly `benchmark` results compared to MSGP benchmark values (a limit where non-compliant → additional monitoring in the next compliance year); **Annual Report due January 30** for the prior calendar year (2021 MSGP requirement); NOT closes coverage.
- All dates are computed on demand against `FacilityProfile.today` and the holiday-aware `Deadline` derivation; nothing is stored that can be derived.

**6. Reference Data** (ship ≤20 rows per table)

- **pollutants/parameters** (parameter_code, name, units, method basis): `00310 BOD5 mg/L`, `00340 COD mg/L`, `00530 TSS mg/L`, `00400 pH s.u.`, `00610 Ammonia-N mg/L`, `00625 TRC µg/L`, `50050 Flow MGD`, `00556 Oil&Grease mg/L`, `00665 TP mg/L`, `00600 TN mg/L`, `01042 Copper µg/L`, `01090 Zinc µg/L`, `31616 E.coli cfu/100mL`, `00300 DO mg/L`, `00078 Temperature °C`, `00605 Nitrate-N mg/L`.
- **limit_type:** daily_max, monthly_avg, 30d_avg, 7d_avg, annual_avg, instant_min, instant_max.
- **basis:** technology_elg, water_quality_rp (`40 CFR 122.44(d)` reasonable potential), production_based.
- **elg_citation:** `40 CFR 433 Metal Finishing`, `437 Centralized Waste Treatment`, `420 Iron & Steel`, `419 Petroleum Refining`, `432 Meat Products`, `430 Food Processing`, `429 Timber`, `414 Organic Chemicals`, `446 Paint Formulating`, `471 Oil & Gas/Coal Mining`, `464 Metal Molding/Casting`, `436 Forest Chem.`, `443 Effluent Guideline Mercury`, `400-n General Pre-treatment`, `430-multiple`… (use 10: 433,437,420,419,432,429,414,471,464,430).
- **monitoring_frequency:** daily, weekly, monthly, quarterly, semiannual, annual, continuous.
- **sample_type:** composite, grab.
- **enforcement_type:** notice_of_violation, administrative_compliance_order, administrative_penalty, field_citation, emergency_action.
- **report_type:** bypass, upset, unauthorized_discharge, noncompliance_notice, section_308_info.
- **milestone_action_type:** engineering_design, construction_start, construction_complete, best_available_tech_install, interim_effluent_limit_achieved, final_effluent_limit, complete_wet_test, submit_certification, operator_certification.
- **permit_status:** proposed, final_issued, renewal_pending, administratively_continued, terminated.
- **deadline_rule:** dmr_due, bypass_24h, bypass_5d, citizen_suit_60d, renewal_180d, msgp_annual_report_0130, milestone_due, response_due.

**7. Response Examples** (real conventions — NPDES/NetDMR/ECHO)

Success — `submit_dmr`:
```
{
  "dmr_id": "dmr-00042",
  "permit_number": "VA0001234",
  "outfall": "OUT001",
  "reporting_period_type": "monthly",
  "reporting_period_start": "2031-05-01",
  "reporting_period_end": "2031-05-31",
  "due_date": "2031-06-15",
  "submitted_date": "2031-06-12",
  "status": "certified",
  "electronic_system": "NetDMR",
  "signed_by": "netdmr@facility.tld",
  "confirmation_id": "CDX-8F3A19C2",
  "exceedances": []
}
```

List — `list_dmrs`:
```
{
  "items": [
    {"dmr_id":"dmr-00041","permit_number":"VA0001234","period_end":"2031-04-30",
     "due_date":"2031-05-15","status":"certified","exceedances":0},
    {"dmr_id":"dmr-00042","permit_number":"VA0001234","period_end":"2031-05-31",
     "due_date":"2031-06-15","status":"prepared","exceedances":1}
  ],
  "next_cursor": null
}
```

Error — `trigger` from a DMR submitted overdue or an illegal status transition (e.g. submit from `draft`):
```
{
  "error": {
    "code": "INVALID_DMR_STATUS",
    "message": "DMR dmr-00042 cannot be submitted from status 'draft'; run prepare_dmr first.",
    "status": 422,
    "permit_number": "VA0001234"
  }
}
```

Exceedance-detailed `get_permit` snippet shows the limit/measurement shape used in `prepare_dmr`:
```
"limits":[
 {"parameter_code":"00530","parameter_name":"TSS","limit_type":"daily_max",
  "limit_value":80,"limit_units":"mg/L","basis":"technology_elg",
  "elg_cfr_citation":"40 CFR 437","monitoring_frequency":"monthly","sample_type":"composite"}
]
```

I commit to this direction: a **Clean Water Act NPDES permit compliance desk** — the natural water-pollution counterpart and same-facility complement to the existing RCRA hazardous-waste manifest desk, filling the sole gap in the `environment` domain (and absent everywhere else) with a real, fully self-contained statutorily-clocked operator system.