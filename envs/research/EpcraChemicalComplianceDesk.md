1. **Direction** — An EPCRA/SARA Title III chemical compliance desk for one manufacturing facility, covering chemical inventory, emergency release notification (EPCRA §304 + CERCLA §103), annual Tier II (§312) and Toxic Release Inventory (§313) reporting. It fills the community-right-to-know / toxic-release / emergency-notification gap in the environment domain, which already covers RCRA waste (HazardousWasteManifestDesk), NPDES water (NpdesPermitComplianceDesk) and CAA power (PowerSectorEmissionsComplianceDesk) but nothing in chemical inventory or release-emergency notification.

2. **Overview** — The desk operates the statutory lifecycle of one facility that stores and emits regulated chemicals (40 CFR Parts 302, 355, 370, 372; EPCRA 42 U.S.C. §§11001–11050; CERCLA 42 U.S.C. §9603). The operator maintains a chemical-inventory ledger (`facility_chemicals`) that drives two outgoing annual filings — Tier II inventory (due March 1) and TRI Form R (due July 1) — and a release-event ledger (`release_events`) that, when a release at or above a Reportable Quantity occurs, opens immediate §304/§103 notification obligations to the local Emergency Planning Committee, the state Emergency Response Commission and the National Response Center, with a 30-day written follow-up. The facility profile owns the simulated clock; SERC, LEPC, fire dept and NRC are state counterparty records. Model JSON follows EPA e-Manifest / CDX REST conventions (camelCase), cited inline.

3. **Entities** — see below.

**FacilityProfile** — singleton identity and clock for the operating facility; every deadline is derived against `today`.
- `facility_id` str: identifier, e.g. "FAC-TX-004517".
- `facility_name` str: e.g. "Arroyo Industrial Coatings".
- `tri_facility_id` str: EPA TRI facility identifier (e.g. "TX0000004517") used on Form R.
- `naics`, `sic` int: primary industry codes ($313 scope).
- `state`, `county`, `epa_region` str/int.
- `full_time_employees` int: TRI 10-FTE eligibility gate.
- `serc_name`, `serc_contact`, `lepc_name`, `lepc_contact`, `fire_department` str: counterparty records (state ERC / local planning addresses).
- `nrc_phone` str: "1-800-424-8802".
- `today` date: simulated clock (all durations measured from here).
- `policy_windows` obj: due-date constants {tier2_due:"*-03-01", form_r_due:"*-07-01", section302_notice_days:60, release_followup_days:30, record_retention_years:3}.

**ChemicalReference (reference)** — a lookup row keyed by CAS, carrying per-chemical regulatory standing.
- `cas_number` str PK: CAS Registry Number.
- `chemical_name` str.
- `is_ehs` bool: on EPCRA EHS list (40 CFR 355 App A).
- `ehs_tpq_lb` int (null if not EHS): Threshold Planning Quantity in lb.
- `is_cercla_hazardous` bool: on CERCLA list (40 CFR 302.4).
- `cercla_rq_lb` int (null): Reportable Quantity in lb.
- `is_tri_listed` bool: on TRI list (40 CFR 372.65).
- `tri_threshold_type` enum standard|pbt_low|pbt_very_low.
- `tri_manufacture_process_lb`, `tri_otherwise_use_lb` int: activity thresholds (default 25,000 / 10,000 lb; lower for PBTs, 40 CFR 372.25/372.28).
- `de_minimis_pct` number: de minimis concentration.
- `physical_state` enum solid|liquid|gas.
- `hazard_classes` list[enum FIRE|SUDDEN_RELEASE_PRESSURE|REACTIVE|SUDDEN_RELEASE|ACUTE_HEALTH|CHRONIC_HEALTH].

**FacilityChemical (inventory row)** — one chemical present onsite; the artifact that decides §302 planning and Tier II reportability.
- `cas_number`, `chemical_name`.
- `max_amount_lb` int: max ounce onsite any one time in the reporting year.
- `average_daily_amount_lb` number.
- `days_on_site` int: days present during the year.
- `storage_locations` list[obj {storage_type enum ABOVE_GROUND_TANK|BELOW_GROUND_TANK|DRUM|CYLINDER|BAG|SILO|PROCESS_VESSEL|RAILCAR, pressure enum ambient|high, temp_class enum ambient|high}].
- `added_date`, `removed_date` (nullable), `status` enum ACTIVE|REMOVED.
- `planning_threshold_reached` bool: max≥TPQ (EHS present).
- `planning_notification_date` date (null): §302 notice sent.
- `emergency_coordinator` str (null): designated facility coordinator.
- `tier2_reportable` bool: derived (EHS ≥500/TPQ, or hazardous chemical ≥10,000 lb present).
- `last_tier2_year` int (derived from submissions).

**ReleaseEvent** — root aggregate for one release, driving §304/§103 notification.
- `release_id` str e.g. "REL-2026-0014".
- `cas_number`, `chemical_name`.
- `quantity_released_lb` number.
- `media` enum AIR_AIR_FUGITIVE|AIR_STACK|WATER|UNDERGROUND_INJECTION|LAND|OTHER.
- `date_time_of_release`, `date_time_of_discovery` datetime.
- `is_federally_permitted` bool.
- `is_continuous_release` bool.
- `description` str.
- `assessment` obj {rq_lb, rq_exceeded, is_ehs, is_cercla_hazardous, notices_required list[enum SERc_LEPC_304|NRC_103]}.
- `status` enum DETECTED|NOTICE_REQUIRED|NO_NOTICE_REQUIRED|OPEN|CLOSED.
- `created_at`.

**ReleaseNotification** — one outbound statutory notice opened by a release.
- `notification_id` str "NTF-2026-0009".
- `release_id`.
- `notice_type` enum SERc_LEPC_304|NRC_103.
- `recipient` str (SERC name / "National Response Center").
- `immediate_due_date` date: day of release (immediate telephonic).
- `immediate_sent_date` date + `immediate_method` enum PHONE|CDX_ONLINE.
- `followup_due_date` date: release date + 30 days.
- `followup_sent_date`, `followup_document_id` (null until filed).
- `status` enum IMMEDIATE_DUE|IMMEDIATE_SENT|FOLLOWUP_PENDING|CLOSED.

**TierIIReport** — annual §312 filing (prior year), due Mar 1.
- `report_id` str "TIERII-2025-0007", `reporting_year` int, `due_date` date.
- `chemicals` list[obj {cas_number, chemical_name, max_amount_lb, average_daily_amount_lb, days_on_site, storage_locations[]}].
- `serc`, `lepc`, `fire_department` recipient addresses.
- `status` enum PREPARED|SUBMITTED default PREPARED.
- `submitted_date`, `submission_method`, `confirmation_id` (e.g. "T2-003344"), `certifier`.

**TriFormR** — annual §313 filing (prior year), due Jul 1.
- `form_id` str "TRI-2025-FR-0018", `reporting_year`, `cas_number`, `chemical_name`.
- `activity` enum MANUFACTURE|PROCESS|OTHERWISE_USE.
- `threshold_basis` str e.g. "25,000 lb manufacture/process".
- `releases` list[obj {media, quantity_lb}].
- `offsite_transfers` list[obj {type enum RECYCLING|TREATMENT|STORAGE|DISPOSAL, quantity_lb, facility_name}].
- `status` enum REPORTABLE|DRAFT|SUBMITTED.
- `submitted_date`, `confirmation_id` (CDX), `certifier`.
- `waste_management`: reduction/recycle totals (per Form R Part V).

**Deadline** — derived, never-stored inventory row over every clock.
- `deadline_id`, `category` enum SECTION302|SECTION304|SECTION103|TIER_II|TRI|RECORD_RETENTION, `subject_type`, `subject_id`, `obligation`, `regulation`, `basis_date`, `due_date`, `days_remaining`, `status`.

**ReferenceTable** — controlled code lists (EHS, CERCLA RQ, TRI, hazard classes, storage types, media, notice types, deadlines rules).

4. **Tools** (all camelCase params in operation; snake_case listed). 26 tools.

**Discovery**
- `get_facility_profile()` → FacilityProfile. (source: EPCRA facility data; RCRAInfo/e-Manifest profile convention.)
- `get_reference_data(table, query, limit)` → rows from a ReferenceTable. (source: 40 CFR lists.)
- `search_chemicals(query, cas_number, is_ehs, is_cercla, is_tri, limit)` → ChemicalReferences.
- `get_chemical(cas_number)` → one ChemicalReference.

**Inventory & planning**
- `list_facility_chemicals(status, planning_threshold_reached, tier2_reportable, limit)` → list envelope.
- `get_facility_chemical(cas_number)` → FacilityChemical with derived flags.
- `add_facility_chemical(cas_number, max_amount_lb, average_daily_amount_lb, days_on_site, storage_locations, added_date)` → FacilityChemical; auto-evaluates §302 threshold and Tier II reportability.
- `update_facility_chemical(cas_number, max_amount_lb, average_daily_amount_lb, days_on_site, storage_locations, remove)` → updated row; re-derives flags; may open §302 (60-day) deadline.
- `check_planning_threshold(cas_number)` → {planning_threshold_reached, notice_required, notice_due_date, tier2_reportable, tier2_reason}.
- `submit_302_notification(cas_number, emergency_coordinator, notice_date)` → records §302 SERC/LEPC notice + coordinator designation (40 CFR 355.30).

**Release & emergency notification**
- `record_release(cas_number, quantity_released_lb, media, date_time_of_release, date_time_of_discovery, is_federally_permitted, is_continuous_release, description)` → ReleaseEvent with computed assessment.
- `get_release(release_id)` → release aggregate incl. notifications.
- `list_releases(status, cas_number, from_date, to_date, limit)` → list.
- `assess_release_notification(release_id)` → recomputes RQ decision and the due dates for each required notice (immediate day-of-release; follow-up +30d) — verifies before sending.
- `notify_serc_lepcr_304(release_id, immediate_sent_date, immediate_method)` → records immediate §304 notice (40 CFR 355.40), advances to FOLLOWUP_PENDING.
- `notify_nrc_103(release_id, immediate_sent_date, immediate_method)` → records immediate §103 notice to NRC (40 CFR 302.6), advances to FOLLOWUP_PENDING.
- `submit_release_followup(release_id, notice_id, followup_sent_date, followup_document_id)` → files written follow-up within 30 days, closes the notification.

**Annual Tier II**
- `prepare_tier2(reporting_year)` → assembles TierIIReport from reportable facilities chemicals (snapshot), status PREPARED.
- `submit_tier2(report_id, submitted_date, submission_method, certifier)` → SUBMITTED with confirmation id; errors if after Mar 1.
- `list_tier2_reports(reporting_year, status)` → list.

**Annual TRI**
- `compute_tri_obligation(reporting_year)` → list of TRI-listed chemicals that are reportable (≥10 FTE, NAICS scope, activity thresholds, PBT lower thresholds) → creates REPORTABLE Form R rows.
- `prepare_form_r(reporting_year, cas_number)` → draft TriFormR with release quantities per media/off-site transfers derived from release events + annual usage basis.
- `submit_form_r(form_id, submitted_date, certifier)` → SUBMITTED with CDX confirmation; errors if after Jul 1.
- `list_tri_forms(reporting_year, status)` → list.

**Compliance**
- `list_deadlines(category, horizon_days, include_overdue, subject_id)` → Deadline inventory.
- `check_compliance(as_of)` → violations and warnings with regulatory citation (40 CFR 355.30, 355.40, 302.6, 370.30/370.10, 372.25/372.30), including record-retention duties (3 yr per 40 CFR 372.85/370.37/350).

Excluded/peripheral source operations (redundant or out of scope): §311 standalone MSDS/SDS e-submission (folded into Tier II), §313 supplier notification duties, trade-secret petitions, per-state additional chemicals, emissions-factor estimation methodology, TRI de minimis concentration math, continuous-release reporting exemption detail, §112(r)/RMP process-safety plan (separate program), and routine inspection/remediation workflows.

5. **State & Rules** —

**ReleaseEvent lifecycle**: DETECTED → assess → NO_NOTICE_REQUIRED (below RQ or federally permitted) **or** NOTICE_REQUIRED. While any notification is IMMEDIATE_DUE/FOLLOWUP_PENDING → OPEN; CLOSED once all notifications are FOLLOWUP_SUBMITTED (or none required).
**ReleaseNotification lifecycle**: IMMEDIATE_DUE → (notify) IMMEDIATE_SENT / FOLLOWUP_PENDING → (follow-up filed) CLOSED.
**TierIIReport**: PREPARED → SUBMITTED.
**TriFormR**: REPORTABLE → DRAFT → SUBMITTED.
**§302 planning (40 CFR 355.30)**: if an EHS max onsite ≥ its TPQ, initial SERC/LEPC notification due within **60 days** of first exceeding; requires a designated emergency coordinator. Re-check on every inventory change.
**§304/§103 release (40 CFR 355.40, 302.6)**: release of an EHS or CERCLA hazardous substance ≥ RQ, not federally permitted → immediate telephonic notice due **on the day of release** to SERC/LEPC (§304) and, for CERCLA hazardous substances, to NRC (§103); a **written follow-up due within 30 days** of the release. RQ exceeds toggles each notice individually.
**Tier II (§312, 40 CFR 370)**: reportable if an EHS is present at ≥ 500 lb (or its TPQ, whichever lower) OR any hazardous chemical with an SDS ≥ 10,000 lb at any time during the year. **Annual filing due March 1** for the prior calendar year.
**TRI §313 (40 CFR 372)**: reportable if facility has ≥10 full-time employees, NAICS 31–33, and the chemical is manufactured/processed ≥25,000 lb or otherwise used ≥10,000 lb in the year (standard), or **lower PBT thresholds** (e.g., lead 100 lb mfg/process; mercury 10 lb / very-low PBTs), with any non-exempt release/transfer. **Form R due July 1** for the prior year. Reportable when a chemical incurred releases/transfers or exceeds thresholds — desk decides per chemical.
**Record retention**: 3 years for Tier II, TRI and release-support records; surfaced as retained-obligation deadlines.

6. **Reference Data** (10–20 entries each).

**EHS list + TPQ** (40 CFR 355 App A) — Gasoline-irrelevant; choose manufacturing chemicals:
| CAS | Name | TPQ lb |
|7782-50-5|Chlorine|100|
|7664-41-7|Ammonia (anhydrous)|500|
|75-44-5|Phosgene|10|
|74-90-8|Hydrogen cyanide|100|
|7446-09-5|Sulfur dioxide|500|
|7783-06-4|Hydrogen sulfide|500|
|107-02-8|Acrolein|500|
|50-00-0|Formaldehyde|500|
|624-83-9|Methyl isocyanate|500|
|7719-12-2|Phosphorus trichloride|1000|
|75-21-8|Ethylene oxide|1000|
|107-13-1|Acrylonitrile|10000|
|75-56-9|Propylene oxide|10000|
|463-58-1|Carbonyl sulfide|100|

**CERCLA RQ table** (40 CFR 302.4):
| CAS | Name | RQ lb |
|71-43-2|Benzene|10|
|108-88-3|Toluene|1000|
|1330-20-7|Xylene (mixed)|100|
|67-56-1|Methanol|5000|
|7782-50-5|Chlorine|10|
|7664-41-7|Ammonia|100|
|50-00-0|Formaldehyde|1000|
|75-44-5|Phosgene|10|
|74-90-8|Hydrogen cyanide|10|
|7446-09-5|Sulfur dioxide|500|
|107-02-8|Acrolein|1|
|108-95-2|Phenol|1000|
|110-82-7|Cyclohexane|100|
|78-93-3|Methyl ethyl ketone|5000|
|118-74-1|Hexachlorobenzene|10|

**TRI chemical list + threshold type** (40 CFR 372.65):
| CAS | Name | Type | Mfg/Proc lb | Otherwise lb |
|71-43-2|Benzene|standard|25000|10000|
|108-88-3|Toluene|standard|25000|10000|
|1330-20-7|Xylene|standard|25000|10000|
|67-56-1|Methanol|standard|25000|10000|
|7664-41-7|Ammonia|standard|25000|10000|
|78-93-3|MEK|standard|25000|10000|
|108-95-2|Phenol|standard|25000|10000|
|7439-92-1|Lead|pbt_low|100|100|
|7439-97-6|Mercury|pbt_very_low|10|10|
|7440-02-0|Nickel|standard|25000|10000|
|7440-47-3|Chromium|standard|25000|10000|
|7440-66-6|Zinc|standard|25000|10000|
|91-20-3|Naphthalene|standard|25000|10000|
|100-42-5|Styrene|standard|25000|10000|

**Hazard classes**: FIRE, SUDDEN_RELEASE_PRESSURE, REACTIVE, SUDDEN_RELEASE, ACUTE_HEALTH, CHRONIC_HEALTH. **Storage**: ABOVE_GROUND_TANK, BELOW_GROUND_TANK, DRUM, CYLINDER, BAG, SILO, PROCESS_VESSEL, RAILCAR. **Media**: AIR_FUGITIVE, AIR_STACK, WATER, UNDERGROUND_INJECTION, LAND, OTHER. **Offsite transfer**: RECYCLING, TREATMENT, STORAGE, DISPOSAL. **Notice types**: SERc_LEPC_304, NRC_103.

7. **Response Examples** (EPA CDX / e-Manifest style camelCase JSON).

**get_facility_profile** success:
```
{
  "facilityId": "FAC-TX-004517",
  "facilityName": "Arroyo Industrial Coatings",
  "triFacilityId": "TX0000004517",
  "naics": 325510,
  "sic": 2851,
  "state": "TX",
  "county": "Harris",
  "epaRegion": 6,
  "fullTimeEmployees": 210,
  "sercName": "Texas Commission on Environmental Quality (SERC)",
  "lepcName": "Harris County LEPC",
  "fireDepartment": "Houston Fire Department",
  "nrcPhone": "1-800-424-8802",
  "today": "2026-03-10",
  "policyWindows": {
    "tier2Due": "*-03-01",
    "formRDue": "*-07-01",
    "section302NoticeDays": 60,
    "releaseFollowupDays": 30,
    "recordRetentionYears": 3
  }
}
```

**list_facility_chemicals** list envelope:
```
{
  "count": 7,
  "nextCursor": null,
  "facilityChemicals": [
    {
      "casNumber": "71-43-2",
      "chemicalName": "Benzene",
      "maxAmountLb": 18500,
      "averageDailyAmountLb": 6400,
      "daysOnSite": 280,
      "storageLocations": [{"storageType":"ABOVE_GROUND_TANK","pressure":"ambient","tempClass":"ambient"}],
      "planningThresholdReached": false,
      "planningNotificationDate": null,
      "tier2Reportable": true,
      "lastTier2Year": 2025,
      "status": "ACTIVE"
    }
  ]
}
```

**record_release** success (benzene 42 lb, RQ 10):
```
{
  "releaseId": "REL-2026-0014",
  "casNumber": "71-43-2",
  "chemicalName": "Benzene",
  "quantityReleasedLb": 42,
  "media": "AIR_FUGITIVE",
  "dateTimeOfRelease": "2026-03-04T09:15:00Z",
  "dateTimeOfDiscovery": "2026-03-04T09:22:00Z",
  "isFederallyPermitted": false,
  "isContinuousRelease": false,
  "assessment": {
    "rqLb": 10,
    "rqExceeded": true,
    "isEhs": false,
    "isCerclaHazardous": true,
    "noticesRequired": ["SERc_LEPC_304", "NRC_103"]
  },
  "status": "NOTICE_REQUIRED",
  "createdAt": "2026-03-04T09:22:00Z"
}
```

**assess_release_notification** (confirming due windows):
```
{
  "releaseId": "REL-2026-0014",
  "status": "NOTICE_REQUIRED",
  "notifications": [
    {
      "notificationId": "NTF-2026-0009",
      "noticeType": "SERc_LEPC_304",
      "recipient": "Harris County LEPC / TCEQ SERC",
      "immediateDueDate": "2026-03-04",
      "immediateSentDate": null,
      "followupDueDate": "2026-04-03",
      "status": "IMMEDIATE_DUE"
    },
    {
      "notificationId": "NTF-2026-0010",
      "noticeType": "NRC_103",
      "recipient": "National Response Center",
      "immediateDueDate": "2026-03-04",
      "immediateSentDate": null,
      "followupDueDate": "2026-04-03",
      "status": "IMMEDIATE_DUE"
    }
  ]
}
```

**submit_tier2** success:
```
{
  "reportId": "TIERII-2025-0007",
  "reportingYear": 2025,
  "dueDate": "2026-03-01",
  "chemicals": [{
    "casNumber": "71-43-2",
    "chemicalName": "Benzene",
    "maxAmountLb": 18500,
    "averageDailyAmountLb": 6400,
    "daysOnSite": 280,
    "storageLocations": [{"storageType":"ABOVE_GROUND_TANK","pressure":"ambient","tempClass":"ambient"}]
  }],
  "status": "SUBMITTED",
  "submittedDate": "2026-02-24",
  "confirmationId": "T2-003344",
  "certifier": "Jane Rivera, Authorized Facility Rep"
}
```

**submit_form_r** success:
```
{
  "formId": "TRI-2025-FR-0018",
  "reportingYear": 2025,
  "dueDate": "2026-07-01",
  "casNumber": "71-43-2",
  "chemicalName": "Benzene",
  "activity": "MANUFACTURE",
  "thresholdBasis": "25,000 lb manufacture/process",
  "releases": [
    {"media":"AIR_FUGITIVE","quantityLb":642},
    {"media":"AIR_STACK","quantityLb":1188},
    {"media":"WATER","quantityLb":35}
  ],
  "offsiteTransfers": [
    {"type":"RECYCLING","quantityLb":1120,"facilityName":"GreenCycle Solvent Recovery"}
  ],
  "status": "SUBMITTED",
  "submittedDate": "2026-06-18",
  "confirmationId": "CDX-77421100",
  "certifier": "Jane Rivera, Authorized Official"
}
```

**list_deadlines** fragment:
```
{
  "deadlines": [
    {
      "deadlineId": "DL-312-0007",
      "category": "TRI",
      "subjectId": "TRI-2025-FR-0018",
      "obligation": "File TRI Form R for Benzene (reporting year 2025)",
      "regulation": "40 CFR 372.30",
      "dueDate": "2026-07-01",
      "daysRemaining": 113,
      "status": "OPEN"
    },
    {
      "deadlineId": "DL-304-0014",
      "category": "SECTION304",
      "subjectId": "NTF-2026-0009",
      "obligation": "Written follow-up for §304 release notice",
      "regulation": "40 CFR 355.40(c)",
      "basisDate": "2026-03-04",
      "dueDate": "2026-04-03",
      "daysRemaining": 24,
      "status": "OPEN"
    }
  ]
}
```

**error envelope**:
```
{
  "status": 400,
  "requestId": "req_9f2c",
  "errors": [
    {
      "code": "BELOW_RQ_NO_NOTICE",
      "message": "No §304/§103 notice is required: the released quantity (4 lb) of Chlorine is below its Reportable Quantity (10 lb)."
    }
  ]
}
```