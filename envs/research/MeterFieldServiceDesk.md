# MeterFieldServiceDesk — Environment Specification

## 1. Direction

**MeterFieldServiceDesk** is the field-services system of record for a mid-size municipal water utility (~58,000 metered services): the meter-as-asset inventory per service address, the bimonthly route read cycles and their validation/export gate, consumption alerts, and the dispatch lifecycle of field service orders (re-read, leak, meter swap, meter accuracy test, connect/disconnect/restore) with crews, appointments and completion records. It fills the gap left by the catalogue's utility/water entries — `WaterRightsDesk` (appropriation of water), `NpdesPermitComplianceDesk` (discharge compliance) and `BuildingPortfolioBenchmarkingDesk` (consumption benchmarking) all stop short of the *metered-distribution field operation*: no existing environment owns a read cycle that must be validated and exported, a meter's test-due obligation, a crew's daily schedule, or the completion record that makes a disconnect legal.

*(Direction is the user-provided target; the environment is built self-contained, and only this system is built in this run.)*

## 2. Overview

The desk operates the physical metering layer of one water utility against a single simulated clock (`DeskProfile.today = 2026-05-14`). The spine is shared with the (separate) billing system by convention only: `ServiceAddress` carries the account/customer projection, and `Meter` carries the asset id and route/sequence that billing keys on. The utility's own state lives here: `MeterRoute` → `ReadCycle` → `MeterRead` (recorded from AMI network, drive-by radio or manual route, exception-screened, validated, then *exported* to billing as a locked batch); `ConsumptionAlert` (continuous flow, high consumption, stopped meter) inbound from the AMI head-end; `ServiceOrder` → `Appointment` → `FieldServiceEvent` → completion, executed by `Crew`s holding capability tags; `MeterInstallationRecord` (meter-at-address history), `EndpointDevice` (AMI/AMR radio), and `MeterTest` (accuracy tests under the periodic test program). Every dated obligation (read window, export deadline, order SLA, restoration clock, apparatus test due, appointment reminder, no-access follow-up) is derived on demand from `DeskProfile.today`, `policy_windows` and the utility holiday calendar — never stored.

## 3. Entities

Field convention: snake_case, ISO-8601 dates (`YYYY-MM-DD`), timestamps with the desk's UTC−04:00/−05:00 offset, money in USD, consumption stored in **gallons** and reported in **ccf** (1 ccf = 748.05 gal), which is how municipal water utilities meter in gallons but bill in hundreds of cubic feet (AWWA M6 / M22 register-and-billing conventions; Oracle Utilities CC&B device/read resource naming).

### 3.1 DeskProfile (singleton)
Purpose: identity, digest, the single clock, and every policy window the derived deadlines read.
| field | type | constraints | default | description |
|---|---|---|---|---|
| profile_id | string | fixed | `FSD-001` | Desk identity |
| utility_name | string | fixed | `Cedar Ridge Water Works` | Utility of record |
| pwsid | string | fixed, `[A-Z]{2}\d{7}` | `NY3310742` | Public water system id (SDWA), for cross-reference only — SDWA compliance is *not* owned here |
| service_area_name | string | — | `Cedar Ridge / North Hollow Service Area` | Territory |
| account_count | int | — | `58412` | Total service accounts in the shared projection |
| metered_service_count | int | — | `57188` | Active metered services |
| base_currency | string | fixed | `USD` | Money unit |
| reading_units | string | enum | `gallons` | Meter register unit |
| billing_units | string | fixed | `ccf` | Converted unit for export |
| gallons_per_ccf | number | fixed | `748.05` | Conversion constant |
| time_zone | string | fixed | `America/New_York` | Offset for all timestamps |
| billing_frequency_months | int | 1–3 | `2` | Bimonthly cycle: ~half the routes are read each month |
| today | date | fixed clock | `2026-05-14` | Sole source of "now" |
| policy_windows | object | see §5 | — | All SLA/window constants |
| holiday_calendar | array | 14 rows | see §6 | Utility holidays (blackout days derive from it) |

### 3.2 ReferenceTable
Purpose: read-only controlled vocabularies that validate every enumerated input (`table`, `query`, `total_results`, `items` shape).

### 3.3 ServiceAddress
Purpose: the premise the crew drives to; carries the shared billing projection (account/customer) and the physical/access facts that gate completion.
| field | type | constraints | default | description |
|---|---|---|---|---|
| service_address_id | string | PK, `SA-\d{9}` | — | Premise id |
| account_id | string | `AC-\d{7}`, projection (read-only here) | — | Billing account |
| customer_name | string | projection | — | Account holder of record |
| account_status | enum | `active, final, collections, closed` | `active` | Projection flag; `collections` drives disconnect orders |
| premise_type | enum | `residential, commercial, industrial, municipal, multi_family, fire_service` | `residential` | Occupancy class |
| street_number, street_name, street_suffix, unit | string | — | — | Address lines |
| city, state, postal_code | string | — | — | Jurisdiction |
| subdivision / lot_number / parcel_id | string | — | — | Plat reference |
| latitude / longitude | number | −90..90 / −180..180 | — | Geocode for routing |
| route_code | string | FK MeterRoute.route_code | — | Read route |
| route_sequence | int | 1..n | — | Walking order within route |
| address_status | enum | `active, active_unoccupied, under_construction, vacant_lot, demolished` | `active` | Premise lifecycle |
| occupancy | enum | `occupied, vacant, seasonal` | `occupied` | Drives zero-use tolerance |
| service_status | enum | `in_service, off_for_nonpayment, off_customer_request, off_vacant, restricted_flow, pending_connection` | `in_service` | Water service state at the premises |
| service_line_size_inches | number | 0.625–8 | — | Service line size (AWWA M22) |
| service_line_material | enum | `copper, galvanized_steel, lead, brass, HDPE, PVC, PEX, unknown` | `unknown` | Needed by `service_line_inspection` orders |
| curb_stop_status | enum | `operable, stiff, inoperable, buried_unknown` | `operable` | AWWA C800 curb stop state |
| meter_id | string | FK Meter, nullable | — | Current in-service meter |
| access_notes | string | — | — | Gate code, meter location, dog |
| access_restrictions | array[string] | enum of `locked_gate, dog_on_premises, indoors_access_required, pit_cover_bolted, key_required` | `[]` | Explains no-access completions |
| last_read_date / last_read_value | date / number | — | — | Denormalised for the route worklist |
| open_order_count | int | derived | `0` | Workload view |
| created_at / updated_at | timestamp | — | — | — |

### 3.4 Meter
Purpose: the metering asset; the only object that can be read, tested, swapped, retired — and whose `next_test_due_date` is a statutory obligation.
| field | type | constraints | default | description |
|---|---|---|---|---|
| meter_id | string | PK, `MTR-\d{7}` | — | Asset id (shared with billing) |
| serial_number | string | unique | — | Manufacturer serial |
| manufacturer | string | FK ref `meter_models` | — | e.g. `Badger Meter` |
| model | string | FK ref `meter_models` | — | e.g. `Recordall M35` |
| meter_type | enum | `positive_displacement, multijet, turbine, compound, propeller, ultrasonic, fire_service` | — | AWWA C700/701/702/703/704/708/710 type |
| meter_size_inches | number | 0.625, 0.75, 1, 1.5, 2, 3, 4, 6, 8 | — | Meter size |
| register_units | enum | `gallons, cubic_feet, cubic_meters` | `gallons` | Register unit |
| register_digits | int | 5–9 | `6` | Rollover capacity 10^digits |
| multiplier | number | >0 | `1` | Register-to-unit multiplier (compound/turbine registers) |
| service_address_id | string | FK, nullable when in stock | — | Install location |
| route_code / route_sequence | string / int | inherited from address | — | Read assignment |
| install_date | date | ≤ today | — | Current installation |
| install_reading | number | ≥0 | — | Reading at installation (baseline for the first read) |
| last_reading_date / last_reading_value / last_read_type | date / number / enum | derived | — | Last accepted read |
| status | enum | `in_stock_new, in_service, removed_to_shop, in_test_bench, damaged, condemned_scrapped, lost_or_stolen` | `in_stock_new` | Asset state |
| condition | enum | `new, serviceable, marginal, unserviceable` | `new` | Shop grading |
| seal_number | string | 6–10 chars | — | Tamper seal |
| seal_installed_date | date | — | — | — |
| endpoint_id | string | FK EndpointDevice, nullable | — | Radio/AMI endpoint |
| endpoint_type | enum | `amr_radio, ami_mesh, ami_cellular, ami_remote_disconnect, manual_only` | `manual_only` | Read acquisition channel |
| remote_shutoff_capable | bool | derived from endpoint_type | `false` | AMI valve |
| last_test_date | date | — | — | Last accuracy test |
| next_test_due_date | date | = last_test_date + interval(size) | — | Statutory test obligation |
| test_interval_years | number | 2–10 | by size (§6) | Program interval |
| purchase_date / purchase_cost_usd | date / number | — | — | Capital record |
| notes | string | — | — | — |
| created_at / updated_at | timestamp | — | — | — |

### 3.5 EndpointDevice
Purpose: the AMI/AMR device that is the read and alert source; its failures generate alerts and order types.
| field | type | description |
|---|---|---|
| endpoint_id (PK, `EP-\d{8}`) | string | Device id |
| meter_id (FK) | string | Bound meter |
| manufacturer / model / serial_number | string | e.g. `Itron 100W`, `Badger ORION`, `Sensus FlexNet` |
| endpoint_type | enum (`amr_radio, ami_mesh, ami_cellular, ami_remote_disconnect`) | Technology |
| install_date | date | — |
| firmware_version | string | — |
| transmit_interval_minutes | int | 60 / 240 / 1440 by type |
| last_transmission_at | timestamp | Last contact |
| signal_strength_dbm | int | −50..−120 |
| battery_level_percent | int | 0–100 |
| status | enum (`active, offline, low_battery, failed, removed, replaced`) | Device state |
| last_alarm_code | string | e.g. `CONTINUOUS_FLOW` |

### 3.6 MeterRoute
Purpose: the route/book/cycle definition that scheduled reads hang from.
| field | type | description |
|---|---|---|
| route_id (PK, `RTE-\d{2}`) / route_code (`R14`) / book_number (`B07`) | string | Route identity |
| cycle_code | string | Billing-cycle code (`C03`) |
| frequency_months | int | 1, 2 or 3 (route may differ from utility default) |
| reads_per_year | int | derived (12 / 6 / 4) |
| sequence_from / sequence_to | int | Meter position range |
| meter_count / active_meter_count | int | Route size |
| read_window_start_day / read_window_end_day | int | Days of month the route is read |
| assigned_crew_id | string | Default crew |
| last_read_date / next_scheduled_read_date | date | Cycle cursor |
| status | enum (`active, suspended, retired`) | Suspended routes block `schedule_read_cycle` |
| service_area_section | string | e.g. `North Hollow West` |

### 3.7 ReadCycle
Purpose: one route × one period read run, with the export gate that gates billing.
| field | type | description |
|---|---|---|
| cycle_id (PK, `RC-YYYY-MM-R14`) | string | Cycle id |
| route_id / route_code / cycle_code | string | Route being read |
| period_label | string | `2026-05/06` |
| period_start / period_end | date | Service period the reads cover |
| scheduled_read_date | date | Planned read day |
| read_window_start / read_window_end | date | `scheduled_read_date` … `+ policy_windows.read_window_days` |
| export_due_date | date | `read_window_end + read_export_deadline_days`, next business day |
| status | enum (`scheduled, in_progress, reads_complete, validated, exported`) | Lifecycle |
| reads_expected / reads_received / reads_estimated | int | Progress |
| exception_count / unresolved_exception_count | int | Export blocker |
| exported_at / billing_batch_reference | timestamp / string | `BR-2026-05-C03-R14` on export |
| closed_at | timestamp | Set at export |

### 3.8 MeterRead
Purpose: the reading record — the unit of value the desk produces and exports.
| field | type | description |
|---|---|---|
| read_id (PK, `RD-YYYY-MM-\d{7}`) | string | Read id |
| cycle_id (FK) / route_code / service_address_id / account_id / meter_id | string | Context |
| read_date | date | Inside or outside the window (outside ⇒ exception) |
| read_source | enum (`ami_network, amr_drive_by, handheld_route, manual_field_entry, customer_supplied, estimated`) | Acquisition channel |
| read_type | enum (`actual, estimated, reread, final, initial, no_read, zero_use, meter_change`) | Read nature |
| register_reading | number | Odometer value, ≥0 |
| prior_register_reading / prior_read_date | number / date | Baseline used |
| multiplier | number | Copied from meter |
| consumption_units (gallons) / consumption_billing_units (ccf) | number | `(reading − prior) × multiplier`; ccf = gallons/748.05 rounded |
| reading_days / average_daily_use_gallons | int / number | Consumption rate |
| expected_consumption / variance_percent | number | Trailing-average expectation |
| exception_codes | array[string] | From `read_exception_codes` |
| status | enum (`pending, exception, validated, exported, superseded, rejected`) | Read lifecycle |
| superseded_by_read_id | string | Amendment chain |
| service_order_id | string | Set for special reads (reread/final/initial) |
| reader_crew_id / entered_by | string | Attribution |
| notes / created_at / updated_at | string / timestamp | — |

### 3.9 ConsumptionAlert
Purpose: inbound AMI/analysis signal that becomes service work (continuous flow, stopped meter, tamper).
| field | type | description |
|---|---|---|
| alert_id (PK, `AL-YYYY-MM-\d{6}`) | string | Alert id |
| meter_id / service_address_id / account_id | string | Subject |
| alert_type | enum (`continuous_flow, high_consumption, reverse_flow, zero_consumption, meter_stopped, endpoint_offline, low_battery, tamper_detected`) | Signal |
| detected_at | timestamp | When raised |
| source | enum (`ami_network, billing_analysis, customer_report, field_discovery`) | Origin |
| severity | enum (`info, warning, critical`) | Priority mapping |
| observed_value / threshold / window_hours | number | Evidence |
| status | enum (`open, under_review, order_created, resolved, dismissed`) | Lifecycle |
| resolution_code | string | From ref `alert_resolution_codes` |
| service_order_id | string | Linked order when converted |
| resolved_at / notes | timestamp / string | — |

### 3.10 ServiceOrder
Purpose: the dispatch unit and the desk's core lifecycle object.
| field | type | description |
|---|---|---|
| service_order_id (PK, `SO-\d{6}`) / order_number | string | Order id |
| order_type | enum (16 values, §6) | What the crew does |
| priority | enum (`emergency, urgent, routine, program`) | SLA class |
| service_order_source | enum (`customer_contact_center, billing_system, collections, ami_alert, field_discovery, compliance_program, preventive_program, municipal_311`) | Origin |
| status | enum (`open, assigned, dispatched, on_site, completed, unable_to_complete, cancelled`) | Lifecycle |
| service_address_id / account_id / meter_id | string | Subject |
| description / customer_reported_issue | string | Free text |
| requested_date | date | Earliest acceptable date |
| due_at | timestamp | Derived: created_at + SLA (business-hours rules for routine) |
| scheduled_date | date | Dispatch date |
| appointment_window_start / appointment_window_end / appointment_type | timestamp / timestamp / enum (`am, pm, exact, all_day, no_appointment`) | Time commitment |
| assigned_crew_id / assigned_technician_id | string | Dispatch |
| required_capabilities | array[string] | Derived from order_type |
| attempts_count | int | No-access attempts |
| first_dispatch_at / arrived_at / completed_at / cancelled_at | timestamp | Milestones |
| completion_code | enum (24 values, §6) | Outcome |
| work_performed / findings | string | Narrative of record |
| labor_hours | number | — |
| parts_used | array[{part_code, description, quantity, unit_cost_usd}] | Material |
| meter_read_id | string | Read produced by the order |
| removed_meter_id / removed_meter_final_reading | string / number | Swap/removal side |
| installed_meter_id / installed_meter_initial_reading / new_seal_number / new_endpoint_id | string / number / string / string | Swap/installation side |
| leak_location_code / leak_side / leak_flow_gallons_per_day | enum (`utility, customer, unknown`) / number | Leak findings |
| willingness_to_pay? — *not modelled (billing's)* | — | — |
| authorization_reference / notice_served_date | string / date | **Required** for `turn_off`, `restricted_flow`, `turn_on` |
| premise_contact_name | string | Who met the crew (disconnect evidence) |
| follow_up_required / follow_up_order_type / follow_up_order_id / follow_up_due_date | bool / enum / string / date | Follow-up chain |
| related_order_id | string | Re-read ↔ original, recheck ↔ leak |
| photo_refs | array[string] | Field evidence |
| created_by / created_at / updated_at | string / timestamp / timestamp | — |
| unable_to_complete_reason | string | Free text when status is `unable_to_complete` |

### 3.11 Appointment
Purpose: the customer-facing time commitment with its own reschedule/miss lifecycle and reminder clock.
| field | type | description |
|---|---|---|
| appointment_id (PK, `AP-YYYY-MM-\d{5}`) | string | Appointment id |
| service_order_id (FK) | string | Order |
| appointment_date | date | Business day only |
| window_start / window_end | timestamp | From `appointment_windows` ref |
| window_type | enum (`am, pm, exact, all_day`) | — |
| status | enum (`scheduled, confirmed, rescheduled, met, missed, cancelled`) | Lifecycle |
| customer_notified / notification_channel / notified_at | bool / enum (`phone, email, sms, door_hanger`) / timestamp | — |
| reminder_due_at | timestamp | `window_start − appointment_reminder_hours` |
| rescheduled_from_appointment_id / reschedule_count | string / int | Chain |
| missed_reason | string | Required when `missed` |

### 3.12 Crew
| field | type | description |
|---|---|---|
| crew_id (PK, `CRW-\d{2}`) / crew_code / crew_name | string | Crew identity |
| crew_type | enum (`meter_services, field_service_leak, distribution_maintenance, valve_crew, contractor_meter, standby_emergency`) | Crew class |
| supervisor_name | string | — |
| home_yard | string | Depot |
| work_days | array[string] | e.g. `["Mon","Tue","Wed","Thu","Fri"]` |
| shift_start / shift_end | time | `07:00` / `15:30` |
| capability_tags | array[string] | 16 tags, §6 |
| certifications | array[{name, expires_date}] | e.g. confined-space, backflow tester |
| status | enum (`on_duty, off_duty, on_leave, standby`) | Availability |
| vehicle_id / vehicle_type | string / enum (`pickup, service_truck, vac_truck, valve_truck`) | Asset |
| assigned_route_codes | array[string] | Read routes owned |
| max_daily_orders / open_order_count / scheduled_today_count | int | Capacity rule inputs |

### 3.13 MeterInstallationRecord
Purpose: meter-at-address history; the audit trail for every install/removal/swap.
| field | type | description |
|---|---|---|
| installation_id (PK, `MI-\d{7}`) | string | Record id |
| service_address_id / meter_id | string | Subject |
| action | enum (`install, swap_in, swap_out, remove`) | Direction |
| effective_date | date | — |
| initial_reading / final_reading | number | Boundary readings (0 or meter value) |
| seal_number / endpoint_id | string | As-installed |
| performed_by_order_id / performed_by_crew_id | string | Attribution |
| reason_code | enum (`new_service, meter_swap, accuracy_failure, stopped_meter, vacancy_removal, damage, program_replacement, final_read_removal`) | Why |
| notes / created_at | string / timestamp | — |

### 3.14 MeterTest
Purpose: accuracy test under the periodic program or a customer request; source of the test-due obligation and the replacement trigger (AWWA M6; state commission periodic-test rules).
| field | type | description |
|---|---|---|
| test_id (PK, `MT-YYYY-\d{6}`) | string | Test id |
| meter_id / service_address_id | string | Meter under test |
| test_date | date | — |
| test_type | enum (`bench, field_test_kit, removed_meter, in_service_verification`) | Method |
| test_reason | enum (`periodic_program, customer_complaint_high_bill, customer_request, stopped_meter_report, leak_survey_finding, damage_investigation, post_repair_verification, new_meter_acceptance`) | Trigger |
| test_bench_id / tested_by_crew_id / tested_by | string | Where/who |
| flow_rates_tested_gpm | array[number] | low / normal / high flow points |
| low_flow_accuracy_percent / normal_flow_accuracy_percent / high_flow_accuracy_percent | number | Signed error % |
| tolerance_percent | number | Default `policy_windows.meter_accuracy_tolerance_percent` |
| result | enum (`passed, failed_low_flow, failed_normal_flow, failed_high_flow, unable_to_test`) | Determination |
| disposition | enum (`returned_to_service, adjusted_and_reinstalled, replaced, condemned_scrapped, pending_replacement`) | Action taken |
| customer_requested / test_fee_usd / fee_credited_to_customer | bool / number / bool | Customer-request test rules (credit when the meter is found inaccurate; billing consumes this) |
| replacement_order_id / certificate_number / notes | string / string / string | — |

### 3.15 FieldServiceEvent (append-only)
Purpose: proves every state advance; the compliance sweep cross-checks it.
`event_id (FS-\w{10})`, `entity_type (service_order, appointment, meter_read, read_cycle, consumption_alert, meter, endpoint)`, `entity_id`, `service_order_id`, `meter_id`, `event_type (order_created, assigned, rescheduled, dispatched, en_route, on_site, no_access_attempt, order_completed, order_cancelled, read_recorded, read_amended, read_exception_resolved, cycle_scheduled, cycle_exported, meter_installed, meter_removed, endpoint_replaced, alert_resolved, test_recorded)`, `occurred_at`, `actor_id (crew or operator)`, `notes`, `recorded_at`.

### 3.16 Deadline (derived, never stored)
`deadline_id`, `category` (see §5), `subject_type`, `subject_id`, `obligation`, `basis_field`, `basis_at`, `due_at`, `days_remaining` / `hours_remaining`, `status (on_track, due_soon, overdue, met, missed)`, `consequence`, `citation`.

## 4. Tools (29)

### Profile & reference
1. **get_field_service_profile** — *seeds every workflow.* No params. Returns the singleton with `policy_windows` and `holiday_calendar`. Errors: none.
2. **get_reference_data** — *discovery of closed vocabularies.* Params: `table` (string), `query` (string, optional), `limit` (int, default 50). Returns `{table, query, total_results, items[]}`. Errors: `REFERENCE_TABLE_NOT_FOUND`.

### Address & meter inventory
3. **list_service_addresses** — *find the premise.* Params: `query` (address/customer/account fuzzy), `route_code`, `address_status`, `service_status`, `account_status`, `access_restrictions`, `limit` (25), `offset` (0). Returns a page of address summaries (incl. `meter_id`, `last_read_date`, `open_order_count`).
4. **get_service_address** — *full premise read-back.* Params: `service_address_id`. Returns address + current `meter` + `endpoint` + last 6 reads + open orders + next appointment + derived deadlines for the premises. Errors: `SERVICE_ADDRESS_NOT_FOUND`.
5. **list_meters** — *asset worklist / test-program queue.* Params: `route_code`, `status`, `meter_type`, `meter_size_inches`, `endpoint_type`, `test_due_before` (date), `installed_before` (date), `limit` (25), `offset` (0).
6. **get_meter** — *single meter aggregate.* Params: `meter_id`. Returns meter + endpoint + current meter-at-address record + installation history + last 12 reads + test history + derived test-due deadline. Errors: `METER_NOT_FOUND`.
7. **add_meter_to_inventory** — *receive a new meter into the shop so it can be installed.* Params: `serial_number`, `manufacturer`, `model`, `meter_type`, `meter_size_inches`, `register_units` (`gallons`), `register_digits` (6), `multiplier` (1), `purchase_date`, `purchase_cost_usd`, `initial_reading` (0), `test_certificate_number`, `notes`. Creates the Meter with `status=in_stock_new` and derives `test_interval_years`/`next_test_due_date`. Errors: `DUPLICATE_SERIAL_NUMBER`, `VALIDATION_ERROR`.

### Scheduled & special reads
8. **list_meter_routes** — *route discovery and next-read view.* Params: `cycle_code`, `frequency_months`, `status`, `crew_id`, `next_read_before` (date), `limit`, `offset`.
9. **schedule_read_cycle** — *open the cycle; the clock starts.* Params: `route_code`, `scheduled_read_date` (default: route's `next_scheduled_read_date`), `read_window_days` (default `policy_windows.read_window_days` = 5), `period_start` (default derived), `assigned_crew_id` (default route's crew). Creates a `ReadCycle` (`scheduled`), snapshots `reads_expected` from in-service meters on the route, and raises the *read window* and *export* deadlines. Errors: `ROUTE_SUSPENDED`, `CYCLE_OVERLAP_EXISTS`, `NOT_A_BUSINESS_DAY`, `NO_ACTIVE_METERS_ON_ROUTE`.
10. **get_read_cycle** — *progress and export readiness.* Params: `cycle_id`. Returns cycle with `reads_expected/received/estimated`, `exception_count`, `unresolved_exception_count`, an exception summary by code, and `exportable` (bool) with blocking reasons.
11. **list_meter_reads** — *read worklist/audit.* Params: `cycle_id`, `route_code`, `service_address_id`, `meter_id`, `read_type`, `status`, `exception_code`, `read_date_from`, `read_date_to`, `limit` (25), `offset` (0). Page envelope.
12. **record_meter_read** — *the core data-capture tool (single read or AMI network batch).* Params: `cycle_id` **or** `meter_id`; `read_date`; `register_reading`; `read_source` (`ami_network`); `read_type` (`actual`); `service_order_id` (for special reads); `notes`; or `readings` (array of `{meter_id, register_reading, read_date, read_source, read_type}`) for head-end import when `cycle_id` is supplied. Behaviour: resolves the baseline (last non-superseded read, or the meter's `install_reading` when the meter changed), computes gallons and ccf, computes `variance_percent` against the trailing average, sets `exception_codes` and status `pending`/`exception`, advances the cycle to `in_progress` → `reads_complete`. Rolls a `FieldServiceEvent`. Errors: `READ_CYCLE_CLOSED`, `READ_CYCLE_EXPORTED`, `METER_NOT_FOUND`, `METER_NOT_IN_SERVICE`, `DUPLICATE_READ`, `READ_BELOW_PRIOR` (when not an explainable register rollover — the ambiguity must be resolved by a re-read).
13. **amend_meter_read** — *correct a reading before export; the read-level reversal path.* Params: `read_id`, `register_reading`, `read_date`, `read_type`, `reason`. Marks the prior read `superseded` with `superseded_by_read_id`, recomputes consumption/exceptions, re-runs the export gate. Errors: `READ_CYCLE_EXPORTED` (immutable after export — a post-export correction requires a re-read order in the *next* cycle), `READ_NOT_FOUND`, `VALIDATION_ERROR`.
14. **resolve_read_exception** — *the required resolution step before export.* Params: `read_id`, `resolution` (`accept | estimate | create_reread_order`), `notes`. `accept` marks the read valid despite the flag (records who accepted and why); `estimate` converts it to `read_type=estimated`; `create_reread_order` creates a `reread` ServiceOrder at the address (priority `urgent`, capability `meter_reading`, linked via `related_order_id`). Errors: `READ_NOT_FOUND`, `READ_CYCLE_EXPORTED`, `ALREADY_RESOLVED`.
15. **export_read_cycle** — *the state advance that locks the batch and hands it to billing.* Params: `cycle_id`, `export_date` (default `today`). Refuses to export while `unresolved_exception_count > 0`, while any expected meter has no read and no accepted estimate, or when a `manual_only` meter on the route has no read in the window; on success sets `status=exported`, `billing_batch_reference`, `exported_at`, marks every read `exported`, advances the route's `next_scheduled_read_date` by `frequency_months`, and raises the next cycle deadline. Errors: `READ_CYCLE_NOT_EXPORTABLE`, `ALREADY_EXPORTED`, `READ_CYCLE_NOT_FOUND`.
16. **list_consumption_alerts** — *alert queue.* Params: `alert_type`, `status`, `severity`, `meter_id`, `service_address_id`, `detected_from`, `detected_to`, `limit`, `offset`.
17. **resolve_consumption_alert** — *acts on the inbound signal.* Params: `alert_id`, `resolution` (`create_service_order | dismiss | resolve_at_meter`), `order_type` (`leak_investigation`), `priority`, `resolution_code`, `notes`. `create_service_order` mints the order, links it on the alert and sets status `order_created`; `resolve_at_meter`/`dismiss` close it with a reason. Errors: `ALERT_NOT_FOUND`, `ALERT_ALREADY_RESOLVED`, `ALERT_NOT_ACTIONABLE` (e.g. `endpoint_offline` must become an `endpoint_swap` order or be dismissed).

### Dispatch lifecycle
18. **list_crews** — *dispatch discovery.* Params: `crew_type`, `status`, `capability`, `work_date`, `limit`, `offset`. Returns crews with capabilities, capacity and load.
19. **create_service_order** — *opens the order and starts the SLA clock.* Params: `order_type`, `service_address_id`, `priority` (default from the order_type table), `service_order_source`, `description`, `requested_date`, `meter_id` (default the address's current meter), `customer_contact_name`, `customer_contact_phone`, `appointment_type`, `authorization_reference`, `notice_served_date`, `related_order_id`. Derives `required_capabilities` and `due_at`. Errors: `SERVICE_ADDRESS_NOT_FOUND`, `UNMETERED_ADDRESS` (for meter-dependent types), `AUTHORIZATION_REQUIRED` (`turn_off`/`restricted_flow`/`turn_on` created without `authorization_reference`), `VALIDATION_ERROR`.
20. **list_service_orders** — *work queue and crew day sheet.* Params: `status`, `order_type`, `priority`, `crew_id`, `service_address_id`, `scheduled_date`, `overdue_only`, `unassigned_only`, `created_from`, `created_to`, `limit` (25), `offset` (0); sort by priority then `due_at`.
21. **get_service_order** — *full order aggregate.* Params: `service_order_id`. Returns the order with appointment(s), event history, read/swap detail, follow-up chain and derived deadline. Errors: `SERVICE_ORDER_NOT_FOUND`.
22. **assign_service_order** — *dispatch.* Params: `service_order_id`, `crew_id`, `scheduled_date`, `window_type`/`appointment_window_start`/`appointment_window_end`, `technician_id`. Validates order state, crew status/work-day/shift, capability match, holiday/weekend rule (only `emergency` may be booked on a non-working day, onto `standby_emergency`), crew capacity, and window conflict; sets status `assigned`, creates the Appointment (`scheduled`), computes `reminder_due_at`. Errors: `SERVICE_ORDER_TERMINAL`, `ORDER_INVALID_TRANSITION`, `CREW_NOT_AVAILABLE`, `CREW_CAPABILITY_MISSING`, `CREW_CAPACITY_EXCEEDED`, `APPOINTMENT_CONFLICT`, `APPOINTMENT_ON_HOLIDAY`.
23. **reschedule_service_order** — *amends the commitment.* Params: `service_order_id`, `new_scheduled_date`, `window_type`, `reason`. Supersedes the prior Appointment (`rescheduled`), increments `reschedule_count`, recomputes the reminder; refuses a third reschedule without `supervisor_override=true`. Errors: `SERVICE_ORDER_TERMINAL`, `APPOINTMENT_CONFLICT`, `TOO_MANY_RESCHEDULES`, `APPOINTMENT_ON_HOLIDAY`.
24. **record_service_order_progress** — *field progress and attempt ledger.* Params: `service_order_id`, `event_type` (`dispatched | en_route | on_site | no_access_attempt | pending_parts | hold`), `occurred_at` (default now), `notes`, `door_hanger_left` (bool, required for `no_access_attempt`), `premise_contact_name`. Enforces sequence (`on_site` before completion, one `dispatched` per dispatch day), marks the Appointment `met` on `on_site`/`missed` on a missed window, and increments `attempts_count`. Errors: `ORDER_INVALID_TRANSITION`, `NO_ACCESS_ATTEMPTS_EXHAUSTED`, `SERVICE_ORDER_TERMINAL`.
25. **complete_service_order** — *the completion record; the tool that carries the business rules.* Params: `service_order_id`, `completion_code`, `completed_at` (default now), `work_performed`, `findings`, `labor_hours`, `parts_used`, `premise_contact_name`, `meter_read{register_reading, read_date}`, `removed_meter_final_reading`, `installed_meter_id`, `installed_meter_initial_reading`, `new_seal_number`, `new_endpoint_id`, `leak_location_code`, `leak_side`, `leak_flow_gallons_per_day`, `follow_up_order_type`, `unable_to_complete_reason`, `photo_refs`. Behaviour by order type: terminal statuses `completed` or `unable_to_complete`; creates the special `MeterRead` (`reread`/`final`/`initial`) attached to the open cycle; performs meter swaps/installations/removals (writes two `MeterInstallationRecord` rows, flips meter statuses, seeds the new baseline, inherits route/sequence); commits a turn-off (`service_status=off_for_nonpayment|off_customer_request`, records the final read, requires `premise_contact_name` unless `occupancy=vacant`); commits a restoration (`in_service`, initial read, remote-valve commissioning check); on utility-side leaks auto-creates the follow-up repair order and refuses to complete without it; on customer-side leaks requires `leak_flow_gallons_per_day` and offers the `leak_recheck` follow-up. Errors: `SERVICE_ORDER_TERMINAL`, `ORDER_INVALID_TRANSITION`, `ORDER_MISSING_AUTHORIZATION`, `SHUTOFF_NOTICE_NOT_ELAPSED`, `SHUTOFF_BLACKOUT_DAY`, `NO_ACCESS_ATTEMPTS_EXHAUSTED`, `INSTALLED_METER_NOT_IN_STOCK`, `INSTALLED_METER_TEST_OVERDUE`, `METER_ALREADY_INSTALLED`, `FINAL_READ_REQUIRED`, `FOLLOW_UP_REQUIRED`, `VALIDATION_ERROR`.
26. **cancel_service_order** — *the void path.* Params: `service_order_id`, `reason_code` (from `cancellation_reasons`), `notes`, `cancelled_at`. Allowed from `open`/`assigned`/`dispatched`; cancels the Appointment; refuses after `completed`. Errors: `SERVICE_ORDER_TERMINAL`, `CANCELLATION_REASON_REQUIRED`, `SERVICE_ORDER_NOT_FOUND`.
27. **record_meter_test** — *accuracy-test result; starts a replacement.* Params: `meter_id`, `test_date`, `test_type`, `test_reason`, `flow_rates_tested_gpm`, `low_flow_accuracy_percent`, `normal_flow_accuracy_percent`, `high_flow_accuracy_percent`, `result`, `disposition`, `test_bench_id`, `tested_by`, `certificate_number`, `customer_requested`, `test_fee_usd`, `create_replacement_order` (bool, default `true` when `result` starts with `failed`), `notes`. Updates `last_test_date`/`next_test_due_date`, sets `fee_credited_to_customer` when the meter is found outside tolerance, and on failure creates a `meter_swap` order at the address and sets `replacement_order_id`. Errors: `METER_NOT_FOUND`, `METER_TEST_DATE_IN_FUTURE`, `TOLERANCE_MISSING`, `VALIDATION_ERROR`.

### Obligation inventory & audit
28. **list_deadlines** — *the dated-obligation inventory.* Params: `category`, `subject_type`, `subject_id`, `route_code`, `crew_id`, `horizon_days` (14), `include_overdue` (true), `limit` (50). Returns rows per §3.16 with `citation` and `consequence`.
29. **check_field_service_compliance** — *audit gate.* Params: `as_of_date` (default `today`), `route_code`, `crew_id`, `service_address_id`, `service_order_id`, `horizon_days`. Recomputes every clock and cross-checks: reads outside window, cycles past export due, unresolved exceptions, orders past SLA or unassigned, appointments with unsent reminders or missed without reschedule, no-access attempts without a door hanger or follow-up, disconnects completed on blackout days or without elapsed notice, meters past test due in service, in-service addresses without a meter or with two, endpoints offline/low battery, leak orders with missing follow-ups, unreviewed `unable_to_complete` orders beyond `returned_order_review_hours`. Returns `violations[]`, `warnings[]`, `passed` (bool), each with citation and remedy.

**Representative source operations deliberately excluded** (peripheral or owned elsewhere): billing-system primitives (`account`, `premise`, `service point`, `billing determinant`, rate/`billingDeterminant` computation, bill print/collections, shutoff-notice letters and medical/hardship holds — Oracle CC&B/OUAF `account`, `billingDeterminant` resources; owned by the BillingDesk); AMI head-end valve command and telemetry subscriptions (modelled here as order completion attributes, not a control channel); distribution asset registries (mains, hydrants, valves, backflow/cross-connection program, flushing); GIS/AVL asset editing; crew timecards and payroll; shop purchasing/receiving beyond `add_meter_to_inventory`; and thin CRUD getters (`list_meter_manufacturers`, `get_crew_by_code`).

## 5. State & Rules

### 5.1 Lifecycles
- **ReadCycle:** `scheduled → in_progress → reads_complete → validated → exported` (terminal). `export_read_cycle` is the only path to `exported`; `validated` is set when the last unresolved exception is resolved while all expected reads are present.
- **MeterRead:** `pending | exception → validated → exported`; `pending|exception|validated → superseded` via `amend_meter_read`; `exception → est` via `resolve_read_exception(estimate)`. **No mutation after export** (post-export errors become a re-read order in the next cycle).
- **ServiceOrder:** `open → assigned → dispatched → on_site → completed | unable_to_complete`; `cancelled` from `open|assigned|dispatched`. Terminal: `completed`, `unable_to_complete`, `cancelled`.
- **Appointment:** `scheduled → confirmed → met | missed`; `scheduled|confirmed → rescheduled → scheduled`; `cancelled`.
- **ConsumptionAlert:** `open → under_review → order_created → resolved`; `open|under_review → dismissed`.
- **Meter:** `in_stock_new → in_service → removed_to_shop → in_test_bench → in_service | condemned_scrapped`; `→ damaged | lost_or_stolen` as side states.
- **EndpointDevice:** `active → offline | low_battery → active`; `→ failed → replaced | removed`.

### 5.2 Cross-entity rules
- **R1 Consumption:** `gallons = (register_reading − prior_register_reading) × multiplier`; `ccf = round(gallons / 748.05)`; both returned. `reading_days` from read dates.
- **R2 Baseline:** the last non-superseded read of the same meter; if a meter change occurred after that read, the baseline is the replaced meter's final reading continuing into the new meter's `install_reading` (the swap's `meter_change` boundary must be recorded so consumption is not lost).
- **R3 Rollover:** if `register_reading < prior`, accept only if `prior ≥ 10^register_digits − prior_plausible_delta` and the implied consumption ≤ 3× the address trailing average; otherwise raise `prior_read_higher` and require a re-read.
- **R4 Exception screening:** `high_consumption` (> `high_consumption_multiplier` × trailing 12-month average, or >3× prior period when <3 periods exist); `zero_consumption` (zero use on an `occupied` account); `continuous_flow` (AMI intervals show flow in ≥ `continuous_flow_hours` consecutive hours); `reverse_flow`; `meter_stopped`; `out_of_range_increment`; `missing_read` (in-service meter with no read at window close); `unreadable_register`.
- **R5 Export gate:** no export with any unresolved exception, any missing expected read without an accepted estimate, or a manual-only meter without a read. Export is the hand-off to billing and freezes the reads.
- **R6 One meter per address:** installing at an address with an `in_service` meter requires a swap/removal order (`METER_ALREADY_INSTALLED`).
- **R7 Swaps:** the installed meter must be `in_stock_new`/`removed_to_shop`+`serviceable` with `next_test_due_date > today` (`INSTALLED_METER_TEST_OVERDUE` — test first); the swap writes `swap_out` + `swap_in` installation records, flips the removed meter to `removed_to_shop`, moves the endpoint binding when `endpoint_swap` is combined, and records the seal.
- **R8 Disconnect (`turn_off`) gating:** requires `authorization_reference` **and** `notice_served_date`; `today − notice_served_date ≥ policy_windows.shutoff_notice_days` (10 calendar days) at `completed_at`; **blackout**: not on a Friday, not on the business day before a utility holiday, not on a holiday; requires a final meter read at disconnect and `premise_contact_name` unless `occupancy = vacant` or the endpoint is `ami_remote_disconnect` (valve closure recorded, verified by a zero-flow check).
- **R9 Restoration (`turn_on`):** must complete within `restoration_hours` (24) of order creation (standby crew on weekends/holidays); requires a turn-on authorization reference; records an initial read and, for remote models, a successful valve-cycle check; sets `service_status = in_service`.
- **R10 No-access attempts:** each `no_access_attempt` needs a door hanger and a distinct day; after `no_access_attempts_max` (3) the order can only be `unable_to_complete` or cancelled; `unable_to_complete` orders enter the supervisor review clock (`returned_order_review_hours`).
- **R11 Appointments:** business days only (holidays excluded), window must exist in `appointment_windows`, a reminder is due ≥ `appointment_reminder_hours` (24) before window start; a missed appointment must be rescheduled within one business day or the order becomes `unable_to_complete` (`appointment_missed`).
- **R12 Crew assignment:** crew must be `on_duty` and scheduled to work that weekday; must hold every `required_capabilities` tag; `scheduled_today_count < max_daily_orders`; no overlapping window for the same crew.
- **R13 Leaks:** a `continuous_flow` critical alert or a customer-reported active leak must be dispatched within 4 hours (order type `leak_investigation`, `emergency` when the leak is at or upstream of the meter); completion must set `leak_side` and `leak_location_code`; **utility-side** completion auto-creates the `leak_repair` follow-up (`urgent`, excavation/capability-tagged) and `complete_service_order` fails without it; **customer-side** completion requires `leak_flow_gallons_per_day`, is refused above the waste threshold without a `leak_recheck` follow-up 14 days out, and a recheck that finds the leak unrepaired above threshold sets `escalate_to_distribution_supervisor = true`.
- **R14 Meter testing:** every in-service meter must be tested within `meter_test_interval_years` for its size (window map below); failure beyond tolerance (`meter_accuracy_tolerance_percent`, 1.5% small / 2.0% ≥2 in) requires `disposition` of `replaced`/`condemned_scrapped` and a replacement order; a customer-requested test that passes leaves the test fee owing, one that fails credits it (`fee_credited_to_customer = true`).
- **R15 Endpoint health (derived):** `last_transmission_at` older than `endpoint_offline_days` (3) ⇒ `endpoint_offline` alert; battery < 20% ⇒ `low_battery` alert; both are deadline categories.
- **R16 Route cursor:** on export, `next_scheduled_read_date += frequency_months`.
- **R17 Business-time SLA (§5.3):** `emergency` uses calendar hours; all other classes advance by business hours (Mon–Fri 07:00–15:30, holidays excluded), so a routine order created Thursday afternoon is due the following Tuesday.

### 5.3 `policy_windows` (the constants every deadline reads)
| key | value | basis |
|---|---|---|
| read_window_days | 5 | Route read window (utility reading schedule practice) |
| read_export_deadline_days | 3 | Export-to-billing deadline after window close |
| billing_frequency_months | 2 | Bimonthly billing |
| order_response_hours | `{"emergency":4,"urgent":24,"routine":72,"program":168}` | Dispatch SLA by priority |
| restoration_hours | 24 | Restore within 24 h of authorization |
| shutoff_notice_days | 10 | Minimum elapsed notice before a physical disconnect |
| shutoff_blackout_weekdays | `["Friday"]` + day before holiday + holidays | Operability/fairness practice |
| no_access_attempts_max | 3 | Attempt rule |
| returned_order_review_hours | 48 | Supervisor review of unable-to-complete |
| appointment_reminder_hours | 24 | Customer reminder |
| leak_investigation_hours | 24 (emergency 4 for active leaks) | Leak response |
| leak_recheck_days | 14 | Customer-side leak follow-up |
| high_consumption_multiplier | 2.5 | Trailing-average trigger (AWWA M36 apparent-loss screening) |
| continuous_flow_hours | 24 | AMI continuous-flow alert rule |
| meter_accuracy_tolerance_percent | 1.5 (2.0 for ≥2 in) | AWWA C700-series acceptance / state periodic-test tolerance |
| meter_test_interval_years | `{"0.625":10,"0.75":10,"1":10,"1.5":8,"2":8,"3":6,"4":6,"6":4,"8":4}` | Periodic test program (AWWA M6 guidance; typical commission schedules) |
| endpoint_offline_days | 3 | AMI health |
| due_soon_days | 7 | Deadline "due_soon" band |

### 5.4 Deadline categories emitted by `list_deadlines`
`read_window_close`, `read_export_due`, `unresolved_read_exception`, `service_order_sla`, `appointment_reminder`, `appointment_missed_followup`, `restoration_sla`, `no_access_followup`, `returned_order_review`, `meter_test_due`, `endpoint_health`, `consumption_alert_open`, `leak_followup_due`, `cycle_not_scheduled`.

## 6. Reference Data

**`order_types`** (code, label, default priority, SLA h, required capabilities, authorization, produces read): `reread` — Meter re-read — urgent — 48 — meter_reading — no — yes. `high_consumption_check` — High consumption investigation — urgent — 72 — meter_reading, leak_detection — no — yes. `leak_investigation` — Leak investigation — urgent — 24 — leak_detection — no — no. `leak_repair` — Utility-side leak repair — urgent — 48 — excavation, plumbing_repair — no — no. `leak_recheck` — Customer-side leak recheck — routine — 336 — leak_detection — no — no. `meter_accuracy_test` — Customer-requested accuracy test — routine — 168 — meter_test, meter_swap — no — yes. `meter_swap` — Meter exchange — routine — 120 — meter_swap, meter_setting — no — yes. `meter_installation` — New meter installation — routine — 120 — meter_setting — no — yes. `meter_removal` — Meter removal (vacancy/abandonment) — routine — 168 — meter_setting — no — yes. `endpoint_swap` — AMI/AMR endpoint replacement — routine — 168 — endpoint_service — no — no. `turn_off` — Disconnect for non-payment or waste — urgent — 72 — remote_disconnect, meter_setting — **yes** — yes. `turn_on` — Restoration of service — emergency — 24 — remote_disconnect, meter_setting — **yes** — yes. `restricted_flow` — Restricted-flow device install — urgent — 72 — meter_setting, remote_disconnect — **yes** — yes. `final_read` — Final read at move-out — routine — 72 — meter_reading — no — yes. `curb_stop_inspection` — Curb stop/valve inspection — routine — 336 — valve_exercise, excavation — no — no. `valve_exercise` — Distribution valve exercise — program — 336 — valve_exercise — no — no. `meter_damage_repair` — Damaged meter or vault repair — urgent — 48 — meter_setting, confined_space — no — no. `service_line_inspection` — Service line material verification — program — 336 — service_line_inspection — no — no.

**`read_sources`**: `ami_network`, `amr_drive_by`, `handheld_route`, `manual_field_entry`, `customer_supplied`, `estimated`.
**`read_types`**: `actual`, `estimated`, `reread`, `final`, `initial`, `no_read`, `zero_use`, `meter_change`.
**`read_exception_codes`**: `high_consumption`, `low_consumption`, `zero_consumption`, `prior_read_higher`, `possible_rollover`, `continuous_flow`, `reverse_flow`, `meter_stopped`, `out_of_range_increment`, `missing_read`, `unreadable_register`, `read_outside_window`.
**`alert_types`**: `continuous_flow` (critical, 24 h), `high_consumption` (warning), `reverse_flow` (warning), `zero_consumption` (info), `meter_stopped` (warning), `endpoint_offline` (warning), `low_battery` (info), `tamper_detected` (critical).
**`alert_resolution_codes`**: `leak_found_utility_side`, `leak_found_customer_side`, `no_leak_found`, `meter_replaced`, `endpoint_replaced`, `seasonal_vacancy`, `irrigation_seasonal`, `data_error_corrected`, `customer_notified`.
**`completion_codes`**: `work_completed`, `reread_obtained`, `read_obtained`, `meter_replaced`, `meter_tested_passed`, `meter_tested_failed`, `endpoint_replaced`, `service_disconnected`, `service_restored`, `flow_restricted`, `leak_repaired_utility_side`, `leak_found_customer_side`, `leak_not_found`, `damage_repaired`, `valve_operated`, `material_verified`, `parts_needed`, `no_access`, `customer_refused`, `unsafe_condition`, `address_not_found`, `meter_not_found`, `abandoned_service`, `authorization_missing`.
**`cancellation_reasons`**: `customer_resolved`, `duplicate_order`, `order_entered_in_error`, `account_paid_prior_to_dispatch`, `service_address_vacant`, `emergency_priority_shift`, `customer_cancelled`, `absorbed_by_related_order`, `no_longer_required_by_billing`, `weather`.
**`meter_types`** (type, size in, register units, digits, AWWA standard): `positive_displacement` 0.625/0.75/1 in, gallons, 6–7, C700; `multijet` 0.75/1 in, gallons, 6–7, C708; `turbine` 2/3 in, gallons, 8, C701; `compound` 3/4/6 in, gallons, 8, C702; `propeller` 6/8 in, gallons, 9, C704; `ultrasonic` 0.625/1/2 in, gallons, 8–9, C710; `fire_service` 6 in, gallons, 9, C703.
**`meter_models`** (manufacturer, model, type, sizes): Badger Meter `Recordall M25` (PD, 5/8″), `Recordall M35` (PD, 3/4″), `Recordall M120` (PD, 1″), `E-Series 3500` (ultrasonic, 5/8″–1″); Sensus `SR-II` (PD, 5/8″–1″), `iPERL` (magnetic/ultrasonic, 5/8″–1″), `OMNI R2` (compound, 2″–8″); Neptune `T-10` (PD, 5/8″–1″), `Mach 10` (turbine, 1½″–12″); Kamstrup `flowIQ 2100` (ultrasonic, 5/8″–2″); Master Meter `Bottom Line` (multijet, 5/8″–1″); Mueller/Hersey `MVR` (PD, 5/8″–1″).
**`endpoint_types`**: `amr_radio` (drive-by 900 MHz), `ami_mesh` (fixed network), `ami_cellular` (LTE), `ami_remote_disconnect` (valve-capable), `manual_only`.
**`crew_types`**: `meter_services`, `field_service_leak`, `distribution_maintenance`, `valve_crew`, `contractor_meter`, `standby_emergency`.
**`capability_tags`**: `meter_reading`, `meter_swap`, `meter_setting`, `meter_test`, `endpoint_service`, `remote_disconnect`, `leak_detection`, `acoustic_survey`, `valve_exercise`, `excavation`, `confined_space`, `service_line_inspection`, `plumbing_repair`, `traffic_control`, `disinfection`, `meter_shop_bench`.
**`appointment_windows`**: `AM 08:00–12:00`, `PM 12:00–16:00`, `SLOT_0800_1000`, `SLOT_1000_1200`, `SLOT_1200_1400`, `SLOT_1400_1600`, `ALL_DAY 08:00–16:00`, `NO_APPOINTMENT`.
**`leak_location_codes`**: `meter_inlet`, `meter_outlet`, `meter_vault`, `curb_stop`, `customer_service_line`, `customer_plumbing_interior`, `irrigation_system`, `sprinkler_system`, `pool_fill_line`, `fire_service_line`, `distribution_main_main`, `unknown`.
**`service_order_sources`**: `customer_contact_center`, `billing_system`, `collections`, `ami_alert`, `field_discovery`, `compliance_program`, `preventive_program`, `municipal_311`.
**`error_codes`**: `VALIDATION_ERROR`, `NOT_FOUND`, `SERVICE_ADDRESS_NOT_FOUND`, `METER_NOT_FOUND`, `METER_NOT_IN_SERVICE`, `METER_ALREADY_INSTALLED`, `UNMETERED_ADDRESS`, `DUPLICATE_SERIAL_NUMBER`, `READ_CYCLE_NOT_FOUND`, `READ_CYCLE_CLOSED`, `READ_CYCLE_EXPORTED`, `READ_CYCLE_NOT_EXPORTABLE`, `CYCLE_OVERLAP_EXISTS`, `ROUTE_SUSPENDED`, `DUPLICATE_READ`, `READ_BELOW_PRIOR`, `READ_NOT_FOUND`, `ALREADY_RESOLVED`, `ALERT_NOT_FOUND`, `ALERT_ALREADY_RESOLVED`, `ALERT_NOT_ACTIONABLE`, `SERVICE_ORDER_NOT_FOUND`, `SERVICE_ORDER_TERMINAL`, `ORDER_INVALID_TRANSITION`, `ORDER_MISSING_AUTHORIZATION`, `AUTHORIZATION_REQUIRED`, `SHUTOFF_NOTICE_NOT_ELAPSED`, `SHUTOFF_BLACKOUT_DAY`, `NO_ACCESS_ATTEMPTS_EXHAUSTED`, `FINAL_READ_REQUIRED`, `FOLLOW_UP_REQUIRED`, `CREW_NOT_AVAILABLE`, `CREW_CAPABILITY_MISSING`, `CREW_CAPACITY_EXCEEDED`, `APPOINTMENT_CONFLICT`, `APPOINTMENT_ON_HOLIDAY`, `TOO_MANY_RESCHEDULES`, `INSTALLED_METER_NOT_IN_STOCK`, `INSTALLED_METER_TEST_OVERDUE`, `METER_TEST_DATE_IN_FUTURE`, `CANCELLATION_REASON_REQUIRED`, `NOT_A_BUSINESS_DAY`.
**`holiday_calendar` (2026)**: 01-01 New Year's Day (Thu); 01-19 Martin Luther King Jr. Day; 02-16 Presidents' Day; 05-25 Memorial Day; 06-19 Juneteenth (Fri); 07-03 Independence Day observed (Fri, for Sat 07-04); 09-07 Labor Day; 10-12 Columbus/Indigenous Peoples' Day; 11-11 Veterans Day (Wed); 11-26 Thanksgiving; 11-27 Day after Thanksgiving; 12-24 Christmas Eve; 12-25 Christmas (Fri).

## 7. Response Examples

Conventions: snake_case JSON per this environment's schema; Oracle Utilities CC&B/OUAF device-and-read resource semantics (`deviceMeterRead`, `deviceInstallation`) for read/meter objects and Cityworks-style work-order fields (`WorkOrderId`, `AssignedTo`, `Status`) for orders; ISO-8601 timestamps with the desk offset; money in USD; `AUTH-DAT`/`AUTH-PMT` authorization references as issued by the billing system.

**`get_field_service_profile` — success**
```json
{
  "profile_id": "FSD-001",
  "utility_name": "Cedar Ridge Water Works",
  "pwsid": "NY3310742",
  "service_area_name": "Cedar Ridge / North Hollow Service Area",
  "account_count": 58412,
  "metered_service_count": 57188,
  "base_currency": "USD",
  "reading_units": "gallons",
  "billing_units": "ccf",
  "gallons_per_ccf": 748.05,
  "time_zone": "America/New_York",
  "billing_frequency_months": 2,
  "today": "2026-05-14",
  "policy_windows": {
    "read_window_days": 5,
    "read_export_deadline_days": 3,
    "order_response_hours": {"emergency": 4, "urgent": 24, "routine": 72, "program": 168},
    "restoration_hours": 24,
    "shutoff_notice_days": 10,
    "shutoff_blackout_weekdays": ["Friday"],
    "no_access_attempts_max": 3,
    "returned_order_review_hours": 48,
    "appointment_reminder_hours": 24,
    "leak_investigation_hours": 24,
    "active_leak_emergency_hours": 4,
    "leak_recheck_days": 14,
    "high_consumption_multiplier": 2.5,
    "continuous_flow_hours": 24,
    "meter_accuracy_tolerance_percent": 1.5,
    "meter_test_interval_years": {"0.625": 10, "0.75": 10, "1": 10, "1.5": 8, "2": 8, "3": 6, "4": 6, "6": 4, "8": 4},
    "endpoint_offline_days": 3,
    "due_soon_days": 7
  },
  "holiday_calendar": [
    {"date": "2026-05-25", "name": "Memorial Day", "observed": true},
    {"date": "2026-06-19", "name": "Juneteenth", "observed": true},
    {"date": "2026-07-03", "name": "Independence Day (observed)", "observed": true}
  ]
}
```

**`get_service_address` — success**
```json
{
  "service_address_id": "SA-000012345",
  "account_id": "AC-1023948",
  "customer_name": "D. Alvarez",
  "account_status": "active",
  "premise_type": "residential",
  "address": {"street_number": "418", "street_name": "Fernwood", "street_suffix": "Ln", "unit": null, "city": "Cedar Ridge", "state": "NY", "postal_code": "12418"},
  "route_code": "R14",
  "route_sequence": 62,
  "address_status": "active",
  "occupancy": "occupied",
  "service_status": "in_service",
  "service_line_size_inches": 0.75,
  "service_line_material": "copper",
  "curb_stop_status": "operable",
  "access_notes": "Meter in basement, side entry; dog in yard.",
  "access_restrictions": ["dog_on_premises"],
  "meter": {
    "meter_id": "MTR-4471982",
    "serial_number": "BM35-8840127",
    "manufacturer": "Badger Meter",
    "model": "Recordall M35",
    "meter_type": "positive_displacement",
    "meter_size_inches": 0.75,
    "register_units": "gallons",
    "multiplier": 1,
    "install_date": "2019-08-06",
    "install_reading": 118340,
    "last_reading_date": "2026-03-12",
    "last_reading_value": 402118,
    "status": "in_service",
    "endpoint_type": "amr_drive_by",
    "next_test_due_date": "2029-08-06"
  },
  "recent_reads": [
    {"read_id": "RD-2026-03-0031188", "read_date": "2026-03-12", "register_reading": 402118, "read_type": "actual", "consumption_units": 14280, "consumption_billing_units": 19, "status": "exported"}
  ],
  "open_orders": [
    {"service_order_id": "SO-114906", "order_type": "reread", "status": "assigned", "scheduled_date": "2026-05-15", "due_at": "2026-05-16T15:30:00-04:00"}
  ],
  "next_appointment": {"appointment_id": "AP-2026-05-00312", "appointment_date": "2026-05-15", "window_start": "2026-05-15T08:00:00-04:00", "window_end": "2026-05-15T12:00:00-04:00", "status": "scheduled"},
  "deadlines": [
    {"category": "unresolved_read_exception", "subject_type": "meter_read", "subject_id": "RD-2026-05-0091877", "obligation": "Resolve high-consumption exception before billing export", "due_at": "2026-05-15", "days_remaining": 1, "status": "on_track"}
  ]
}
```

**`record_meter_read` — success with exception**
```json
{
  "read_id": "RD-2026-05-0091877",
  "cycle_id": "RC-2026-05-R14",
  "route_code": "R14",
  "service_address_id": "SA-000012345",
  "account_id": "AC-1023948",
  "meter_id": "MTR-4471982",
  "read_date": "2026-05-14",
  "read_source": "amr_drive_by",
  "read_type": "actual",
  "register_reading": 432980,
  "prior_register_reading": 402118,
  "prior_read_date": "2026-03-12",
  "multiplier": 1,
  "consumption_units": 30862,
  "consumption_billing_units": 41,
  "reading_days": 63,
  "average_daily_use_gallons": 489.9,
  "expected_consumption": 14100,
  "variance_percent": 118.9,
  "exception_codes": ["high_consumption", "continuous_flow"],
  "status": "exception",
  "service_order_id": null,
  "created_at": "2026-05-14T13:22:07-04:00",
  "cycle": {"reads_received": 1418, "reads_expected": 1452, "unresolved_exception_count": 7}
}
```

**`list_meter_reads` — list envelope**
```json
{
  "total": 1452,
  "limit": 25,
  "offset": 0,
  "cycle_id": "RC-2026-05-R14",
  "items": [
    {"read_id": "RD-2026-05-0091872", "service_address_id": "SA-000012401", "meter_id": "MTR-4472015", "read_date": "2026-05-13", "read_source": "ami_network", "read_type": "actual", "register_reading": 22140, "consumption_units": 1260, "consumption_billing_units": 2, "exception_codes": ["zero_consumption"], "status": "exception"},
    {"read_id": "RD-2026-05-0091871", "service_address_id": "SA-000012399", "meter_id": "MTR-4471960", "read_date": "2026-05-13", "read_source": "ami_network", "read_type": "actual", "register_reading": 98177, "consumption_units": 13940, "consumption_billing_units": 19, "exception_codes": [], "status": "validated"}
  ]
}
```

**`schedule_read_cycle` — success (opening the cycle and its clock)**
```json
{
  "cycle_id": "RC-2026-05-R14",
  "route_code": "R14",
  "cycle_code": "C03",
  "period_label": "2026-05/06",
  "period_start": "2026-05-11",
  "period_end": "2026-07-10",
  "scheduled_read_date": "2026-05-11",
  "read_window_start": "2026-05-11",
  "read_window_end": "2026-05-15",
  "export_due_date": "2026-05-18",
  "status": "scheduled",
  "reads_expected": 1452,
  "assigned_crew_id": "CRW-14",
  "created_at": "2026-05-14T08:00:11-04:00"
}
```

**`export_read_cycle` — success on a later date**
```json
{
  "cycle_id": "RC-2026-05-R14",
  "route_code": "R14",
  "status": "exported",
  "reads_expected": 1452,
  "reads_received": 1452,
  "reads_estimated": 4,
  "exception_count": 9,
  "unresolved_exception_count": 0,
  "exported_at": "2026-05-18T11:41:52-04:00",
  "billing_batch_reference": "BR-2026-05-C03-R14",
  "route_next_scheduled_read_date": "2026-07-13",
  "next_cycle_id": "RC-2026-07-R14"
}
```

**`create_service_order` — success (turn-off with authorization)**
```json
{
  "service_order_id": "SO-114921",
  "order_number": "114921",
  "order_type": "turn_off",
  "priority": "urgent",
  "service_order_source": "collections",
  "status": "open",
  "service_address_id": "SA-000012777",
  "account_id": "AC-1044112",
  "meter_id": "MTR-4473110",
  "description": "Disconnect for non-payment per billing authorization.",
  "authorization_reference": "AUTH-DAT-2026-00441",
  "notice_served_date": "2026-04-30",
  "required_capabilities": ["remote_disconnect", "meter_setting"],
  "due_at": "2026-05-17T15:30:00-04:00",
  "created_by": "operator.jnaidoo",
  "created_at": "2026-05-14T09:12:44-04:00",
  "deadline": {"category": "service_order_sla", "due_at": "2026-05-17T15:30:00-04:00", "hours_remaining": 78, "status": "on_track"}
}
```

**`complete_service_order` — success (meter swap; the completion record)**
```json
{
  "service_order_id": "SO-114872",
  "status": "completed",
  "order_type": "meter_swap",
  "completion_code": "meter_replaced",
  "completed_at": "2026-05-14T10:47:31-04:00",
  "labor_hours": 0.75,
  "work_performed": "Removed stopped 5/8 in. meter, installed new meter, replaced seal, verified endpoint binding and flow on two fixtures.",
  "findings": "Old meter register frozen at 118,340; no leakage observed at setting.",
  "premise_contact_name": "D. Alvarez",
  "meter_read": {"read_id": "RD-2026-05-0091904", "read_type": "meter_change", "register_reading": 118340, "consumption_units": 0, "consumption_billing_units": 0, "status": "pending"},
  "removed_meter": {"meter_id": "MTR-4471982", "final_reading": 118340, "status": "removed_to_shop"},
  "installed_meter": {"meter_id": "MTR-4499001", "initial_reading": 0, "next_test_due_date": "2036-02-09", "status": "in_service"},
  "new_seal_number": "SN-704122",
  "installation_records": ["MI-0091204", "MI-0091205"],
  "service_address": {"service_address_id": "SA-000012345", "service_status": "in_service", "meter_id": "MTR-4499001"},
  "events": [
    {"event_id": "FS-3f91c2ab70", "event_type": "order_created", "occurred_at": "2026-05-12T15:03:00-04:00"},
    {"event_id": "FS-3f91c2ab71", "event_type": "dispatch" , "occurred_at": "2026-05-14T08:16:00-04:00"},
    {"event_id": "FS-3f91c2ab72", "event_type": "meter_installed", "occurred_at": "2026-05-14T10:47:31-04:00"}
  ]
}
```

**`list_service_orders` — list envelope**
```json
{
  "total": 214,
  "limit": 25,
  "offset": 0,
  "items": [
    {"service_order_id": "SO-114931", "order_type": "leak_investigation", "priority": "emergency", "status": "assigned", "service_address_id": "SA-000014402", "account_id": "AC-1077810", "scheduled_date": "2026-05-14", "appointment_window_start": "2026-05-14T12:00:00-04:00", "appointment_window_end": "2026-05-14T16:00:00-04:00", "assigned_crew_id": "CRW-06", "due_at": "2026-05-14T18:00:00-04:00", "attempts_count": 0},
    {"service_order_id": "SO-114921", "order_type": "turn_off", "priority": "urgent", "status": "assigned", "service_address_id": "SA-000012777", "account_id": "AC-1044112", "scheduled_date": "2026-05-15", "appointment_window_start": "2026-05-15T08:00:00-04:00", "appointment_window_end": "2026-05-15T12:00:00-04:00", "assigned_crew_id": "CRW-03", "due_at": "2026-05-17T15:30:00-04:00", "attempts_count": 1}
  ]
}
```

**`list_deadlines` — success**
```json
{
  "generated_at": "2026-05-14T08:00:00-04:00",
  "as_of_date": "2026-05-14",
  "horizon_days": 14,
  "total": 4,
  "deadlines": [
    {"deadline_id": "DL-0001", "category": "read_window_close", "subject_type": "read_cycle", "subject_id": "RC-2026-05-R14", "obligation": "Complete R14 reads for period 2026-05/06", "basis_field": "read_window_end", "basis_at": "2026-05-15", "due_at": "2026-05-15", "days_remaining": 1, "status": "on_track", "consequence": "Missed reads push the route to the next cycle and delay billing", "citation": "policy_windows.read_window_days"},
    {"deadline_id": "DL-0002", "category": "read_export_due", "subject_type": "read_cycle", "subject_id": "RC-2026-05-R14", "obligation": "Export validated reads to billing", "basis_field": "export_due_date", "basis_at": "2026-05-18", "due_at": "2026-05-18", "days_remaining": 4, "status": "on_track", "consequence": "Late export delays the bimonthly billing run", "citation": "policy_windows.read_export_deadline_days"},
    {"deadline_id": "DL-0003", "category": "leak_followup_due", "subject_type": "service_order", "subject_id": "SO-114915", "obligation": "Customer-side leak recheck (leak found 3,400 gpd on 2026-05-06)", "basis_field": "follow_up_due_date", "basis_at": "2026-05-20", "due_at": "2026-05-20", "days_remaining": 6, "status": "on_track", "consequence": "Unrepaired customer-side leak above threshold escalates to the distribution supervisor", "citation": "policy_windows.leak_recheck_days"},
    {"deadline_id": "DL-0004", "category": "meter_test_due", "subject_type": "meter", "subject_id": "MTR-4471982", "obligation": "Periodic accuracy test (0.625 in., 10-year interval)", "basis_field": "next_test_due_date", "basis_at": "2029-08-06", "due_at": "2029-08-06", "days_remaining": 1179, "status": "on_track", "consequence": "Meter may not be reinstalled in service past its test due date", "citation": "policy_windows.meter_test_interval_years"}
  ]
}
```

**`check_field_service_compliance` — violations and warnings**
```json
{
  "as_of_date": "2026-05-14",
  "scope": {"route_code": "R14", "crew_id": null},
  "passed": false,
  "violations": [
    {"code": "UNRESOLVED_READ_EXCEPTION", "subject_type": "read_cycle", "subject_id": "RC-2026-05-R14", "detail": "7 reads carry unresolved high_consumption/continuous_flow exceptions; the cycle cannot be exported.", "citation": "policy_windows.read_export_deadline_days", "remedy": "resolve_read_exception per read, or create a reread order before 2026-05-18."},
    {"code": "ORDER_PAST_SLA", "subject_type": "service_order", "subject_id": "SO-114842", "detail": "routine meter_swap due 2026-05-13T15:30:00-04:00, still open.", "citation": "policy_windows.order_response_hours.routine", "remedy": "assign and dispatch, or cancel with a reason code."},
    {"code": "DISCONNECT_BLACKOUT_RISK", "subject_type": "service_order", "subject_id": "SO-114921", "detail": "scheduled_date 2026-05-15 is permitted, but rescheduling to 2026-05-22 would violate the day-before-holiday blackout (Memorial Day 2026-05-25).", "citation": "policy_windows.shutoff_blackout_weekdays", "remedy": "keep the disconnect inside 2026-05-15...2026-05-21."}
  ],
  "warnings": [
    {"code": "ENDPOINT_OFFLINE", "subject_type": "endpoint", "subject_id": "EP-88213045", "detail": "No transmission since 2026-05-09 (5 days).", "citation": "policy_windows.endpoint_offline_days"},
    {"code": "NO_ACCESS_ATTEMPT_1_OF_3", "subject_type": "service_order", "subject_id": "SO-114921", "detail": "1 of 3 permitted attempts used; door hanger recorded 2026-05-11.", "citation": "policy_windows.no_access_attempts_max"},
    {"code": "REMINDER_NOT_SENT", "subject_type": "appointment", "subject_id": "AP-2026-05-00312", "detail": "window starts 2026-05-15T08:00-04:00; reminder due 24h prior.", "citation": "policy_windows.appointment_reminder_hours"}
  ]
}
```

**Error envelope — `complete_service_order` refused on a blackout day**
```json
{
  "error": {
    "code": "SHUTOFF_BLACKOUT_DAY",
    "message": "Disconnect orders may not be completed on a Friday or the business day before a utility holiday.",
    "http_status": 409,
    "details": [
      {"field": "completed_at", "issue": "2026-05-22 is the business day before Memorial Day (2026-05-25).", "rule": "policy_windows.shutoff_blackout_weekdays"}
    ],
    "subject": {"service_order_id": "SO-114921", "order_type": "turn_off"},
    "request_id": "req_01J9F2K7QN4W3Z"
  }
}
```

**Error envelope — `complete_service_order` refused without elapsed notice**
```json
{
  "error": {
    "code": "SHUTOFF_NOTICE_NOT_ELAPSED",
    "message": "Physical disconnection requires at least 10 calendar days of elapsed notice.",
    "http_status": 409,
    "details": [
      {"field": "notice_served_date", "issue": "notice served 2026-05-08 gives 6 days at 2026-05-14; 10 required.", "rule": "policy_windows.shutoff_notice_days"}
    ],
    "subject": {"service_order_id": "SO-114930"},
    "request_id": "req_01J9F2M1AB7YQX"
  }
}
```

**Error envelope — `export_read_cycle` refused (validation gate)**
```json
{
  "error": {
    "code": "READ_CYCLE_NOT_EXPORTABLE",
    "message": "The read cycle cannot be exported while reads are unresolved or missing.",
    "http_status": 409,
    "details": [
      {"field": "unresolved_exception_count", "issue": "7 reads still carry unresolved exceptions.", "rule": "R5 export gate"},
      {"field": "reads_received", "issue": "1439 of 1452 expected reads received; 13 meters have neither a read nor an accepted estimate.", "rule": "R5 export gate"}
    ],
    "blocking_subjects": {"read_ids": ["RD-2026-05-0091877", "RD-2026-05-0091872"], "missing_meter_ids": ["MTR-4471880", "MTR-4471901"]},
    "request_id": "req_01J9F2P8CC1V5T"
  }
}
```

**Error envelope — read recording refused (register went backwards)**
```json
{
  "error": {
    "code": "READ_BELOW_PRIOR",
    "message": "Register reading is lower than the prior reading and is not an explainable full-register rollover.",
    "http_status": 409,
    "details": [
      {"field": "register_reading", "issue": "8214 is below prior reading 402118 on a 6-digit register (rollover capacity 1,000,000).", "rule": "R3 rollover"},
      {"field": "prior_register_reading", "issue": "Baseline from read RD-2026-03-0031188 dated 2026-03-12.", "rule": "R2 baseline"}
    ],
    "suggested_action": "create a reread service order or resolve_read_exception with resolution=create_reread_order",
    "request_id": "req_01J9F2R5DD9K2B"
  }
}
```

**Error envelope — malformed request**
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed.",
    "http_status": 422,
    "details": [
      {"field": "order_type", "issue": "'shut_off_meter' is not a valid order_type.", "allowed_values_ref": "reference_data.order_types"},
      {"field": "priority", "issue": "priority must be one of emergency, urgent, routine, program."}
    ],
    "request_id": "req_01J9F2S0EE4M8H"
  }
}
```

## Sources relied on (documentation named, not linked)

- **ANSI/AWWA standards C700** (displacement), **C701** (turbine), **C702** (compound), **C703** (fire-service), **C704** (propeller), **C708** (multijet), **C710** (ultrasonic), **C706/C707** (encoder/radio remote registration) — meter types, register units/digits, accuracy acceptance.
- **AWWA Manual M6, *Water Meters—Selection, Installation, Testing, and Maintenance*** — periodic testing, bench/field test procedure at low/normal/high flow, tolerance and disposition practice.
- **AWWA Manual M22, *Sizing Water Service Lines and Meters*** — service size/meter size relationship; **AWWA Manual M36, *Water Audits and Loss Control Programs*** — apparent loss, continuous-flow and under-registration screening; **AWWA C800** (underground service line valves and fittings, curb stops) and **C651** (disinfection of new mains/services) — field-capability vocabulary.
- **State public-utility-commission water meter rules** (periodic-test intervals, customer-requested meter tests with fee credited when the meter is found inaccurate, tolerance such as ±1.5%/±2%) — e.g. **N.J.A.C. 14:9-3** and comparable schedules in other states.
- **AMI/AMR product documentation** — Itron (100W/encoder endpoints, Field Collection System), Sensus (FlexNet, SR-II/iPERL/OMNI), Badger Meter (ORION, Recordall, E-Series), Kamstrup flowIQ, Master Meter Bottom Line, Mueller/Neptune T-10 and Mach 10 — endpoint types, transmission intervals, battery/offline alarms, remote-disconnect valves.
- **Oracle Utilities Customer Care and Billing (CC&B) / OUAF REST resources** (`account`, `premise`, `servicePoint`, `device`, `deviceInstallation`, `deviceMeterRead`, `fieldActivity`) and **Cityworks/EAM work-order conventions** (`WorkOrderId`, `WorkOrderType`, `Status`, `AssignedTo`) — object-model and response-naming conventions used for meters, reads and service orders.
- **US federal/business-day conventions** — utility holiday calendars, Friday/holiday-eve disconnect blackout practice, three-attempt/no-access and door-hanger field practice for non-payment disconnects.
- **OSHA 29 CFR 1910.146** (confined space), **29 CFR 1926 Subpart P** (excavation), **MUTCD** (traffic control) — crew capability tags and order-type capability requirements.