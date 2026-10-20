# AirworthinessMaintenanceControlDesk — Research Report & Build Specification

## 1. Direction

**AirworthinessMaintenanceControlDesk** — the maintenance-control desk of one FAA Part 135 air carrier that also holds a Part 145 repair-station certificate, owning the fleet's airworthiness records ledger (inspection intervals, airworthiness-directive compliance, life-limited components, MEL deferrals, work orders, returned-to-service aircraft).

**Gap filled:** the catalogue has cargo *forwarding* (AirCargoForwardingDesk, OceanCargoFreightForwardingDesk) and rail/air *passenger ticketing*, but nothing that owns the **maintenance and airworthiness compliance ledger of physical aircraft** — a resource whose every dated obligation is an hours/cycles/calendar interval derived from utilization, gated by 14 CFR Parts 39/43/65/91/135/145, and wholly absent from the 100+ existing environments. It is the counterpart an air-cargo and airline environment naturally implies (who keeps the aeroplane legal to fly).

## 2. Overview

The desk is the maintenance control / quality-control function of *Cactus Sky Aviation, LLC* (Part 135 certificate holder and Part 145 repair station, base KSDL). It owns: the **fleet** of aircraft with running total times and cycles, the **utilization ledger** that advances those times, **inspection program items** and their per-aircraft due states, the **airworthiness-directive ledger** per aircraft, **squawks (discrepancies)** and their **MEL deferrals**, **work orders** with signed tasks, **installed components/parts** with life-limited and shelf-life tracking, **maintenance records** written to §43.9/§43.11 conventions, **tooling** calibration, and **authorized personnel** with their certificate/IA data.

Everything is self-contained: FAA FSDO correspondence, customer operators, and parts vendors arrive as in-state records; the single simulated clock (`desk_profile.today`) plus each aircraft's hours/cycles drives every derived `deadline` row. A core loop is: post utilization → a due item flips `overdue` → the aircraft becomes not airworthy → open a work order → accomplish tasks/sign for them → return to service with a §43.9 record → dispatch is legal again.

Authoritative sources relied on (no web access; cited inline): **14 CFR Parts 1, 39, 43, 65, 91, 121, 135, 145**; FAA Order 8900.1 Vol. 4 Ch. 4 and **MMEL Policy Letter 25** (MEL categories/intervals); **FAA Order 8130.21** (Authorized Release Certificate, FAA Form 8130-3); **AC 20-62E** (eligibility/identification of replacement parts); **AC 43-9D / AC 43.11** style maintenance-record conventions; **AC 120-16H** (air carrier maintenance programs) and **AC 135-10B** (approved aircraft inspection programs); **AC 145-9A** (repair station/quality-control manuals); the FAA **Airworthiness Directive database / Dynamic Regulatory System** (AD numbering `YYYY-GG-NN`, docket numbers, "within X hours time-in-service after the effective date" compliance language); **ATA iSpec 2200 / ATA 100** chapter numbering; and commercial M&E conventions from **CAMP Systems, TRAX eMRO, Veryon (ex-Flightdocs), Ramco Aviation** (tail number, tach, TSN/TSO/CSN/CSO, squawk, work order, 8130-3 tag, logbook entry, AD compliance status).

## 3. Entities

**DeskProfile** (singleton) — identity + clock + policy windows.
`desk_id` (str), `certificate_holder_name` (str; "Cactus Sky Aviation, LLC"), `part_135_certificate_number` (str; seeded, FAA air-carrier certificate convention "CS9A123M"), `part_145_certificate_number` (str; seeded, "XRXR418Y"), `repair_station_ratings` (list[str]; from §145.59: airframe, powerplant, propeller, radio, instrument, accessory, limited), `quality_control_manual_revision` (str; "QCM Rev 14", §145.211), `primary_fsdo` (str; "Scottsdale FSDO"), `operating_base` (str ICAO/IATA; "KSDL"), `time_zone` (str; "America/Phoenix"), `today` (date, ISO; the simulated clock — default "2026-03-09"), `due_soon_policy` ({hours_pct:10, cycles_pct:10, calendar_days:30}), `inspection_overrun_tolerance_hours` (int; 10, §91.409(b)), `record_retention_years` (int; 2, §145.219), `ad_status_transfer_required` (bool; true, §91.417(b)(2)).

**ReferenceTable** — `table`, `code`, `description`, `attributes` (dict). Every mutation validates against it (§4).

**Customer** — owner/operator whose aircraft the station maintains.
`customer_id` ("cust_00101"), `name`, `account_type` (enum: part_135_carrier | part_91_owner | flight_school | public_agency | part_137_operator), `certificate_number` (str|nil), `base_airport`, `contact_name`, `contact_phone`, `contact_email`, `billing_terms` (str), `status` (active|inactive), `notes`.

**Aircraft** — root aggregate; every obligation hangs off it.
`aircraft_id` ("acft_208B0723"), `tail_number` (str, regex `^N[0-9]{1,5}[A-Z]{0,2}$`; "N735TR"), `make`, `model`, `series`, `serial_number`, `year_manufactured`, `category` (airplane|rotorcraft), `engine_make`, `engine_model`, `engine_count`, `mtow_lbs`, `customer_id`, `inspection_program_type` (aaip | progressive | manufacturer_chapter5; §135.419 / §91.409(d)–(f)), `inspection_program_code` ("CAMP-208B"), `maintenance_program_revision`, `status` (in_service | in_maintenance | aog | out_of_service), `base_airport`, `total_hours` (dec 1dp), `total_cycles` (int landings), `tach_hours`, `hobbs_hours`, `last_flight_date`, `airworthy` (derived bool), `open_discrepancy_count` (derived), `open_mel_count` (derived), `created_at`, `updated_at`.

**FlightSegment** (utilization ledger) — the only thing that advances the hours/cycles clock.
`segment_id`, `aircraft_id`, `flight_date`, `departure_airport`, `arrival_airport`, `hours_flown` (>0, 1dp), `cycles` (≥0 int), `tach_start`, `tach_end`, `recorded_by_person_id`, `recorded_at`.

**InspectionProgramItem** (per program, reference-grade) — `item_id`, `program_code`, `ata_chapter`, `task_code` ("05-10-00"), `title`, `interval_hours` (int|nil), `interval_cycles` (int|nil), `interval_months` (int|nil), `initial_due_hours`, `tolerance_hours` (int; default 0 for mandatory ALS items), `mandatory` (bool; true for airworthiness-limitation items, §§23.1529/25.1529), `reference` (e.g. "ICA Ch. 05-10-00").

**AircraftMaintenanceItem** — per-aircraft state of one program item.
`status_id`, `aircraft_id`, `item_id`, `last_accomplished_date`, `last_accomplished_hours`, `last_accomplished_cycles`, `next_due_hours` (derived), `next_due_cycles` (derived), `next_due_date` (derived), `work_order_id`, `status` (compliant|due_soon|overdue).

**AirworthinessDirective** (seeded catalog, FAA AD format) — `ad_id`, `ad_number` ("2023-14-05", `YYYY-GG-NN`), `federal_register_docket` ("FAA-2023-0417"), `effective_date`, `category` (airframe|powerplant|propeller|appliance|avionics), `subject`, `make`, `model`, `applicability` (text incl. serial ranges), `compliance_type` (one_time|repetitive), `interval_hours`, `interval_cycles`, `interval_months`, `initial_compliance` (phrase, e.g. "within 100 hours TIS after the effective date"), `required_action`, `referenced_document` (SB/ICA), `supersedes`, `superseded_by`, `emergency` (bool).

**AdCompliance** (per aircraft × AD) — `compliance_id`, `aircraft_id`, `ad_id`, `applicability` (applicable|not_applicable|undetermined), `status` (not_complied|complied|overdue|not_applicable), `method_of_compliance`, `last_complied_date`, `last_complied_hours`, `last_complied_cycles`, `next_due_date`, `next_due_hours`, `next_due_cycles` (all derived for repetitive ADs), `terminating` (bool; one-time + complied ⇒ no further due), `approved_by_person_id`, `work_order_id`, `record_reference`, `notes`.

**Discrepancy** (squawk) — `discrepancy_id`, `aircraft_id`, `reported_date`, `reported_by_person_id` (nullable), `reported_by_role` (flight_crew|mechanic|inspection), `reported_aircraft_hours`, `reported_aircraft_cycles`, `ata_chapter` (ATA 100 code), `description`, `severity` (minor|major|grounding), `status` (open|deferred|corrected|closed), `mel_deferral_id`, `correction_work_order_id`, `corrected_date`, `correction_description`, `closed_by_person_id`.

**MelDeferral** — `deferral_id`, `discrepancy_id`, `aircraft_id`, `mel_reference` ("MMEL 32-40-01 / operator MEL item 32-40-01"), `mel_item_code`, `mel_category` (A|B|C|D), `interval_specified_days` (required for A), `deferred_date`, `due_date` (derived), `days_remaining` (derived), `operational_restrictions` (list[str]), `placard_required` (bool), `authorized_by_person_id`, `status` (open|closed|expired), `closed_date`, `closed_by_person_id`, `work_order_id`.

**WorkOrder** — `work_order_id` ("WO-2026-00418"), `customer_id`, `aircraft_id`, `work_order_type` (scheduled_inspection|unscheduled_repair|aog|ad_compliance|modification|component_change), `opened_date`, `opened_by_person_id`, `promised_date`, `status` (open|in_progress|awaiting_parts|awaiting_inspection|closed|cancelled), `description`, `aircraft_hours_at_open`, `aircraft_cycles_at_open`, `discrepancy_ids`, `labor_hours_total`, `parts_cost_usd`, `labor_cost_usd`, `rts_record_id`, `closed_date`, `closed_by_person_id`.

**WorkOrderTask** — `task_id`, `work_order_id`, `sequence` (int), `task_type` (inspection|ad_compliance|repair|replacement|functional_check|service), `description`, `ata_chapter`, `source_item_id`, `source_ad_id`, `required` (bool), `status` (open|accomplished|deferred|not_applicable), `performed_by_person_id`, `performed_date`, `aircraft_hours_at_accomplishment`, `aircraft_cycles_at_accomplishment`, `labor_hours`, `certificate_number`, `certificate_kind` (mechanic|repairman|inspection_authorization), `skill_scope` (airframe|powerplant|avionics|propeller), `parts_used` (list[{part_id, quantity}]), `findings`.

**MaintenanceRecord** — §43.9(a)(1)–(4) content plus §43.11 inspection-record content.
`record_id`, `aircraft_id`, `component_id` (nil for airframe-level), `work_order_id`, `task_id`, `record_type` (maintenance|inspection|return_to_service|major_repair_alteration|component_installation|component_removal), `description_of_work`, `completion_date`, `aircraft_total_hours`, `aircraft_total_cycles`, `performed_by_person_id`, `approved_by_person_id`, `name_of_person`, `certificate_number`, `kind_of_certificate`, `inspection_scope` (for inspection records), `inspection_items_checked` (list[str]), `rts_statement` (the §43.9(a)(4)/§43.11(a)(6) certification text), `form_337_required` (bool), `form_337_reference`, `logbook` (airframe|engine_1|propeller_1|component), `regulatory_citations` (list[str]), `created_at`.

**Part** (stock) — `part_id`, `part_number`, `serial_number` (nil for bulk), `description`, `manufacturer`, `ata_chapter`, `part_category` (life_limited|shelf_life_limited|standard|expendable), `condition` (new|serviceable|overhauled|repaired|as_removed|unserviceable|scrap), `quantity` (int ≥0), `unit_of_measure` ("EA"), `bin_location`, `certification_type` (FAA 8130-3 | EASA Form 1 | dual release 8130-3/EASA Form 1 | TSO marking | PMA | owner_produced; AC 20-62E), `release_document_number` (Form 8130-3 block 3 tracking number, Order 8130.21), `approving_repair_station`, `status_work` (NEW|OVERHAULED|REPAIRED|MODIFIED|INSPECTED; block 11), `manufacture_date`, `cure_date`, `shelf_life_months`, `expiration_date` (derived), `life_limit_hours`, `life_limit_cycles`, `hours_since_new`, `cycles_since_new`, `hours_since_overhaul`, `cycles_since_overhaul`, `received_date`, `received_by_person_id`, `airworthiness_tag_verified` (bool), `quarantined` (bool), `quarantine_reason`, `notes`.

**Component** (installation history) — `component_id`, `aircraft_id`, `part_id`, `part_number`, `serial_number`, `description`, `ata_chapter`, `position` (nose|left|right|#1|#2|tail|main_rotor|avionics_rack_1…), `installation_date`, `installation_aircraft_hours`, `installation_aircraft_cycles`, `installed_by_work_order_id`, `installed_by_person_id`, `current_hours_since_new`, `current_cycles_since_new`, `current_hours_since_overhaul`, `current_cycles_since_overhaul`, `life_limit_hours`, `life_limit_cycles`, `remaining_hours`, `remaining_cycles`, `percent_life_remaining`, `status` (installed|removed), `removal_date`, `removal_reason`, `removal_work_order_id`, `maintenance_record_id`.

**ToolEquipment** — `equipment_id`, `description`, `manufacturer`, `model`, `serial_number`, `calibration_required` (bool), `calibration_interval_months` (int; default 12 per QCM/§145.109(c)), `last_calibration_date`, `next_calibration_due` (derived), `calibration_provider`, `certificate_reference`, `tolerance`, `status` (serviceable|out_of_calibration|in_repair), `location`.

**AuthorizedPersonnel** — `person_id`, `full_name`, `employee_number`, `role` (director_of_maintenance|chief_inspector|mechanic|repairman|avionics_technician|quality_control), `certificate_type` (mechanic|repairman|none), `certificate_number`, `ratings` (list[airframe|powerplant]), `inspection_authorization` (bool), `ia_expiration_date` (date; next 31 March, §65.91(c)), `part_145_authorized_rts` (bool; §145.157), `rts_scope` (list[str]), `status` (active|inactive), `hire_date`.

**Deadline** (derived, never stored) — `deadline_id`, `category` (inspection|airworthiness_directive|mel_deferral|life_limited_component|shelf_life_part|equipment_calibration|personnel_authorization), `subject_type` (aircraft|part|component|equipment|person), `subject_id`, `obligation`, `regulation`, `basis_date`, `basis_hours`, `due_date`, `due_hours`, `due_cycles`, `remaining_days`, `remaining_hours`, `remaining_cycles`, `status` (compliant|due_soon|due|overdue|expired), `blocking_dispatch` (bool), `consequence`.

## 4. Tools (29)

1. **get_desk_profile** — no params. Returns DeskProfile: certificate numbers, ratings, FSDO, `today`, due-soon policy, overrun tolerance, retention. *Errors:* none.
2. **get_reference_data** — `table` (str|nil), `query` (str|nil), `limit` (int, 50). Serves §6 tables. *Errors:* `unknown_reference_table`.
3. **list_aircraft** — `status`, `customer_id`, `model`, `due_within_days` (int), `limit` (50), `offset` (0). Discovery of tail numbers; each row carries `airworthy`, open counts, and nearest due item. 
4. **get_aircraft** — `aircraft_id`. Full record incl. totals, program, MELs, discrepancies, components, nearest due items.
5. **update_aircraft_status** — `aircraft_id`, `status`, `reason` (str), `effective_date` (default today). Moves to `in_maintenance`/`aog`/`out_of_service`; **refuses `in_service`** (`use return_to_service`) — states not airworthy cannot be dispatched. *Errors:* `invalid_status_transition`, `aircraft_has_open_maintenance`.
6. **record_aircraft_time** — `aircraft_id`, `flight_date`, `hours_flown`, `cycles` (default 1), `tach_end` (nil), `departure_airport`, `arrival_airport`. Appends FlightSegment, rolls `total_hours`/`total_cycles`/`tach_hours`, recomputes every hours/cycles due value, returns newly overdue items. *Errors:* `hours_non_positive`, `flight_date_in_future`, `aircraft_out_of_service`.
7. **list_airworthiness_directives** — `aircraft_id` (nil), `ad_number`, `model`, `category`, `ata_chapter`, `status` (not_complied|complied|overdue|not_applicable), `limit`, `offset`. Returns the AD catalog joined to per-aircraft compliance; yields `ad_id`/`compliance_id`.
8. **record_ad_compliance** — `compliance_id`|(`aircraft_id`+`ad_id`), `status` (complied|not_applicable), `method_of_compliance`, `complied_date` (default today), `aircraft_hours` (default current), `aircraft_cycles` (default current), `work_order_id`, `approved_by_person_id`, `record_reference`. For repetitive ADs derives `next_due_hours/cycles/date` from the AD interval; one-time ADs become `terminating`. `not_applicable` requires `notes`. *Errors:* `ad_not_applicable_to_aircraft`, `signer_not_authorized`, `complied_date_before_effective_date`, `work_order_not_found`.
9. **get_airworthiness_status** — `aircraft_id`, `horizon_days` (90). The dispatch gate read-back: `airworthy` bool + `blockers[]` (overdue AD, overdue inspection, expired MEL, component at/over life limit, open grounding discrepancy, aircraft not in a maintenance status) with regulation citations, plus `due_items[]`, `mel_deferrals[]`, `life_limited_components[]`. 
10. **report_discrepancy** — `aircraft_id`, `description`, `ata_chapter`, `severity`, `reported_date` (default today), `reported_by_person_id`, `reported_by_role`. Creates an open squawk; a `grounding` severity flips an in-service aircraft to `aog`. *Errors:* `invalid_ata_chapter`, `aircraft_not_found`.
11. **list_discrepancies** — `aircraft_id`, `status`, `severity`, `ata_chapter`, `reported_from`/`reported_to`, `limit`, `offset`.
12. **defer_discrepancy** — `discrepancy_id`, `mel_item_code`, `authorized_by_person_id`, `operational_restrictions` (list), `interval_specified_days` (required for category A), `deferred_date` (default today). Validates the MEL item exists for the model, `severity != grounding`, and the delegating person is authorized; computes `due_date` = deferred date + category interval **excluding the day of discovery** (MMEL PL-25: A = as specified, B = 3, C = 10, D = 120 consecutive calendar days). *Errors:* `mel_item_not_authorized_for_model`, `grounding_discrepancy_cannot_be_deferred`, `mel_category_a_requires_interval`, `authorizer_not_current`.
13. **correct_discrepancy** — `discrepancy_id`, `work_order_id`, `correction_description`, `corrected_date` (default today), `performed_by_person_id`. Closes any linked MEL deferral (status `closed`) and marks the squawk corrected (→ `closed` at return to service). *Errors:* `work_order_not_found`, `deferral_expired_requires_inspection`.
14. **open_work_order** — `aircraft_id`, `customer_id`, `work_order_type`, `description`, `promised_date`, `discrepancy_ids` (list), `opened_by_person_id`. Mints `WO-YYYY-NNNNN`, snapshots aircraft hours/cycles, sets the aircraft to `in_maintenance` when it is in service. *Errors:* `aircraft_not_found`, `customer_not_found`, `invalid_work_order_type`.
15. **get_work_order** — `work_order_id`. Full detail: tasks, parts consumed, findings, maintenance records, RTS record.
16. **list_work_orders** — `aircraft_id`, `customer_id`, `status`, `work_order_type`, `opened_from`/`opened_to`, `limit`, `offset`.
17. **add_work_order_task** — `work_order_id`, `task_type`, `description`, `ata_chapter`, `source_item_id` (nil), `source_ad_id` (nil), `required` (true), `skill_scope`, `sequence` (auto). Cannot be added to a closed/cancelled order. *Errors:* `work_order_closed`.
18. **record_task_accomplishment** — `task_id`, `performed_by_person_id`, `performed_date` (default today), `labor_hours`, `findings`, `parts_used` (list[{part_id, quantity}]), `certificate_kind`, `inspection_scope` (for inspection/AD tasks). Validates the mechanic's ratings cover `skill_scope` and, for annual/progressive inspection sign-off, that an unexpired **inspection authorization** is held (§65.91(c); IA expires 31 March). Writes a §43.9 MaintenanceRecord for the task; increments `aircraft_hours_at_accomplishment`. *Errors:* `signer_lacks_rating_for_scope`, `inspection_authorization_expired`, `task_already_accomplished`.
19. **close_work_order** — `work_order_id`, `closed_date` (default today). Refuses while any task is `open` (must be accomplished, deferred-with-squawk, or `not_applicable`), while any component installation/removal record is unresolved, or while any required signature is missing. Posts the work-order summary record and retains it for `record_retention_years` (§145.219). *Errors:* `open_tasks_remain`, `unresolved_component_activity`, `work_order_already_closed`.
20. **list_parts** — `part_number`, `description`, `condition`, `ata_chapter`, `part_category`, `serial_number`, `bin_location`, `serviceable_only` (bool), `limit`, `offset`. Availability view incl. shelf-life/expiry and remaining life.
21. **receive_part** — `part_number`, `description`, `serial_number` (nil), `manufacturer`, `ata_chapter`, `part_category`, `condition`, `quantity` (1), `certification_type`, `release_document_number`, `approving_repair_station`, `status_work`, `manufacture_date`, `cure_date`, `shelf_life_months`, `life_limit_hours`, `life_limit_cycles`, `hours_since_new` (0), `hours_since_overhaul` (0), `bin_location`, `airworthiness_tag_verified` (false), `received_by_person_id`. The creation path for stock; flagged unverified/quarantined parts cannot be installed. *Errors:* `duplicate_serial_in_stock`, `certification_document_required`.
22. **install_part** — `part_id`, `aircraft_id`, `position`, `work_order_id`, `installed_by_person_id`, `installation_date` (default today), `hours_since_new_at_install`, `hours_since_overhaul_at_install`. Creates a Component, writes a `component_installation` maintenance record (§43.9), decrements stock (quantity 0 ⇒ out of stock). Gates: part serviceable family, not quarantined, tag verified, shelf life unexpired (cure date + shelf months), life-limited part has remaining life > 0 documented, serial not already installed elsewhere, work order open. *Errors:* `part_not_serviceable`, `part_quarantined`, `shelf_life_expired`, `life_limit_reached`, `serial_already_installed`, `duplicate_installation`.
23. **remove_part** — `component_id`, `work_order_id`, `removal_reason`, `removal_date` (default today), `condition_after_removal`, `release_document_number` (required for serviceable/overhauled), `performed_by_person_id`. Closes the Component with accumulated TSN/CSN/TSO/CSO, writes a `component_removal` record, returns the article to stock (`as_removed`/`unserviceable`, or `scrap` if at/over life limit — scrap cannot be reinstalled). *Errors:* `component_not_installed`, `release_document_required`, `scrap_part_cannot_be_stocked`.
24. **list_components** — `aircraft_id`, `ata_chapter`, `status` (installed|removed), `life_limited_only`, `remaining_life_below_percent`, `limit`, `offset`.
25. **list_authorized_personnel** — `role`, `ratings`, `rts_scope`, `ia_current_only` (bool), `status`, `limit`, `offset`. Discover valid signers.
26. **list_equipment** — `status`, `calibration_due_within_days`, `overdue_only`, `limit`, `offset`. Tooling calibration posture (§145.109(c)).
27. **return_to_service** — `aircraft_id`|`component_id`, `work_order_id`, `approved_by_person_id`, `signature_kind` (mechanic|repairman|inspection_authorization), `completed_date` (default today), `scope` (airframe|powerplant|avionics|propeller), `major_repair_or_alteration` (bool, false), `form_337_reference` (required if true), `statement` (override of default text). Evaluates the full gate (see §5), writes the `return_to_service` maintenance record with the §43.9(a)(4)/§43.11 certification statement and logbook entry, updates AircraftMaintenanceItem `last_accomplished_*` and recomputed next dues, closes corrected squawks, and sets the aircraft `in_service`. *Errors:* `aircraft_not_airworthy` (with `blockers[]`), `signer_not_authorized_for_scope`, `inspection_authorization_expired`, `aircraft_not_in_maintenance_status`, `form_337_reference_required`, `expired_mel_deferral`.
28. **list_deadlines** — `category`, `subject_type`, `subject_id`, `aircraft_id`, `hours_horizon` (int), `horizon_days` (90), `include_overdue` (true), `limit`, `offset`. Fleet-wide derived inventory with `blocking_dispatch` flags.
29. **check_compliance** — `aircraft_id` (nil = fleet), `as_of_date` (default today). Returns per-aircraft airworthiness determinations, every overdue/expiring obligation with its regulation citation and consequence, personnel/IA and calibration gaps, and a fleet `pass` boolean.

*Representative source operations deliberately excluded as peripheral or redundant:* service-difficulty-RTE reporting endpoints (§121.703/§145.221) — folded into notes rather than a tool; weight-and-balance amendment endpoints; separate Form 337 filing endpoints (a `form_337_reference` parameter suffices); purchasing/payables for parts (costs are fields on the work order); crew flight/duty-time and medical certificate tracking (§§135.263–135.267, §61.23) — a different operator role; and thin getters such as `get_part`, `get_mel_deferral`, `get_component` (all reachable through list tools and `get_aircraft`).

## 5. State & Rules

**Aircraft lifecycle.** `in_service → in_maintenance|aog → in_service` (only through `return_to_service`); `out_of_service` is terminal for the scenario and blocks `record_aircraft_time`. A `grounding` squawk or an overdue mandatory item on an in-service aircraft forces `aog` and makes `get_airworthiness_status.airworthy = false`.

**Airworthiness gate (evaluated by `get_airworthiness_status` and enforced by `return_to_service`).** Not airworthy if *any* of: (1) a repetitive AD is overdue (Part 39; AD compliance status is a transferable aircraft record, §91.417(b)(2)); (2) a required inspection item is overdue (annual, 12 calendar months, §91.409(a); 100-hour, within the preceding 100 hours TIS with a **10-hour overrun** permitted only en route to a place where the inspection can be performed, §91.409(b); altimeter/static system test, 24 calendar months, §91.411; transponder test, 24 calendar months, §91.413; ELT inspection, 12 months, §91.207(d); ELT battery at 50% of useful life or 1 cumulative hour of use, §91.207(c); VOR check, 30 days for IFR, §91.171(b)); (3) an MEL deferral has expired; (4) an installed life-limited component has reached its ICA Airworthiness Limitations Section limit (§§23.1529/25.1529); (5) an open discrepancy of severity `grounding`; (6) the aircraft is not in `in_maintenance`/`aog`; (7) no signer is authorized for the work scope — annual/progressive inspection approval requires a current inspection authorization (§65.91(c)), and a mechanic may only approve work within the airframe/powerplant ratings held (§§65.85, §65.87).

**MEL deferral state machine.** `open → closed` (on correction, `correct_discrepancy`) or `open → expired` when `today > due_date`. Intervals: **Category A** as specified in the operator's MEL (`interval_specified_days` mandatory, no standard), **B** 3, **C** 10, **D** 120 consecutive calendar days, the day of discovery excluded (MMEL Policy Letter 25; FAA Order 8900.1 Vol. 4 Ch. 4; operating authority §§91.213, 135.179). Expiry is a hard airworthiness blocker; restrictions and placards travel with the deferral.

**Work-order lifecycle.** `open → in_progress → awaiting_parts|awaiting_inspection → closed` (or `cancelled` before any task signature). Closure requires every task `accomplished`/`not_applicable`/`deferred` **with a linked squawk**, no unresolved component movement, and complete signatures; a closed order is immutable and retained ≥2 years (§145.219). Tasks carry a signer identity, certificate number, kind of certificate, scope and work description, which is exactly the §43.9(a)(1)–(4) content of the record they generate.

**Part lifecycle.** `received (stock) → installed (component) → removed (as_removed/unserviceable or scrap) → re-certified by receive_part (overhauled/repaired, new 8130-3 tracking number) → installed again` with TSO/CSO re-baselined. Invariants: a serial number may be installed in exactly one position on one aircraft; quarantine and unverified tags block installation; expired shelf life (cure date + shelf months) blocks installation; a life-limited article at limit must be scrapped on removal, and scrap can never be installed; installation of any life-limited article requires documented remaining life (AC 20-62E; §43.9 record content).

**Temporal rules (all measured from `desk_profile.today` / the aircraft's current hours and cycles).** Hours/cycle dues are recomputed on every `record_aircraft_time` (they can go overdue mid-day); calendar dues are day-based and never roll to a business day (MMEL and §91.409 use calendar, not business, days). Due-soon threshold = within 10% of an hour/cycle interval or within 30 calendar days (desk policy). IA expiration recurs every **31 March**. Tool calibration recurs per QCM interval (default 12 months). Shelf life expires on `cure_date + shelf_life_months`. AD repetitive dues are the earlier of hours TIS, cycles and calendar months.

**Cross-entity rules.** `record_ad_compliance` requires an applicable `AdCompliance` row and an authorized approver; `defer_discrepancy` requires a MEL item authorized for the aircraft model in reference data; `correct_discrepancy` must reference an open work order; `return_to_service` with `major_repair_or_alteration = true` requires a Form 337 reference and produces a `major_repair_alteration` record; a component removal at or over life limit forces `scrap`; closing a work order does not by itself clear airworthiness — `return_to_service` does.

## 6. Reference Data

**`customers`** (12 seeded): cust_00100 Cactus Sky Aviation, LLC (part_135_carrier, CS9A123M, KSDL); cust_00101 Sedona Air Tours, LLC (part_135_carrier, KSEZ); cust_00102 Grand Canyon Helicopters, Inc. (part_135_carrier, KGCN); cust_00103 Desert Wings Flying Club (flight_school, KDVT); cust_00104 Arizona DPS Air Rescue Unit (public_agency, KPHX); cust_00105 Flagstaff MedFlight, LLC (part_135_carrier, KFLG); cust_00106 Sonoran Aerial Survey, Inc. (part_91_owner, KTUS); cust_00107 Mesa Aero Club (flight_school, KFFZ); cust_00108 Prescott Valley Skydiving, LLC (part_135_carrier, KPRC); cust_00109 Tucson Corporate Jet Management, LLC (part_91_owner, KTUS); cust_00110 Yuma Agricultural Air, LLC (part_137_operator, KNYL); cust_00111 Northern Arizona Charter, LLC (part_135_carrier, KFLG).

**`aircraft_make_model`** (16 rows: make, model, category, engine, program_code, notable life-limited articles) — Cessna 172S Skyhawk / Lycoming IO-360-L2A / `PROG-172S`; Cessna 182T Skylane / IO-540-AB1A5 / `PROG-182T`; Cessna 208B Grand Caravan EX / PT6A-140 / `CAMP-208B` (engine LLP discs, flap actuator); Cessna 525 CJ3 / Williams FJ44-3A / `CAMP-CJ3`; Cessna 414A Chancellor / TSIO-520-NB / `PROG-414A`; Piper PA-28-181 Archer III / O-360-A4M / `PROG-PA28`; Piper PA-31-350 Chieftain / TIO-540-J2BD / `PROG-PA31`; Beechcraft B200 King Air / PT6A-42 / `CAMP-B200`; Beechcraft 1900D / PT6A-67D / `CAMP-1900D`; Beechcraft 58 Baron / IO-550-C / `PROG-58`; Pilatus PC-12/47E / PT6A-67P / `CAMP-PC12`; Embraer EMB-505 Phenom 300 / PW535E / `CAMP-E55P`; Learjet 45 / TFE731-20AR / `CAMP-LJ45`; Robinson R44 Raven II (rotorcraft) / IO-540-AE1A5 / `PROG-R44` (mast, blades, tail rotor drive); Bell 206B-3 JetRanger III (rotorcraft) / 250-C20B / `CAMP-206B`; Airbus Helicopters H125 (rotorcraft) / Arriel 2D / `CAMP-H125`.

**`inspection_interval_catalog`** (14 rows: code, interval, basis, citation) — annual_inspection 12 calendar months §91.409(a); hundred_hour_inspection 100 h TIS §91.409(b) (10-hour overrun); aaip/progressive per approved program §91.409(d)–(f), §135.419; altimeter_static_test 24 calendar months §91.411; transponder_test 24 calendar months §91.413; elt_inspection 12 calendar months §91.207(d); elt_battery 50% useful life or 1 h use §91.207(c); vor_check 30 days §91.171(b); engine_hot_section_inspection per ICA (§§23.1529/25.1529); propeller_overhaul per ICA/ALS; life_limited_part_retirement per ALS; repetitive_ad per AD; equipment_calibration per QCM §145.109(c); inspection_authorization_renewal 31 March §65.91(c); maintenance_record_retention 2 years §145.219.

**`ad_catalog`** (14 seeded rows, FAA AD numbering `YYYY-GG-NN`, each with docket, applicability, interval and referenced SB/ICA) — 2024-06-03 main rotor blade spar strap eddy-current inspection, R44, repetitive 1,200 h TIS; 2023-21-12 pitot-static heating element bonding, PC-12/47E, one-time within 120 days after the effective date; 2023-14-05 fuselage skin lap-joint inspection, Cessna 208B s/n 208B-0001 through 208B-1200, repetitive 2,400 h TIS or 24 months, ref Cessna SB; 2022-09-11 fuel quantity indicating system wiring chafe, PA-31-350, repetitive 500 h; 2021-18-07 PT6A compressor turbine blade inspection, repetitive 3,000 h TSO; 2020-25-10 wing spar lower cap corrosion, PA-28-181, repetitive 100 h; 2020-04-02 seat rail track replacement, one-time; 2019-22-09 aileron cable turnbuckle inspection, repetitive 100 h; 2018-11-04 landing gear actuator seal replacement, 1,500 h; 2017-05-09 engine mount corrosion inspection, 100 h/annual; 2015-19-08 propeller blade eddy-current inspection, 1,000 h; 2012-07-03 static line chafing, 24 months; 2010-14-11 oil cooler hose replacement, 500 h; 2009-18-05 fuel bladder replacement, 60 months. *(Seeded representative entries in the FAA AD record format; the environment ships its own catalog.)*

**`mel_items`** (14 rows: code, title, category, relief conditions) — 21-31-01 pressurization system B; 22-11-01 autopilot C; 23-11-01 VHF comm #2 C; 24-31-01 DC generation C; 24-38-01 static inverter B; 25-60-01 emergency equipment B; 26-20-01 engine fire detection A; 28-20-01 fuel quantity indicating C; 30-31-01 pitot heat B; 31-31-01 flight data/recording system A; 32-40-01 anti-skid system B; 33-40-01 landing/taxi lights D; 34-20-01 weather radar D; 35-10-01 oxygen system B.

**`ata_chapters`** (20 rows, ATA iSpec 2200): 05 Time Limits/Maintenance Checks; 11 Placards; 21 Air Conditioning; 22 Auto Flight; 23 Communications; 24 Electrical Power; 25 Equipment/Furnishings; 26 Fire Protection; 27 Flight Controls; 28 Fuel; 29 Hydraulic Power; 31 Indicating/Recording; 32 Landing Gear; 33 Lights; 34 Navigation; 35 Oxygen; 36 Pneumatic; 52 Doors; 55 Stabilizers; 56 Windows; 61 Propellers; 71 Power Plant; 72 Engine; 73 Engine Fuel & Control; 79 Oil.

**`part_condition_codes`** (8): new, serviceable, overhauled, repaired, as_removed, unserviceable, scrap, quarantine. **`status_work_codes`** (5): NEW, OVERHAULED, REPAIRED, MODIFIED, INSPECTED. **`certification_types`** (6): FAA 8130-3, EASA Form 1, dual release 8130-3/EASA Form 1, TSO marking, PMA, owner_produced.

**`fsdo_offices`** (10): Scottsdale FSDO (AZ), Van Nuys FSDO (CA), Denver FSDO (CO), Albuquerque FSDO (NM), Seattle FSDO (WA), Portland FSDO (OR), Dallas FSDO (TX), Fort Worth FSDO (TX), Kansas City FSDO (MO), Orlando FSDO (FL). *(Office codes seeded.)*

**`work_order_types`** (6) and **`discrepancy_severities`** (3: minor, major, grounding) as enumerated in §3. Seeded state also includes 8 aircraft, ~40 `inspection_program_items` per CAMP program, 8 `tool_equipment` rows (e.g. pitot-static test set, transponder test set, torque wrenches, borescope, cable tensiometer) and 9 `authorized_personnel` rows (one director of maintenance, one chief inspector with IA expiring 2026-03-31, two IA mechanics, four A&P mechanics, one avionics technician).

## 7. Response Examples

**`get_aircraft` — success** (single-object response; ISO dates, hours 1dp, cycles int, USD decimal):
```json
{
  "data": {
    "aircraft_id": "acft_208B0723",
    "tail_number": "N735TR",
    "make": "Cessna", "model": "208B", "series": "Grand Caravan EX",
    "serial_number": "208B-0723", "year_manufactured": 2013,
    "category": "airplane",
    "engine_make": "Pratt & Whitney Canada", "engine_model": "PT6A-140", "engine_count": 1,
    "customer_id": "cust_00100", "customer_name": "Cactus Sky Aviation, LLC",
    "inspection_program_type": "aaip",
    "inspection_program_code": "CAMP-208B",
    "maintenance_program_revision": "CAMP rev 27",
    "status": "in_maintenance",
    "base_airport": "KSDL",
    "total_hours": 7342.8, "total_cycles": 6120, "tach_hours": 7342.8, "hobbs_hours": 9884.2,
    "last_flight_date": "2026-03-06",
    "airworthy": false,
    "open_discrepancy_count": 2, "open_mel_count": 1,
    "nearest_due_item": {
      "category": "airworthiness_directive", "reference": "AD 2023-14-05",
      "basis": "hours", "due_hours": 7300.0, "current_hours": 7342.8,
      "remaining_hours": -42.8, "status": "overdue", "blocking_dispatch": true
    },
    "created_at": "2019-05-02T15:04:00Z", "updated_at": "2026-03-09T14:22:07Z"
  }
}
```

**`get_airworthiness_status` — not-airworthy determination**:
```json
{
  "data": {
    "aircraft_id": "acft_208B0723", "tail_number": "N735TR", "as_of": "2026-03-09",
    "current_hours": 7342.8, "current_cycles": 6120,
    "airworthy": false,
    "determination": "NOT AIRWORTHY — DO NOT DISPATCH",
    "blockers": [
      {"type": "airworthiness_directive", "reference": "AD 2023-14-05",
       "regulation": "14 CFR Part 39; 14 CFR 91.417(b)(2)",
       "overdue_hours": 42.8, "required_before_next_flight": true},
      {"type": "life_limited_component", "reference": "comp_00318 engine LLP disc, s/n PCE-44120",
       "regulation": "ICA Airworthiness Limitations Section, 14 CFR 23.1529",
       "remaining_cycles": 0, "required_before_next_flight": true}
    ],
    "due_items": [
      {"category": "inspection", "reference": "100-hour inspection", "regulation": "14 CFR 91.409(b)",
       "due_hours": 7391.0, "remaining_hours": 48.2, "status": "due_soon", "blocking_dispatch": false},
      {"category": "inspection", "reference": "91.411 altimeter/static system test", "regulation": "14 CFR 91.411(a)(1)",
       "due_date": "2026-04-30", "remaining_days": 52, "status": "compliant", "blocking_dispatch": false}
    ],
    "mel_deferrals": [
      {"deferral_id": "mel_0041", "mel_reference": "MEL 32-40-01", "mel_category": "C",
       "deferred_date": "2026-03-09", "due_date": "2026-03-19", "days_remaining": 10,
       "status": "open", "blocking_dispatch": false}
    ],
    "life_limited_components": [
      {"component_id": "comp_00318", "description": "Compressor turbine disc",
       "part_number": "3035643", "serial_number": "PCE-44120",
       "life_limit_cycles": 15000, "current_cycles_since_new": 15000,
       "remaining_cycles": 0, "percent_life_remaining": 0.0, "status": "installed"}
    ]
  }
}
```

**`record_ad_compliance` — repetitive AD complied, next due derived on both bases**:
```json
{
  "data": {
    "compliance_id": "adc_208B0723_2023-14-05",
    "aircraft_id": "acft_208B0723", "ad_id": "ad_2023_14_05", "ad_number": "2023-14-05",
    "status": "complied", "applicability": "applicable",
    "method_of_compliance": "Visual and eddy-current inspection of fuselage skin lap joints per Cessna SB-208-53-06, no defects found.",
    "last_complied_date": "2026-03-09",
    "last_complied_hours": 7342.8, "last_complied_cycles": 6120,
    "terminating": false,
    "next_due_hours": 9742.8, "next_due_date": "2028-03-09", "next_due_cycles": null,
    "approved_by_person_id": "per_0042",
    "certificate_number": "3761288", "kind_of_certificate": "mechanic",
    "work_order_id": "WO-2026-00418",
    "record_reference": "mrec_000918",
    "notes": "Next due is the earlier of 2,400 hours TIS or 24 calendar months."
  }
}
```

**`defer_discrepancy` — MEL Category C (day of discovery excluded)**:
```json
{
  "data": {
    "deferral_id": "mel_0041",
    "discrepancy_id": "disc_0193",
    "aircraft_id": "acft_208B0723",
    "mel_reference": "MMEL 32-40-01 / operator MEL item 32-40-01",
    "mel_item_code": "32-40-01", "mel_category": "C",
    "mel_category_definition": "10 consecutive calendar days, excluding the day of discovery (MMEL Policy Letter 25)",
    "deferred_date": "2026-03-09", "due_date": "2026-03-19", "days_remaining": 10,
    "operational_restrictions": ["Flight into known icing prohibited", "Antiskid must be verified inoperative before each departure"],
    "placard_required": true,
    "authorized_by_person_id": "per_0042",
    "status": "open",
    "regulation": "14 CFR 135.179; MMEL Policy Letter 25"
  }
}
```

**`list_parts` — list envelope with pagination**:
```json
{
  "data": [
    {
      "part_id": "part_005512", "part_number": "3035643", "serial_number": "PCE-44120",
      "description": "Compressor turbine disc", "manufacturer": "Pratt & Whitney Canada",
      "ata_chapter": "72", "part_category": "life_limited", "condition": "serviceable",
      "quantity": 1, "unit_of_measure": "EA", "bin_location": "B-12-3",
      "certification_type": "FAA 8130-3", "release_document_number": "8130-3-TR-88421",
      "approving_repair_station": "StandardAero Scottsdale", "status_work": "OVERHAULED",
      "life_limit_hours": 20000, "life_limit_cycles": 15000,
      "hours_since_overhaul": 1204.3, "cycles_since_overhaul": 986,
      "expiration_date": null, "airworthiness_tag_verified": true, "quarantined": false,
      "received_date": "2025-11-14"
    },
    {
      "part_id": "part_007744", "part_number": "MS29513-012", "serial_number": null,
      "description": "O-ring, fluorocarbon elastomer", "manufacturer": "Parker Hannifin",
      "ata_chapter": "29", "part_category": "shelf_life_limited", "condition": "new",
      "quantity": 24, "unit_of_measure": "EA", "bin_location": "K-04-1",
      "certification_type": "PMA", "release_document_number": "COC-2025-77120",
      "cure_date": "2024-06-01", "shelf_life_months": 48, "expiration_date": "2028-06-01",
      "airworthiness_tag_verified": true, "quarantined": false, "received_date": "2025-09-02"
    }
  ],
  "pagination": {"page": 1, "per_page": 50, "total_count": 137, "has_more": true},
  "desk_today": "2026-03-09"
}
```

**`return_to_service` — success (the §43.9/§43.11 record)**:
```json
{
  "data": {
    "record_id": "mrec_000921",
    "record_type": "return_to_service",
    "aircraft_id": "acft_208B0723", "tail_number": "N735TR",
    "work_order_id": "WO-2026-00418",
    "description_of_work": "100-hour inspection, AD 2023-14-05 lap-joint inspection, compressor turbine disc replacement, MEL 32-40-01 correction (antiskid control unit).",
    "completion_date": "2026-03-09",
    "aircraft_total_hours": 7342.8, "aircraft_total_cycles": 6120,
    "name_of_person": "R. Delgado", "certificate_number": "3761288",
    "kind_of_certificate": "mechanic",
    "rts_statement": "I certify that this aircraft has been inspected in accordance with a 100-hour inspection and an approved aircraft inspection program and was determined to be in airworthy condition, and that the maintenance, preventive maintenance and alterations performed were accomplished in accordance with the applicable regulations.",
    "logbook": "airframe",
    "form_337_required": false, "form_337_reference": null,
    "regulatory_citations": ["14 CFR 43.9(a)(1)-(4)", "14 CFR 43.11", "14 CFR 91.409(b)", "14 CFR 135.443"],
    "aircraft_status": "in_service",
    "next_due_items": [
      {"category": "inspection", "reference": "100-hour inspection", "due_hours": 7442.8},
      {"category": "inspection", "reference": "Annual inspection", "due_date": "2027-03-09"}
    ],
    "created_at": "2026-03-09T14:41:52Z"
  }
}
```

**`return_to_service` — error envelope (HTTP 409), the core failure branch**:
```json
{
  "error": {
    "code": "aircraft_not_airworthy",
    "message": "Return to service rejected: N735TR is not airworthy. 2 blocking conditions remain.",
    "status": 409,
    "details": {
      "aircraft_id": "acft_208B0723", "tail_number": "N735TR", "desk_today": "2026-03-09",
      "blockers": [
        {"type": "airworthiness_directive", "reference": "AD 2023-14-05",
         "regulation": "14 CFR Part 39", "overdue_by_hours": 42.8},
        {"type": "life_limited_component", "reference": "comp_00318 compressor turbine disc s/n PCE-44120",
         "remaining_cycles": 0, "regulation": "ICA Airworthiness Limitations Section"}
      ],
      "recovery": ["record_ad_compliance(compliance_id=adc_208B0723_2023-14-05)", "remove_part(component_id=comp_00318) then install_part with a serviceable disc"]
    },
    "request_id": "req_01HX8Q2K7M4P0Z"
  }
}
```

**`list_deadlines` — derived inventory (fleet sweep)**:
```json
{
  "data": [
    {"deadline_id": "dl_acft_208B0723_ad_2023_14_05", "category": "airworthiness_directive",
     "subject_type": "aircraft", "subject_id": "acft_208B0723",
     "obligation": "Comply with AD 2023-14-05 (fuselage skin lap-joint inspection)",
     "regulation": "14 CFR Part 39", "basis_date": "2024-02-01", "basis_hours": 4900.0,
     "due_hours": 7300.0, "remaining_hours": -42.8, "status": "overdue",
     "blocking_dispatch": true, "consequence": "Aircraft may not be operated; AD non-compliance invalidates airworthiness."},
    {"deadline_id": "dl_person_per_0042_ia", "category": "personnel_authorization",
     "subject_type": "person", "subject_id": "per_0042",
     "obligation": "Inspection authorization expires",
     "regulation": "14 CFR 65.91(c)", "basis_date": "2025-04-01",
     "due_date": "2026-03-31", "remaining_days": 22, "status": "due_soon",
     "blocking_dispatch": false, "consequence": "No holder may approve annual/progressive inspections or return them to service."},
    {"deadline_id": "dl_equip_equip_0007_cal", "category": "equipment_calibration",
     "subject_type": "equipment", "subject_id": "equip_0007",
     "obligation": "Calibration of transponder/datalink test set",
     "regulation": "14 CFR 145.109(c); QCM Rev 14 §5.4", "basis_date": "2025-04-15",
     "due_date": "2026-04-15", "remaining_days": 37, "status": "due_soon",
     "blocking_dispatch": false, "consequence": "Out-of-calibration equipment may not be used for 14 CFR 91.413 testing."}
  ],
  "pagination": {"page": 1, "per_page": 50, "total_count": 137, "has_more": true},
  "desk_today": "2026-03-09",
  "generated_at": "2026-03-09T07:15:00Z"
}
```

**Generic error shape used by all tools** (single envelope, code/message/status/details/regression-safe `request_id`), e.g. `invalid_status_transition` (409), `mel_item_not_authorized_for_model` (422), `shelf_life_expired` (422 on `install_part`), `signer_lacks_rating_for_scope` (403), `unknown_reference_table` (404), `work_order_closed` (409).