# 1. Direction

**BuildingPortfolioBenchmarkingDesk** — the energy-domain environment the catalogue is missing: a benchmarking service provider's compliance desk for one ENERGY STAR **Portfolio Manager** account (`accountId 87656`) that must turn raw utility meter data into valid ENERGY STAR metrics and file the jurisdiction's annual benchmarking submission on a statutory clock. It faithfully reproduces EPA's **Portfolio Manager Web Services** (v27.0, base URI `https://portfoliomanager.energystar.gov/ws`, XML bodies, `response` envelope, error codes −100/−200) — the Connection/Share counterparty ledger, Meter/MeterConsumption services, the property-metrics reporting services, and the Property verification services — and layers the real annual benchmarking obligation (NYC Local Law 84: file by **May 1**, fallback quarterly deadlines Aug 1 / Nov 1 / Feb 1, $500 per missed deadline up to $2,000/yr) and the real ENERGY STAR certification rules (score ≥ 75, PE verification, **12-month validity, renewed annually**).

Nothing in the catalogue covers **energy**; nothing covers utility-data exchange, share/connection counterparty ledgers, or metric-eligibility gates. This desk's core loop is *data quality → metric eligibility → verified score → statutory filing*, which is a different failure mode from every existing environment (regulatory chain-of-custody, bookings, dockets).

# 2. Overview

The desk belongs to a benchmarking service provider ("SPP") whose Portfolio Manager account is connected to several customer accounts. Customer accounts send **connection requests** and **property/meter share requests**; the desk accepts or rejects them, and only then can it read or write that customer's properties and meters. For each covered property the desk loads **meter consumption** records (usage, cost, estimated flag, demand) for the prior calendar year so that all fuels have 12 full calendar months with no gaps or overlaps; property use details (GFA, weekly operating hours, workers) determine whether the property is **score-eligible** at all. When the gate passes, the **property metrics** service returns the `score`, site/source energy totals and GHG metrics for a period-ending date. The score feeds two downstream clocks: the **ENERGY STAR certification** ledger (score ≥ 75 plus recorded PE verification, valid 12 months) and the **benchmarking submission** ledger (annual filing for the compliance year, with quarterly fallbacks and penalty exposure). A derived dated inventory (`list_deadlines`) and a compliance audit (`check_compliance`) sit over the whole portfolio.

Key relationships: `ProviderAccount` 1—n `Customer`; `Customer` —(ExchangeRequest)— `Property`/`Meter`; `Property` 1—n `PropertyUse`, 1—n `Meter` 1—n `MeterConsumption`; `Property` → `MetricResult` per period-ending date; `MetricResult.score` → `Certification`, `BenchmarkingSubmission`, and `ScoreBlocker` explains its absence. `DataRequest` (from a customer) → `DataResponse` (created, generated, previewed, sent by the desk).

# 3. Entities

### ProviderAccount (direct)
The one authenticated Portfolio Manager account that owns this desk; supplies identity, the simulated date and the policy windows every clock is computed from. Sourced from EPA's **Basic Account Services** category and the documented rate limit (https://portfoliomanager.energystar.gov/webservices/home/api).
- `accountId` string — numeric Portfolio Manager account id (example `87656`).
- `username` string — account login handle (example `acme_school`, per the verbatim `createdBy`/`username` values in the documentation example).
- `organization` string — display name.
- `is_service_provider` boolean — true; the desk operates other parties' accounts, which is what `POST /account/(accountId)/property` and the Connection/Share services require.
- `default_measurement_system` string — `EPA` | `METRIC` (verbatim `measurementSystem` values).
- `primary_contact` dict — `{first_name, last_name, email, phone}`.
- `base_uri` string — `https://portfoliomanager.energystar.gov/ws` (verbatim).
- `content_type` string — `application/xml` (only supported media type; docs: 415 otherwise).
- `rate_limit` dict — `{calls_per_minute, window_seconds, retry_after_seconds}`; exceeding it yields 429.
- `today` string — simulated current date, default `2026-04-20`; basis for every `days_remaining`.
- `policy_windows` dict — `{ll84_filing_month_day "05-01", ll84_quarterly_fallbacks ["08-01","11-01","02-01"], ll84_penalty_cents 50000, ll84_annual_penalty_cap_cents 200000, certification_valid_months 12, min_score_for_certification 75, min_eligible_gfa_pct 75, min_single_eligible_use_pct 50, min_weekly_operating_hours 30, min_gfa_sq_ft 5000, share_request_response_days 30, data_response_grace_days 5, metric_year_months 12}`.

### Customer (direct)
A counterparty Portfolio Manager account (building owner, manager or utility programme administrator) with whom the desk has a connection. Owning the connection state is the precondition for every share request (docs: "These property share requests belong to customers that you are already connected to").
- `accountId` string — customer's id (e.g. `68023`, `11111` — both appear verbatim in the connect-service examples).
- `username` string — customer handle.
- `organization` string.
- `connection_state` string — `None` | `Requested` | `Connected` | `Rejected` | `Disconnected`.
- `connection_requested_date` string, `connection_response_date` string, `response_note` string.
- `shares` dict — `{property_count, meter_count, read_write_count, read_count}`.
- `data_requests_open` integer.

### ExchangeRequest (direct)
One inbound request from a customer that the desk must answer: a **connection** request (`GET /connect/account/pending/list`), a **property share** request (`GET /share/property/pending/list`) or a **meter share** request (`GET /share/meter/pending/list`). The response body shape is verbatim: `<pendingList><property>…</property><links>…</links></pendingList>`.
- `request_id` string — environment id, e.g. `REQ-0007`.
- `kind` string — `Connection` | `PropertyShare` | `MeterShare`.
- `account_id` string — requesting customer (verbatim `accountId`).
- `username` string — verbatim `username` (e.g. `vaschools`, `acme_school`).
- `property_id` string / `meter_id` string — present for share requests (verbatim `propertyId 3635611`).
- `access_level` string — `Read Write` | `Read` (verbatim `accessLevel` value "Read Write").
- `property_info` dict — verbatim embedded block: `{name, address{address1, city, postal_code, state, country}, number_of_buildings, construction_status, primary_function, year_built, gross_floor_area{value, units, temporary, default}, occupancy_percentage, is_federal_property, notes}`.
- `custom_field_list` list[dict] — `[{name, value}]` (verbatim `customField name="Lot Number"`).
- `audit` dict / `share_audit` dict — verbatim `{created_by, created_by_account_id, created_date, last_updated_by, last_updated_by_account_id, last_updated_date}`.
- `requested_date` string; `response_due_date` string = requested_date + `share_request_response_days`.
- `status` string — `Pending` | `Accepted` | `Rejected` | `Expired`.
- `response_note` string.

### Property (direct)
The building record. Field names and nesting are verbatim from EPA's pending-share-request example (https://portfoliomanager.energystar.gov/webservices/home/api/connection/pendingPropertyList/get) plus the ordinance extensions the environment owns.
- `property_id` string — e.g. `3635611`.
- `account_id` string — the property's Data Administrator; `GET /idHierarchy/property/(propertyId)` resolves it.
- `username` string.
- `access_level` string — `Read Write` | `Read`; every read/write service requires a share, and writes require `Read Write`.
- `name`, `address{address1, city, postal_code, state, country}`.
- `number_of_buildings` integer — `0` means single building.
- `construction_status` string — verbatim `Existing`.
- `primary_function` string — the GFA-dominant property type, e.g. `Office`.
- `year_built` integer.
- `gross_floor_area` dict — verbatim `{value, units ("Square Feet"|"Square Meters"), temporary (bool), default ("N/A")}`.
- `occupancy_percentage` integer.
- `is_federal_property` boolean.
- `notes` string — verbatim CDATA-carried free text.
- `audit` dict — verbatim `{created_by, created_by_account_id, created_date, last_updated_by, last_updated_by_account_id, last_updated_date}`.
- `custom_field_list` list[dict] — e.g. `{name: "Lot Number", value: "987"}` (verbatim).
- `shares` list[dict] — the accounts this property is shared with (and their access level / share audit).
- `metric_summary` dict — `{period_ending_date, energy_star_score (nullable), site_eui, source_eui, total_ghg_emissions, score_blockers[]}`.
- `ordinance` dict — `{jurisdiction, covered (bool, GFA > 25,000 sq ft), compliance_year, filing_status ("NotFiled"|"Filed"|"Late"|"Violation"), last_filed_date, penalty_cents_accrued, audit_due_date (LL87), retro_commissioning_due_date (LL87)}`.
- `verification_recorded` boolean.

### PropertyUse (indirect)
The per-use operational data that decides score eligibility; the real gate is quoted verbatim in §5. Written by `update_property_use`.
- `use_type` string — a `property_types` reference value (`Office`, `Retail Store`, `Warehouse`, …).
- `gross_floor_area` dict — same shape as the property's.
- `weekly_operating_hours` number — must be ≥ 30 unless the use type is exempt (hotels, hospitals, religious worship).
- `number_of_workers` number — "Weeks workers on main shift" / FTE; at least 1 where asked.
- `number_of_computers` number — required for Offices, bank branches, financial offices and courthouses.
- `number_of_beds` integer — hospitals (≥ 1 set up and staffed).
- `number_of_units` integer — multifamily (≥ 20).
- `number_of_seats` integer — religious worship (25–4,000).
- `number_of_rooms` integer — residence halls/dormitories and barracks (≥ 5).
- `percent_heated` / `percent_cooled` number.
- `percent_that_can_be_heated` / `percent_that_can_be_cooled` number.

### Meter (direct)
A utility meter (or delivered-fuel account) at a property; its share state governs whether consumption is writable.
- `meter_id` string.
- `property_id` string.
- `meter_type` string — e.g. `Electric - Grid Purchase`, `Natural Gas`, `District Steam`, `Water` (Meter Services manages "electric, natural gas, water, IT, flow meters, waste" — verbatim category description).
- `meter_name` string.
- `unit_of_measure` string — `kWh`, `therms`, `Gallons`, …
- `metered` boolean — utility-metered vs. delivered fuel.
- `in_use` boolean.
- `meter_start_date` / `meter_stop_date` string — allow a shortened metric year only when aligned with bill dates (rule quoted in §5).
- `first_bill_date` / `last_bill_date` string — the coverage window shown in `list_meters`.
- `access_level` string — `Read Write` | `Read`.
- `shared_by_account_id` string.
- `coverage` dict — derived: `{months_covered, gaps[], overlaps[], estimated_count}`.

### MeterConsumption (indirect)
One billing-period consumption record. Shape is verbatim from the Edit Meter Consumption Data service (`PUT /consumptionData/(consumptionDataId)`).
- `consumption_data_id` integer — verbatim `711`, `713`.
- `meter_id` string.
- `usage` number — verbatim `<usage>12345</usage>`.
- `usage_units` string.
- `start_date` / `end_date` string — verbatim `2011-01-01` / `2011-01-31`; mid-month readings require 13 bills for a 12-month metric year.
- `estimated_value` boolean — verbatim attribute `estimatedValue="false"`; omitting an existing cost deletes it (verbatim documented behaviour).
- `cost` number — optional; `<cost/>` clears it.
- `demand_tracking` dict — `{demand, demand_cost}`; verbatim allowed only on **electric grid-purchase** meters.
- `audit` dict.

### MetricResult (indirect)
The verbatim metrics payload returned for a property and a period-ending date (`GET /property/(propertyId)/metrics?year=&month=&measurementSystem=`), with `PM-Metrics` header listing up to 10 metric identifiers.
- `property_id` string, `month` integer (1–12), `year` integer, `measurement_system` string (`EPA`|`METRIC`).
- `metrics` list[dict] — `{name, data_type ("numeric"|"string"), uom (nullable), value (nullable; nil when not calculable)}`. Verbatim members: `score`, `siteTotal` (uom `kBtu`), `sourceTotal` (uom `kBtu`), `directGHGEmissions`, `inDirectGHGEmissions`, `totalGHGEmissions`.
- `score_available` boolean — false when `score` is nil.

### ScoreBlocker (indirect)
The dated explanation of why a property has no score, modelled on `GET /property/(propertyId)/reasonsForNoScore` and on EPA's published score requirements (https://energystar.my.site.com/PortfolioManager/s/article/What-are-the-requirements-to-get-an-ENERGY-STAR-score-1748913892118).
- `blocker_code` string — see the `score_blockers` reference table.
- `description` string.
- `requirement_type` string — `PropertyType` | `EnergyUse` | `UseDetail` | `Size` | `Operations`.
- `metric_year` string — e.g. `2025`.

### VerificationRecord (direct)
The professional verification block kept under a property (`GET|POST|PUT|DELETE /property/(propertyId)/verification`, plus `GET /property/professionalDesignation/list`).
- `property_id` string.
- `verified` boolean — the documented verified flag.
- `verification_date` string.
- `verifier_name` / `company_name` string.
- `professional_designations` list[dict] — `{designation_type_id, designation_type, licenses[]}` (modelled on the professionalDesignation services).
- `associated_energy_audit` boolean, `audit_conducted_date` string.

### Certification (direct)
The ENERGY STAR building certification ledger. EPA's program rules are the source: eligible at score ≥ 75 on the 1–100 scale, validated by a licensed professional, **valid 12 months, renewed annually** (https://www.energystar.gov/buildings/building-recognition/building-certification).
- `certification_id` string, e.g. `CERT-2026-004`.
- `property_id` string.
- `period_ending_date` string — the metric year the awarded score belongs to.
- `score` integer — must be ≥ 75.
- `status` string — `NotEligible` | `Eligible` | `Applied` | `Awarded` | `Denied` | `Expired`.
- `applied_date` / `awarded_date` string.
- `certified_to` string — awarded_date + 12 months (policy window `certification_valid_months`).
- `renewal_due_date` string — `certified_to`; renewal needs a new score for the new period ending date.
- `verified_by` string — verifier name + designation.
- `denial_reasons` list[string].

### DataRequest (direct)
An inbound request from a customer account (e.g. a utility programme administrator or a portfolio owner) for a set of properties' data, served by `GET /reports/customers/(customerId)/dataRequests?status=`.
- `data_request_id` string.
- `customer_id` string / `customer_name` string.
- `template_id` string — the report template the request is built on.
- `report_name` string.
- `property_ids` list[string].
- `requested_date` string, `due_date` string.
- `status` string — `Pending` | `ResponseCreated` | `ResponsePreviewed` | `ResponseSent` | `Failed` | `Expired` (modelled on the Data Response API Guide's status filter).
- `response_id` string — the response created against it.

### DataResponse (direct)
The desk's outbound response to a data request: create → generate preview → resolve preview errors → send. Endpoints are verbatim: `POST /reports/customers/(customerId)/dataResponses`, `…/generate`, `…/status`, `…/errors/download`, `…/send`, `…/receipt/download`.
- `data_response_id` string.
- `customer_id` string, `data_request_id` string.
- `property_ids` list[string].
- `status` string — `Created` | `PreviewGenerating` | `PreviewReady` | `PreviewFailed` | `Sent`.
- `preview_generated_date` / `sent_date` string.
- `error_count` integer.
- `receipt_available` boolean.

### ExchangeNotification (direct)
The ledger `GET /notification/list?clear=(clear)` returns for disconnect/unshare events.
- `notification_id` string.
- `notification_type` string — `ConnectionAccepted` | `ConnectionRejected` | `Disconnected` | `PropertyUnshared` | `MeterUnshared`.
- `account_id` string, `username` string, `property_id` / `meter_id` string.
- `created_date` string.
- `read` boolean — set true by `clear=true`.

### BenchmarkingSubmission (direct)
The jurisdiction filing for one property and one compliance year, with the statutory clock attached.
- `submission_id` string, e.g. `LL84-2025-0042`.
- `property_id` string, `property_name` string.
- `jurisdiction` string — e.g. `New York City`.
- `statute` string — e.g. `NYC Admin. Code §28-309.4 (Local Law 84 of 2009)`.
- `compliance_year` integer — the calendar year benchmarked.
- `filing_type` string — `Annual` | `QuarterlyFallback` | `Amendment`.
- `period_ending_date` string — `YYYY-12-31` of the compliance year.
- `due_date` string — `2026-05-01` for compliance year 2025; fallbacks `2026-08-01`, `2026-11-01`, `2027-02-01`.
- `filed_date` string, `days_late` integer, `on_time` boolean.
- `status` string — `Draft` | `Filed` | `FiledLateAsQuarterly` | `Violation` | `Amended`.
- `water_included` boolean — water consumption must be reported where the property is required to report it.
- `reported_metrics` dict — `{energy_star_score, site_eui, source_eui, total_ghg_emissions, total_water_use}`.
- `data_quality_flag` string — `Complete` | `EstimatedDataPresent` | `GapInData`.
- `confirmation_number` string.
- `penalty_cents_accrued` integer — `$500` per missed deadline, capped at `$2,000`/year.
- `revision_of` string — set on an `Amendment` (recovery path).

### Deadline (internal, derived)
Never stored; computed from basis date + policy window against `ProviderAccount.today`, exactly as the catalogue's other desks do. Categories: `LL84_FILING`, `LL84_QUARTERLY_FALLBACK`, `CERTIFICATION_RENEWAL`, `VERIFICATION_REQUIRED`, `SHARE_REQUEST_RESPONSE`, `DATA_RESPONSE_DUE`, `METER_DATA_GAP`.
- `deadline_id`, `category`, `entity_ref`, `obligation`, `regulation` (e.g. `NYC Admin Code §28-309.4`), `basis_date`, `due_date`, `days_remaining`, `status` (`SCHEDULED`|`DUE_SOON`|`OVERDUE`|`MET`).

### ReferenceTable (indirect)
Controlled code lists (see §6) validated by every mutation tool via `get_reference_data`.

# 4. Tools

29 tools. Source-operation exclusions are noted at the end.

**1. `get_provider_account`** — Discovery of the account identity, `today`, and every policy window all clocks derive from. No params. Returns the ProviderAccount including `policy_windows` and `today`. Never errors, never mutates. *(Source: Basic Account Services.)*

**2. `get_reference_data`** — Supplies valid codes for every mutation. Params: `table` (string, default null = all), `query` (string, default null, case-insensitive substring on code/description), `limit` (integer, default 50). Unknown table → `404 UNKNOWN_TABLE`; read-only.

**3. `list_properties`** — Dated inventory / discovery of `property_id`s, with the compliance state of each. Params: `access_level` (default null), `primary_function` (default null), `ordinance_status` (`NotFiled`|`Filed`|`Late`|`Violation`, default null), `compliance_year` (integer, default 2025), `missing_score_only` (boolean, default false), `overdue_only` (boolean, default false), `limit` (default 20), `cursor` (default null). Returns rows carrying `property_id, name, primary_function, access_level, gross_floor_area, score, coverage_months, ordinance.filing_status, next_due, open_obligation_count` plus cursor. Unknown enum values return no rows rather than erroring. *(Modelled on `GET /account/(accountId)/property/list`, using the verbatim `<property>` element shape.)*

**4. `get_property`** — Reads one complete property aggregate to verify every mutation and to obtain child ids. Params: `property_id` (required), `include_shares` (boolean, default false). Returns property + `property_uses`, `meters`, `metric_summary`, `verification_recorded`, `ordinance`, `shares`. Errors: `404 PROPERTY_NOT_FOUND`, `403 PROPERTY_NOT_SHARED` when the property is not shared with the desk.

**5. `update_property_use`** — Writes the use details that gate score eligibility (GFA share, operating hours, workers, use-type-specific counts). Params: `property_id` (required), `use_type` (required), `gross_floor_area` (dict), `weekly_operating_hours` (number), `number_of_workers` (number), `number_of_computers` (integer), `number_of_beds` (integer), `number_of_units` (integer), `number_of_seats` (integer), `percent_heated`/`percent_cooled` (number). Validates `use_type` against `property_types`, requires `weekly_operating_hours ≥ 30` for non-exempt types, requires rooms/seats/units where the use type demands it, and rejects writes without `Read Write`. Errors: `422 UNKNOWN_USE_TYPE`, `422 OPERATING_HOURS_BELOW_MINIMUM`, `403 READ_ONLY_ACCESS`. *(Property Use Services category.)*

**6. `get_property_metrics`** — Verifies the effect of data work by computing the ENERGY STAR metrics for a period-ending date. Params: `property_id` (required), `year` (integer, required), `month` (integer 1–12, required), `metric_names` (list[string], max 10 — the `PM-Metrics` header cap), `measurement_system` (`EPA`|`METRIC`, default `EPA`; not required when only `score`/GHG metrics are requested). Returns the verbatim `propertyMetrics` payload, `score_available`, and a `blockers` array when the score is nil. Errors: `422 TOO_MANY_METRICS`, `422 INVALID_MEASUREMENT_SYSTEM`, `404 PROPERTY_NOT_FOUND`. *(Verbatim source: `GET /property/(propertyId)/metrics`.)*

**7. `list_score_blockers`** — Explains a missing score so the desk can repair it — the single most important diagnosis tool here. Params: `property_id` (required), `year` (integer, default = current compliance year). Returns blocker objects with code, requirement type and description. Errors: `404 PROPERTY_NOT_FOUND`. *(Source: `GET /property/(propertyId)/reasonsForNoScore` + EPA's published requirements.)*

**8. `list_meters`** — Discovers `meter_id`s and each meter's data coverage before adding consumption. Params: `property_id` (default null; null = all shared meters), `meter_type` (default null), `access_level` (default null), `min_coverage_months` (integer, default null), `limit` (default 50). Returns `meter_id, property_id, meter_type, unit_of_measure, in_use, access_level, first_bill_date, last_bill_date, coverage{gaps,overlaps,estimated_count}`. *(Meter Services category.)*

**9. `list_meter_consumption`** — Inspects the monthly records for a meter so gaps, overlaps and stale values can be found. Params: `meter_id` (required), `start_date`/`end_date` (default null), `estimated_only` (boolean, default false), `limit` (default 100). Returns consumption records with `consumption_data_id`. *(Source: `GET /meter/(meterId)/consumptionData`.)*

**10. `add_meter_consumption`** — Loads a billing period for a meter; the core state-advancing call for the whole environment. Params: `meter_id` (required), `usage` (number, required), `start_date`/`end_date` (required), `estimated_value` (boolean, default false), `cost` (number, default null), `demand_tracking` (dict `{demand, demand_cost}`, default null; only on `Electric - Grid Purchase` meters). Validates: meter shared with `Read Write`; no overlap with an existing period; use unit is the meter's `unit_of_measure`; period inside the compliance year. Returns the new `consumption_data_id` in the `response` envelope. Errors: `403 READ_ONLY_ACCESS`, `422 PERIOD_OVERLAPS_EXISTING`, `422 DEMAND_NOT_APPLICABLE_TO_METER_TYPE`, `422 INVALID_DATE_RANGE`, `404 METER_NOT_FOUND`. *(Source: `POST /meter/(meterId)/consumptionData`.)*

**11. `update_meter_consumption`** — Corrects an existing record; also the recovery path, because omitting `cost` deletes the stored cost and omitting `demand_tracking` removes demand, exactly as documented. Params: `consumption_data_id` (required), `usage` (number), `start_date`/`end_date`, `estimated_value` (boolean), `cost` (number, nullable), `demand_tracking` (dict, nullable). Errors: `404 CONSUMPTION_NOT_FOUND`, `422 PERIOD_OVERLAPS_EXISTING`. *(Verbatim source: `PUT /consumptionData/(consumptionDataId)`, example `711`/`713`.)*

**12. `list_pending_connection_requests`** — Discovers inbound counterparty requests; the returned `account_id`s feed `respond_to_connection_request`. No params beyond `page` (default null). Returns the connection-request list; page size 20 with a `links` next-page pointer. *(Verbatim source: `GET /connect/account/pending/list`.)*

**13. `respond_to_connection_request`** — Establishes or refuses the counterparty relationship that every later share depends on. Params: `account_id` (required), `action` (`Accept`|`Reject`, required), `note` (string, default null). Returns `<response status="Ok"/>`. Errors: `404 CONNECTION_REQUEST_NOT_FOUND`, `409 ALREADY_CONNECTED`, `422 INVALID_ACTION`. *(Verbatim source: `POST /connect/account/(accountId)`.)*

**14. `list_pending_share_requests`** — Discovers pending property and meter share requests from connected customers. Params: `kind` (`PropertyShare`|`MeterShare`|null for both, default null), `account_id` (default null), `page` (default null). Returns the verbatim `pendingList` blocks including `accessLevel`, `accountId`, `username`, `propertyInfo`/`meter` payloads and `links`. *(Verbatim source: `GET /share/property/pending/list`, `GET /share/meter/pending/list`.)*

**15. `respond_to_share_request`** — Grants or refuses the desk's access to a property or meter; the gate for all data work. Params: `property_id` (default null), `meter_id` (default null), `action` (`Accept`|`Reject`, required), `note` (default null). Exactly one of `property_id`/`meter_id` must be supplied. Returns `<response status="Ok"/>`. Errors: `422 SHARE_TARGET_REQUIRED`, `404 SHARE_REQUEST_NOT_FOUND`, `409 CUSTOMER_NOT_CONNECTED`, `422 INVALID_ACTION`. *(Verbatim sources: `POST /share/property/(propertyId)`, `POST /share/meter/(meterId)`.)*

**16. `revoke_share`** — Recovery path that removes the desk's access to a property or meter. Params: `property_id` (default null), `meter_id` (default null), `reason` (default null). Revoking a property also removes the property's meter shares (documented). Returns the unshared counts. Errors: `404 SHARE_NOT_FOUND`, `422 SHARE_TARGET_REQUIRED`. *(Verbatim source: `POST /unshare/property/(propertyId)`, `POST /unshare/meter/(meterId)`.)*

**17. `list_exchange_notifications`** — Reads the disconnect/unshare event ledger. Params: `clear` (boolean, default false — marks them read when true), `since` (string, default null). Returns notification rows. *(Verbatim source: `GET /notification/list?clear=(clear)`.)*

**18. `list_data_requests`** — Discovers inbound customer data requests and their `data_request_id`s. Params: `customer_id` (required), `status` (default null), `due_before` (default null). Returns request rows with `template_id`, `property_ids`, `due_date`. Errors: `404 CUSTOMER_NOT_FOUND`. *(Verbatim source: `GET /reports/customers/(customerId)/dataRequests?status=`.)*

**19. `create_data_response`** — Opens the desk's outbound response to a data request with the chosen properties. Params: `customer_id` (required), `data_request_id` (required), `property_ids` (required). Returns `{data_response_id, status: "Created", property_count}`. Errors: `404 DATA_REQUEST_NOT_FOUND`, `422 NO_PROPERTIES_SELECTED`, `409 RESPONSE_ALREADY_EXISTS`. *(Source: `POST /reports/customers/(customerId)/dataResponses`.)*

**20. `generate_data_response`** — Runs the asynchronous preview so validation errors surface before the send. Params: `customer_id` (required), `data_response_id` (required). Returns `{status: "PreviewGenerating"|"PreviewReady"|"PreviewFailed", error_count}`. Errors: `404 DATA_RESPONSE_NOT_FOUND`, `409 PREVIEW_ALREADY_RUNNING`. *(Source: `POST …/dataResponses/(dataResponseId)/generate` + `GET …/status`.)*

**21. `get_data_response_errors`** — Recovery: shows exactly which property/field failed validation in the preview so the desk can repair the underlying data. Params: `customer_id` (required), `data_response_id` (required). Returns per-property error rows `{property_id, property_name, field, message}`. Errors: `409 PREVIEW_NOT_GENERATED`. *(Source: `GET …/dataResponses/(dataResponseId)/errors/download`.)*

**22. `send_data_response`** — Finalises and transmits the response; the only way a data request reaches `ResponseSent`. Params: `customer_id` (required), `data_response_id` (required), `confirm` (boolean, required true). Returns `{status: "Sent", sent_date, receipt_available}`. Errors: `409 PREVIEW_NOT_READY`, `409 PREVIEW_HAS_ERRORS`, `404 DATA_RESPONSE_NOT_FOUND`. *(Source: `POST …/dataResponses/(dataResponseId)/send`.)*

**23. `get_property_verification`** — Checks whether the professional sign-off a certification needs is already recorded. Params: `property_id` (required). Returns the verification block including professional designations and licences. Errors: `404 PROPERTY_NOT_FOUND`. *(Source: `GET /property/(propertyId)/verification`.)*

**24. `record_property_verification`** — Records the licensed professional's verification under a property so a certification can be applied for. Params: `property_id` (required), `verified` (boolean, required), `verification_date` (required), `verifier_name`, `company_name`, `professional_designations` (list of `{designation_type_id, licenses[]}`, validated against `professional_designations` reference data). Errors: `422 UNKNOWN_DESIGNATION_TYPE`, `422 VERIFICATION_DATE_AFTER_METRIC_YEAR`, `403 READ_ONLY_ACCESS`. *(Source: `POST /property/(propertyId)/verification` + `GET /property/professionalDesignation/list`.)*

**25. `apply_for_energy_star_certification`** — Turns a verified score of ≥ 75 into a dated certification and starts the 12-month renewal clock (this is the certificate state machine's only edge). Params: `property_id` (required), `period_ending_date` (required), `applied_date` (required), `score_override` (integer, default null; must match the computed score if supplied). Preconditions: metrics for that period ending date computed, `score ≥ 75`, verification recorded with `verified: true`. Returns `{certification_id, status: "Awarded"|"Denied", score, awarded_date, certified_to, renewal_due_date}`. Errors: `409 VERIFICATION_MISSING`, `422 SCORE_BELOW_THRESHOLD`, `422 SCORE_NOT_AVAILABLE`, `409 CERTIFICATION_ALREADY_ACTIVE`, `404 PROPERTY_NOT_FOUND`.

**26. `file_benchmarking_submission`** — Files the jurisdiction's annual benchmarking submission for one property and compliance year, and computes lateness and penalty exposure against the statutory windows. Params: `property_id` (required), `compliance_year` (required), `filed_date` (required), `water_included` (boolean, default false), `attest` (boolean, required true), `amendment_reason` (string, default null). Preconditions: property shared `Read Write`; coverage complete (12 months per in-use fuel, no gaps/overlaps inside the metric year); metrics computed for `YYYY-12-31`; water included when the property has water meters. Sets `due_date` to `YYYY+1-05-01` and, if filed later, to the next quarterly fallback actually met, with `$500` per missed deadline capped at `$2,000`. Errors: `409 METRIC_YEAR_INCOMPLETE` (with the missing ranges), `409 WATER_DATA_MISSING`, `422 METRICS_NOT_COMPUTED`, `409 SUBMISSION_ALREADY_FILED` (use an amendment), `409 NOT_COVERED_BY_ORDINANCE` (GFA ≤ 25,000 sq ft).

**27. `list_benchmarking_submissions`** — The filing ledger: what is filed, late, or violates for the portfolio. Params: `property_id` (default null), `compliance_year` (integer, default 2025), `status` (default null), `violation_only` (boolean, default false). Returns submission rows with `days_late`, `on_time`, `penalty_cents_accrued`, `next_deadline`, `overdue_count`.

**28. `list_deadlines`** — Dated inventory over every clock. Params: `category` (default null), `property_id` (default null), `horizon_days` (integer, default 30), `include_overdue` (boolean, default true). Returns rows with `basis_date`, `due_date`, `days_remaining` (against `today` = 2026-04-20), `status`, `regulation`, plus `overdue_count`/`due_soon_count`. Never mutates.

**29. `check_compliance`** — The audit an inspector or a programme administrator would raise. Params: `property_id` (default null; null audits the portfolio), `compliance_year` (integer, default 2025). Reports as **violations**: `LL84_FILING_MISSED` (no filing by May 1 and by every elapsed quarterly fallback — `NYC Admin. Code §28-309.4`, penalty exposure `$500`/deadline up to `$2,000`), `METRIC_YEAR_INCOMPLETE` (fewer than 12 full months for an in-use fuel), `METER_GAP_OR_OVERLAP_IN_METRIC_YEAR`, `SCORE_NOT_AVAILABLE_WITH_BLOCKERS`, `SUBMISSION_FILED_WITH_ESTIMATED_DATA`, `CERTIFICATION_EXPIRED` (past `certified_to`), `VERIFICATION_MISSING_FOR_CERTIFICATION`, `DATA_RESPONSE_PAST_DUE`, `SHARE_REQUEST_UNANSWERED` (past `share_request_response_days`); warns on `SCORE_BELOW_CERTIFICATION_THRESHOLD`, `SINGLE_USE_GFA_BELOW_50_PCT`, `OPERATING_HOURS_BELOW_MINIMUM`, `CERTIFICATION_RENEWAL_DUE_SOON`. Returns `{as_of, scope, violations[], warnings[]}`, each with `code`, `message`, `regulation`, `entity_ref`. Read-only.

**Representative source operations excluded as redundant or peripheral:** Basic Account Services account/user CRUD (`POST /account`, user create/update); Property services create/delete, Design services, Custom Metrics, Unique Identifiers CRUD, EDU/Power-Generation-Plant/International-Weather-Station assignment, billboard settings, energy performance projects, baseline-and-target, custom fields, `GET /customer/(customerId)/property/whatChanged`, `GET /idHierarchy/property/(propertyId)`; Building Services; Target Finder; Home Energy Yardstick; Meter create/delete and `consumptionDataGetWhatChanged`; Custom Reporting template and report management (`/reports/templates`, `/reports/(reportId)`), report download/status; data-response PUT/DELETE/status/download-of-all and receipt download; disconnect-account and its `keepShares` variant (recovery is `revoke_share`); `GET /share/meter/pending/list` paging variants beyond one page.

# 5. State & Rules

**Access chain (enforced on every read and write).** A property or meter read requires an accepted share; a write requires `Read Write`. Documented behaviour: "The corresponding meter must already be shared with you and you must have write access to the meter" (Edit Meter Consumption Data). Share requests can only exist for customers already connected ("These property share requests belong to customers that you are already connected to"). Creating a property on behalf of a customer requires the connection (`POST /account/(accountId)/property`). Unsharing a property removes that property's meter shares; disconnecting an account removes the connection and all shares unless `keepShares` is set; both raise `ExchangeNotification` rows.

**Exchange state machine.** `Connection`: `None → Requested → (Accept) Connected | (Reject) Rejected`; `Connected → Disconnected` via revoke/disconnect. `ShareRequest`: `Pending → Accepted | Rejected | Expired` (expires when unanswered past `share_request_response_days` = 30). A rejected request never grants access and leaves the property list unchanged.

**Meter consumption rules (verbatim from EPA).** Periods cannot overlap ("Meter entries cannot include gaps or overlaps during the 12-month period"); overlapping entries must be repaired by `update_meter_consumption`. Estimated values must carry `estimatedValue="true"`. Demand data applies only to electric grid-purchase meters and is removed by omitting it. Omitting `cost` deletes the stored cost. Delivered fuels (not metered) need at least one delivery in the 12-month period. Mid-month readings need 13 bills.

**Metric/score gate (verbatim from EPA's score requirements).** A score requires: more than 50% of GFA (excluding parking) in a single score-eligible property type, or a shared parent model (Office covers office/bank branch/financial office/courthouse; Retail Store covers retail/wholesale club-supercenter; Warehouse covers distribution center/non-refrigerated/refrigerated warehouse); at least 75% of GFA in eligible types (non-eligible uses ≤ 25%); **twelve full calendar months of energy bill data for all fuels**; ≥ 30 weekly operating hours (hotels and hospitals, and religious worship, exempt; multiple uses sharing a model average their hours by area); minimum size 5,000 sq ft, 1,000 sq ft for convenience stores, K-12 schools, offices, religious worship and warehouses, 20,000 sq ft for hospitals, and no minimum for data centers, multifamily and wastewater plants; ≥ 1 worker where asked (not for K-12 in the U.S.); hospitals ≥ 1 staffed bed, multifamily ≥ 20 units, wastewater > 0.6 MGD with specified BOD, offices/banks/financial offices/courthouses ≥ 1 PC, residence halls and barracks ≥ 5 rooms, retail a single store with a public exterior entrance, religious worship 25–4,000 seats; and "single building" status except K-12 schools, hospitals, hotels, multifamily and senior living. A recent gap or overlap pushes the current energy date back to the last clean 12-month stretch — so gap repair literally changes which period-ending date can be requested.

**Certification state machine.** `NotEligible → Eligible (score ≥ 75) → Applied → Awarded | Denied`; `Awarded` sets `certified_to = awarded_date + 12 months` and expires silently at `certified_to`; renewal requires a fresh score for the new period-ending date and (per EPA) annual renewal. Verification (`verified: true` plus a licensed professional designation) is a precondition of application.

**Benchmarking filing rules (NYC Local Law 84 of 2009).** Cover: buildings over 25,000 gross sq ft must be benchmarked annually in ENERGY STAR Portfolio Manager; data must be submitted to the City by **May 1st of every year**; if the May 1 deadline is missed, the next quarterly deadlines are **August 1, November 1 and February 1** of the following year; each missed deadline carries a **$500 violation**, up to **$2,000 per year** (https://www.nyc.gov/site/buildings/codes/ll84-benchmarking-law.page , https://www.nyc.gov/site/buildings/codes/ll84-benchmarking-violations.page). Filing for compliance year *Y* reports the prior calendar year's energy and (where required) water consumption and is against period ending `Y-12-31`; filing requires complete data for all in-use fuels and a computed metric set, and flags `EstimatedDataPresent` when any month was estimated. A filed submission is immutable; corrections are `Amendment` filings carrying `revision_of`.

**Temporal rules.** `today` defaults to `2026-04-20`, so the 2025 compliance year's May 1 deadline is 11 days out; all `days_remaining` are computed as `due_date − today` (negative = overdue). Compliance year `Y` filings open 2026-01-01 and are due 2026-05-01; a filing made on or after 2026-05-02 is recorded against the next quarterly fallback and accrues penalties for each elapsed deadline.

**Operational rules.** `application/xml` is the only accepted request media type (415 otherwise); responses use the `response` envelope with `status="Ok"` and a `links` block; application errors are `-100` (schema validation failure, with a detailed message) or `-200` (application error) returned with a 4xx status; HTTP 400/401/403/404/405/406/415/429/500/502 are all reachable, with 429 for rate-limit breaches and 502 during EPA maintenance windows. `get_property_metrics` accepts at most 10 metric identifiers per call and returns `nil` for metrics that cannot be calculated (the verbatim example's `directGHGEmissions`), which must never be silently coerced to 0.

# 6. Reference Data

**`property_types`** (score-eligible flag, minimum GFA, parent model) — 21 rows, names per EPA's score-requirements and eligible-property-type articles: Office (eligible, 1,000 sq ft, parent *Office*), Bank Branch (eligible, 1,000, *Office*), Courthouse (eligible, 1,000, *Office*), Financial Office (eligible, 1,000, *Office*), Retail Store (eligible, eligible, *Retail Store*), Wholesale Club/Supercenter (eligible, *Retail Store*), Distribution Center (eligible, 1,000, *Warehouse*), Non-Refrigerated Warehouse (eligible, 1,000, *Warehouse*), Refrigerated Warehouse (eligible, 1,000, *Warehouse*), K-12 School (eligible, 1,000), Convenience Store (eligible, 1,000), Religious Worship Facility (eligible, 1,000), Hospital (eligible, 20,000), Hotel (eligible), Multifamily Housing (eligible, no minimum), Senior Living Community (eligible), Residence Hall/Dormitory (eligible), Barracks (eligible), Wastewater Treatment Plant (eligible, no minimum), Data Center (eligible, no minimum), Parking (not eligible). Source: EPA score-requirements article.

**`meter_types`** (unit of measure, metered flag) — 16 rows, per the Meter Services category ("electric, natural gas, water, IT, flow meters, waste"): Electric – Grid Purchase (kWh, metered), Electric – Onsite Renewable (kWh, metered), Natural Gas (therms, metered/delivered), District Steam (kBtu, metered), District Hot Water (kBtu, metered), District Chilled Water (kBtu, metered), Fuel Oil (No. 2) (Gallons, delivered), Fuel Oil (No. 6) (Gallons, delivered), Propane (Gallons, delivered), Diesel (Gallons, delivered), Kerosene (Gallons, delivered), Wood (Tons, delivered), Water (Gallons, metered), Municipal Waste – Landfilled (Tons), Municipal Waste – Incinerated (Tons), IT Equipment Energy (kWh, metered).

**`units_of_measure`** — 14 rows: kWh, MWh, therms, ccf, Mcf, kBtu, MBtu, GJ, Gallons, Litres, Tons, Short Tons, lbs, ft³.

**`metric_names`** (uom, verified flag) — 16 rows; verbatim-verified from the `PM-Metrics` example and the metrics page: `score` (no uom), `siteTotal` (kBtu), `sourceTotal` (kBtu), `directGHGEmissions`, `inDirectGHGEmissions`, `totalGHGEmissions`; from the published metric inventory (`Custom_Reporting_Metric_Inventory_en_US.xlsx`, linked from `GET /property/(propertyId)/metrics`): `siteEUI` (kBtu/ft²), `sourceEUI` (kBtu/ft²), `weatherNormalizedSiteEUI` (kBtu/ft²), `totalGHGEmissionsIntensity` (kgCO₂e/ft²), `waterScore`, `totalWaterUse` (Gallons), `waterUseIntensity` (Gallons/ft²), `electricityUse` (kWh), `naturalGasUse` (therms), `energyCost` (currency).

**`access_levels`** — `Read Write` (verbatim; required to add/update meters, consumption, property uses, verification), `Read` (read-only; every write returns 403), `None` (no share).

**`sharing_actions`** — `Accept`, `Reject` (verbatim from the connection-response examples).

**`response_statuses`** — `Ok`, `Error` (envelope values) with application `error_code`: `-100` schema validation error (verbatim), `-200` application error (verbatim).

**`http_status_codes`** — 13 rows verbatim from EPA's Guide to Error Codes: 200 Success, 201 Created, 202 Accepted for asynchronous processing, 400 Bad request, 401 Invalid credentials, 403 No access, 404 Missing resource, 405 Method not supported, 406 Unsupported MIME type, 415 Unsupported media type (only `application/xml`), 429 Rate limit exceeded, 500 Internal error, 502 Maintenance/unavailable.

**`measurement_systems`** — `EPA`, `METRIC` (verbatim; no default value).

**`score_blockers`** — 15 environment codes derived from EPA's published requirements and surfaced like `reasonsForNoScore` alerts: `INSUFFICIENT_FULL_MONTHS_OF_DATA`, `GAP_IN_METER_DATA`, `OVERLAP_IN_METER_DATA`, `NO_DELIVERED_FUEL_DELIVERY`, `NO_ELIGIBLE_PROPERTY_USE`, `SINGLE_USE_GFA_BELOW_50_PCT`, `ELIGIBLE_GFA_BELOW_75_PCT`, `WEEKLY_OPERATING_HOURS_BELOW_MINIMUM`, `GFA_BELOW_MINIMUM`, `FEWER_THAN_ONE_WORKER`, `NOT_A_SINGLE_BUILDING`, `PROPERTY_TYPE_NOT_ELIGIBLE_FOR_SCORE`, `WATER_METER_NOT_CONFIGURED`, `METRIC_YEAR_INCOMPLETE`, `PROPERTY_OUT_OF_OPERATION`. (Ship alongside EPA's published alert list: `Alerts_Public_Reference_en_US.xlsx`.)

**`professional_designations`** — 15 rows for `record_property_verification`, validated against `GET /property/professionalDesignation/list`: Licensed Professional Engineer (PE), Registered Architect (RA), Certified Energy Manager (CEM), Building Energy Assessment Professional (BEAP), Certified Energy Auditor (CEA), Existing Building Commissioning Professional (EBCP), Commissioning Authority (CxA), Building Commissioning Professional (BCxP), Certified Measurement & Verification Professional (CMVP), High Performance Building Design Professional, Certified Lighting Efficiency Professional (CLEP), LEED AP, Energy Manager in Training, Professional Engineer (P.Eng., Canada), Registered Energy Advisor.

**`certification_statuses`** — `NotEligible`, `Eligible`, `Applied`, `Awarded`, `Denied`, `Expired`; thresholds `min_score 75`, `validity_months 12`, `renewal: annual` (source: ENERGY STAR certification page).

**`ordinance_deadlines`** — 14 rows; NYC rows verbatim: `NYC LL84 Annual Benchmarking` (NYC Admin. Code §28-309.4, covered > 25,000 gross sq ft, due `May 1`, penalty $500); `NYC LL84 Q2 Fallback` (`August 1`, $500); `NYC LL84 Q3 Fallback` (`November 1`, $500); `NYC LL84 Q4 Fallback` (`February 1, following year`, $500, annual cap $2,000); `NYC LL84 Water Consumption` (report water where required, same dates); `NYC LL87 Energy Audit` (covered buildings, audit every 10 years, §28-308); `NYC LL87 Retro-commissioning` (§28-308, every 10 years on the same cycle); `NYC LL97 Annual Emissions Report` (May 1, §28-320). Additional jurisdictions to populate from EPA's "State/local compliance ordinances" article: Washington DC (BEPS/benchmarking), Chicago, Boston, Seattle, Portland, Philadelphia — each row carrying `jurisdiction, statute_citation, covered_threshold_sq_ft, due_date_rule, penalty_rule`.

**`data_request_statuses` / `data_response_statuses`** — request: `Pending`, `ResponseCreated`, `ResponsePreviewed`, `ResponseSent`, `Failed`, `Expired`; response: `Created`, `PreviewGenerating`, `PreviewReady`, `PreviewFailed`, `Sent` (modelled on the Data Response API Guide `status` filter and generate/send/status endpoints).

**`notification_types`** — `ConnectionAccepted`, `ConnectionRejected`, `Disconnected`, `PropertyUnshared`, `MeterUnshared`, `ShareRequestExpired`.

**`deadline_categories`** — `LL84_FILING`, `LL84_QUARTERLY_FALLBACK`, `CERTIFICATION_RENEWAL`, `VERIFICATION_REQUIRED`, `SHARE_REQUEST_RESPONSE`, `DATA_RESPONSE_DUE`, `METER_DATA_GAP`.

# 7. Response Examples

**Metric payload — verbatim from Get Property Metrics** (`GET /property/712/metrics?year=2000&month=12&measurementSystem=EPA` with `PM-Metrics: score, siteTotal, sourceTotal, directGHGEmissions`; note the nil metric and per-metric `uom`):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<propertyMetrics propertyId="712" month="12" year="2000" measurementSystem="EPA">
  <metric name="score" dataType="numeric">
    <value>75</value>
  </metric>
  <metric name="siteTotal" uom="kBtu" dataType="numeric">
    <value>197895.97966</value>
  </metric>
  <metric name="sourceTotal" uom="kBtu" dataType="numeric">
    <value>629036.25052</value>
  </metric>
  <metric name="directGHGEmissions" dataType="numeric">
    <value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:nil="true"/>
  </metric>
</propertyMetrics>
```

**Meter consumption write — verbatim from Edit Meter Consumption Data** (`PUT /consumptionData/713`; response is the `response` envelope incl. the follow-up link):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<meterConsumption estimatedValue="false">
  <usage>1000</usage>
  <startDate>2010-03-15</startDate>
  <endDate>2010-04-14</endDate>
  <demandTracking>
    <demand>99</demand>
    <demandCost>5859</demandCost>
  </demandTracking>
</meterConsumption>
```
```xml
<?xml version="1.0" encoding="UTF-8"?>
<response status="Ok">
  <id>711</id>
  <links>
    <link httpMethod="GET" link="/meter/1/consumptionData" linkDescription="This is the GET url for this Meter Consumption Data."/>
  </links>
</response>
```

**Pending counterparty ledger — verbatim from Get Pending Property Share Requests** (`GET /share/property/pending/list`, page size 20, next-page link):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<pendingList>
  <property>
    <propertyId>3635611</propertyId>
    <customFieldList>
      <customField name="Lot Number">987</customField>
    </customFieldList>
    <accessLevel>Read Write</accessLevel>
    <accountId>87656</accountId>
    <username>vaschools</username>
    <propertyInfo>
      <name>Broadway Elementary</name>
      <address address1="91 Broadway Street" city="Arlington" postalCode="20221" state="VA" country="US"/>
      <numberOfBuildings>0</numberOfBuildings>
      <constructionStatus>Existing</constructionStatus>
      <primaryFunction>Office</primaryFunction>
      <yearBuilt>2000</yearBuilt>
      <grossFloorArea units="Square Feet" temporary="false" default="N/A">
        <value>10000</value>
      </grossFloorArea>
      <occupancyPercentage>90</occupancyPercentage>
      <isFederalProperty>false</isFederalProperty>
      <notes><![CDATA[Permit license > 5 years old.]]></notes>
      <audit>
        <createdBy>vaschools</createdBy>
        <createdByAccountId>87656</createdByAccountId>
        <createdDate>2012-08-02T18:32:24-04:00</createdDate>
        <lastUpdatedBy>vaschools</lastUpdatedBy>
        <lastUpdatedByAccountId>87656</lastUpdatedByAccountId>
        <lastUpdatedDate>2012-08-02T18:33:16-04:00</lastUpdatedDate>
      </audit>
    </propertyInfo>
    <shareAudit>
      <createdBy>acme_school</createdBy>
      <createdByAccountId>87656</createdByAccountId>
      <createdDate>2014-12-03T11:29:54.000-05:00</createdDate>
      <lastUpdatedBy>acme_school</lastUpdatedBy>
      <lastUpdatedByAccountId>87656</lastUpdatedByAccountId>
      <lastUpdatedDate>2014-12-03T16:29:54.000-05:00</lastUpdatedDate>
    </shareAudit>
  </property>
  <!-- assume more records -->
  <links>
    <link linkDescription="next page" link="/share/property/pending/list?page=2" httpMethod="GET"/>
  </links>
</pendingList>
```

**Connection decision — verbatim from Accept/Reject Pending Connection Requests** (`POST /connect/account/68023`):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<sharingResponse>
  <action>Accept</action>
  <note>Your connection request has been verified and accepted.</note>
</sharingResponse>
```
```xml
<?xml version="1.0" encoding="UTF-8"?>
<response status="Ok"/>
```
`list_properties` / `get_property` / `list_pending_share_requests` reuse the verbatim `<property>` element above; `list_properties` additionally returns environment rows:
```json
{
  "properties": [
    {"property_id": "3635611", "name": "Broadway Elementary", "primary_function": "Office",
     "access_level": "Read Write", "gross_floor_area": {"value": 10000, "units": "Square Feet"},
     "compliance_year": 2025, "coverage_months": 11, "score": null,
     "ordinance": {"jurisdiction": "New York City", "filing_status": "NotFiled", "penalty_cents_accrued": 0},
     "next_due": "2026-05-01", "open_obligation_count": 2}
  ],
  "cursor": null, "total": 1, "as_of": "2026-04-20"
}
```

**Score blockers** — output contract for `list_score_blockers` (codes from §6; the wording mirrors EPA's published requirements):
```json
{
  "property_id": "3635611",
  "metric_year": "2025",
  "score_available": false,
  "blockers": [
    {"blocker_code": "INSUFFICIENT_FULL_MONTHS_OF_DATA", "requirement_type": "EnergyUse",
     "description": "Twelve full calendar months of energy bill data for all fuels is required. Electric – Grid Purchase covers 11 months (missing 2025-11-01..2025-11-30)."},
    {"blocker_code": "NO_DELIVERED_FUEL_DELIVERY", "requirement_type": "EnergyUse",
     "description": "Fuels that are delivered must have at least one delivery in a 12-month period. Natural Gas has no delivery in 2025."},
    {"blocker_code": "WEEKLY_OPERATING_HOURS_BELOW_MINIMUM", "requirement_type": "UseDetail",
     "description": "All properties must have at least 30 weekly operating hours; Office use is recorded at 24."}
  ]
}
```

**Benchmarking submission** — output contract for `file_benchmarking_submission`:
```json
{
  "submission_id": "LL84-2025-0042",
  "property_id": "3635611",
  "jurisdiction": "New York City",
  "statute": "NYC Admin. Code §28-309.4 (Local Law 84 of 2009)",
  "compliance_year": 2025,
  "filing_type": "Annual",
  "period_ending_date": "2025-12-31",
  "due_date": "2026-05-01",
  "filed_date": "2026-04-20",
  "days_late": 0,
  "on_time": true,
  "water_included": true,
  "data_quality_flag": "Complete",
  "reported_metrics": {"energy_star_score": 78, "site_eui": 61.4, "source_eui": 118.2, "total_ghg_emissions": 421.7},
  "confirmation_number": "NYC-2026-0842-01",
  "penalty_cents_accrued": 0,
  "status": "Filed"
}
```

**Refusal — modelled on the verbatim error contract** (HTTP 4xx with application code −100 schema failure / −200 application error; body follows `response.xsd`, so the Draft agent should confirm the inner element names against https://portfoliomanager.energystar.gov/schema/27.0/response/response.xsd):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<response status="Error">
  <code>-200</code>
  <message>The corresponding meter must already be shared with you and you must have write access to the meter.</message>
  <links>
    <link httpMethod="PUT" link="/consumptionData/711" linkDescription="This is the PUT url for this Meter Consumption Data."/>
  </links>
</response>
```
```json
{"error": "METRIC_YEAR_INCOMPLETE",
 "message": "Compliance year 2025 cannot be filed: 11 of 12 full calendar months are present for Electric - Grid Purchase (meter 9001).",
 "missing_ranges": [{"meter_id": "9001", "start_date": "2025-11-01", "end_date": "2025-11-30"}],
 "statute": "NYC Admin. Code §28-309.4"}
```

**Certification** — output contract for `apply_for_energy_star_certification`:
```json
{
  "certification_id": "CERT-2026-004",
  "property_id": "3635611",
  "period_ending_date": "2025-12-31",
  "score": 78,
  "status": "Awarded",
  "applied_date": "2026-04-21",
  "awarded_date": "2026-04-21",
  "certified_to": "2027-04-21",
  "renewal_due_date": "2027-04-21",
  "verified_by": "Dana Whitfield, Licensed Professional Engineer (PE)"
}
```

**Compliance audit** — output contract for `check_compliance`:
```json
{
  "as_of": "2026-04-20",
  "scope": {"compliance_year": 2025},
  "violations": [
    {"code": "METRIC_YEAR_INCOMPLETE", "entity_ref": "3635611",
     "message": "Electric - Grid Purchase covers 11 of 12 full months for the 2025 metric year.",
     "regulation": "NYC Admin. Code §28-309.4"},
    {"code": "SHARE_REQUEST_UNANSWERED", "entity_ref": "REQ-0009",
     "message": "Property share request from account 68023 has been pending 34 days.",
     "regulation": "Portfolio Manager Connection/Share Services: respond to the pending request"}
  ],
  "warnings": [
    {"code": "SCORE_BELOW_CERTIFICATION_THRESHOLD", "entity_ref": "3635620",
     "message": "Score 71 is below the ENERGY STAR certification threshold of 75.",
     "regulation": "ENERGY STAR certification eligibility"}
  ]
}
```

**Deadlines** — output contract for `list_deadlines`:
```json
{
  "as_of": "2026-04-20",
  "deadlines": [
    {"deadline_id": "DL-0101", "category": "LL84_FILING", "entity_ref": "3635611",
     "obligation": "File the 2025 annual benchmarking submission for a covered building",
     "regulation": "NYC Admin. Code §28-309.4", "basis_date": "2026-01-01",
     "due_date": "2026-05-01", "days_remaining": 11, "status": "DUE_SOON"},
    {"deadline_id": "DL-0102", "category": "CERTIFICATION_RENEWAL", "entity_ref": "CERT-2025-011",
     "obligation": "Renew ENERGY STAR certification (valid 12 months) with a new period-ending score",
     "regulation": "ENERGY STAR building certification", "basis_date": "2025-06-15",
     "due_date": "2026-06-15", "days_remaining": 56, "status": "SCHEDULED"}
  ],
  "overdue_count": 0, "due_soon_count": 1
}
```