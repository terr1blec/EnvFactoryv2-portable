# Prior-Appropriation Water-Rights Administration Desk

## 1. Direction

A **prior-appropriation water-rights administration desk** for one state Division of Water Resources, modeled on the Colorado Division of Water Resources / Water Court system. It closes the gap that the resource domain holds only a mining-claims desk — the natural adjacent system is the priority-appropriation water-rights ledger, where operators perfect, surface, administer, and foreclose rights under statutory diligence, filing, and non-use clocks. (Sources relied on throughout: Colorado Revised Statutes Title 37, Water and Irrigation; Colorado Water Court Rules 1–11; Colorado Const. Art. XVI §§5–6; the DWR/CDSS HydroBase water-rights data conventions; and the doctrine of prior appropriation.)

## 2. Overview

The desk administers the complete lifecycle of a water right in a prior-appropriation state. An applicant files an **application** to appropriate water from a **water source**; the desk notices it for public comment, processes **statements of opposition**, and upon satisfaction issues a **conditional decree** carrying a preserved **priority date**. The conditional right is held open only so long as the owner demonstrates **due diligence** on the statutory interval; once the diversions are actually constructed and the water is applied to a beneficial use, the owner files **proof of completion** and the right is perfected into an **absolute decree**. The desk then administers annual **water-use reports**, **change petitions** that convert an existing right, and **abandonment/forfeiture proceedings** for prolonged non-use. Every dated obligation — diligence due dates, report deadlines, completion deadlines, and abandonment triggers — is a derived deadline computed on demand against `DivisionProfile.today`.

## 3. Entities

**DivisionProfile** — Singleton identity and clock of the desk. Fields: `division_profile_id` (str, PK), `division_number` (str), `division_name` (str), `division_engineer` (str), `state_code` (str), `max_cfs_preference` (float), `today` (date, baseline for all derivations), `policy_windows` (map, the statutory intervals: diligence_interval_years, notice_period_days, completion_grace_years, nonuse_forfeiture_years, report_due_day_mm_dd).

**WaterSource** — The stream, reach, or aquifer unit a right is drawn from (e.g., the South Platte). Fields: `water_source_id` (str), `name` (str), `river_basin` (str), `water_district_code` (str), `source_type` (enum: stream, reservoir, underground, lake, spring), `admin_unit` (str), `is_fully_appropriated` (bool).

**RightHolder** — A party who may own a water right: the applicant, an intervening owner, or a transferee. Fields: `right_holder_id` (str), `legal_name` (str), `holder_type` (enum: individual, entity, municipality, ditch_company, irrigation_district, state, federal), `address` (str), `contact_email` (str), `is_applicant` (bool), `active` (bool).

**WaterRightApplication** — Root state machine for a new appropriation. Fields: `application_id` (str), `right_holder_id` (str), `water_source_id` (str), `case_number` (str, e.g. `16CW3077`), `water_division` (str), `application_date` (date), `priority_date` (date, preserved when the right is perfected), `requested_amount_cfs` (float), `requested_amount_af` (float, acre-feet), `use_type` (enum), `purpose_of_use` (str), `points_of_diversion` (list of PointOfDiversion), `places_of_use` (list), `status` (enum: draft, filed, noticed, opposition, under_review, recommend_issuance, denied, dismissed, withdrawn), `statement_of_opposition_ids` (list), `diligence_interval_years` (int), `created_at` (datetime), `updated_at` (datetime).

**PointOfDiversion** — Where and by what structure the water is diverted. Fields: `point_id` (str), `application_id` (str), `structure_type` (enum: headgate, well, pump, reservoir, ditch_screen, tunnel), `stream_mile` (float), `latitude` (float), `longitude` (float), `structures_geographic_name` (str), `well_permit_number` (str, for wells).

**Opposition** — A third party's statement of opposition to an application. Fields: `opposition_id` (str), `application_id` (str), `opponent_id` (str, RightHolder), `filed_date` (date), `grounds` (str), `status` (enum: pending, resolved), `resolution_note` (str), `resolved_date` (date).

**WaterRight** — Aggregated decree record; enters as a conditional decree and is perfected to absolute. Fields: `decree_id` (str), `application_id` (str), `right_holder_id` (str), `water_source_id` (str), `case_number` (str), `amount_cfs` (float), `amount_af` (float), `use_type` (enum), `decree_date` (date), `priority_date` (date), `right_type` (enum: conditional, absolute, changed, abandoned, dismissed), `diligence_due_date` (date), `diligence_last_filed` (date), `completion_deadline` (date), `points_of_diversion` (list), `place_of_use` (str), `status` (enum), `is_ongoing` (bool), `abandonment_proceeding_id` (str), `created_at` and `updated_at` (datetime).

**DiligenceReport** — Evidence that a conditional right remains viable. Fields: `diligence_id` (str), `decree_id` (str), `filed_date` (date), `period_ending` (date), `substantial_progress` (bool), `progress_toward_construction` (str), `documents` (list), `status` (enum: submitted, accepted, found_insufficient), `ruling_date` (date), `next_diligence_due` (date).

**ProofOfCompletion** — Filing that converts a conditional right to absolute. Fields: `completion_id` (str), `decree_id` (str), `filed_date` (date), `construction_completed_date` (date), `water_first_applied_date` (date), `evidence` (str), `status` (enum: submitted, verified, rejected), `ruling_date` (date), `absolute_decree_date` (date).

**WaterUseReport** — Annual reported diversion/use of an absolute right. Fields: `report_id` (str), `decree_id` (str), `report_year` (int), `diversion_amount_af` (float), `consumptive_use_amount_af` (float), `use_type` (enum), `diversion_days` (int), `due_date` (date), `status` (enum: due, filed, late, waived), `filed_date` (date).

**ChangePetition** — A change of place, type, or point of diversion of an existing right, preserving priority. Fields: `petition_id` (str), `decree_id` (str), `case_number` (str), `petition_type` (enum: change_of_place, change_of_use, change_of_point, exchange, augmentation), `old_diversion_point_id` (str), `new_diversion_point_id` (str), `old_use_type` (enum), `new_use_type` (enum), `old_place_of_use` (str), `new_place_of_use` (str), `filed_date` (date), `status` (enum: filed, noticed, hearing, decreed, denied), `decree_amended_date` (date), `priority_preserved` (bool).

**AbandonmentProceeding** — Determination that a right is abandoned/forfeited for non-use. Fields: `proceeding_id` (str), `decree_id` (str), `basis_date` (date, last date of beneficial use), `non_use_years_trigger` (int), `proceeding_date` (date), `evidence` (str), `status` (enum: opened, under_review, ruling_issued), `ruling` (enum: abandoned, forfeited, not_abandoned), `effective_date` (date), `reinstatement_note` (str).

**Deadline** — Derived dated-obligation row, never stored, computed against `DivisionProfile.today`. Fields: `deadline_id` (str), `category` (enum: diligence, completion, report, notice_response, nonuse_forfeiture), `subject_type` (str: application, decree, petition, report), `subject_id` (str), `obligation` (str), `basis_date` (date), `due_date` (date), `days_remaining` (int), `status` (enum: open, due_soon, overdue, met), `consequence` (str), `statute` (str).

## 4. Tools

1. **get_division_profile** (core discovery) — Returns `DivisionProfile` with `today` and `policy_windows` used by every derived deadline. No parameters. Errors: none.

2. **get_reference_data** (discovery) — Looks up valid enums/codes: `use_types`, `structure_types`, `water_districts`, `right_types`, `petition_types`, `statuses`, `deadline_categories`. Parameters: `table` (str), `limit` (int). Errors: `INVALID_TABLE`.

3. **search_water_sources** (discovery) — Finds `water_source_id`. Parameters: `name_query` (str), `river_basin` (str), `water_district` (str), `limit` (int). Returns matching sources. Errors: none.

4. **get_water_source** (validation) — Read one source. Parameters: `water_source_id`. Errors: `NOT_FOUND`.

5. **list_right_holders** (discovery) — Parameters: `holder_type`, `name_query`, `limit`. Errors: none.

6. **get_right_holder** — Parameters: `right_holder_id`. Errors: `NOT_FOUND`.

7. **create_right_holder** — Onboard an applicant/intervenor. Parameters: `legal_name`, `holder_type`, `address`, `contact_email`, `is_applicant`. Errors: `VALIDATION`.

8. **file_water_right_application** (core create) — Opens an application with a preserved priority date equal to the filing date. Parameters: `right_holder_id`, `water_source_id`, `requested_amount_cfs`, `requested_amount_af`, `use_type`, `purpose_of_use`, `application_date`. Returns the `application_id`, `case_number`, and `priority_date`. Errors: `SOURCE_FULLY_APPROPRIATED`, `VALIDATION`.

9. **get_application** — Parameters: `application_id`. Errors: `NOT_FOUND`.

10. **list_applications** — Parameters: `status`, `water_district`, `use_type`, `due_before`, `limit`. Errors: none.

11. **set_application_details** — Writes points of diversion and places of use. Parameters: `application_id`, `points_of_diversion` (list), `places_of_use` (list). Errors: `VALIDATION`.

12. **publish_application_notice** — Notices the application for public comment, opening the notice window. Parameters: `application_id`, `notice_period_days`. Returns a deadline row for the notice response. Errors: `NOT_FILED` (must be status filed).

13. **record_opposition** — Log a third-party statement of opposition. Parameters: `application_id`, `opponent_id`, `grounds`, `filed_date`. Errors: `NOT_IN_NOTICE`.

14. **resolve_opposition** — Settle/deny an opposition, advancing the application. Parameters: `application_id`, `opposition_id`, `resolution_note`, `outcome`. Errors: `NOT_PENDING`.

15. **issue_conditional_decree** (core advance) — Perfects a priority date and creates the `WaterRight` in `conditional` state, setting the first diligence due date = decree_date + diligence_interval_years. Parameters: `application_id`, `decree_date`, `diligence_interval_years`. Returns the `decree_id` and the computed `diligence_due_date`. Errors: `NOT_READY`.

16. **record_diligence_report** (core maintenance) — Files a diligence showing; on acceptance, rolls forward `diligence_due_date`. Parameters: `decree_id`, `filed_date`, `substantial_progress`, `progress_toward_construction`. Errors: `CONDITIONAL_REQUIRED`, `LATE_BEYOND_TERM` (if past the statutory lapse).

17. **get_diligence_status** — Parameters: `decree_id`. Errors: `NOT_FOUND`.

18. **file_proof_of_completion** — Files evidence of completion and application to beneficial use. Parameters: `decree_id`, `filed_date`, `construction_completed_date`, `water_first_applied_date`, `evidence`. Errors: `CONDITIONAL_REQUIRED`.

19. **issue_absolute_decree** — Verifies completion and converts conditional → absolute, clearing the diligence clock. Parameters: `decree_id`, `decree_date`. Errors: `COMPLETION_NOT_VERIFIED`.

20. **record_water_use_report** — Files an annual diversion/use report. Parameters: `decree_id`, `report_year`, `diversion_amount_af`, `consumptive_use_amount_af`, `use_type`, `filed_date`. Errors: `ABSOLUTE_REQUIRED`, `VALIDATION`.

21. **list_water_use_reports** — Parameters: `decree_id`, `report_year`, `limit`. Errors: none.

22. **file_change_petition** — Opens a change/conversion petition. Parameters: `decree_id`, `petition_type`, `old_diversion_point_id`, `new_diversion_point_id`, `old_use_type`, `new_use_type`, `old_place_of_use`, `new_place_of_use`, `filed_date`. Maintains the existing priority. Errors: `CONDITIONAL_DILIGENCE_PENDING` (a conditional right in default cannot be changed).

23. **record_change_adjudication** — Enters the change decree, amending the right while preserving priority. Parameters: `petition_id`, `outcome` (decreed/denied), `decree_amended_date`. Errors: `NOT_FILED`.

24. **commence_abandonment_proceeding** (core recovery) — Opens a non-use proceeding against an absolute right with no reported use for the statutory non-use window. Parameters: `decree_id`, `proceeding_date`, `evidence`. Returns the proceeding id and ruling due date. Errors: `NOT_ABSOLUTE`, `USE_RECENT` (use reported within window).

25. **record_abandonment_ruling** — Records the ruling; on abandonment/forfeiture, closes the right. Parameters: `proceeding_id`, `ruling`, `effective_date`, `reinstatement_note`. Errors: `NOT_OPEN`.

26. **list_deadlines** — The derived obligation inventory. Parameters: `category`, `subject_id`, `horizon_days`, `include_overdue`. Errors: none.

27. **check_compliance** — Audit sweep returning violations/warnings with citations and remedies. Parameters: `as_of_date`, `subject_id`. Errors: none.

Deliberately excluded as redundant/peripheral: geospatial/map-service endpoints, water-court document-filing wireframes, adjudication-trial transcripts, and read-only public-records getter matrixes (e.g., separate list/get per entity when a list/get pair already covers the record).

## 5. State & Rules

**Application lifecycle:** `draft → filed → noticed → (opposition) → under_review → recommend_issuance → (denied | dismissed | withdrawn)`; a reasoned recommendation leads to `issue_conditional_decree`. The priority date is fixed at filing and is never re-set by later steps (CRS §37-92-103).

**Conditional → absolute:** A conditional right must show due diligence on a statutory interval (in the modeled state, every **6 years** from the decree date; CRS §37-92-301(4)). A failure to file diligence by the deadline risks lapse/dismissal of the priority. Persisting diligence rolls the next due date forward by the interval. Filing proof of completion and having it verified converts the right to absolute and ends the diligence obligation.

**Completion deadline:** An absolute right arises after construction and application of water to a beneficial use (Colorado Const. Art. XVI §5); the completion grace window derives from the diligence ladder and appears as a completion deadline row.

**Water-use reporting:** An absolute right files an annual diversion/use report by the statutory due day (modeled: March 1 following the report year, matching established water-use reporting conventions). Late or missed reports feed non-use evidence.

**Change petitions:** A change of place/use/point preserves the original priority date provided the parent right is in good standing (conditional rights must be current on diligence, CRS §37-92-302); approval amends and re-types the right as `changed`.

**Abandonment/forfeiture:** Continuous non-use for the statutory period (modeled: non-use over the forfeiture window plus lack of intent to use, adjudicated in the proceeding) surrenders the priority. The proceeding carries its own ruling-due clock.

**Cross-entity rules:** A water source flagged `is_fully_appropriated` rejects new applications unless the filing demonstrates a senior augmentation. Deadlines and compliance are always derived on demand against `DivisionProfile.today`; `list_deadlines` and `check_compliance` never store obligation state.

## 6. Reference Data

**use_types:** irrigation, municipal, industrial, domestic, stock_watering, commercial, power_generation, recreation, environmental_flow, augmentation, exchange, reservoir_storage.

**structure_types:** headgate, well, pump, reservoir, ditch_screen, tunnel, direct_diversion.

**water_districts:** 1 (Cache la Poudre), 2 (South Platte), 3, 4, 5 (Arkansas), 6, 7, 8 (Rio Grande Conejos), 9 (Colorado above Grand), 10 (Grand), 11 (Colorado above Gunnison), 12 (Gunnison), 13 (Colorado above San Juan), 14 (San Juan Animas), 15 (La Plata), 16 (Dolores), 17 (San Miguel), 18 (Little Snake), 19 (White), 20 (Yampa), 21 (North Platte) — representative entries.

**right_types:** conditional, absolute, changed, abandoned, dismissed.

**petition_types:** change_of_place, change_of_use, change_of_point, exchange, augmentation.

**deadline_categories:** diligence, completion, report, notice_response, nonuse_forfeiture.

**application_statuses:** draft, filed, noticed, under_opposition, under_review, recommend_issuance, denied, dismissed, withdrawn.

**proceeding_rulings:** abandoned, forfeited, not_abandoned.

## 7. Response Examples

Success body (get_water_right / a decree):
```json
{
  "decree_id": "DR-2019-00331",
  "case_number": "19CW0502",
  "right_holder_id": "RH-0441",
  "water_source_id": "WS-AR2",
  "amount_cfs": 12.5,
  "amount_af": 880.0,
  "use_type": "irrigation",
  "decree_date": "2019-06-14",
  "priority_date": "2018-03-22",
  "right_type": "conditional",
  "status": "active",
  "is_ongoing": true,
  "diligence_last_filed": "2023-04-02",
  "diligence_due_date": "2025-06-14",
  "completion_deadline": "2027-03-22",
  "points_of_diversion": [
    {"point_id": "POD-771", "structure_type": "headgate", "stream_mile": 3.2}
  ],
  "place_of_use": "NW quarter, Sec 12, T6N R68W",
  "created_at": "2019-06-14T10:00:00Z",
  "updated_at": "2023-04-02T11:15:00Z"
}
```

List envelope (list_deadlines):
```json
{
  "data": [
    {"deadline_id": "DL-901", "category": "diligence", "subject_id": "DR-2019-00331",
     "obligation": "File due-diligence showing by 6-year interval",
     "basis_date": "2019-06-14", "due_date": "2025-06-14",
     "days_remaining": 41, "status": "due_soon", "statute": "CRS 37-92-301(4)"},
    {"deadline_id": "DL-902", "category": "report", "subject_id": "DR-2015-00110",
     "obligation": "File annual water-use report",
     "basis_date": "2024-12-31", "due_date": "2025-03-01",
     "days_remaining": -4, "status": "overdue", "statute": "DWR reporting rule"}
  ],
  "next_cursor": null,
  "total": 2
}
```

Error envelope:
```json
{
  "error": {
    "code": "SOURCE_FULLY_APPROPRIATED",
    "message": "Water source WS-PLT4 is fully appropriated; new applications require a senior augmentation plan.",
    "details": {
      "water_source_id": "WS-PLT4",
      "is_fully_appropriated": true,
      "remedy": "file_water_right_application with an augmentation source"
    }
  }
}
```

Mutation body (issue_conditional_decree):
```json
{
  "application_id": "APP-2020-0188",
  "decree_id": "DR-2020-00990",
  "case_number": "20CW1124",
  "priority_date": "2020-02-10",
  "right_type": "conditional",
  "diligence_due_date": "2026-02-10",
  "completion_deadline": "2028-02-10",
  "status": "active"
}
```
(All response bodies and field conventions follow the DWR/CDSS HydroBase modelling and Water Court case-record conventions cited above.)