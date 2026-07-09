# CarbonLedger — Carbon Accounting & ESG Management Platform

## 1. Existing-Environment Analysis

**Domain coverage across existing environments:**

| Domain | Environments | Coverage |
|--------|-------------|---------|
| travel | 11 (FlightHub, HotelBooking, CarRental, RailConnect, etc.) | Oversaturated |
| finance | 6 (PaymentGate, PaymentGateway, PaymentHub, SubManager, etc.) | Oversaturated |
| resource | 5 (BucketManager, CloudFrontCDN, CloudInfraManager, etc.) | Well-covered |
| business | 2 (DealFlow, StoreFlow) | Moderate |
| code | 2 (DevPlatform, RepoManager) | Moderate |
| social_media | 1 (SocialConnect) | Thin |
| health | 1 (HealthBridge) | Thin |
| security | 1 (IAManager) | Thin |
| ip | 1 (DnsManager) | Thin |
| energy | 1 (GridFlow) | Thin |
| agriculture | 1 (CropCycle) | Thin |
| academic | 1 (LearnHub) | Thin |
| film | 1 (CinemaPro) | Thin |
| gaming | 1 (GameStore) | Thin |
| legal | 1 (DocketPro) | Thin |
| **environment** | **0** | **No coverage** |
| general | 1 (MapFlow) | — |

**Gap identified:** The **environment** domain has **zero environments** despite being listed as an available domain. This is the most underserved domain in the entire catalogue.

**Adjacent systems:** GridFlow (energy DERM) covers solar/battery demand response but not carbon accounting. CropCycle (agriculture) covers farm operations but not emissions tracking.

**Domain viability:** Carbon accounting and ESG management is a rapidly growing real-world industry with well-documented APIs (Climatiq, emissions.dev, WattTime, CarbonRegistry) and mature standards (GHG Protocol, SBTi). The domain is distinct from everything in the existing catalogue.

---

## 2. Overview

**CarbonLedger** is a carbon accounting and ESG management platform modeled on real-world APIs from Climatiq (emission factor database & calculation engine), emissions.dev (freight/travel/energy/fuel calculation), WattTime (grid marginal emissions), and carbon registries (credit issuance/retirement). The platform enables organizations to:

- Define their organizational structure (organization → facilities → emission sources)
- Manage an emission factor database for converting activity data to CO₂e
- Calculate emissions across GHG Protocol Scopes 1, 2, and 3 (all 15 categories)
- Set science-based reduction targets (aligned with SBTi methodology)
- Purchase, hold, and retire carbon credits to offset residual emissions
- Generate compliance reports (GHG Protocol, CSRD, TCFD)

**Core resources and their relationships:**

```
Organization ──► Facility ──► EmissionSource
     │                              │
     │                    EmissionFactor (lookup)
     │                              │
     ├──► EmissionInventory ───► EmissionEstimate
     │         │                      
     │         └──► ReductionTarget (SBTi-aligned)
     │
     ├──► CarbonCredit (issued/transferred/retired)
     │
     └──► ComplianceReport
```

**Primary sources used:**
- **Climatiq API** — Emission factor search, estimate endpoints, data versioning methodology [docs.climatiq.io]
- **GHG Protocol Corporate Standard** — Scope definitions, accounting principles [ghgprotocol.org]
- **emissions.dev API** — Freight/travel/electricity/fuel calculation endpoints [emissions.dev/docs]
- **WattTime API v3** — Grid marginal emissions data (MOER) [docs.watttime.org]
- **SBTi Corporate Net-Zero Standard v2.0** — Target-setting framework [sciencebasedtargets.org]
- **CarbonRegistry.com API** — Credit issuance, transfer, retirement lifecycle [documentation.carbonregistry.com]
- **SINAI & Persefoni** — Enterprise carbon accounting workflow patterns [sinai.com, persefoni.com]

---

## 3. Research Findings

### 3.1 GHG Protocol Scopes (Source: GHG Protocol Corporate Standard, Scope 3 Standard)

**Scope 1** — Direct emissions from owned/controlled sources: stationary combustion (boilers, generators), mobile combustion (fleet vehicles), process emissions (industrial processes), fugitive emissions (refrigerants, methane leaks).

**Scope 2** — Indirect emissions from purchased electricity, steam, heating, cooling. Two methods: location-based (avg grid intensity) and market-based (supplier-specific contracts, RECs).

**Scope 3** — 15 categories of value chain emissions: (1) Purchased goods & services, (2) Capital goods, (3) Fuel & energy-related activities, (4) Upstream transportation, (5) Waste in operations, (6) Business travel, (7) Employee commuting, (8) Upstream leased assets, (9) Downstream transportation, (10) Processing of sold products, (11) Use of sold products, (12) End-of-life treatment, (13) Downstream leased assets, (14) Franchises, (15) Investments.

### 3.2 Emission Factors (Source: Climatiq API docs, emissions.dev docs)

Emission factors convert activity data → CO₂e using formula: `Emissions = Activity Data × Emission Factor`

Key attributes: activity_id, source (e.g., DEFRA, EPA, GLEC), region, year, unit_type (weight, energy, volume, money, distance), source_lca_activity (well-to-tank, tank-to-wheel, etc.), calculation_method (AR4, AR5, AR6).

### 3.3 Grid Emissions (Source: WattTime API v3 docs)

Marginal Operating Emissions Rate (MOER) measures the emissions rate of the marginal generator responding to load changes. WattTime provides real-time (5-min updates), 72-hour forecast, and 2+ year historical data across 342 grid regions in 210 countries.

### 3.4 Carbon Credits (Source: CarbonRegistry.com API)

Credit lifecycle: **Issued** → **Held** → **Transferred** → **Retired**. Retirement is permanent (cannot be re-sold). Each credit has a serial number, vintage year, project ID, and certification standard (Verra VCS, Gold Standard, ACR, CAR, ART, Isometric).

### 3.5 Science-Based Targets (Source: SBTi Corporate Net-Zero Standard v2.0)

Near-term targets: 5-10 year horizon, covering Scope 1+2 (absolute or intensity) and Scope 3 (if >40% of total). Net-zero targets: 90-95% reduction by 2050, with residual emissions neutralized via permanent removals.

---

## 4. Entities

### 4.1 Organization
**Purpose:** Root entity representing a company or reporting entity conducting GHG accounting.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| org_id | string | auto-generated, prefix `org_` | — | Unique organization identifier |
| name | string | 1-255 chars, unique | — | Legal entity name |
| industry | string | from reference list | null | Industry classification (NAICS sector) |
| reporting_year | string | ISO date YYYY-MM-DD | null | End date of current reporting period |
| base_year | integer | 2000-2029 | null | GHG inventory base year |
| organizational_boundary | string | `equity_share`, `financial_control`, `operational_control` | `operational_control` | Consolidation approach per GHG Protocol |
| currency | string | ISO 4217 | `USD` | Reporting currency |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### 4.2 Facility
**Purpose:** Physical site or operational unit where emissions occur — the granularity for activity data collection.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| facility_id | string | auto-generated, prefix `fac_` | — | Unique facility identifier |
| org_id | string | FK to Organization | — | Parent organization |
| name | string | 1-200 chars, unique per org | — | Facility name |
| country | string | ISO 3166-1 alpha-2 | — | Country of operation |
| facility_type | string | `office`, `factory`, `warehouse`, `retail`, `data_center`, `fleet`, `other` | `office` | Facility classification |
| square_meters | float | >0, nullable | null | Facility floor area |
| status | string | `active`, `inactive`, `sold`, `closed` | `active` | Operational status |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### 4.3 EmissionSource
**Purpose:** Specific emission source category at a facility (e.g., natural gas boiler, fleet vehicle fleet, purchased electricity meter).

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| source_id | string | auto-generated, prefix `src_` | — | Unique identifier |
| facility_id | string | FK to Facility | — | Parent facility |
| source_type | string | `stationary_combustion`, `mobile_combustion`, `process_emission`, `fugitive_emission`, `purchased_electricity`, `purchased_steam`, `purchased_heating`, `purchased_cooling` | — | Source category type |
| scope | string | computed from source_type: `1`, `2`, `3` | — | GHG Protocol scope |
| name | string | 1-200 chars | — | Descriptive name |
| fuel_type | string | nullable, from reference list | null | Fuel type if stationary/mobile combustion |
| equipment_type | string | nullable | null | Specific equipment model |
| is_active | boolean | — | `true` | Whether source is currently contributing |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### 4.4 EmissionFactor
**Purpose:** Lookup data for converting activity data into CO₂e, modeled on Climatiq's emission factor database.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| factor_id | string | auto-generated | — | Unique emission factor identifier |
| activity_id | string | 1-100 chars | — | Machine-readable activity identifier (e.g., `electricity-supply_grid-source_residual_mix`) |
| name | string | 1-500 chars | — | Human-readable factor name |
| category | string | from reference list | — | Activity category (e.g., `Electricity`, `Fuel`, `Freight`) |
| sector | string | from reference list | — | Economic sector |
| source | string | from reference list (e.g., `DEFRA`, `EPA`, `GLEC`, `IPCC`, `IEA`) | — | Data source organization |
| source_dataset | string | nullable | null | Specific dataset name |
| year | integer | 1990-2029 | — | Publication/relevance year |
| region | string | ISO alpha-2 or regional code | `GLOBAL` | Geographic applicability |
| co2e_per_unit | float | >0 | — | kg CO₂e per unit of activity |
| unit_type | string | `weight`, `energy`, `volume`, `money`, `distance`, `count`, `area` | — | Type of activity unit |
| unit | string | e.g., `kWh`, `kg`, `liter`, `km`, `tonne_km` | — | Specific activity unit |
| scope | string | `1`, `2`, `3`, `3.1`, `3.3`, `3.4`, `3.6`, etc. | — | GHG Protocol scope(s) this factor applies to |
| source_lca_activity | string | nullable | null | Lifecycle stage (e.g., `well_to_tank`, `tank_to_wheel`, `cradle_to_gate`) |
| calculation_method | string | `ar4`, `ar5`, `ar6` | `ar6` | IPCC GWP methodology version |
| data_quality_flags | list[string] | max 5 items | `[]` | Flags for data quality issues |
| is_active | boolean | — | `true` | Whether factor is current |

### 4.5 EmissionInventory
**Purpose:** A reporting-period-specific collection of all emission estimates for an organization. Modeled on the GHG Protocol inventory concept — a single source of truth for a given year.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| inventory_id | string | auto-generated, prefix `inv_` | — | Unique inventory identifier |
| org_id | string | FK to Organization | — | Reporting organization |
| reporting_year | integer | 2000-2029 | — | Calendar/fiscal year of inventory |
| status | string | `draft`, `in_review`, `locked`, `verified`, `archived` | `draft` | Lifecycle state |
| total_scope_1 | float | computed, >=0 | 0.0 | Sum of all Scope 1 estimates (kg CO₂e) |
| total_scope_2_location | float | computed, >=0 | 0.0 | Scope 2 location-based total |
| total_scope_2_market | float | computed, >=0 | 0.0 | Scope 2 market-based total |
| total_scope_3 | float | computed, >=0 | 0.0 | Sum of all Scope 3 estimates |
| base_year_inventory_id | string | FK to EmissionInventory, nullable | null | Reference inventory for tracking changes |
| locked_at | string | ISO 8601, nullable | null | When inventory was locked |
| verified_by | string | nullable | null | Third-party verifier name |
| notes | string | max 5000 chars | `""` | Inventory notes |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### 4.6 EmissionEstimate
**Purpose:** A single calculated result converting activity data to CO₂e using a specific emission factor. Each estimate belongs to an inventory, is sourced to a facility/source, and maps to a specific scope category.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| estimate_id | string | auto-generated, prefix `est_` | — | Unique estimate identifier |
| inventory_id | string | FK to EmissionInventory | — | Parent inventory |
| facility_id | string | FK to Facility | — | Source facility |
| source_id | string | FK to EmissionSource, nullable | null | Specific emission source |
| factor_id | string | FK to EmissionFactor | — | Emission factor used |
| scope | string | `1`, `2`, `3` | computed | Derived from source/factor |
| scope_3_category | integer | nullable, 1-15 | null | Scope 3 category number |
| activity_data_value | float | >0 | — | Activity quantity |
| activity_data_unit | string | e.g., `kWh`, `kg`, `km`, `liter` | — | Unit of activity |
| co2e_kg | float | computed: activity_value × factor.co2e_per_unit | — | Result in kg CO₂e |
| calculation_method | string | `ar4`, `ar5`, `ar6` | — | IPCC method used |
| data_quality | string | `measured`, `estimated`, `supplier_specific`, `spend_based`, `extrapolated` | `estimated` | Data quality tier |
| effective_date | string | ISO 8601 | — | When the activity occurred |
| created_at | string | ISO 8601 | auto | When estimate was calculated |

### 4.7 GridRegion
**Purpose:** Represents an electricity grid balancing authority or region for Scope 2 location-based emissions calculations. Modeled on WattTime's grid regions.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| region_code | string | 3-20 chars, unique | — | Grid region identifier (e.g., `CAISO_NORTH`, `PJM`) |
| region_name | string | 1-200 chars | — | Human-readable name |
| country | string | ISO 3166-1 alpha-2 | — | Country |
| grid_intensity_gco2_per_kwh | float | >=0 | — | Average grid intensity (g CO₂e/kWh) |
| marginal_intensity_gco2_per_kwh | float | >=0, nullable | null | Marginal operating emissions rate (MOER) |
| data_source | string | `ember`, `epa_egrid`, `watt_time`, `defra` | — | Source of intensity data |
| data_year | integer | — | — | Year of the intensity data |
| is_clean_grid | boolean | — | computed | Whether intensity < 100 gCO₂/kWh |

### 4.8 ReductionTarget
**Purpose:** A science-based emissions reduction target aligned with SBTi methodology. Near-term targets cover 5-10 years; net-zero targets cover 2050.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| target_id | string | auto-generated, prefix `tgt_` | — | Unique target identifier |
| org_id | string | FK to Organization | — | Organization setting the target |
| target_type | string | `near_term`, `net_zero` | — | SBTi target classification |
| scope_coverage | list[string] | min 1 item | — | Which scopes covered: `scope_1`, `scope_2`, `scope_3` |
| base_year | integer | — | — | Reference year for reduction |
| base_year_emissions_kg | float | >0 | — | Total emissions in base year for covered scopes |
| target_year | integer | — | — | Year target must be achieved |
| reduction_pct | float | 0-100 | — | Required reduction percentage |
| target_type_method | string | `absolute`, `intensity`, `supplier_engagement`, `renewable_energy` | `absolute` | Target-setting method per SBTi |
| intensity_metric | string | nullable | null | e.g., `kgCO2e_per_revenue`, `kgCO2e_per_unit` |
| intensity_base_value | float | nullable | null | Baseline intensity |
| intensity_target_value | float | nullable | null | Target intensity |
| status | string | `committed`, `submitted`, `validated`, `active`, `achieved`, `expired` | `committed` | Lifecycle status |
| validation_body | string | nullable | null | SBTi or other validation body |
| validation_date | string | ISO 8601, nullable | null | When validated |
| progress_pct | float | computed: (actual vs. target path) | 0.0 | Progress toward target |
| notes | string | max 2000 chars | `""` | Target notes |

### 4.9 CarbonCredit
**Purpose:** Represents a verified carbon offset credit from a registry. Tracks issuance, holding, transfer, and retirement.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| credit_id | string | auto-generated, prefix `crd_` | — | Unique identifier |
| org_id | string | FK to Organization | — | Current holder |
| serial_number | string | unique, 1-100 chars | — | Registry serial number |
| registry | string | `verra_vcs`, `gold_standard`, `acr`, `car`, `art`, `isometric` | — | Issuing registry |
| project_id | string | nullable | null | Registry project ID |
| project_name | string | 1-500 chars | — | Project name |
| project_type | string | `renewable_energy`, `forestry`, `methane_capture`, `energy_efficiency`, `blue_carbon`, `technology_removal`, `soil_carbon`, `other` | — | Project type |
| vintage_year | integer | 2000-2029 | — | Year credits were generated |
| quantity | float | >0, up to 2 decimal places | — | Tonnes CO₂e |
| unit | string | `tCO2e` | — | Unit of measure |
| certification_standard | string | nullable | null | Additional certification |
| status | string | `issued`, `held`, `transferred`, `retired`, `cancelled` | `held` | Current lifecycle state |
| acquisition_date | string | ISO 8601, nullable | null | When acquired |
| retirement_date | string | ISO 8601, nullable | null | When retired |
| retirement_reason | string | nullable | null | Reason for retirement |
| retirement_beneficiary | string | nullable | null | Entity on whose behalf retired |
| cost_per_tonne | float | >=0, nullable | null | Cost in reporting currency |
| currency | string | ISO 4217 | `USD` | Currency of cost |
| notes | string | max 2000 chars | `""` | Additional notes |

### 4.10 ComplianceReport
**Purpose:** A generated report summarizing emissions for disclosure to regulators, investors, or frameworks (GHG Protocol, CSRD, CDP, TCFD).

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| report_id | string | auto-generated, prefix `rpt_` | — | Unique report identifier |
| org_id | string | FK to Organization | — | Reporting organization |
| inventory_id | string | FK to EmissionInventory | — | Source inventory |
| framework | string | `ghg_protocol`, `csrd_esrs`, `cdp`, `tcfd`, `sec`, `sbti_progress` | — | Reporting framework |
| title | string | 1-500 chars | — | Report title |
| status | string | `draft`, `generated`, `reviewed`, `finalized`, `submitted` | `draft` | Report lifecycle |
| total_scope_1_kg | float | computed | — | Scope 1 total |
| total_scope_2_location_kg | float | computed | — | Scope 2 location-based |
| total_scope_2_market_kg | float | computed | — | Scope 2 market-based |
| total_scope_3_kg | float | computed | — | Scope 3 total |
| total_gross_kg | float | computed: sum of scopes | — | Gross total |
| offsets_kg | float | computed from retired credits | 0.0 | Offset amount claimed |
| net_kg | float | computed: gross - offsets | — | Net total |
| scope_3_breakdown | dict | computed | — | Per-category scope 3 totals |
| year_over_year_change_pct | float | nullable | null | Change from prior year |
| assurance_type | string | `limited`, `reasonable`, `none` | `none` | Assurance level |
| generated_at | string | ISO 8601 | auto | Generation timestamp |

### 4.11 GridHistoricalDataPoint
**Purpose:** A time-series datapoint of grid carbon intensity for location-based Scope 2 calculations. Modeled on WattTime's 5-minute resolution data.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| datapoint_id | string | auto-generated | — | Unique identifier |
| region_code | string | FK to GridRegion | — | Grid region |
| timestamp | string | ISO 8601 | — | Time of measurement |
| moer_co2_lbs_per_mwh | float | nullable | null | Marginal operating emissions rate |
| aoer_co2_lbs_per_mwh | float | nullable | null | Average operating emissions rate |
| grid_intensity_gco2_per_kwh | float | nullable | null | Grid intensity in g/kWh |
| percent_renewable | float | 0-100 | null | % renewable generation at time |
| data_quality | string | `actual`, `estimated`, `forecast` | — | Data quality stamp |

---

## 5. Tools

### Organization & Facility Management

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| **create_org** | name (req), industry, reporting_year, base_year, organizational_boundary, currency | Creates organization in `draft` state | Organization object | DUPLICATE_NAME, INVALID_INDUSTRY |
| **get_org** | org_id (req) | Returns org with inventory summary | Organization with computed rollups | NOT_FOUND |
| **update_org** | org_id (req), optional fields | Updates mutable fields. Changing base_year after inventory exists creates roll-forward | Organization | NOT_FOUND, INVALID_STATE |
| **list_orgs** | page, per_page | Paginated list | {orgs: [], total: N} | — |
| **create_facility** | org_id (req), name (req), country (req), facility_type, square_meters | Creates facility in `active` status | Facility | NOT_FOUND (org), DUPLICATE_NAME |
| **get_facility** | facility_id (req) | Returns facility with emission source summary | Facility | NOT_FOUND |
| **update_facility** | facility_id (req), optional fields | Updates facility. Can set status to closed | Facility | NOT_FOUND, HAS_ACTIVE_SOURCES |
| **list_facilities** | org_id, status, country, page, per_page | Filtered paginated list of facilities | {facilities: [], total: N} | — |
| **create_emission_source** | facility_id (req), source_type (req), name (req), fuel_type, equipment_type | Creates source in `active` status. Validates scope assignment | EmissionSource | NOT_FOUND, INVALID_TYPE |
| **get_emission_source** | source_id (req) | Returns source details | EmissionSource | NOT_FOUND |
| **list_emission_sources** | facility_id, scope, source_type, is_active, page, per_page | Filtered list | {sources: [], total: N} | — |

### Emission Factor & Calculation

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| **search_factors** | query, activity_id, category, source, region, year, unit_type, calculation_method, scope, page, per_page | Searches emission factor database by criteria. Sources: DEFRA, EPA, GLEC, IPCC, IEA. Max 500 results per page. Based on Climatiq `/search` endpoint. | {factors: [], total: N, possible_filters: {}} | — |
| **get_factor** | factor_id (req) | Returns full factor details | EmissionFactor | NOT_FOUND |
| **calculate_estimate** | inventory_id (req), facility_id (req), source_id (nullable), factor_id (req), activity_value (req), activity_unit (req), effective_date (req), data_quality | Calculates emissions: `co2e_kg = activity_value × factor.co2e_per_unit`. Validates unit compatibility. Auto-assigns scope from factor/ source. Creates EmissionEstimate. Returns estimate with provenance trail. | EmissionEstimate | NOT_FOUND, UNIT_MISMATCH, INVENTORY_LOCKED, SCOPE_CONFLICT |
| **batch_calculate_estimates** | estimates (list of estimate objects, max 100) | Batch version of calculate_estimate. All-or-nothing transaction. Based on Climatiq batch estimate pattern. | [EmissionEstimate] | Same per-item errors |

### Inventory Management

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| **create_inventory** | org_id (req), reporting_year (req), base_year_inventory_id | Creates inventory in `draft` status. Validates no duplicate year per org. | EmissionInventory | DUPLICATE_YEAR, INVALID_YEAR |
| **get_inventory** | inventory_id (req) | Returns inventory with totals and per-scope breakdown. | EmissionInventory with computed totals | NOT_FOUND |
| **lock_inventory** | inventory_id (req) | Transitions from `draft` or `in_review` to `locked`. Recomputes all totals. Blocks further estimate creation. | EmissionInventory | INVALID_STATE, MISSING_SOURCES |
| **unlock_inventory** | inventory_id (req) | Transitions from `locked` back to `in_review`. | EmissionInventory | INVALID_STATE |
| **list_inventories** | org_id, reporting_year, status, page, per_page | Filtered paginated list | {inventories: [], total: N} | — |
| **get_inventory_summary** | inventory_id (req) | Returns full emissions breakdown: per-scope, per-category (scope 3), per-facility, per-source, year-over-year change vs base year | {scopes: {}, facilities: {}, categories: {}, yoy_change: {}} | NOT_FOUND |

### Grid & Electricity

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| **get_grid_regions** | country, page, per_page | Lists available grid regions with their intensity factors. Based on emissions.dev `/electricity/grid` endpoint. | {regions: [], total: N} | — |
| **get_grid_historical** | region_code (req), start_time (req), end_time (req), signal_type | Returns time-series of grid intensity data. Max 90 days per request. Based on WattTime `/v3/historical` endpoint. | {data_points: [], region: {}} | NOT_FOUND, RANGE_EXCEEDED |
| **get_grid_forecast** | region_code (req), start_time, end_time, signal_type | Returns forecast grid intensity (72h max). Based on WattTime `/v3/forecast` endpoint. | {forecast: [], region: {}} | NOT_FOUND, REGION_UNSUPPORTED |
| **calculate_electricity** | kwh (req), country, state, cloud_provider, cloud_region, include_wtt, include_td_losses | Calculates Scope 2 emissions from electricity use. Returns location-based, market-based (if applicable), and WTT breakdown. Based on emissions.dev `/electricity/emissions` endpoint. | {scope_2: {}, scope_3_category_3: {}, grid_source: {}} | INVALID_COUNTRY |

### Reduction Targets

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| **create_target** | org_id (req), target_type (req), scope_coverage (req), base_year (req), target_year (req), reduction_pct (req), target_type_method | Creates target in `committed` status. Validates scope coverage alignment with SBTi criteria (scope 3 must be included if >40% of total). Target year must be 5-10 years from base for near-term, 2050 for net-zero. | ReductionTarget | INVALID_SCOPE, INVALID_TIMEFRAME, UNREALISTIC_REDUCTION |
| **get_target** | target_id (req) | Returns target with computed progress_pct based on latest locked inventory for target year vs base year. | ReductionTarget | NOT_FOUND |
| **update_target** | target_id (req), optional fields | Updates target. Cannot update if `validated` or `achieved`. | ReductionTarget | INVALID_STATE |
| **list_targets** | org_id, status, target_type, page, per_page | Filtered list | {targets: [], total: N} | — |
| **calculate_target_path** | target_id (req) | Generates annual reduction pathway from base_year to target_year using linear interpolation. Returns array of milestone years with required and projected emissions. | {milestones: [{year, required_kg, projected_kg, gap_kg}], total_gap_kg} | NOT_FOUND, MISSING_INVENTORY |

### Carbon Credits

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| **register_credit** | org_id (req), serial_number (req), registry (req), project_name (req), project_type (req), vintage_year (req), quantity (req), cost_per_tonne, notes | Registers credit in `held` status. Validates serial_number uniqueness. | CarbonCredit | DUPLICATE_SERIAL, INVALID_REGISTRY |
| **get_credit** | credit_id (req) | Returns credit with full provenance | CarbonCredit | NOT_FOUND |
| **list_credits** | org_id, registry, status, project_type, vintage_year, page, per_page | Filtered list | {credits: [], total: N} | — |
| **transfer_credit** | credit_id (req), target_org_id (req) | Transfers credit to another org. Both must exist. Credit must be `held`. Sets org_id to target, status stays `held`. | CarbonCredit | NOT_FOUND, INVALID_STATE |
| **retire_credit** | credit_id (req), retirement_reason (req), retirement_beneficiary (nullable) | Retires credit permanently. Status → `retired`. Cannot be undone. Sets retirement_date, reason, beneficiary. Based on CarbonRegistry.com retirement endpoint. | CarbonCredit | ALREADY_RETIRED, INVALID_STATE |
| **get_credit_inventory** | org_id (req) | Returns summary: total_held_tco2e, total_retired_tco2e, total_available_tco2e, breakdown by registry and project type | {held: {}, retired: {}, available: {}} | — |

### Compliance Reports

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| **generate_report** | inventory_id (req), framework (req), title | Generates compliance report from inventory data. Must be `locked` status. Computes all totals, scope 3 breakdown, year-over-year, and offset summary. | ComplianceReport | INVENTORY_NOT_LOCKED, MISSING_DATA |
| **get_report** | report_id (req) | Returns full report | ComplianceReport | NOT_FOUND |
| **list_reports** | org_id, framework, status, page, per_page | Filtered list | {reports: [], total: N} | — |
| **finalize_report** | report_id (req) | Transitions from `generated` to `finalized`. | ComplianceReport | INVALID_STATE |

---

## 6. State & Rules

### 6.1 EmissionInventory Lifecycle

```
    ┌──────────┐
    │  draft   │──── lock() ────► ┌────────┐
    └────┬─────┘                  │ locked │── unlock() ──► ┌──────────┐
         │                        └───┬────┘               │ in_review │
         │                            │                     └──────────┘
         │                            │
         │                            ▼
         │                     ┌──────────┐
         └── submit() ──────► │in_review │── lock() ──► ┌────────┐
                              └──────────┘              │ locked │
                                                         └────────┘
```

**Rules:**
- `draft`: Estimates can be added, edited, deleted freely
- `in_review`: Estimates cannot be added/deleted, existing can still be adjusted
- `locked`: Immutable — no estimates can be added, modified, or removed. Required before report generation
- An inventory must have at least one EmissionEstimate before transitioning from `draft`
- A locked inventory can be unlocked back to `in_review` (but not to `draft`)
- Only one inventory per org per reporting_year

### 6.2 CarbonCredit Lifecycle

```
    ┌────────┐
    │ issued │ (external origin — initial state on registration)
    └───┬────┘
        │ register_credit()
        ▼
    ┌──────┐
    │ held │── transfer_credit() ──────► ┌──────┐ (same state, different org)
    └──┬───┘                            │ held │
       │                                └──────┘
       │
       ├── retire_credit() ──► ┌─────────┐ (terminal — permanent)
       │                       │ retired │
       │                       └─────────┘
       │
       └── (system only) ──► ┌───────────┐ (if registry reports cancellation)
                              │ cancelled │
                              └───────────┘
```

**Rules:**
- `held` → `retired` is permanent and irreversible
- Only credits in `held` status can be transferred
- `retired` credits cannot be transferred, re-issued, or re-sold
- A credit's quantity is always positive; fractional retirement is allowed
- `cancelled` status is set by the system if the registry reports invalidation

### 6.3 ReductionTarget Lifecycle

```
committed ──► submitted ──► validated ──► active ──► achieved
                                              │
                                              └──► expired
```

**Rules:**
- `committed` → `submitted` requires a locked inventory for the base year
- `submitted` → `validated` requires external validation reference
- `active` targets track progress against each new locked inventory
- `achieved` is set automatically when a locked inventory shows cumulative reduction >= target
- `expired` is set if target_year passes without achieving the reduction
- A net-zero target must include Scope 1, 2, and 3 coverage
- Near-term targets must have target_year = base_year + 5 to 10

### 6.4 Cross-Entity Rules

1. **Scope consistency**: An EmissionEstimate's scope must match its EmissionSource's scope. A Scope 1 source cannot produce a Scope 2 estimate.

2. **Inventory exclusivity**: Only one inventory per org per reporting_year. Creating a new inventory for the same year as an existing one fails.

3. **Base year anchoring**: An inventory designated as base_year must be locked before any reduction targets can reference it.

4. **Offset allocation**: Carbon credits can only be retired against a locked inventory year. Retired credits cannot exceed total gross emissions for that inventory.

5. **Facility cascade**: Closing a facility (`status=closed`) requires all its EmissionSources to be inactive first.

6. **Inventory completeness**: An inventory must have at least one EmissionEstimate covering each scope that the organization actually has sources for, before it can be locked.

7. **Data quality tiers**: Estimates with `data_quality=spend_based` or `extrapolated` are flagged in compliance reports with an uncertainty note per GHG Protocol guidance.

8. **Grid lookup precedence**: For Scope 2 estimates, if a facility has a country but no specific grid region, the country-level average grid intensity is used as fallback.

### 6.5 Temporal Rules

1. **Inventory year lock**: An inventory's reporting_year cannot be changed once the first estimate is added.
2. **Target progress calculation**: Progress is measured annually by comparing the most recent locked inventory against the base year inventory.
3. **Credit vintage**: Credits can only be retired against inventory years >= their vintage_year.
4. **Report freshness**: A compliance report is considered stale if the source inventory was modified (unlocked) after the report was generated.

---

## 7. Reference Data

### 7.1 Emission Factor Sources

| Source Code | Source Name | Coverage | Category |
|-------------|-------------|----------|----------|
| DEFRA | UK Government GHG Conversion Factors | UK, international | Government |
| EPA | US EPA eGRID | US (state-level) | Government |
| GLEC | Global Logistics Emissions Council Framework | Global freight | Industry |
| IEA | International Energy Agency | Global energy | Intergovernmental |
| IPCC | Intergovernmental Panel on Climate Change | Global (GWP values) | Scientific |
| ADEME | Base Carbone (French Agency) | France, EU | Government |
| Ecoinvent | Ecoinvent LCA Database | Global processes | LCA |
| Ember | Ember Global Electricity Review | 100+ countries grid | NGO |

### 7.2 Sample Grid Regions

| Region Code | Region Name | Country | Grid Intensity (gCO₂/kWh) | Data Source |
|-------------|-------------|---------|--------------------------|-------------|
| CAISO_NORTH | California ISO — North | US | 192 | EPA eGRID |
| CAISO_SOUTH | California ISO — South | US | 215 | EPA eGRID |
| PJM | PJM Interconnection | US | 378 | EPA eGRID |
| ERCOT | Electric Reliability Council of Texas | US | 364 | EPA eGRID |
| GB | Great Britain | GB | 207 | Ember/DEFRA |
| DE | Germany | DE | 332 | Ember |
| FR | France | FR | 56 | Ember |
| IS | Iceland | IS | 10 | Ember |
| NO | Norway | NO | 18 | Ember |
| AU-NSW | New South Wales | AU | 820 | Ember |
| AU-TAS | Tasmania | AU | 140 | Ember |
| JP-KN | Kansai (Japan) | JP | 470 | Ember |
| IN | India (national) | IN | 710 | IEA |
| CN | China (national) | CN | 550 | IEA |
| BR | Brazil (national) | BR | 100 | IEA |

### 7.3 Sample Emission Factors

| activity_id | Name | Source | Region | CO₂e/Unit | Unit | Scope |
|-------------|------|--------|--------|-----------|------|-------|
| electricity-supply_grid-source_residual_mix | Grid electricity — residual mix | DEFRA | GB | 0.207 | kWh | 2 |
| electricity-supply_grid-source_residual_mix | Grid electricity — residual mix | DEFRA | DE | 0.332 | kWh | 2 |
| electricity-supply_grid-source_residual_mix | Grid electricity — residual mix | EPA | US | 0.378 | kWh | 2 |
| fuel-combustion-natural_gas | Natural gas combustion | DEFRA | GB | 0.18316 | kWh | 1 |
| fuel-combustion-diesel | Diesel combustion | DEFRA | GB | 2.68 | liter | 1 |
| fuel-combustion-gasoline | Gasoline combustion | EPA | US | 2.31 | liter | 1 |
| freight-road-articulated_diesel | Freight — articulated HGV diesel | GLEC | GLOBAL | 0.62 | tonne_km | 3.4 |
| freight-sea-container | Freight — container ship | GLEC | GLOBAL | 0.013 | tonne_km | 3.4 |
| freight-air-long_haul | Freight — long haul air | GLEC | GLOBAL | 0.56 | tonne_km | 3.4 |
| travel-flight-short_haul_economy | Short-haul flight economy | DEFRA | GB | 0.125 | km | 3.6 |
| travel-flight-long_haul_business | Long-haul flight business | DEFRA | GB | 0.362 | km | 3.6 |
| travel-rail-national | National rail | DEFRA | GB | 0.028 | km | 3.6 |
| waste-landfill-municipal | Municipal waste to landfill | EPA | US | 0.58 | kg | 3.5 |
| purchased-goods-steel | Steel — section (cradle-to-gate) | ICE | GLOBAL | 1.61 | kg | 3.1 |
| purchased-goods-concrete | Concrete (cradle-to-gate) | ICE | GLOBAL | 0.13 | kg | 3.1 |
| fugitive-refrigerant-r410a | Refrigerant R410A leak | DEFRA | GB | 2088 | kg | 1 |

### 7.4 Scope 3 Categories Reference

| Number | Category | Direction | Typical Data Sources |
|--------|----------|-----------|---------------------|
| 1 | Purchased goods and services | Upstream | Supplier invoices, spend data, LCA databases |
| 2 | Capital goods | Upstream | Fixed asset register, procurement records |
| 3 | Fuel- and energy-related activities (not in S1/S2) | Upstream | Well-to-tank emission factors |
| 4 | Upstream transportation and distribution | Upstream | Logistics records, freight bills |
| 5 | Waste generated in operations | Upstream | Waste management records |
| 6 | Business travel | Upstream | Travel bookings, expense reports |
| 7 | Employee commuting | Upstream | Employee surveys, HR data |
| 8 | Upstream leased assets | Upstream | Lease agreements |
| 9 | Downstream transportation and distribution | Downstream | Sales logistics data |
| 10 | Processing of sold products | Downstream | Product specifications |
| 11 | Use of sold products | Downstream | Product energy/emission profiles |
| 12 | End-of-life treatment of sold products | Downstream | Product disposal data |
| 13 | Downstream leased assets | Downstream | Lease agreements |
| 14 | Franchises | Downstream | Franchise operations data |
| 15 | Investments | Downstream | Portfolio emissions, financed emissions |

### 7.5 Industry Classification (Sample)

| Code | Industry Name |
|------|---------------|
| AGR | Agriculture, Forestry & Fishing |
| MFG | Manufacturing |
| TEC | Technology / Software |
| RET | Retail & Consumer Goods |
| FIN | Financial Services |
| HEA | Healthcare |
| TRA | Transportation & Logistics |
| ENE | Energy & Utilities |
| CON | Construction |
| PRO | Professional Services |

### 7.6 Carbon Credit Registry Standards

| Registry Code | Full Name | Primary Project Types |
|---------------|-----------|----------------------|
| verra_vcs | Verra (Verified Carbon Standard) | REDD+, renewable energy, methane |
| gold_standard | Gold Standard | Renewable energy, community co-benefits |
| acr | American Carbon Registry | Forestry, methane, soil carbon |
| car | Climate Action Reserve | US-based projects |
| art | Architecture for REDD+ Transactions | REDD+ (jurisdictional) |
| isometric | Isometric | Carbon removal (durable) |

### 7.7 GWP Values (IPCC AR6)

| Gas | Chemical Formula | GWP100 Value |
|-----|-----------------|-------------|
| Carbon dioxide | CO₂ | 1 |
| Methane (fossil) | CH₄ | 29.8 |
| Methane (biogenic) | CH₄ | 27.0 |
| Nitrous oxide | N₂O | 273 |
| HFC-134a | CH₂FCF₃ | 1,530 |
| HFC-23 | CHF₃ | 14,600 |
| Sulfur hexafluoride | SF₆ | 25,200 |
| Nitrogen trifluoride | NF₃ | 17,400 |
| PFC-14 | CF₄ | 7,380 |