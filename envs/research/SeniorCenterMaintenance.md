# SeniorCenterMaintenance — UpKeep CMMS Workspace for a Senior Center

## 1. Direction
A senior-center maintenance-coordination workspace that faithfully reproduces the **UpKeep CMMS REST API v1** (https://api.upkeep.com/api/v1): room-by-room walkthrough inspections with recorded readings/conditions, volunteer-submitted repair requests converted to work orders, a parts/Purchase-Order approval path, and boiler-inspection deadline tracking against the January sticker. It fills the gap left by TravisCountyFMD (records-only NFPA 72 fire-alarm history) and StormClaimFieldWorkspace (property-insurance claims): a general-purpose, request-driven CMMS with asset compliance deadlines.

## 2. Overview
Antonio Rivera, the center's maintenance coordinator, works with board president Ms. Delgado at the Northside Senior Center. The workspace reproduces the UpKeep CMMS API: **Locations** are rooms (Community Room, Dining Hall, Boiler Room, Restrooms, Supply Closet) under the parent "Northside Senior Center"; **Assets** are trackable equipment (the hot-water boiler and two HVAC package units); **Meters** record boiler readings (water temperature °F, water pressure psi). **PMs** (preventive-maintenance schedules) generate **Work Orders**: quarterly room walkthroughs carry the printed **flyer checklist** whose items are recorded as *conditions* (task items: pass/fail) and *readings* (number items), plus monthly boiler-room checks and the annual boiler inspection. Additional findings captured during walkthroughs (exit lights, handrails, restroom fixtures, door hardware, HVAC filters) become corrective work orders. Volunteers submit **Requests** that Antonio converts to **Work Orders**; parts are ordered through **Purchase Orders** whose approval path is bounded by the seeded **Coordinator Scope** (weekly hours, repair priority, parts approval threshold, start date). Boiler compliance is derived from the annual-inspection rule: a sticker dated January 2026 expires 2026-01-31 and the next inspection must be completed before it. Environment date is **2026-01-15**; every call requires `Authorization: Bearer <token>` and errors return JSON `{"error": "...", "message": "..."}` (UpKeep-style HTTP error bodies).

**Source mapping (Mode: REAL).** Entity fields, statuses, priorities, and JSON bodies below follow UpKeep's public API reference (apidocs.upkeep.com) — `Work Orders`, `Requests`, `Assets`, `Locations`, `Meters`, `PMs`, `Parts`, `Purchase Orders`, `Users`, `Vendors`, checklists, and the PO approval workflow (support.upkeep.com: "Purchase Order approval workflow", "Requests", "PMs", "Checklists"). The January boiler sticker rule follows NYC DOB annual boiler inspection requirements (certificate/sticker valid 12 months; next inspection before expiration — nyc.gov/site/buildings/business/boiler-inspection.page). Three tools are environment-side rather than verbatim UpKeep endpoints, using the precedent pattern of ProSchedulerDC's `get_booking_policy` and StormClaim's `get_dashboard`: `get_coordinator_scope` (workspace configuration record), `get_boiler_compliance` and `get_maintenance_dashboard` (derived read-only summaries over authentic UpKeep data). `create_finding` creates a real UpKeep corrective work order carrying two UpKeep `customFields` (`finding_category`, `walkthrough_wo_id`).

## 3. Entities
Tool parameters are snake_case (environment convention); UpKeep JSON field names are given as `json: dateCreated` where they differ. Response bodies reproduce UpKeep's camelCase JSON verbatim.

### User — `json: user`
Who operates the workspace: assignee (Antonio), approver (Ms. Delgado), volunteer requesters.
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required, unique | — | UpKeep user id |
| name | string | required | — | Full name |
| email | string | required | — | Email |
| first_name / last_name | string | — | — | `json: firstName/lastName` |
| role | string enum | account_owner, administrator, manager, technician, limited_technician, viewer | viewer | UpKeep role |
| job_title | string | — | — | `json: jobTitle`, e.g. Maintenance Coordinator |
| phone | string | — | — | — |
| active | boolean | — | true | — |

### Location — `json: location`
Rooms; parent–child tree rooted at the center.
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | UpKeep location id |
| name | string | required | — | e.g. Community Room |
| description | string | — | — | — |
| code | string | required | — | e.g. COMM-1 |
| parent_location | object\|null | — | null | `json: parentLocation` {id, name} |
| users | list | — | [] | Users with access |
| custom_fields | list | — | [] | `json: customFields` [{fieldName, fieldValue}] |

### Asset — `json: asset`
Trackable equipment; the boiler carries inspection-sticker custom fields consumed by compliance reads.
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | UpKeep asset id |
| name | string | required | — | e.g. Main Hot Water Boiler |
| description | string | — | — | — |
| asset_category | object\|null | — | null | `json: assetCategory` {id, name} (Boiler, HVAC) |
| location | object\|null | — | null | {id, name} |
| parent_asset | object\|null | — | null | `json: parentAsset` |
| assigned_to_user | object\|null | — | null | `json: assignedToUser` |
| status | string enum | active, inactive, retired, pending | active | UpKeep asset status |
| serial_number / model_number / manufacturer | string | — | — | `json: serialNumber/modelNumber/manufacturer` |
| year | integer | — | — | Install year |
| cost | number | ≥ 0 | — | — |
| meter_value | object\|null | — | null | `json: meterValue` latest meter reading |
| warranty_expiration | date\|null | — | null | `json: warrantyExpiration` |
| custom_fields | list | — | [] | `json: customFields`; boiler seeds `lastInspectionDate`, `nextInspectionDate`, `inspectionCertificate` |

### Meter + MeterEntry — `json: meter`
Measurement definition on an asset; readings are entries.
- Meter: id, name, unit_of_measurement (`json: unitOfMeasurement`, e.g. °F, psi), asset {id, name}, last_value, last_reading_date (`json: lastReadingDate`).
- MeterEntry (returned by `log_meter_reading`): id, name, unit_of_measurement, value (number), date (ISO datetime), user {id, name}, asset {id, name}, meter {id, name, unitOfMeasurement}, notes.

### PreventiveMaintenance (PM) — `json: pm`
Recurring schedule that generates work orders (walkthroughs, boiler-room check, annual boiler inspection).
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | UpKeep PM id |
| name | string | required | — | e.g. Quarterly Community Room Walkthrough |
| description | string | — | — | — |
| asset / location | object\|null | — | null | Target asset or location |
| assigned_to_user | object | required | — | `json: assignedToUser` |
| status | string enum | active, inactive | active | — |
| frequency | object | {date_interval: days\|weeks\|months\|years; value: int ≥ 1} | — | UpKeep recurrence |
| next_occurrence | date | — | — | `json: nextOccurrence`; advances on generation |
| estimated_duration | number | — | 0 | `json: estimatedDuration` (hours) |
| cost_estimate | number | — | 0 | `json: costEstimate` |
| checklist | list | — | [] | Template ChecklistItems (the flyer items) |

### WorkOrder — `json: workOrder`
Walkthrough records (from PM), repair jobs (from requests/findings).
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | UpKeep work order id |
| title | string | required | — | e.g. Community Room Walkthrough — Q1 2026 |
| description | string | — | — | — |
| status | string enum | queued, open, hold, in_progress, closed, needs_attention | queued | UpKeep WO status |
| priority | string enum | low, medium, high, critical, urgent | medium | UpKeep WO priority |
| asset / location | object\|null | — | null | {id, name} |
| assigned_to_user / created_by_user / completed_by_user | object\|null | — | null | `json: assignedToUser/createdByUser/completedByUser` |
| date_created / date_completed | datetime\|null | — | now / null | `json: dateCreated/dateCompleted` |
| due_date | date\|null | — | — | `json: dueDate` |
| estimated_duration / cost_estimate | number | — | 0 | `json: estimatedDuration/costEstimate` |
| checklist | list | — | [] | ChecklistItems |
| parts | list | — | [] | Parts on the WO |
| meter_value | object\|null | — | null | `json: meterValue` |
| notes | string | — | — | e.g. "Walkthrough with Ms. Delgado" |
| custom_fields | list | — | [] | `json: customFields`; findings carry `finding_category`, `walkthrough_wo_id` |
| request | object\|null | — | null | Linked Request when converted |

### ChecklistItem — `json: checklist[]` embedded in WorkOrder/PM
The flyer line item: condition (task) or reading (number).
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | UpKeep checklist item id |
| name | string | required | — | e.g. Exit light above north door — operational |
| description | string | — | — | How to check |
| item_type | string enum | task, text, number, date, image | task | `json: itemType`; task=condition, number=reading |
| completed | boolean | — | false | task items only |
| value | string\|number\|null | required when item_type=number | null | Recorded reading |
| user | object\|null | — | null | Who recorded |
| date_completed | datetime\|null | — | null | `json: dateCompleted` |

### Request — `json: request`
Volunteer-submitted repair request.
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | UpKeep request id |
| title | string | required | — | e.g. Dining hall chair with broken leg |
| description | string | — | — | — |
| status | string enum | open, in_progress, closed | open | UpKeep request status |
| priority | string enum | low, medium, high, critical, urgent | medium | — |
| asset / location | object\|null | — | null | {id, name} |
| requested_by_user / created_by_user | object | required | — | `json: requestedByUser/createdByUser` |
| date_created / date_completed | datetime\|null | — | now / null | `json: dateCreated/dateCompleted` |
| work_order | object\|null | — | null | `json: workOrder`; set on conversion |

### Finding
An inspection observation captured during a walkthrough (categories: exit light, handrail, restroom fixture, door hardware, HVAC filter, boiler, other). Implemented as an UpKeep corrective **WorkOrder** whose `customFields` hold `finding_category` and `walkthrough_wo_id` (the source walkthrough WO id); severity maps to UpKeep priority (low→low, medium→medium, high→high, critical→critical). No separate UpKeep resource — this mirrors how UpKeep tracks corrective follow-ups as work orders.

### Part — `json: part`
Inventory item for repairs and restock.
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | UpKeep part id |
| name | string | required | — | e.g. 20x20x1 MERV-8 HVAC filter |
| description / part_number | string | — | — | `json: partNumber` |
| category | object | — | — | {id, name} (HVAC Supplies, Hardware, Electrical, Plumbing) |
| quantity | integer | ≥ 0 | — | On-hand |
| min_quantity / max_quantity | integer | ≥ 0 | — | `json: minQuantity/maxQuantity`; below-min flagged |
| cost | number | ≥ 0 | — | Unit cost |
| location / vendor | object\|null | — | null | {id, name} |

### PurchaseOrder — `json: purchaseOrder`
Parts ordering with approval path (UpKeep PO approval workflow).
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | UpKeep PO id |
| title | string | required | — | e.g. Q1 HVAC filter restock |
| description | string | — | — | — |
| status | string enum | draft, open, approved, partially_received, received, cancelled | open | UpKeep PO status |
| vendor / ship_to | object\|null | — | null | `json: shipTo` location |
| cost_estimate | number | — | 0 | `json: costEstimate` = Σ line totals |
| parts | list | ≥ 1 line | — | {id, name, quantity, unit_cost (`json: unitCost`), total_cost (`json: totalCost`)} |
| created_by_user / approved_by_user | object\|null | — | null | `json: createdByUser/approvedByUser` |
| date_created / date_completed | datetime\|null | — | now / null | `json: dateCreated/dateCompleted` |
| notes | string | — | — | — |

### Vendor — `json: vendor`
Supply/reference vendors (UpKeep /vendors): id, name, email, phone, address. Indirect reference data.

### CoordinatorScope — workspace configuration record (environment-side, seeded; pattern: ProSchedulerDC `get_booking_policy`)
| name | type | constraints | default | description |
|---|---|---|---|---|
| coordinator | object | — | Antonio Rivera (id 3, role manager) | {id, name, role, jobTitle} |
| weekly_hours | integer | 1–40 | 20 | Antonio's scheduled maintenance hours/week |
| repair_priority_threshold | string enum | low, medium, high, critical | high | Highest priority Antonio handles himself; above → flag for contractor/urgent handling |
| parts_approval_path | object | — | — | `{self_approval_limit: 100.00, required_approver_role: "administrator", required_approver: "Ms. Delgado"}` |
| start_date | date | — | 2026-01-05 | `json: startDate` — coordinator's effective start |
| boiler_sticker_expiration | date | — | 2026-01-31 | `json: boilerStickerExpiration` — from the boiler's January sticker |

## 4. Tools
25 tools. All calls require `Authorization: Bearer <token>`; list tools support `limit` (default 20, max 100) and `offset` (default 0) and return `{"results": [...], "pagination": {"limit": ..., "offset": ..., "count": ...}}` (UpKeep paginated-list shape). Excluded as redundant/peripheral: DELETE endpoints, user/team/vendor/category CRUD, asset and part CRUD, PM CRUD, attachment upload, custom-field definition, manual bare work-order creation (orders originate only from PM/request/finding).

**Discovery & scope**
1. `list_users` — GET /api/v1/users. Params: `role`. Returns users; discovers Antonio/Ms. Delgado/volunteer ids.
2. `list_locations` — GET /api/v1/locations. Params: `parent_location_id`, `query`. Returns rooms; discovers location ids.
3. `list_assets` — GET /api/v1/assets. Params: `location_id`, `asset_category`, `status`. Returns assets incl. boiler.
4. `get_asset` — GET /api/v1/assets/{id}. Returns asset with latest `meterValue` and derived `compliance` summary (inspection deadline, days remaining, overdue, sticker month, annual PM id). Unknown id → `not_found`.
5. `list_pms` — GET /api/v1/pms. Params: `location_id`, `asset_id`, `status`. Returns PM schedules with template checklists (flyer items) and `nextOccurrence`.
6. `get_coordinator_scope` — environment-side reference read. Returns the seeded CoordinatorScope; used to know the approval threshold, repair priority, and boiler sticker deadline.

**Walkthroughs (PM → WO with flyer checklist)**
7. `generate_pm_work_order` — creates the next WorkOrder from a PM (UpKeep PM behavior: PMs generate WOs on schedule). Copies title ("{PM name} — {occurrence label}"), location/asset, assignedToUser, checklist template (fresh ids, completed=false, value=null); sets `dueDate` = PM `nextOccurrence`, status `queued`; advances PM `nextOccurrence` by its `frequency`. Refuses `state_error` if an open/in_progress WO already exists for the PM's current occurrence (UpKeep avoids duplicate PM WOs), `not_found` for unknown pm_id.
8. `get_work_order` — GET /api/v1/work-orders/{id}. Returns full WO incl. checklist items; verifies walkthrough state.
9. `update_checklist_item` — records a flyer item reading/condition on a walkthrough WO (UpKeep PATCH work-order checklist). Params: `work_order_id`, `item_id`, `completed` (task items), `value` (number items), `note`. Sets `user` = caller and `dateCompleted` = now when marked complete; recording a `value` on a number item marks it complete. Refuses `not_found`; `validation_error` if item_type conflicts with supplied value/completed.
10. `log_meter_reading` — POST /api/v1/meters. Params: `meter_id`, `value` (number), `date` (default now), `notes`. Creates a MeterEntry, updates `asset.meterValue`. Refuses `not_found` for unknown meter, `validation_error` for non-numeric value. This records boiler temperature/pressure readings during the boiler-room walkthrough.

**Findings**
11. `create_finding` — captures an additional inspection finding (exit lights, handrails, restroom fixtures, door hardware, HVAC filters, boiler, other). Creates a corrective WorkOrder with customFields `finding_category`, `walkthrough_wo_id`, `severity`. Params: `location_id`, `category`, `severity` (low/medium/high/critical), `description`, `walkthrough_wo_id` (required — a finding must come from a walkthrough), `asset_id` optional. Returns the WO.

**Requests (volunteer)**
12. `create_request` — POST /api/v1/requests. Params: `title`, `description`, `requested_by_user` (volunteer user id), `location_id`, `asset_id`, `priority`. Creates request status `open`.
13. `list_requests` — GET /api/v1/requests. Params: `status`, `priority`, `location_id`.
14. `get_request` — GET /api/v1/requests/{id}. Shows `workOrder` link after conversion.
15. `update_request` — PATCH /api/v1/requests/{id}. Params: `status` (open→in_progress→closed; closed sets `dateCompleted`), `priority`, `assigned...` none. Refuses illegal transitions `state_error`.
16. `convert_request_to_work_order` — UpKeep "convert request to work order" behavior: creates a WorkOrder from the request (title/description/location/asset/priority), sets `request.workOrder`, request status → `in_progress`. Refuses `state_error` when the request is already closed or already converted.

**Work orders**
17. `update_work_order` — PATCH /api/v1/work-orders/{id}. Params: `status`, `priority`, `assigned_to_user`, `due_date`, `notes`, `completed_date`. Enforces lifecycle (below). Completing sets `dateCompleted` and `completedByUser`.
18. `list_work_orders` — GET /api/v1/work-orders. Params: `status`, `priority`, `location_id`, `asset_id`, `source` (walkthrough|request|finding — filters on customFields/request link).

**Parts & purchase orders**
19. `list_parts` — GET /api/v1/parts. Params: `category`, `location_id`, `below_min` (boolean). Returns on-hand quantities.
20. `create_purchase_order` — POST /api/v1/purchase-orders. Params: `title`, `description`, `vendor_id`, `ship_to_location_id`, `parts` (list of {part_id, quantity}), `notes`. Computes `costEstimate`. Applies CoordinatorScope approval path: total ≤ `self_approval_limit` (100.00) → status `approved`, `approvedByUser` = Antonio; total > limit → status `open` (pending administrator approval). Refuses `validation_error` for empty/invalid parts, `state_error` if any part id unknown.
21. `list_purchase_orders` — GET /api/v1/purchase-orders. Params: `status`, `vendor_id`.
22. `approve_purchase_order` — PATCH PO → `approved`. Approver must have role `administrator` (Ms. Delgado) — passing any other approver returns `state_error`; sets `approvedByUser`. Refuses if PO already received/cancelled.
23. `receive_purchase_order` — PATCH PO → `received` (all lines) or `partially_received` (partial quantities via `received_lines`); increments `part.quantity` per line; sets `dateCompleted` when fully received. Refuses `state_error` unless status is `approved`.

**Compliance & dashboard**
24. `get_boiler_compliance` — derived read over asset customFields + PM: last inspection date, sticker (issued/expiration month/expiration date), next inspection due (min of PM `nextOccurrence` and sticker expiration), days remaining, `overdue` (environment date > expiration), and open corrective WOs on the boiler. Refuses `not_found` for a non-boiler asset.
25. `get_maintenance_dashboard` — derived summary: environment date, open work orders by priority, open requests, open POs by status, boiler compliance block, overdue WOs, parts below min, walkthroughs due (PMs with `nextOccurrence` ≤ today). Verifies overall state.

## 5. State & Rules
- **Environment clock**: fixed at **2026-01-15** (local Eastern). All dates ISO 8601; datetimes ISO 8601 UTC in UpKeep bodies.
- **WorkOrder lifecycle** (UpKeep statuses): `queued → open → in_progress → closed`; from `open`/`in_progress` may go to `hold` or `needs_attention`, and back; `cancelled` terminal (UpKeep allows closing/cancelling from open states). `closed` requires `dateCompleted` (defaults to now) and sets `completedByUser`. Walkthrough WOs start `queued`; completing a walkthrough with failed flyer items is allowed (findings are separate corrective WOs, not auto-created).
- **PM generation**: `generate_pm_work_order` refuses while an open/in_progress WO from that PM's current occurrence exists; on success the PM's `nextOccurrence` advances by `frequency` (months/3 → +3 months; months/1 → +1; months/12 → +12).
- **Checklist items**: task items record `completed`; number items record `value` (numeric); both stamp `user`/`dateCompleted`. A number value may be flagged out-of-range (boiler temp outside 150–190 °F or pressure outside 12–25 psi → dashboard warning) but is not blocked (a walkthrough records facts).
- **Request lifecycle**: `open → in_progress → closed`; conversion to a WO is one-way (request `workOrder` set, status `in_progress`); closed or already-converted requests cannot be converted.
- **PO approval path** (CoordinatorScope): total ≤ $100.00 auto-approved by Antonio (manager); total > $100.00 must be approved by role `administrator` (Ms. Delgado) — `approve_purchase_order` enforces the role. Only `approved` POs can be received; receiving increments `part.quantity`; parts below `minQuantity` are flagged in the dashboard.
- **Boiler compliance**: sticker from last annual inspection (issued 2025-01-24, expires **2026-01-31** — the January sticker). `nextInspectionDue` = annual PM `nextOccurrence` (2026-01-24); `overdue` when environment date > sticker expiration. **Recovery path**: completing the "Annual Boiler Inspection" WO (via `update_work_order` status `closed`, `completed_date`) simulates the licensed inspection — it sets asset customFields `lastInspectionDate` = completed date, `nextInspectionDate` = +12 months, updates the sticker, and resets the annual PM `nextOccurrence`; `get_boiler_compliance` then shows the renewed deadline.
- **Scope enforcement**: `repair_priority_threshold = high` — assigning/creating WOs at `critical`/`urgent` priority sets a dashboard flag `needs_contractor` (life-safety/emergency beyond in-house scope); findings at severity `critical` create WOs at priority `critical`. `weekly_hours = 20` is reported and enforced as a soft constraint: cumulative open-WO `estimatedDuration` > 20 in a week triggers a dashboard `scheduling_overload` warning.
- **Cross-entity**: findings always link `walkthrough_wo_id` (must reference an existing walkthrough WO at the same location, else `validation_error`); completing a finding does not complete the walkthrough. Assets can be referenced by multiple WOs; retiring an asset (not exposed) is out of scope. Unknown ids → `not_found`; enum violations → `validation_error`; lifecycle violations → `state_error` (all UpKeep-style JSON errors).

## 6. Reference Data
**Users (6)**: 1 System (system); 2 Ms. Delgado — administrator, Board President; 3 Antonio Rivera — manager, Maintenance Coordinator; 4 Earl T. — viewer, Volunteer; 5 Marge H. — viewer, Volunteer; 6 Sam K. — viewer, Volunteer.

**Locations (6)**: 1 Northside Senior Center (NSC-1, parent); 2 Community Room (COMM-1); 3 Dining Hall (DINING-1); 4 Boiler Room (BOILER-1); 5 Restrooms (REST-1); 6 Supply Closet (SUPPLY-1).

**Assets (3)**: 10 Main Hot Water Boiler (Boiler Room, AERCO VFC 399, serial CLE-88912, category Boiler, customFields lastInspectionDate=2025-01-24, nextInspectionDate=2026-01-31, inspectionCertificate=DOB-BOI-2025-0117); 11 Dining Hall HVAC Package Unit (Dining Hall, category HVAC); 12 Community Room HVAC Package Unit (Community Room, category HVAC).

**Meters (3)**: 30 Boiler Water Temperature (°F) on asset 10; 31 Boiler Water Pressure (psi) on asset 10; 32 Boiler Run Hours (hrs) on asset 10.

**PMs (5)**: 21 Community Room Walkthrough (location 2, months/3, nextOccurrence 2026-01-15); 22 Dining Hall Walkthrough (location 3, months/3, nextOccurrence 2026-01-15); 23 Boiler Room Walkthrough (location 4, months/3, nextOccurrence 2026-01-15); 20 Monthly Boiler Room Check (asset 10, months/1, nextOccurrence 2026-01-20); 24 Annual Boiler Inspection (asset 10, months/12, nextOccurrence 2026-01-24). Assigned to Antonio.

**Flyer (walkthrough checklist template — PM checklists)**:
- *Community Room*: Exit light above north door — operational (task); Exit light above south door — operational (task); Handrail on stage steps — secure (task); Restroom fixtures — no leaks (task); Main entry door hardware — operates smoothly (task); Thermostat set point °F (number); HVAC filter — clean (task); Ceiling tiles — no water stains (task).
- *Dining Hall*: Exit light above serving line — operational (task); Handrail at ramp — secure (task); Restroom fixtures — no leaks (task); Kitchen door hardware — operates (task); HVAC filter — clean (task); Thermostat set point °F (number); Tables/chairs — no visible damage (task).
- *Boiler Room*: Boiler water temperature °F (number); Boiler water pressure psi (number); Boiler inspection sticker present (task); Sticker expiration — January 2026 (task); Pressure relief valve — no discharge (task); Floor drain — clear (task); No gas odor (task); Exhaust vent — unobstructed (task).

**Finding categories (7)**: exit_light, handrail, restroom_fixture, door_hardware, hvac_filter, boiler, other.

**Volunteer requests (5, seeded open)**: 701 Dining hall chair with broken leg (Marge H., Dining Hall, medium); 702 Men's restroom sink slow drain (Earl T., Restrooms, medium); 703 Community room projector won't turn on (Sam K., Community Room, high); 704 Handrail loose on dining ramp (Marge H., Dining Hall, high); 705 Exit light bulb flickering above serving line (Earl T., Dining Hall, low).

**Parts (10)** (id, name, partNumber, category, qty, min, cost, vendor): 1001 20x20x1 MERV-8 HVAC filter, F20020-M8, HVAC Supplies, 12/4, $18.00, ABC Supply; 1002 16x20x1 MERV-8 HVAC filter, F16020-M8, HVAC Supplies, 10/4, $15.00, ABC Supply; 1003 LED exit light bulb 9W, EXIT-LED9, Electrical, 6/2, $8.00, Ace Hardware; 1004 Toilet flapper kit, FLP-2, Plumbing, 1/4, $11.00, Ace Hardware; 1005 Grade 1 door closer, DC-6891, Hardware, 2/1, $65.00, ABC Supply; 1006 Handrail bracket, HRB-4, Hardware, 8/4, $6.00, Ace Hardware; 1007 Pressure relief valve 3/4", PRV-34, Plumbing, 1/1, $42.00, City Boiler Service; 1008 Boiler gauge glass kit, GGK-1, Boiler, 0/1, $28.00, City Boiler Service; 1009 Non-slip tape 2"x60', NST-2, Hardware, 5/2, $9.00, Ace Hardware; 1010 Chair glides pack, GL-50, Furniture, 3/2, $12.00, Ace Hardware.

**Vendors (4)**: 3 ABC Supply; 4 City Boiler Service (licensed boiler contractor — used for the annual inspection); 5 Ace Hardware; 6 Electrical Wholesalers.

**Priority/status enums**: WO priority low|medium|high|critical|urgent; WO status queued|open|hold|in_progress|closed|needs_attention; request status open|in_progress|closed; PO status draft|open|approved|partially_received|received|cancelled; asset status active|inactive|retired|pending; checklist item_type task|text|number|date|image.

## 7. Response Examples
Verbatim UpKeep-style JSON (camelCase).

**list_locations — success** (discover room ids):
```json
{
  "results": [
    {"id": 1, "name": "Northside Senior Center", "description": "Parent location", "code": "NSC-1", "parentLocation": null, "users": [], "customFields": []},
    {"id": 2, "name": "Community Room", "description": "Main program and activity room", "code": "COMM-1", "parentLocation": {"id": 1, "name": "Northside Senior Center"}, "users": [], "customFields": []},
    {"id": 3, "name": "Dining Hall", "description": "Meal service room", "code": "DINING-1", "parentLocation": {"id": 1, "name": "Northside Senior Center"}, "users": [], "customFields": []},
    {"id": 4, "name": "Boiler Room", "description": "Mechanical room housing the main boiler", "code": "BOILER-1", "parentLocation": {"id": 1, "name": "Northside Senior Center"}, "users": [], "customFields": []},
    {"id": 5, "name": "Restrooms", "description": "Public restrooms", "code": "REST-1", "parentLocation": {"id": 1, "name": "Northside Senior Center"}, "users": [], "customFields": []},
    {"id": 6, "name": "Supply Closet", "description": "Parts and supplies storage", "code": "SUPPLY-1", "parentLocation": {"id": 1, "name": "Northside Senior Center"}, "users": [], "customFields": []}
  ],
  "pagination": {"limit": 20, "offset": 0, "count": 6}
}
```

**generate_pm_work_order — success** (creates a Community Room walkthrough WO with the flyer checklist):
```json
{
  "id": 501,
  "title": "Community Room Walkthrough — Q1 2026",
  "description": "Quarterly walkthrough per the January flyer, with Ms. Delgado",
  "status": "queued",
  "priority": "medium",
  "asset": null,
  "location": {"id": 2, "name": "Community Room"},
  "assignedToUser": {"id": 3, "name": "Antonio Rivera"},
  "createdByUser": {"id": 1, "name": "System"},
  "completedByUser": null,
  "dateCreated": "2026-01-15T09:00:00.000Z",
  "dateCompleted": null,
  "dueDate": "2026-01-31",
  "estimatedDuration": 1.5,
  "costEstimate": 0,
  "checklist": [
    {"id": 5001, "name": "Exit light above north door — operational", "description": "Press test button; confirm illumination", "itemType": "task", "completed": false, "value": null, "user": null, "dateCompleted": null},
    {"id": 5002, "name": "Thermostat set point (°F)", "description": "Record the thermostat reading", "itemType": "number", "completed": false, "value": null, "user": null, "dateCompleted": null},
    {"id": 5003, "name": "HVAC filter — clean", "description": "Inspect filter, note dust/debris", "itemType": "task", "completed": false, "value": null, "user": null, "dateCompleted": null}
  ],
  "parts": [],
  "meterValue": null,
  "notes": "Walkthrough with Ms. Delgado",
  "customFields": [{"fieldName": "walkthroughType", "fieldValue": "quarterly"}],
  "request": null
}
```
**refusal**: `{"error": "state_error", "message": "An open work order already exists for this PM occurrence"}`

**update_checklist_item — success** (record a reading and a condition):
```json
{
  "work_order_id": 501,
  "updated_items": [
    {"id": 5002, "name": "Thermostat set point (°F)", "itemType": "number", "value": 68, "completed": true, "user": {"id": 3, "name": "Antonio Rivera"}, "dateCompleted": "2026-01-15T09:12:00.000Z"},
    {"id": 5003, "name": "HVAC filter — clean", "itemType": "task", "completed": false, "user": {"id": 3, "name": "Antonio Rivera"}, "dateCompleted": "2026-01-15T09:12:00.000Z"}
  ]
}
```

**log_meter_reading — success** (boiler water temperature during the boiler-room walkthrough):
```json
{
  "id": 1200,
  "name": "Boiler Water Temperature",
  "unitOfMeasurement": "°F",
  "value": 171.0,
  "date": "2026-01-15T08:30:00.000Z",
  "user": {"id": 3, "name": "Antonio Rivera"},
  "asset": {"id": 10, "name": "Main Hot Water Boiler"},
  "meter": {"id": 30, "name": "Water Temperature", "unitOfMeasurement": "°F"},
  "notes": "Recorded during boiler room walkthrough"
}
```

**create_finding — success** (exit light failed during Community Room walkthrough; creates corrective WO):
```json
{
  "id": 520,
  "title": "Exit light above north door — not illuminated",
  "description": "During Community Room walkthrough the exit light above the north door failed its test button check.",
  "status": "open",
  "priority": "critical",
  "asset": null,
  "location": {"id": 2, "name": "Community Room"},
  "assignedToUser": {"id": 3, "name": "Antonio Rivera"},
  "createdByUser": {"id": 3, "name": "Antonio Rivera"},
  "dateCreated": "2026-01-15T09:20:00.000Z",
  "dueDate": "2026-01-16",
  "checklist": [],
  "customFields": [
    {"fieldName": "finding_category", "fieldValue": "exit_light"},
    {"fieldName": "walkthrough_wo_id", "fieldValue": "501"},
    {"fieldName": "severity", "fieldValue": "critical"}
  ],
  "request": null
}
```

**create_request — success** (volunteer submission) and **convert_request_to_work_order — success**:
```json
{
  "id": 710,
  "title": "Community room projector won't turn on",
  "description": "Projector used for afternoon movies is dead; no power light.",
  "status": "open",
  "priority": "high",
  "asset": null,
  "location": {"id": 2, "name": "Community Room"},
  "requestedByUser": {"id": 6, "name": "Sam K."},
  "createdByUser": {"id": 6, "name": "Sam K."},
  "dateCreated": "2026-01-15T10:05:00.000Z",
  "dateCompleted": null,
  "workOrder": null
}
```
After conversion, `get_request` returns `"status": "in_progress", "workOrder": {"id": 525, "title": "Community room projector won't turn on"}`.

**create_purchase_order — success** (below $100 → auto-approved by Antonio) and **approve_purchase_order — success** (over $100 → requires Ms. Delgado):
```json
{
  "id": 901,
  "title": "Q1 HVAC filter restock",
  "description": "Filters for dining hall and community room units",
  "status": "approved",
  "vendor": {"id": 3, "name": "ABC Supply"},
  "shipTo": {"id": 6, "name": "Supply Closet"},
  "costEstimate": 132.00,
  "parts": [
    {"id": 1001, "name": "20x20x1 MERV-8 HVAC filter", "quantity": 4, "unitCost": 18.00, "totalCost": 72.00},
    {"id": 1002, "name": "16x20x1 MERV-8 HVAC filter", "quantity": 4, "unitCost": 15.00, "totalCost": 60.00}
  ],
  "createdByUser": {"id": 3, "name": "Antonio Rivera"},
  "approvedByUser": {"id": 2, "name": "Ms. Delgado"},
  "dateCreated": "2026-01-10T11:20:00.000Z",
  "dateCompleted": null
}
```
**approve_purchase_order refusal**: `{"error": "state_error", "message": "PO totals above $100.00 require an administrator approver"}`

**get_boiler_compliance — success** (deadline vs January sticker, environment date 2026-01-15):
```json
{
  "asset": {"id": 10, "name": "Main Hot Water Boiler"},
  "lastInspectionDate": "2025-01-24",
  "sticker": {"issuedDate": "2025-01-24", "expirationMonth": "January", "expirationYear": 2026, "expirationDate": "2026-01-31"},
  "nextInspectionDue": "2026-01-24",
  "daysRemaining": 9,
  "overdue": false,
  "inspectionPm": {"id": 24, "name": "Annual Boiler Inspection", "nextOccurrence": "2026-01-24", "status": "active"},
  "openCorrectiveWorkOrders": 1
}
```

**get_coordinator_scope — success**:
```json
{
  "coordinator": {"id": 3, "name": "Antonio Rivera", "role": "manager", "jobTitle": "Maintenance Coordinator"},
  "weeklyHours": 20,
  "repairPriorityThreshold": "high",
  "partsApprovalPath": {"selfApprovalLimit": 100.00, "requiredApproverRole": "administrator", "requiredApprover": "Ms. Delgado"},
  "startDate": "2026-01-05",
  "boilerStickerExpiration": "2026-01-31"
}
```

**get_maintenance_dashboard — success** (verifies state after a walkthrough and a finding):
```json
{
  "clock": "2026-01-15T09:20:00-05:00",
  "openWorkOrders": {"total": 3, "byPriority": {"low": 0, "medium": 1, "high": 1, "critical": 1, "urgent": 0}},
  "openRequests": 4,
  "openPurchaseOrders": {"draft": 0, "open": 1, "approved": 1, "partially_received": 0, "received": 0, "cancelled": 0},
  "boiler": {"inspectionDeadline": "2026-01-31", "daysRemaining": 16, "overdue": false},
  "overdueWorkOrders": 0,
  "needsContractor": 1,
  "schedulingOverload": false,
  "partsBelowMin": [{"id": 1004, "name": "Toilet flapper kit", "quantity": 1, "minQuantity": 4}],
  "walkthroughsDue": [
    {"pmId": 21, "name": "Community Room Walkthrough", "nextOccurrence": "2026-01-15"},
    {"pmId": 22, "name": "Dining Hall Walkthrough", "nextOccurrence": "2026-01-15"},
    {"pmId": 23, "name": "Boiler Room Walkthrough", "nextOccurrence": "2026-01-15"}
  ]
}
```

**Error shapes (all tools)**:
```json
{"error": "not_found", "message": "Work order not found"}
{"error": "validation_error", "message": "checklist item item_type number requires a numeric value"}
{"error": "state_error", "message": "Cannot convert a closed request to a work order"}
```

**Sources**: UpKeep CMMS REST API v1 reference (https://apidocs.upkeep.com) and UpKeep support articles on Work Orders/statuses and priorities, Requests, PMs, Checklists (item types/values), Parts, Purchase Order approval workflow, Meters, and custom fields (https://support.upkeep.com). NYC DOB annual boiler inspection and certificate/sticker rule (https://www.nyc.gov/site/buildings/business/boiler-inspection.page). Environment-side derived/workspace-config tools follow the precedent of ProSchedulerDC `get_booking_policy` and StormClaimFieldWorkspace `get_dashboard`.
