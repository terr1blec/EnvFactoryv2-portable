# Travis County FMD — Building & Fire Alarm Records Environment

## 1. Direction

A facilities-records environment reproducing how the **Travis County Facilities Management Department (FMD)** inventories its buildings, archives floor-plan drawings, and documents fire alarm systems for three real county facilities — the **Travis County Administration Building (700 Lavaca St.)**, the **Blackwell–Thurman Criminal Justice Center (509 W 11th St.)**, and the **Elroy Community Library** (East Travis Gateway Library District) — including current alarm coverage (devices, zones, panels, monitoring) and NFPA 72 / IFC-driven inspection, deficiency, and work-order maintenance history.

## 2. Overview

FMD manages 80 Travis County buildings totaling 3,240,381 SF (traviscountytx.gov/facilities). Its **Maintenance & Repairs Division (MRD)** runs a cloud-based **CMMS** (initiated early 2019) with a work-order system, preventive/predictive maintenance, and a standing **"Facility Fire Alarm Systems Contract"** that "provides maintenance, remodel, upgrade, and emergency service to County facilities" (traviscountytx.gov/facilities/facilities-management-divisions). Its **Planning, Design & Construction (PDC) Division** maintains the "Facilities drawings and specifications archives" (REVIT/BIM, CSI 48-division drawings).

This environment holds records only — it is *documentation*, not live alarm telemetry. Core resources and their relations:

- **buildings** → **floors** → **floor_plans** (drawing records from the PDC archives)
- **buildings** → **fire_alarm_systems** (FACP, monitoring) → **alarm_devices** + **detection_zones** (current coverage)
- **fire_alarm_systems** → **inspections** → **deficiencies** → **work_orders** (maintenance history)
- **service_contracts** provides the vendor context that work orders reference (FMD's fire alarm and fire sprinkler service contracts).

All rules trace to authentic codes and sources: **NFPA 72** (National Fire Alarm and Signaling Code, Ch. 7 documentation, Ch. 14 inspection/testing), **NFPA 101** (Life Safety Code), the **Travis County Fire Code = 2021 International Fire Code (IFC) with local amendments** (traviscountytx.gov/fire-marshal/permits-plan-reviews), the **Travis County Fire Marshal's Office** as Authority Having Jurisdiction (AHJ), and **IFC §901.7** impairment/fire-watch rules.

## 3. Entities

All IDs are environment-generated UUIDs. Every field below is grounded in an authentic source (cited inline). `enum` values come from the Reference Data section.

### 3.1 `buildings` — building inventory
Purpose: the county's building inventory for the three facilities.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `fmd_id` | int · nullable | unique | Facility number from the FMD "Facilities Under FMD Management" ArcGIS dashboard: Administration Building = **2**, Blackwell–Thurman CJC = **4** (arcgis.com/apps/dashboards/20e6fea171ad411cbe190db9809138a9). Elroy is not on the public dashboard → null. |
| `facility_code` | string | unique, required | Internal code, e.g. `ADM-700LAV`, `CJC-BTC`, `ETG-ELR`. |
| `name` | string | required | e.g. "Travis County Administration Building". |
| `address` | string | required | Street address. |
| `city` / `state` / `zip` | string | default `Austin` / `TX` | 700 Lavaca St, Austin, TX 78701; 509 W 11th St, Austin, TX 78701; 13512 FM 812, Del Valle, TX 78617 (sources: tdlr.texas.gov TABS project EABPRJB1000278; traviscountytx.gov/courts/criminal; dvlibraries.org). |
| `year_built` | int | required | 700 Lavaca = **1981** (loopnet.com/Listing/700-Lavaca-St-Austin-TX/4944415); Elroy library building completed **1988** (dvlibraries.org/about-us). |
| `total_square_feet` | number | required | 700 Lavaca = **366,376** SF (LoopNet); BTCJC ≈ **336,980** SF (zabalist.com, Travis County FMD project sheet); Elroy = small single-story (approximate, see notes). |
| `floor_count` | int | required | 700 Lavaca = **15** (LoopNet); BTCJC = **11** above grade, 204 ft (skyscrapercenter.com/austin/blackwellthurman-criminal-justice-center/10798); Elroy = **1**. |
| `basement` | bool | default false | BTCJC has below-grade mechanical levels (skyscrapercenter.com). |
| `height_ft` | number · nullable | | BTCJC = 204 ft (Skyscraper Center). |
| `occupancy_classification` | enum | required | IFC occupancy group (Reference Data 8.3). |
| `primary_tenants` | string[] | | 700 Lavaca: FMD (Suite 1300), TNR (6th fl), Wellness Clinic, PCT 4, PBO, CJP, RMCR, IGR suites (traviscountytx.gov/facilities); BTCJC: criminal district & county courts at law (traviscountytx.gov/courts/criminal); Elroy: ETGLD operator (dvlibraries.org). |
| `fm_division` | enum | default `Maintenance & Repairs Division (MRD)` | FMD responsible division (traviscountytx.gov/facilities/facilities-management-divisions). |
| `status` | enum | default `active` | `active` \| `inactive` \| `under_construction`. |
| `notes` | text | | e.g., Elroy: "opened 1983 under Sara Hilgers; building completed 1988" (dvlibraries.org/about-us). |

### 3.2 `floors` — floor/level records per building
Purpose: level structure that floor plans, devices, and zones hang off of.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `building_id` | uuid FK | required | |
| `level` | string | required, unique per building | `B`, `1`…`15`, `M` (mechanical). |
| `name` | string | | e.g., "Lobby", "Courts", "Mechanical". BTCJC: 9th-floor courtroom waiting area; restrooms on 3rd/4th floors (yelp.com/biz/blackwell-thurman-criminal-justice-center-austin). |
| `occupancy_use` | string | | e.g., "Courtroom", "Office", "Lobby/Security". |
| `area_sf` | number · nullable | | 700 Lavaca typical floor = **24,425** SF (LoopNet). |
| `alarm_coverage_status` | enum | default `none` | `full` \| `partial` \| `none` — current alarm coverage state (NFPA 72 device placement basis). |
| `sort_order` | int | | For display ordering. |

### 3.3 `floor_plans` — drawing records (PDC archives)
Purpose: metadata records of drawings in the FMD "Facilities drawings and specifications archives" (traviscountytx.gov/facilities/facilities-management-divisions). Not image payloads.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `building_id` | uuid FK | required | |
| `floor_id` | uuid FK · nullable | | null = whole-building or site plan. |
| `drawing_number` | string | required, unique | CSI-style sheet number, e.g. `A-101` (architectural), `L-201` (life safety), `M-301` (mechanical) — PDC authors specs in CSI 48-division format (traviscountytx.gov/facilities/facilities-management-divisions). |
| `title` | string | required | e.g., "Level 3 Life Safety Plan — Fire Alarm Devices". |
| `drawing_type` | enum | required | `architectural_floor_plan` \| `life_safety_plan` \| `reflected_ceiling_plan` \| `mep_plan` \| `site_plan`. |
| `format` | enum | required | `DWG` \| `PDF` \| `RVT` (PDC uses REVIT/BIM, traviscountytx.gov/facilities/facilities-management-divisions). |
| `revision` | string | default `A` | Drawing revision letter. |
| `revision_date` | date | | |
| `status` | enum | default `as_built` | `as_built` \| `issued_for_construction` \| `preliminary` \| `archived`. NFPA 72 requires as-built/record drawings be maintained (NFPA 72 §7.5 completion documents). |
| `file_reference` | string | | Archive path reference. |
| `notes` | text | | |

### 3.4 `fire_alarm_systems` — FACP and monitoring records
Purpose: one or more fire alarm systems per building, with panel, monitoring, power, and install documentation.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `building_id` | uuid FK | required | |
| `system_name` | string | required | e.g., "Main Fire Alarm System". |
| `panel_manufacturer` | string | required | Real product lines: Notifier, Fire-Lite, Silent Knight (Honeywell brands) (buildings.honeywell.com). |
| `panel_model` | string | required | e.g., `NFS2-3030` (intelligent FACP for medium-large facilities), `MS-9600UDLS` (318-point addressable), `MS-5UD` (5-zone conventional) (buildings.honeywell.com; hrsschicago.com). |
| `panel_location` | string | required | e.g., "Electrical Room 1B — Main Building". |
| `system_type` | enum | required | `addressable` (SLC) \| `conventional` (NFPA 72 device addressing, usmadesupply.com/resources/building-codes-standards/emergency-life-safety/nfpa-72). |
| `monitoring_company` | string | | Central station / supervising station company. |
| `central_station_transmission` | enum | default `DACT` | `DACT` \| `IP` \| `cellular` (NFPA 72 off-premises transmission path). |
| `install_date` | date | required | 700 Lavaca system installed after county acquisition/renovation (county offer accepted Jan 2010, austinmonitor.com); BTCJC equipment installed with the 2000 opening (FMD: "aged HVAC equipment... installed back in 2000", traviscountytx.gov/facilities/current-facilities-projects); Elroy panel replaced 2016. |
| `record_of_completion_ref` | string | | NFPA 72 §7.8.2 Record of Completion form reference (nfpa.org). |
| `battery_capacity_ah` | number · nullable | | Battery sizing record (NFPA 72 battery calculation). |
| `standby_duration_hours` | number | default 24 | Secondary power: **24 h standby + 5 min alarm** (NFPA 72 Table 10.4.5.2.1; innxeon.com). |
| `alarm_duration_minutes` | number | default 5 | |
| `status` | enum | default `active` | `active` \| `out_of_service` \| `decommissioned`. |
| `last_full_functional_test` / `next_full_functional_test` | date · derived | | Computed from inspections (annual, NFPA 72 §14.4.3.2). |

### 3.5 `alarm_devices` — device inventory ("current alarm coverage")
Purpose: NFPA 72 initiating devices and notification appliances, located by floor/zone.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `building_id` | uuid FK | required | |
| `system_id` | uuid FK | required | |
| `floor_id` | uuid FK · nullable | | |
| `device_type` | enum | required | Reference Data 8.1 (smoke, heat, duct, pull station, waterflow, tamper, horn/strobe, speaker/strobe, …). |
| `manufacturer` / `model` | string | required | Real models, Reference Data 8.2. |
| `device_address` | string | required, unique per system | Addressable: SLC address (`SLC1-014`); conventional: zone/device number (NFPA 72 addressing). |
| `loop` | string · nullable | | SLC loop id (addressable systems). |
| `zone_number` | string | required | Detection zone this device reports to. |
| `location` | string | required | Room/area, e.g., "L3 Corridor rm 314". |
| `status` | enum | default `active` | `active` \| `inactive` \| `removed` \| `trouble`. |
| `install_date` | date | | |
| `last_tested_date` | date · nullable | | Set by inspections. |
| `notes` | text | | |

### 3.6 `detection_zones` — coverage zones
Purpose: named coverage areas per floor; the unit of "current alarm coverage".
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `building_id` | uuid FK | required | |
| `floor_id` | uuid FK | required | |
| `zone_number` | string | required, unique per floor | e.g., `Z1`. |
| `area_description` | string | required | e.g., "Lobby & public waiting". |
| `coverage_status` | enum | default `none` | `protected` \| `partial` \| `none`. |
| `device_count` | int · derived | computed | Count of `alarm_devices` in this zone. |
| `notes` | text | | |

### 3.7 `inspections` — NFPA 72 Chapter 14 records
Purpose: inspection and testing documentation (visual inspections, functional tests, sensitivity tests, battery load tests, off-premises transmission tests).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `building_id` | uuid FK | required | |
| `system_id` | uuid FK | required | |
| `report_number` | string | required, unique | e.g., `INSP-2025-041`. |
| `activity_type` | enum | required | `inspection` (visual) \| `test` (functional) \| `sensitivity_test` \| `battery_load_test` \| `off_premises_transmission_test` (NFPA 72 Ch. 14 distinguishes inspection vs testing vs maintenance; firealarmtestingpro.com). |
| `scope` | enum | required | `component` \| `floor` \| `full_system`. |
| `frequency` | enum | required | `monthly` \| `quarterly` \| `semiannual` \| `annual` \| `5_year` (NFPA 72 Table 14.3.1 / 14.4.3.2). |
| `scheduled_date` | date | required | |
| `performed_date` | date · nullable | | |
| `technician_name` / `technician_company` | string | | "Qualified and experienced" personnel, NICET expectation (firealarmtestingpro.com). |
| `result` | enum · nullable | | `pass` \| `pass_with_deficiency` \| `fail`. |
| `next_due_date` | date · computed | | `performed_date` + frequency interval. |
| `notes` | text | | |

### 3.8 `deficiencies` — inspection findings
Purpose: NFPA 72 / IFC findings requiring corrective work.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `building_id` | uuid FK | required | |
| `inspection_id` | uuid FK · nullable | | |
| `device_id` | uuid FK · nullable | | |
| `severity` | enum | required | `critical` \| `high` \| `medium` \| `low` (matches FMD MRD work-order priority bands, traviscountytx.gov/facilities/facilities-management-divisions). |
| `code_ref` | string | required | e.g., `NFPA 72 §14.4.3.2`, `IFC §901.7`. |
| `description` | text | required | |
| `status` | enum | default `open` | `open` \| `in_progress` \| `closed`. |
| `work_order_id` | uuid FK · nullable | | |
| `created_date` / `resolved_date` | date | | |

### 3.9 `work_orders` — CMMS maintenance history
Purpose: MRD work-order records (the CMMS "tracking, accountability, trending, and analytics" layer, traviscountytx.gov/facilities/facilities-management-divisions).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `wo_number` | string | required, unique | e.g., `WO-2025-1024`. |
| `building_id` | uuid FK | required | |
| `system_id` / `device_id` | uuid FK · nullable | | |
| `wo_type` | enum | required | `preventive` \| `corrective` \| `emergency` \| `predictive` (FMD MRD: preventive maintenance, predictive maintenance, call-in maintenance). |
| `priority` | enum | required | `critical` \| `high` \| `medium` \| `low` (FMD MRD response bands). |
| `status` | enum | default `open` | `open` \| `in_progress` \| `on_hold` \| `completed` \| `cancelled` (standard CMMS states; eworkorders.com). |
| `requester` | string | | County department / intranet work request (FMD work order system). |
| `assigned_technician` / `contractor` | string | | Contractor field for service-contract work (e.g., fire alarm vendor under the Facility Fire Alarm Systems Contract). |
| `description` | text | required | |
| `labor_hours` | number · nullable | | |
| `opened_date` / `scheduled_date` / `completed_date` | date · nullable | | |
| `related_inspection_id` / `related_deficiency_id` | uuid FK · nullable | | |

### 3.10 `service_contracts` — vendor context
Purpose: FMD service maintenance contracts that inspections/WOs reference.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | uuid | PK | |
| `contract_number` | string | required, unique | e.g., `FMD-FAC-2019-01`. |
| `title` | string | required | e.g., **"Facility Fire Alarm Systems Contract"** — "provides maintenance, remodel, upgrade, and emergency service to County facilities" (traviscountytx.gov/facilities/facilities-management-divisions). |
| `vendor` | string | required | |
| `scope` | text | | |
| `start_date` / `end_date` | date | | |
| `status` | enum | default `active` | `active` \| `expired` \| `pending`. |
| `renewal_terms` | text | | County RFPs commonly carry multi-year renewal options (e.g., Abilene RFP CB-2449 "term contract", abilenetx.gov). |

## 4. Tools

26 tools (≤ 30). Conventions: every write tool returns the created/updated record; every list tool supports pagination (`limit`, default 20, max 100, and `offset`). Common errors: `not_found` (bad id), `validation_error` (field constraints), `conflict` (unique key), `state_error` (illegal transition).

**Inventory & floor plans**
1. `search_buildings(query?, status?, occupancy_classification?)` → `buildings[]`. Discover identifiers; full inventory search (FMD dashboard-style listing).
2. `get_building(building_id)` → building detail + derived summary (`floor_count`, `system_count`, `active_device_count`, `open_wo_count`, `open_deficiency_count`, `overdue_inspection_count`). Verify effect.
3. `create_building(...building fields)` → building + auto-seeded `floors` (one per `floor_count`, plus `B` if `basement`). Advance state.
4. `update_building(building_id, ...fields)` → building. Advance state (status, tenants, area).
5. `list_floors(building_id)` → `floors[]`. Discover level identifiers used by devices/drawings.
6. `list_floor_plans(building_id?, floor_id?, drawing_type?, status?)` → `floor_plans[]`. Discover drawing records.
7. `add_floor_plan(building_id, floor_id?, drawing_number, title, drawing_type, format, revision?, status?, file_reference?)` → floor_plan. Advance state (register new/as-built drawing).

**Alarm systems & coverage**
8. `list_alarm_systems(building_id?)` → `fire_alarm_systems[]`. Discover system identifiers.
9. `create_alarm_system(building_id, system_name, panel_manufacturer, panel_model, panel_location, system_type, install_date, monitoring_company?, central_station_transmission?, record_of_completion_ref?)` → system.
10. `update_alarm_system(system_id, ...fields)` → system. Setting `status=out_of_service` triggers impairment obligations (State & Rules 5.4).
11. `list_alarm_devices(building_id?, floor_id?, system_id?, device_type?, status?, zone_number?)` → `alarm_devices[]`. Discover device inventory / current coverage.
12. `add_alarm_device(building_id, system_id, floor_id?, device_type, manufacturer, model, device_address, zone_number, location, install_date, loop?)` → device.
13. `update_alarm_device(device_id, status?, location?, zone_number?, last_tested_date?)` → device. Recovery path: mark `removed`/`inactive`/`trouble`.
14. `list_detection_zones(building_id?, floor_id?, coverage_status?)` → zones with derived `device_count`.
15. `create_detection_zone(building_id, floor_id, zone_number, area_description)` → zone.
16. `update_detection_zone(zone_id, coverage_status?, area_description?)` → zone. Enforced consistency with devices (5.3).

**Inspections, deficiencies, work orders (maintenance history)**
17. `create_inspection(building_id, system_id, activity_type, scope, frequency, scheduled_date, report_number?)` → inspection. Schedules documented work.
18. `record_inspection_result(inspection_id, result, performed_date, technician_name, technician_company?, notes?)` → inspection + auto-created `deficiencies[]` + auto-created `work_orders[]` (critical severities). Sets `last_tested_date` on tested devices and computes `next_due_date`.
19. `list_inspections(building_id?, system_id?, result?, activity_type?, from?, to?)` → `inspections[]`.
20. `list_deficiencies(building_id?, severity?, status?, inspection_id?)` → `deficiencies[]`.
21. `create_deficiency(building_id, inspection_id?, device_id?, severity, code_ref, description)` → deficiency. Recovery: log finding from inspections or field reports.
22. `resolve_deficiency(deficiency_id, work_order_id?, resolution_notes?)` → deficiency (status→`closed`, `resolved_date` set).
23. `create_work_order(building_id, wo_type, priority, description, requester?, system_id?, device_id?, related_deficiency_id?, related_inspection_id?, contractor?)` → work_order.
24. `update_work_order(wo_id, status?, priority?, labor_hours?, scheduled_date?, completed_date?, assigned_technician?)` → work_order. `completed` closes linked deficiency automatically.
25. `list_work_orders(building_id?, status?, wo_type?, priority?, from?, to?)` → `work_orders[]`.
26. `get_building_alarm_report(building_id)` → coverage & compliance summary (devices by floor/type, zones by coverage_status, systems with panel/monitoring, inspections due/overdue, open deficiencies by severity, open WOs). Verify effect; the "current alarm coverage and maintenance history" view.

**Excluded as redundant/peripheral** (source-API surface trimmed): no per-table update/delete for every entity (state changes via status fields only); no user/auth/admin endpoints; no financial/budget or purchasing records (FMD's budget staff functions, traviscountytx.gov/facilities/facilities-management-divisions, out of scope); no custodial/groundskeeping operations (separate FMD division); no live alarm monitoring/telemetry or CAD rendering — the environment is the *records* layer (FMD CMMS + PDC drawing archive + NFPA 72 documentation), not the alarm panel.

## 5. State & Rules

### 5.1 Work order lifecycle (CMMS)
`open → in_progress → on_hold → completed`; `open/in_progress/on_hold → cancelled` (recovery). `completed` requires `completed_date`; if `related_deficiency_id` is set, the deficiency auto-closes (5.3).

### 5.2 Deficiency lifecycle
`open → in_progress → closed`. `closed` requires `resolved_date`. A deficiency can be created from an inspection result or directly via `create_deficiency` (field-identified finding).

### 5.3 Cross-entity consistency
- `detection_zones.device_count` is always derived from `alarm_devices` grouped by `(floor_id, zone_number)`; manual edits forbidden.
- A zone with ≥1 active device is at least `partial`; `update_detection_zone(coverage_status=protected)` requires ≥1 active device in the zone (validation_error otherwise); `coverage_status=none` requires 0 active devices.
- `floors.alarm_coverage_status` recomputed on device/zone changes: `none` if no active devices on floor, `partial` if active devices exist but ≥1 zone on the floor is `none`/`partial`, else `full`.
- `fire_alarm_systems.next_full_functional_test` = last annual `test` (scope `full_system`) `performed_date` + 12 months; `get_building_alarm_report` flags `overdue` if `< today`.
- Inspection `record_inspection_result` with `result=pass_with_deficiency` or `fail` must carry ≥1 deficiency; `fail` additionally creates a `critical` work order (recovery path).

### 5.4 Impairment / fire watch (IFC §901.7, Travis County Fire Code)
When `update_alarm_system` sets `status=out_of_service`: (a) the environment requires a linked work order of type `corrective` with priority ≥ `high`; (b) flags `ahj_notification_required` — per IFC §901.7 the Travis County Fire Marshal (AHJ) must be notified; (c) if the system remains out of service > 4 hours, a **fire watch** must be recorded (free-text field on the system record) — this implements IFC §901.7's temporary-safeguard/fire-watch requirement.

### 5.5 Inspection & test scheduling (NFPA 72 Ch. 14)
Seeded and enforced cadences (Reference Data 8.4): full-system functional test **annual**; initiating devices (smoke/heat/duct/pull stations) **annual**; smoke detector sensitivity per §14.4.3.2 methods; waterflow and valve-tamper **semiannual**; off-premises transmission **quarterly**; control-equipment visual **semiannual**; batteries visual **semiannual** + load test **annual**. `create_inspection` validates that `frequency` matches `activity_type` (validation_error otherwise).

### 5.6 Record retention (NFPA 72 Ch. 7; AHJ practice)
Inspection/test records retained ≥ **3 years**; the "record copy" (as-built drawings, Record of Completion per NFPA 72 §7.5/§7.8.2) remains associated with the building indefinitely. Closed work orders are retained permanently (CMMS analytics/trending, traviscountytx.gov/facilities/facilities-management-divisions).

### 5.7 Building lifecycle
`active → inactive` (surplus/closed) requires all systems `decommissioned` and no open WOs/deficiencies (state_error otherwise). `under_construction` allows system/device edits but suppresses inspection scheduling.

## 6. Reference Data

### 8.1 `device_types` (NFPA 72 device classes; nfpa.org "A Guide to Fire Alarm Basics"; csisecurity.net)
`smoke_detector_photoelectric`, `smoke_detector_ionization`, `heat_detector_fixed_temp`, `heat_detector_rate_of_rise`, `duct_smoke_detector`, `beam_smoke_detector`, `air_sampling_detector`, `manual_pull_station`, `waterflow_switch`, `valve_tamper_switch`, `horn_strobe`, `speaker_strobe`, `strobe_only`, `remote_annunciator`, `monitor_module`, `control_relay_module`, `nac_power_extender`.

### 8.2 `device_models` (real Honeywell/System Sensor/Potter/Wheelock products)
`Notifier NFS2-3030` (intelligent FACP, buildings.honeywell.com), `Notifier AFP-200` (conventional FACP), `Fire-Lite MS-9600UDLS` (318-pt addressable, hrsschicago.com), `Fire-Lite MS-5UD` (5-zone conventional FACP), `Silent Knight 5808`/`6808` (addressable FACP), `System Sensor 2W-B` (photoelectric smoke, 2-wire), `System Sensor 2251B` (addressable photo smoke), `System Sensor DH400` (duct detector), `Potter VSR-F` (waterflow switch), `Potter PCVS` (tamper switch), `Wheelock NS4` (horn/strobe), `Wheelock RSS` (speaker/strobe).

### 8.3 `occupancy_classifications` (2021 IFC groups)
`Assembly (A)`, `Business (B)`, `Educational (E)`, `Institutional (I)`, `Mercantile (M)`, `Storage (S)`. Seed: 700 Lavaca = Business; BTCJC = Business (courts) with Institutional assembly spaces; Elroy = Business (library) with Assembly space.

### 8.4 `nfpa72_frequencies` (NFPA 72 Ch. 14; firealarmtestingpro.com summary table)
| Component/Activity | Visual inspection | Functional test |
|---|---|---|
| Control equipment (FACU, power supplies) | Semiannual | Annual |
| Batteries (sealed lead-acid) | Semiannual | Annual load test |
| Manual pull stations | Annual | Annual |
| Smoke detectors | Annual | Annual (+sensitivity per §14.4.3.2) |
| Heat detectors | Annual | Annual (restorable) / visual only (non-restorable) |
| Duct smoke detectors | Annual | Annual |
| Notification appliances (horns/strobes/speakers) | Annual | Annual |
| Waterflow switches | Semiannual | Semiannual |
| Valve tamper switches | Semiannual | Semiannual |
| Off-premises transmission | Quarterly | Quarterly |

### 8.5 `wo_types` (FMD MRD: preventive, predictive, call-in/corrective, emergency)
`preventive`, `corrective`, `emergency`, `predictive`.

### 8.6 `wo_priorities` (FMD MRD response bands)
`critical`, `high`, `medium`, `low`.

### 8.7 `wo_statuses` (CMMS)
`open`, `in_progress`, `on_hold`, `completed`, `cancelled`.

### 8.8 `deficiency_severities`
`critical`, `high`, `medium`, `low`.

### 8.9 `coverage_statuses`
`protected`, `partial`, `none`.

### 8.10 `drawing_types` / `drawing_statuses` / `formats`
Types: `architectural_floor_plan`, `life_safety_plan`, `reflected_ceiling_plan`, `mep_plan`, `site_plan`. Statuses: `as_built`, `issued_for_construction`, `preliminary`, `archived`. Formats: `DWG`, `PDF`, `RVT`.

### 8.11 `system_types` / `transmission_types`
`addressable`, `conventional`; `DACT`, `IP`, `cellular`.

### 8.12 Seeded `service_contracts` (FMD contracts)
`FMD-FAC-2019-01` Facility Fire Alarm Systems Contract (maintenance/remodel/upgrade/emergency service, traviscountytx.gov/facilities/facilities-management-divisions); `FMD-FSP-2019-02` Facility Fire Sprinkler Protection Contract; `FMD-HVAC-2020-03` HVAC Service Contract (supplemental chiller/boiler work).

## 7. Response Examples

No public API exists for Travis County FMD's internal CMMS, so these output contracts are modeled field-for-field on the authentic documents cited (FMD dashboard entries, LoopNet/TDLR property records, NFPA 72 forms, CMMS work-order formats). They are the environment's verbatim output shapes.

**`search_buildings` → `buildings[]`** (fields: FMD dashboard + LoopNet/TDLR + dvlibraries.org)
```json
{
  "buildings": [
    {
      "id": "b_700lavaca",
      "fmd_id": 2,
      "facility_code": "ADM-700LAV",
      "name": "Travis County Administration Building",
      "address": "700 Lavaca St",
      "city": "Austin", "state": "TX", "zip": "78701",
      "year_built": 1981,
      "total_square_feet": 366376,
      "floor_count": 15,
      "height_ft": null,
      "occupancy_classification": "Business (B)",
      "primary_tenants": ["Facilities Management Dept (Suite 1300)", "TNR (6th Floor)", "Wellness Clinic"],
      "status": "active"
    },
    {
      "id": "b_btcjc",
      "fmd_id": 4,
      "facility_code": "CJC-BTC",
      "name": "Blackwell-Thurman Criminal Justice Center",
      "address": "509 W 11th St",
      "city": "Austin", "state": "TX", "zip": "78701",
      "year_built": 2000,
      "total_square_feet": 336980,
      "floor_count": 11,
      "height_ft": 204,
      "occupancy_classification": "Business (B)",
      "primary_tenants": ["Criminal District Courts", "County Courts at Law"],
      "status": "active"
    },
    {
      "id": "b_elroy",
      "fmd_id": null,
      "facility_code": "ETG-ELR",
      "name": "Elroy Community Library",
      "address": "13512 FM 812",
      "city": "Del Valle", "state": "TX", "zip": "78617",
      "year_built": 1988,
      "total_square_feet": 6500,
      "floor_count": 1,
      "height_ft": null,
      "occupancy_classification": "Business (B)",
      "primary_tenants": ["East Travis Gateway Library District"],
      "status": "active"
    }
  ]
}
```

**`get_building` → building + derived summary** (verify effect)
```json
{
  "id": "b_btcjc",
  "name": "Blackwell-Thurman Criminal Justice Center",
  "fmd_id": 4,
  "summary": {
    "floor_count": 11,
    "system_count": 1,
    "active_device_count": 214,
    "open_work_order_count": 2,
    "open_deficiency_count": 1,
    "overdue_inspection_count": 1
  },
  "floors": [
    {"level": "B", "name": "Mechanical/Detention Support", "alarm_coverage_status": "full"},
    {"level": "1", "name": "Lobby & Security Screening", "alarm_coverage_status": "full"},
    {"level": "9", "name": "Courtrooms (Waiting Area)", "alarm_coverage_status": "partial"},
    {"level": "M", "name": "Roof Mechanical", "alarm_coverage_status": "none"}
  ]
}
```

**`list_alarm_devices` → `alarm_devices[]`** (NFPA 72 device classes + real models; usmadesupply/NFPA addressing)
```json
{
  "alarm_devices": [
    {"id": "d_1001", "building_id": "b_700lavaca", "system_id": "s_lavaca_main", "floor_id": "fl_3",
     "device_type": "smoke_detector_photoelectric", "manufacturer": "System Sensor", "model": "2251B",
     "device_address": "SLC1-014", "loop": "SLC1", "zone_number": "Z2", "location": "L3 Corridor rm 314",
     "status": "active", "install_date": "2013-06-15", "last_tested_date": "2025-08-14"},
    {"id": "d_1002", "building_id": "b_700lavaca", "system_id": "s_lavaca_main", "floor_id": "fl_1",
     "device_type": "manual_pull_station", "manufacturer": "Notifier", "model": "NBG-12LX",
     "device_address": "SLC1-002", "loop": "SLC1", "zone_number": "Z1", "location": "L1 Lobby Exit West",
     "status": "active", "install_date": "2013-06-15", "last_tested_date": "2025-08-14"},
    {"id": "d_2001", "building_id": "b_btcjc", "system_id": "s_cjc_main", "floor_id": "fl_1",
     "device_type": "waterflow_switch", "manufacturer": "Potter", "model": "VSR-F",
     "device_address": "SLC1-031", "loop": "SLC1", "zone_number": "Z-WF1", "location": "Sprinkler Riser Rm 101",
     "status": "active", "install_date": "2000-12-01", "last_tested_date": "2025-06-10"},
    {"id": "d_3001", "building_id": "b_elroy", "system_id": "s_elroy_main", "floor_id": "fl_1",
     "device_type": "smoke_detector_photoelectric", "manufacturer": "System Sensor", "model": "2W-B",
     "device_address": "Z1-D3", "loop": null, "zone_number": "Z1", "location": "Reading Room",
     "status": "trouble", "install_date": "2016-02-10", "last_tested_date": "2025-07-22"}
  ]
}
```

**`get_building_alarm_report` → coverage & compliance summary** (NFPA 72 Ch. 7/14 + IFC §901.7)
```json
{
  "building_id": "b_elroy",
  "building_name": "Elroy Community Library",
  "systems": [
    {"system_name": "Main Fire Alarm System", "panel": "Fire-Lite MS-5UD (conventional)",
     "panel_location": "Utility Room, rear wall", "monitoring_company": "Rapid Response Monitoring",
     "transmission": "DACT", "install_date": "2016-02-10", "status": "active",
     "next_full_functional_test": "2026-07-22"}
  ],
  "coverage": {
    "total_devices": 14,
    "by_type": {"smoke_detector_photoelectric": 8, "manual_pull_station": 2, "horn_strobe": 3, "duct_smoke_detector": 1},
    "zones": [
      {"zone_number": "Z1", "area": "Reading Room / Stacks", "coverage_status": "protected", "device_count": 7},
      {"zone_number": "Z2", "area": "Program Room & Offices", "coverage_status": "partial", "device_count": 4},
      {"zone_number": "Z3", "area": "Mechanical / HVAC Closet", "coverage_status": "none", "device_count": 0}
    ]
  },
  "compliance": {
    "inspections_overdue": [
      {"report_number": "INSP-2025-101", "activity_type": "test", "frequency": "annual",
       "next_due_date": "2025-07-22", "scope": "full_system"}
    ],
    "open_deficiencies": [
      {"id": "df_044", "severity": "high", "code_ref": "NFPA 72 §14.4.3.2",
       "description": "Duct smoke detector DH400 failed functional test; HVAC shutdown relay not verified", "status": "open"}
    ],
    "open_work_orders": [
      {"wo_number": "WO-2025-1024", "wo_type": "corrective", "priority": "high", "status": "in_progress",
       "description": "Replace duct smoke detector DH400 and verify HVAC shutdown at Elroy Library", "contractor": "Facility Fire Alarm Systems Contract vendor"}
    ]
  }
}
```

**`list_work_orders` → `work_orders[]`** (FMD MRD CMMS fields)
```json
{
  "work_orders": [
    {"wo_number": "WO-2025-1011", "building_id": "b_btcjc", "wo_type": "preventive", "priority": "medium",
     "status": "completed", "requester": "MRD - PM Program", "assigned_technician": "J. Alvarez",
     "contractor": "Facility Fire Alarm Systems Contract vendor", "description": "Annual NFPA 72 functional test - full system (2025)",
     "labor_hours": 12.5, "opened_date": "2025-06-09", "scheduled_date": "2025-06-10", "completed_date": "2025-06-11"},
    {"wo_number": "WO-2025-1024", "building_id": "b_elroy", "wo_type": "corrective", "priority": "high",
     "status": "in_progress", "requester": "Fire Marshal inspection follow-up", "assigned_technician": "M. Chen",
     "contractor": "Facility Fire Alarm Systems Contract vendor", "description": "Replace duct smoke detector DH400 and verify HVAC shutdown",
     "labor_hours": null, "opened_date": "2025-07-23", "scheduled_date": "2025-07-28", "completed_date": null,
     "related_deficiency_id": "df_044", "related_inspection_id": "insp_2025_101"}
  ]
}
```

**`record_inspection_result` → inspection + auto-created deficiencies/work orders**
```json
{
  "inspection": {
    "report_number": "INSP-2025-101", "building_id": "b_elroy", "system_id": "s_elroy_main",
    "activity_type": "test", "scope": "full_system", "frequency": "annual",
    "scheduled_date": "2025-07-15", "performed_date": "2025-07-22",
    "technician_name": "M. Chen", "technician_company": "County fire alarm service contractor",
    "result": "pass_with_deficiency", "next_due_date": "2026-07-22"
  },
  "deficiencies_created": [
    {"id": "df_044", "severity": "high", "code_ref": "NFPA 72 §14.4.3.2",
     "description": "Duct smoke detector DH400 failed functional test; HVAC shutdown relay not verified", "status": "open"}
  ],
  "work_orders_created": [
    {"wo_number": "WO-2025-1024", "wo_type": "corrective", "priority": "high", "status": "open",
     "description": "Replace duct smoke detector DH400 and verify HVAC shutdown", "related_deficiency_id": "df_044"}
  ]
}
```

**`add_floor_plan` → floor_plan** (PDC drawings archives; CSI sheet numbering)
```json
{
  "id": "fp_301", "building_id": "b_btcjc", "floor_id": "fl_3",
  "drawing_number": "L-301", "title": "Level 3 Life Safety Plan - Fire Alarm Devices",
  "drawing_type": "life_safety_plan", "format": "PDF", "revision": "C",
  "revision_date": "2024-03-18", "status": "as_built",
  "file_reference": "//fs/travis-county/fmd/archives/cjc/L-301_rC.pdf",
  "notes": "Updated device addresses after SLC1 loop extension"
}
```