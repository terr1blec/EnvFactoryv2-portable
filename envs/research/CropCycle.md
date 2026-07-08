# CropCycle — Farm Management System

## 1. Existing-Environment Analysis

**Domain coverage across existing environments:**

| Domain | Count | Environments |
|---|---|---|
| travel | 11 | ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard |
| finance | 6 | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement |
| resource | 5 | BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM |
| business | 2 | DealFlow, StoreFlow |
| security | 1 | IAManager |
| social_media | 1 | SocialConnect |
| health | 1 | HealthBridge |
| legal | 1 | DocketPro |
| ip | 1 | DnsManager |
| energy | 1 | GridFlow |
| code | 1 | DevPlatform |
| gaming | 1 | GameStore |
| film | 1 | CinemaPro |
| academic | 1 | LearnHub |
| **environment** | **0** | — |
| **agriculture** | **0** | — |

Two domains remain completely uncovered: **environment** and **agriculture**. The agriculture domain is particularly rich for tool-use scenarios because it involves complex state machines (crop phenology), cross-entity dependencies, temporal constraints (pre-harvest intervals, growing seasons), regulatory compliance (pesticide recordkeeping, organic certification), and multi-step operational workflows (soil sampling → analysis → fertilizer recommendation → application → harvest → sale).

## 2. Proposed Research Directions

### Direction A: **CropCycle** — Precision Farm Management Platform (agriculture)
A farm management system modeled on real-world platforms (Farmable, xarvio Field Manager, farmOS, Cropwise by Syngenta, KisanHub, John Deere Operations Center). Users manage farms, fields, crops, growing seasons, and a full lifecycle of field operations (planting, spraying, fertilizing, irrigating, harvesting) with regulatory compliance, soil testing, equipment tracking, and yield recording. Complexities include BBCH growth-stage-based application windows, pre-harvest intervals, crop rotation constraints, pesticide recordkeeping mandates, and organic buffer zone rules.

### Direction B: **CarbonLedger** — Carbon Credit Registry and Trading Platform (environment)
A voluntary carbon market platform modeled on Verra, Gold Standard, and ICR registries. Users register emission-reduction projects, get them validated/verified, issue carbon credits, trade them on an exchange, and retire them. Complexities include project methodology qualification, double-counting prevention, vintage management, buffer pool contributions, and registry interoperability.

### Direction C: **WasteWatch** — Waste Management & Compliance Platform (environment)
A waste management platform modeled on Sensoneo and WasteCheck APIs. Users manage waste containers with fill-level sensors, schedule collection routes, classify waste by EWC codes, generate digital waste transfer notes, and track CO2e emissions. Complexities include hazardous waste classification, carrier verification, regulatory reporting, and route optimization.

**Committed direction: CropCycle** — Agriculture is completely uncovered, has the richest set of real-world APIs to model from, involves the most complex domain-specific state machines (crop growth stages), and offers the deepest regulatory and temporal constraint layers.

---

## 3. Overview

**CropCycle** is a precision farm management platform that helps growers plan, execute, and record all field operations throughout a growing season. It models the full agricultural lifecycle: from soil preparation and planting through crop protection, irrigation, fertilization, and harvest — with compliance, traceability, and analytics.

### Core Resources

**Farm** — An agricultural enterprise (organization) that owns or manages land. A farm has a name, address, timezone, production methods (conventional, organic, transitional), and accreditations.

**Field** — A discrete land parcel with known boundaries, area, soil type, and crop rotation history. Fields belong to a Farm and are the fundamental spatial unit.

**Crop** — A plant species / variety catalog (e.g., Corn `Pioneer P1197Y`, Soybean `Asgrow AG36X6`). Crops have typical maturity durations, recommended planting windows, and BBCH growth-stage definitions.

**Season** — A time-bounded growing period (e.g., "2025 Spring"). A season has a start/end date, a crop assignment at the farm level, and may span multiple fields.

**CropSeason** — The unique combination of a Season × Field × Crop. This is the core operational entity: it tracks the crop planted in a specific field during a specific season, with its current BBCH growth stage, planting date, and expected harvest window.

**Activity** — A field operation: land preparation, planting, spraying (pesticide/herbicide/fungicide), fertilizing, irrigation, scouting, or harvesting. Activities have a type, status (PLANNED, IN_PROGRESS, COMPLETED, CANCELLED), assigned worker, used equipment, applied products (with rates), and completion timestamps.

**Product** — An agricultural input: seed variety, fertilizer (with NPK rating), or pesticide (with EPA registration number, active ingredient, REI, PHI). Products have application units and recommended rates.

**Equipment** — Farm machinery: tractors, sprayers, harvesters, planters, irrigation systems. Equipment has type, make/model, tank capacity (for sprayers), working width, and maintenance schedule.

**Worker** — A farm employee or contractor assigned to perform activities. Workers have roles, certifications (pesticide applicator license), and contact information.

**HarvestYield** — A harvest record tied to a CropSeason: yield quantity, quality grade, moisture content, harvest date, and destination (storage, sale, feed).

**SoilSample** — A soil test result from a field location: pH, organic matter, N-P-K levels, cation exchange capacity, and micronutrients. Soil tests drive fertilizer recommendations.

**ComplianceRecord** — A regulatory record mandated for restricted-use pesticide applications: product used, amount, location, date, applicator name/certification, and pre-harvest interval observance.

**CropRotationPlan** — A multi-year plan specifying which crops follow which in each field, enforcing minimum rotation gaps to prevent disease buildup and nutrient depletion.

---

## 4. Research Findings

### 4.1 Real-World API Ecosystems

**Farmable API** (Spain-focused, EU regulatory) — RESTful v2 API with CRUD for farms, fields, spray jobs, fertilizer jobs, equipment, treatments, members, sales. Write capabilities for spray/fertilizer job submissions. Rate limit: 60 req/min. Supports Spanish regulatory IDs (SIEX codes) and sewage sludge documentation.

**xarvio Field Manager API** (BASF Digital Farming) — Comprehensive REST API covering farms, fields, crop seasons, tasks (spraying, fertilizing, land preparation, harvesting, soil sampling, seed treatment, water management, crop residue management), growth-stage predictions, satellite imagery, risk assessments, action recommendations, and nutritional status. Uses a crop-season-as-primary-entity model where each field has one crop per season.

**farmOS** (Open-source Drupal-based) — JSON:API with entity types: Asset (land, plant, animal, equipment, structure, sensor, water, material, product), Log (activity, observation, input, harvest, seeding, transplanting, lab test, maintenance, medical), Plan, Taxonomy Term. Logs have status (pending, done, abandoned), timestamps, geometry, flags, and movement tracking. Plant assets track variety, seeding/transplanting history.

**Cropwise Open Platform** (Syngenta) — Season-focused with Crop Zones (Season × Field unique pair). Operation types: irrigation, land preparation, planting, sampling, scouting, spraying, harvesting, maintenance, CP treatment, transportation, soil test, detasseling, flowering, roguing. Operation status lifecycle: PLANNED → IN_PROGRESS → COMPLETED → ARCHIVED. Supports agronomic info, variety tracking, and GeoJSON geometry.

**John Deere Operations Center** — Field Operations API for harvest, seeding, and application layers. Equipment API for machines (self-propelled) and implements (paired). Shapefile export with point-level data. Webhooks for async notifications.

**KisanHub** — Plot/growing-area level management with operations, crop schedules, soil testing, crop quality assessments, and variety tracking.

### 4.2 Crop Growth Stages (BBCH Scale)

The BBCH scale is the global standard for describing crop phenological development, adopted by BASF, Bayer, Syngenta, and the German Federal Research Centre. Principal stages:

| Code | Stage | Example for Cereals |
|---|---|---|
| 00-09 | Germination | Dry seed → coleoptile emerges |
| 10-19 | Leaf development | 1st leaf through coleoptile → 9+ leaves |
| 20-29 | Tillering | First tiller → max tillers |
| 30-39 | Stem elongation | Node 1 → flag leaf stage |
| 40-49 | Booting | Sheath extending → awns visible |
| 50-59 | Inflorescence emergence | Heading begins → fully emerged |
| 60-69 | Flowering (anthesis) | First anthers → flowering complete |
| 70-79 | Fruit development | Watery ripe → late milk |
| 80-89 | Ripening | Early dough → fully ripe |
| 90-99 | Senescence | Over-ripe → plant dead |

Action windows depend on BBCH stage: herbicides applied at BBCH 12-16 (2-6 leaves), fungicides at BBCH 37-39 (flag leaf), PGRs at BBCH 30-32 (start stem elongation).

### 4.3 Regulatory Compliance

**Pesticide Recordkeeping** (USDA 7 CFR §110) — For restricted-use pesticides (RUPs), applicators must record within 14 days: product name & EPA registration number, total amount applied, location (county/range/township, field ID, or legal description), date, applicator name & certification number. Records retained for 2 years. Spot treatments (<1/10 acre) have simplified requirements.

**Pre-Harvest Interval (PHI)** — The minimum days between last pesticide application and harvest. Varies by product and crop (0-60+ days). Violation can lead to crop seizure. Restricted-Entry Interval (REI) — minimum time before workers can enter treated areas.

**Organic Certification** (USDA 7 CFR §205) — 3-year transition period with no prohibited substances. Requires buffer zones from conventional fields. Mandates crop rotation, cover crops, and prohibitions on synthetic pesticides, GMOs, sewage sludge, and ionizing radiation.

**Crop Rotation** — Agronomic best practice and organic requirement: minimum 2 different crops in sequence. Purpose: break pest/disease cycles, manage soil fertility, reduce erosion. Nutrient management requires accounting for N from previous legume crop.

### 4.4 Soil Testing

Standard soil tests measure: pH (target 6.0-7.0 for most crops), phosphorus (P), potassium (K), calcium (Ca), magnesium (Mg), organic matter, cation exchange capacity (CEC), and micronutrients (Zn, Mn, Cu, Fe, B). Fertilizer recommendations are based on soil test results and crop-specific removal rates. NPK fertilizer labeling: e.g., 10-20-10 = 10% N, 20% P₂O₅, 10% K₂O.

---

## 5. Entities

### Farm
- **farm_id** (string, PK, prefix: `farm_`): Unique identifier
- **name** (string, 1-200 chars): Farm name
- **address** (string, 1-500 chars): Physical address
- **timezone** (string): IANA timezone identifier
- **production_method** (string): `CONVENTIONAL`, `ORGANIC`, `TRANSITIONAL`
- **total_acres** (float, >0): Total managed acreage
- **organic_certification_body** (string, nullable): Certifying agency if organic
- **organic_transition_date** (string, ISO date, nullable): Date transition started
- **created_at** (string, ISO 8601): Creation timestamp
- **updated_at** (string, ISO 8601): Last update

### Field
- **field_id** (string, PK, prefix: `field_`): Unique identifier
- **farm_id** (string, FK -> Farm): Owning farm
- **name** (string, 1-200 chars): Field name or ID (e.g., "North 40")
- **acres** (float, 0.1-10000.0): Field size
- **soil_type** (string): `SANDY_LOAM`, `SILT_LOAM`, `CLAY_LOAM`, `LOAM`, `SAND`, `CLAY`, `PEAT`
- **soil_ph** (float, nullable, 0.0-14.0): Last measured pH
- **soil_organic_matter_pct** (float, nullable, 0.0-100.0): Last measured OM%
- **slope** (string): `FLAT`, `GENTLE`, `MODERATE`, `STEEP`
- **irrigation_type** (string, nullable): `DRYLAND`, `PIVOT`, `DRIP`, `FLOOD`, `MICRO_SPRINKLER`
- **has_buffer_zone** (boolean): Whether organic buffer exists from adjacent non-organic land
- **status** (string): `ACTIVE`, `FALLOW`, `RETIRED`
- **last_crop** (string, nullable): Crop code from last season's planting
- **created_at** (string, ISO 8601): Creation timestamp

### Crop
- **crop_code** (string, PK, e.g., `CORN`, `SOYBN`, `WWHT`): Unique crop identifier
- **name** (string, 1-200 chars): Common name
- **scientific_name** (string, nullable): Botanical name
- **crop_family** (string): `GRASS`, `LEGUME`, `BRASSICA`, `SOLANACEAE`, `CUCURBIT`, `COMPOSITAE`, `CHENOPOD`, `OTHER`
- **typical_maturity_days** (integer, 30-365): Days from planting to harvest
- **nitrogen_need** (string): `LOW`, `MEDIUM`, `HIGH`
- **is_cover_crop** (boolean): Whether used as cover/green manure
- **active** (boolean): Whether this crop is available for planting

### CropVariety
- **variety_id** (string, PK, prefix: `var_`): Unique identifier
- **crop_code** (string, FK -> Crop): Parent crop
- **name** (string, 1-200 chars): Variety name (e.g., "Pioneer P1197Y")
- **brand** (string, nullable): Seed company
- **relative_maturity_days** (integer): CRM days
- **traits** (list of strings): `RR`, `BT`, `HT`, `LL`, `CONV`, `ORGANIC`
- **active** (boolean): Available for use

### Season
- **season_id** (string, PK, prefix: `seas_`): Unique identifier
- **farm_id** (string, FK -> Farm): Owning farm
- **name** (string, 1-200 chars): e.g., "2025 Spring"
- **start_date** (string, ISO date): Season begins
- **end_date** (string, ISO date): Season ends
- **status** (string): `PLANNING`, `ACTIVE`, `COMPLETE`, `ARCHIVED`
- **created_at** (string, ISO 8601)

### CropSeason
- **crop_season_id** (string, PK, prefix: `cs_`): Unique identifier
- **season_id** (string, FK -> Season): Parent season
- **field_id** (string, FK -> Field): Field planted
- **crop_code** (string, FK -> Crop): Crop planted
- **variety_id** (string, FK -> CropVariety, nullable): Specific variety
- **planting_date** (string, ISO date, nullable): Actual planting date
- **bbch_stage** (integer, 0-99, nullable): Current BBCH growth stage
- **bbch_updated_at** (string, ISO 8601, nullable): When stage was last assessed
- **expected_harvest_date** (string, ISO date, nullable): Projected harvest window
- **actual_harvest_date** (string, ISO date, nullable): When harvested
- **planting_density** (float, nullable): Seeds/plants per acre
- **row_spacing_inches** (float, nullable): Row spacing
- **status** (string): `PLANNED`, `PLANTED`, `GROWING`, `HARVESTED`, `FAILED`, `ABANDONED`
- **notes** (string, max 2000, nullable)
- **created_at** (string, ISO 8601)

### Activity
- **activity_id** (string, PK, prefix: `act_`): Unique identifier
- **crop_season_id** (string, FK -> CropSeason): Which crop/field/season
- **type** (string): `LAND_PREPARATION`, `PLANTING`, `SPRAYING`, `FERTILIZING`, `IRRIGATION`, `SCOUTING`, `HARVESTING`, `CULTIVATION`, `MAINTENANCE`
- **status** (string): `PLANNED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED`
- **assigned_worker_id** (string, FK -> Worker, nullable)
- **equipment_id** (string, FK -> Equipment, nullable)
- **start_datetime** (string, ISO 8601, nullable): When work began
- **end_datetime** (string, ISO 8601, nullable): When work finished
- **acres_covered** (float, nullable): Area treated
- **notes** (string, max 2000, nullable)
- **created_at** (string, ISO 8601)
- **updated_at** (string, ISO 8601)

### ActivityProduct
- **activity_product_id** (string, PK, prefix: `ap_`): Unique identifier
- **activity_id** (string, FK -> Activity): Parent activity
- **product_id** (string, FK -> Product): Applied product
- **rate_per_acre** (float): Application rate
- **rate_unit** (string): `GALLONS`, `POUNDS`, `LITERS`, `KILOGRAMS`, `OUNCES`, `SEEDS`
- **total_amount** (float): Total product used
- **tank_mix_ratio** (float, nullable): If tank mixed, proportion

### Product
- **product_id** (string, PK, prefix: `prod_`): Unique identifier
- **name** (string, 1-200 chars): Product name
- **category** (string): `SEED`, `FERTILIZER`, `PESTICIDE`, `HERBICIDE`, `FUNGICIDE`, `INSECTICIDE`, `ADJUVANT`, `BIOLOGICAL`
- **manufacturer** (string): Manufacturer name
- **epa_registration_number** (string, nullable): EPA Reg No. for pesticides
- **active_ingredient** (string, nullable): Chemical name
- **signal_word** (string, nullable): `CAUTION`, `WARNING`, `DANGER`
- **restricted_use** (boolean): Whether RUP
- **reentry_interval_hours** (integer, nullable): REI in hours
- **pre_harvest_interval_days** (integer, nullable): PHI in days
- **phi_by_crop** (dict, nullable): Crop-specific PHI overrides `{crop_code: days}`
- **npk_ratio** (string, nullable): e.g., "10-20-10" for fertilizers
- **unit** (string): `GALLONS`, `POUNDS`, `LITERS`, `KILOGRAMS`, `BAGS`, `SEEDS`
- **active** (boolean): Available for use

### Equipment
- **equipment_id** (string, PK, prefix: `eq_`): Unique identifier
- **farm_id** (string, FK -> Farm): Owning farm
- **name** (string, 1-200 chars): Equipment name
- **type** (string): `TRACTOR`, `SPRAYER`, `HARVESTER`, `PLANTER`, `TILLAGE`, `IRRIGATION`, `HAND_TOOL`, `DRONE`, `OTHER`
- **make** (string): Manufacturer
- **model** (string): Model number
- **year** (integer, nullable): Model year
- **tank_capacity_gallons** (float, nullable): For sprayers
- **working_width_feet** (float, nullable): Implement width
- **horsepower** (integer, nullable): Engine power
- **status** (string): `OPERATIONAL`, `MAINTENANCE`, `BROKEN`, `RETIRED`
- **last_maintenance_date** (string, ISO date, nullable)
- **created_at** (string, ISO 8601)

### Worker
- **worker_id** (string, PK, prefix: `wkr_`): Unique identifier
- **farm_id** (string, FK -> Farm): Employing farm
- **first_name** (string, 1-100 chars)
- **last_name** (string, 1-100 chars)
- **role** (string): `FARMER`, `MANAGER`, `OPERATOR`, `AGRO`, `LABOR`, `CONTRACTOR`
- **pesticide_license_number** (string, nullable): Applicator cert #
- **pesticide_license_expiry** (string, ISO date, nullable)
- **phone** (string, nullable)
- **email** (string, nullable)
- **active** (boolean)

### HarvestYield
- **harvest_id** (string, PK, prefix: `harv_`): Unique identifier
- **crop_season_id** (string, FK -> CropSeason)
- **activity_id** (string, FK -> Activity): Harvesting activity
- **harvest_date** (string, ISO date)
- **yield_amount** (float): Quantity harvested
- **yield_unit** (string): `BUSHELS`, `TONS`, `POUNDS`, `KILOGRAMS`, `BARRELS`
- **moisture_pct** (float, nullable, 0.0-100.0): Moisture content at harvest
- **quality_grade** (string, nullable): `NO_1`, `NO_2`, `NO_3`, `FEED`, `PREMIUM`
- **destination** (string, nullable): `STORAGE`, `SOLD`, `FEED`, `SEED`
- **buyer** (string, nullable): If sold, buyer name
- **price_per_unit** (float, nullable): Sale price
- **notes** (string, max 2000, nullable)

### SoilSample
- **sample_id** (string, PK, prefix: `soil_`): Unique identifier
- **field_id** (string, FK -> Field): Field sampled
- **sample_date** (string, ISO date): When sampled
- **sampling_depth_inches** (integer): Typically 6 or 8
- **ph** (float, nullable, 0.0-14.0)
- **nitrogen_ppm** (float, nullable)
- **phosphorus_ppm** (float, nullable)
- **potassium_ppm** (float, nullable)
- **calcium_ppm** (float, nullable)
- **magnesium_ppm** (float, nullable)
- **sulfur_ppm** (float, nullable)
- **zinc_ppm** (float, nullable)
- **manganese_ppm** (float, nullable)
- **organic_matter_pct** (float, nullable)
- **cec_meq100g** (float, nullable): Cation exchange capacity
- **laboratory** (string, nullable): Lab name
- **notes** (string, max 2000, nullable)

### ComplianceRecord
- **compliance_id** (string, PK, prefix: `comp_`): Unique identifier
- **activity_id** (string, FK -> Activity): Associated spraying activity
- **product_id** (string, FK -> Product): Applied pesticide
- **epa_registration_number** (string): EPA Reg No.
- **total_amount_applied** (float): Quantity used
- **application_date** (string, ISO date): When applied
- **field_location** (string): Location description
- **applicator_worker_id** (string, FK -> Worker): Who applied
- **phi_observed_days** (integer): Days until harvest
- **phi_compliant** (boolean): Was PHI respected?
- **record_created_date** (string, ISO date): Within 14 days?
- **created_at** (string, ISO 8601)

### CropRotationPlan
- **rotation_id** (string, PK, prefix: `rot_`): Unique identifier
- **field_id** (string, FK -> Field): Field this plan covers
- **plan_years** (integer): Number of years in rotation cycle
- **sequence** (list of strings): Ordered list of crop_codes
- **current_position** (integer): Index in sequence for current season
- **active** (boolean)

---

## 6. Tools

### Farm Management

**`create_farm`** — Create a new farm. Validates name uniqueness per user.
- Params: `name` (required), `address`, `timezone` (required), `production_method` (default: `CONVENTIONAL`), `total_acres`, `organic_certification_body`, `organic_transition_date`
- Returns: Farm object
- Errors: `INVALID_PRODUCTION_METHOD`, `NAME_TAKEN`, `INVALID_TIMEZONE`

**`get_farm`** — Retrieve farm details.
- Params: `farm_id`
- Returns: Farm with summary (field count, active seasons, total acres)

**`update_farm`** — Update farm fields. Cannot change `production_method` from `ORGANIC` to `CONVENTIONAL` if any field has certified organic crop.
- Params: `farm_id`, mutable fields
- Errors: `ORGANIC_CERT_ACTIVE`, `INVALID_TRANSITION`

**`delete_farm`** — Soft-delete. Fails if any field has an active CropSeason.
- Params: `farm_id`
- Errors: `FARM_HAS_ACTIVE_SEASONS`

**`list_farms`** — Paginated list with filters by `production_method`, `status`.

### Field Management

**`create_field`** — Create a field on a farm. If farm is `ORGANIC`, `has_buffer_zone` is required.
- Params: `farm_id` (required), `name` (required), `acres` (required), `soil_type`, `slope`, `irrigation_type`, `has_buffer_zone`
- Errors: `FARM_NOT_FOUND`, `NAME_TAKEN_ON_FARM`, `BUFFER_REQUIRED_FOR_ORGANIC`

**`get_field`** — Retrieve field with soil test history summary and current crop.
- Params: `field_id`

**`update_field`** — Update field properties. Status changes validated.
- Params: `field_id`, mutable fields

**`delete_field`** — Soft-delete. Fails if any active or planned CropSeason exists.
- Params: `field_id`
- Errors: `FIELD_HAS_ACTIVE_CROPS`

**`list_fields`** — Filter by `farm_id`, `soil_type`, `status`, `irrigation_type`.

### Crop & Variety Management

**`list_crops`** — List available crops, filterable by `crop_family`, `is_cover_crop`.

**`get_crop`** — Crop details including BBCH stage descriptions.

**`list_crop_varieties`** — Filter by `crop_code`, `brand`, `traits`.

### Season & CropSeason Management

**`create_season`** — Create a growing season. Validates date range and uniqueness.
- Params: `farm_id` (required), `name` (required), `start_date` (required), `end_date` (required), `status` (default: `PLANNING`)
- Errors: `START_AFTER_END`, `NAME_TAKEN`, `OVERLAPS_EXISTING_SEASON`

**`get_season`** — Season with list of CropSeasons.

**`update_season`** — Update season. Can't change dates after any CropSeason has status `PLANTED` or later.
- Errors: `CROPS_ACTIVE`

**`list_seasons`** — Filter by `farm_id`, `status`, `year`.

**`plant_crop`** — Create a CropSeason (plant a crop in a field). Validates: field is on same farm as season; no other CropSeason exists for same field+season; crop rotation plan (if any) allows this crop. Sets status to `PLANTED`, records planting_date, sets initial BBCH based on crop.
- Params: `season_id` (required), `field_id` (required), `crop_code` (required), `variety_id`, `planting_date` (required), `planting_density`, `row_spacing_inches`
- Errors: `FIELD_NOT_ON_FARM`, `FIELD_ALREADY_PLANTED`, `CROP_NOT_IN_ROTATION`, `SEASON_NOT_ACTIVE`, `INVALID_VARIETY_FOR_CROP`

**`update_crop_season`** — Update BBCH stage, status, or other fields. Status transitions: `PLANNED`→`PLANTED`→`GROWING`→`HARVESTED`, `GROWING`→`FAILED`. No backward transitions.
- Errors: `INVALID_STATUS_TRANSITION`

**`get_crop_season`** — Full details with linked activities, harvests, and compliance records.

**`list_crop_seasons`** — Filter by `season_id`, `field_id`, `crop_code`, `status`.

### Activity Management

**`create_activity`** — Create a field operation. Validates that the activity type is allowed for the CropSeason's current BBCH stage (e.g., SPRAYING only on certain growth stages; HARVESTING only after PHI has elapsed since last spray).
- Params: `crop_season_id` (required), `type` (required), `assigned_worker_id`, `equipment_id`, `start_datetime`, `notes`
- Errors: `INVALID_FOR_BBCH_STAGE`, `PHI_NOT_MET`, `EQUIPMENT_NOT_AVAILABLE`, `WORKER_NOT_CERTIFIED`

**`update_activity`** — Change activity fields. Once `COMPLETED`, only `notes` can change.
- Errors: `ACTIVITY_ALREADY_COMPLETED`

**`complete_activity`** — Mark activity as `COMPLETED`, record `end_datetime`. For SPRAYING activities, also creates ComplianceRecord if the product is RUP.
- Params: `activity_id`, `end_datetime`, `acres_covered`
- Errors: `MISSING_PRODUCT_DATA`

**`cancel_activity`** — Set status to `CANCELLED`.

**`list_activities`** — Filter by `crop_season_id`, `type`, `status`, `assigned_worker_id`, date range.

### Product & Application Management

**`add_product_to_activity`** — Record a product used in an activity. For SPRAYING, validates PHI and REI for the crop. For FERTILIZING, validates NPK rate.
- Params: `activity_id` (required), `product_id` (required), `rate_per_acre` (required), `rate_unit` (required), `tank_mix_ratio`
- Errors: `PRODUCT_NOT_FOR_ACTIVITY_TYPE`, `RATE_EXCEEDS_MAX`, `PHI_TOO_LONG_FOR_CROP`, `PRODUCT_EXPIRED`

**`remove_product_from_activity`** — Remove a product record.

**`list_products`** — Filter by `category`, `manufacturer`, `restricted_use`.

### Harvest Management

**`record_harvest`** — Record yield for a CropSeason. Validates: CropSeason status is `GROWING` (transitions to `HARVESTED`); if any SPRAYING activity exists on this CropSeason, checks that PHI is satisfied for all sprayed products. Creates HarvestYield record.
- Params: `crop_season_id` (required), `harvest_date` (required), `yield_amount` (required), `yield_unit` (required), `moisture_pct`, `quality_grade`, `destination`, `buyer`, `price_per_unit`
- Errors: `CROP_NOT_GROWING`, `PHI_NOT_SATISFIED`, `MOISTURE_TOO_HIGH`

**`get_harvest`** — Retrieve harvest record.

**`list_harvests`** — Filter by `crop_season_id`, `field_id`, `harvest_date` range.

### Soil Sampling

**`submit_soil_sample`** — Submit a soil test result for a field. Can also trigger a fertilizer recommendation.
- Params: `field_id` (required), `sample_date` (required), `ph`, `nitrogen_ppm`, `phosphorus_ppm`, `potassium_ppm`, `organic_matter_pct`, `cec_meq100g`, plus optional micronutrients, `laboratory`
- Errors: `FIELD_NOT_FOUND`

**`get_soil_samples`** — Retrieve soil test history for a field. Returns latest result summary plus trend.

**`get_fertilizer_recommendation`** — Given a field and upcoming crop, returns N-P-K recommendation based on latest soil sample and crop removal rates.
- Params: `field_id`, `crop_code`, `expected_yield`
- Returns: Recommendation with pounds N/P₂O₅/K₂O per acre

### Equipment Management

**`register_equipment`** — Add equipment to farm.
- Errors: `DUPLICATE_NAME_ON_FARM`

**`update_equipment_status`** — Set status. If `BROKEN`, checks no active activity uses this equipment.

**`list_equipment`** — Filter by `farm_id`, `type`, `status`.

### Worker Management

**`add_worker`** — Add farm worker.
- Errors: `LICENSE_EXPIRED`

**`update_worker`** — Update worker info and license.

**`list_workers`** — Filter by `farm_id`, `role`, `active`.

### Compliance

**`get_compliance_record`** — Retrieve a compliance record by ID.

**`list_compliance_records`** — Filter by `farm_id`, `worker_id`, `date_range`, `phi_compliant`.

**`generate_compliance_report`** — Generate summary of RUP applications for a date range. Validates all records were created within 14 days of application.
- Params: `farm_id`, `start_date`, `end_date`
- Returns: Summary with total applications, PHI compliance rate, applicator breakdown

### Crop Rotation

**`create_rotation_plan`** — Define a multi-year rotation sequence for a field.
- Params: `field_id` (required), `sequence` (required, array of crop_codes, min 2), `plan_years`
- Errors: `SEQUENCE_TOO_SHORT`, `DUPLICATE_CROP_IN_SEQUENCE`

**`get_rotation_plan`** — Retrieve plan with current position and upcoming crops.
- Errors: `PLAN_NOT_FOUND`

**`update_rotation_plan`** — Change sequence. Fails if current season planting already committed.
- Errors: `CURRENT_SEASON_LOCKED`

### BBCH & Growth Monitoring

**`update_bbch_stage`** — Manually update a CropSeason's BBCH stage.
- Params: `crop_season_id`, `bbch_stage` (0-99)
- Errors: `INVALID_BBCH_FOR_CROP`, `BBCH_OUT_OF_RANGE`

**`get_growth_stage_info`** — Return BBCH stage name/description for a given crop and stage number.

### Dashboard & Analytics

**`get_field_dashboard`** — Overview of a field: current crop, BBCH stage, days since planting, upcoming activities, soil test summary, rotation position.

**`get_season_summary`** — Season totals: planted acres by crop, completed activities, total harvest by crop, cost summary.

---

## 7. Complexity Design

### Lifecycle & State Machines

**CropSeason State Machine:**
```
PLANNED ──(plant)──→ PLANTED ──(bbch > 10)──→ GROWING ──(harvest)──→ HARVESTED
                        │                     │
                        └──(fail)──→ FAILED    └──(fail)──→ FAILED
                                              GROWING ──→ ABANDONED
```
- Transitions from `PLANTED→GROWING` happen automatically when the BBCH stage exceeds 10 (first leaf through coleoptile for cereals).
- `HARVESTED` is the terminal success state; `FAILED` and `ABANDONED` are terminal failure states.

**Activity State Machine:**
```
PLANNED ──(start)──→ IN_PROGRESS ──(complete)──→ COMPLETED
    │                      │
    └──(cancel)──→ CANCELLED   └──(cancel)──→ CANCELLED
```
- A `COMPLETED` activity cannot be modified (except notes).
- A SPRAYING activity that is `COMPLETED` automatically generates a ComplianceRecord.

**Season State Machine:**
```
PLANNING ──(activate)──→ ACTIVE ──(close)──→ COMPLETE ──→ ARCHIVED
```
- CropSeasons can only be created when Season is `PLANNING` or `ACTIVE`.
- Changing from `PLANNING→ACTIVE` validates at least one CropSeason exists.

### Rules

**R1 — Pre-Harvest Interval Enforcement:** When a SPRAYING activity is recorded using a product with a PHI > 0, any HARVESTING activity on that CropSeason is blocked until `(harvest_date - last_spray_date) >= max(phi_by_crop.get(crop, product.phi))`. If a tank mix includes multiple products, the longest PHI applies. This models real-world regulation where violating PHI can lead to crop destruction.

**R2 — Restricted-Entry Interval Adherence:** After a SPRAYING activity is completed with a product having an REI > 0, no worker can be assigned a SCOUTING or HARVESTING activity on that CropSeason until `(current_time - spray_end_time) >= REI_hours`. Models the real-world regulation protecting workers from pesticide exposure.

**R3 — Crop Rotation Compliance:** When planting a crop (`plant_crop`), if a CropRotationPlan exists for that field, the system checks that the new crop_code is the next expected crop in the rotation sequence. If the same crop family was planted in the same field within the last 2 seasons, the operation is blocked. Models real-world agronomy: planting corn after corn increases pest pressure and depletes specific nutrients.

**R4 — Organic Buffer Zone Requirement:** For a farm with `production_method = ORGANIC`, any field adjacent (same farm, within 100 ft) to a field with conventional pesticide use must have `has_buffer_zone = true`. If a conventional field is created adjacent to an organic one, the organic field's buffer requirement is flagged and the organic certifier must be notified. Models USDA organic regulation §205.202(c).

**R5 — Pesticide Applicator Certification Validity:** A SPRAYING activity using a restricted-use product requires the `assigned_worker` to have a valid `pesticide_license_number` with an unexpired `pesticide_license_expiry`. Without a valid license, the activity creation is blocked. Models federal and state regulations requiring certified applicators for RUPs.

**R6 — 14-Day Compliance Recording Window:** Any completed SPRAYING activity using a restricted-use product must have its ComplianceRecord created within 14 days of the application date (triggered automatically on `complete_activity`). If the `generate_compliance_report` spans dates where records were created >14 days late, it flags a "late record" violation. Models USDA 7 CFR §110.3(c).

**R7 — BBCH-Based Application Windows:** Certain activity types are restricted by the CropSeason's current BBCH stage. For example:
- Pre-emergence herbicides: only allowed at BBCH 00-09
- Post-emergence herbicides: BBCH 10-16 (for cereals)
- Fungicides: BBCH 30-59
- Harvest: BBCH 80-99 (for most crops)
If an activity type is attempted at a disallowed BBCH stage, the `create_activity` call fails with `INVALID_FOR_BBCH_STAGE`.

**R8 — Equiment Maintenance Interlock:** Equipment in `MAINTENANCE` or `BROKEN` status cannot be assigned to any activity. If equipment maintenance is overdue (based on `last_maintenance_date` + 365 days), the system warns but does not block — modeling real-world where deferred maintenance is common but risky.

**R9 — Organic Transition Lock:** A farm with `production_method = TRANSITIONAL` that has been in that state for < 3 years cannot use synthetic pesticides or fertilizers on fields designated for eventual organic certification. The system checks the `organic_transition_date` and blocks prohibited inputs. Models the USDA 3-year transition rule.

**R10 — Maximum Soil Sample Age:** Fertilizer recommendations (`get_fertilizer_recommendation`) require a soil sample no older than 3 years. If the most recent sample is older, the tool returns a warning and a null recommendation, forcing the user to submit a new soil sample. Models real-world agronomy: stale soil tests lead to inaccurate fertilizer recommendations.

### Dependencies

**D1 — Season Activation Requires Plantings:** A Season cannot transition from `PLANNING` to `ACTIVE` unless at least one CropSeason exists on it (representing a planted crop). This prevents empty seasons from being marked active.

**D2 — Field Deletion Cascades:** A field cannot be deleted (soft or hard) if it has any non-terminal CropSeasons (status ≠ `HARVESTED`, `FAILED`, `ABANDONED`). The user must first harvest, fail, or abandon all active CropSeasons on that field.

**D3 — Worker Unavailable for Activities:** A Worker cannot be assigned as the applicator for a SPRAYING activity using a restricted-use product if their pesticide license has expired. Additionally, if a Worker has 40+ hours of `COMPLETED` activities in the past 7 days, they cannot be assigned new activities (models realistic labor regulations / fatigue management).

**D4 — Product Disposal Cascade:** A Product cannot be deleted if there are any existing ActivityProduct records referencing it. The product must be deactivated (`active = false`) instead, which prevents new usage while preserving historical records.

**D5 — Farm Production Method Lock:** A farm with `production_method = ORGANIC` cannot switch to `CONVENTIONAL` if any CropSeason in the past 2 years was certified organic and harvested. This prevents "greenwashing" — farms flipping back and forth.

**D6 — CropSeason Status Consistency:** A CropSeason's status must remain `GROWING` until all planned activities for that season are completed (or cancelled). If a user tries to transition to `HARVESTED` without having first recorded a HARVESTING activity, the system blocks it.

### Constraints

**C1 — Name Uniqueness per Farm:** Farm, Field, and Equipment names must be unique within their parent farm (case-insensitive). This models real-world farm management where you can't have two "North 40" fields.

**C2 — Maximum Application Rate Per Acre:** Product application rates are capped by a `max_rate` derived from the product registration (for pesticides) or agronomic guidelines (for fertilizers). If the `rate_per_acre` exceeds the maximum, the call fails with `RATE_EXCEEDS_MAX`. Models real-world label restrictions.

**C3 — Season Date Boundaries:** A Season's `start_date` must be at least 30 days before its `end_date`. CropSeason `planting_date` must fall within the parent Season's `[start_date, end_date]`. This prevents unrealistically short seasons.

**C4 — Harvest Yield vs. Field Size:** Recorded yield amounts are capped at reasonable maxima per crop: for corn, max ~300 bu/acre; for soybeans ~100 bu/acre. Values exceeding these crop-specific thresholds are flagged as potential data-entry errors (warn, do not block).

**C5 — Soil pH Range:** Soil pH must be 0.0-14.0 (chemically impossible outside this range). Most agricultural soils fall between 4.5-8.5. A value outside 3.5-10.0 triggers a warning.

**C6 — Multiple SPRAYING PHI Enforcement:** If multiple SPRAYING activities on the same CropSeason use products with different PHIs, the `record_harvest` tool uses the MAX PHI of all products applied. This models the real-world rule: "if you tank mix, use the longest PHI."

**C7 — CropSeason Count per Field per Season:** A field can have at most one active CropSeason per Season (represented by the unique `(season_id, field_id)` pair). This prevents double-planting the same field in the same season.

**C8 — Work Hour Limits on Equipment:** A single piece of equipment cannot be assigned to overlapping activities (time-based conflict detection). Additionally, equipment cannot be used for more than 14 hours in a continuous 24-hour period (realistic operator fatigue rules).

**C9 — Perennial Crop Rotation Exception:** For perennial crops (e.g., alfalfa, tree fruit), the crop rotation rule (R3) is waived — the same crop can be planted year after year. The system maintains a `perennial` flag on the Crop entity to implement this exception.

---

## 8. Reference Data

### Crops (10 entries)

| crop_code | name | crop_family | typical_maturity_days | nitrogen_need | is_cover_crop |
|---|---|---|---|---|---|
| CORN | Corn (Maize) | GRASS | 110-130 | HIGH | false |
| SOYBN | Soybean | LEGUME | 100-120 | LOW | false |
| WWHT | Winter Wheat | GRASS | 240-270 | MEDIUM | false |
| SWHT | Spring Wheat | GRASS | 100-120 | MEDIUM | false |
| COTTO | Cotton | OTHER | 140-160 | MEDIUM | false |
| RICE | Rice | GRASS | 120-150 | HIGH | false |
| ALFAL | Alfalfa | LEGUME | 60-75 (cut) | LOW | false |
| SUNFL | Sunflower | COMPOSITAE | 100-120 | MEDIUM | false |
| CRYE | Cereal Rye | GRASS | — | LOW | true |
| CRP | Crimson Clover | LEGUME | — | LOW | true |

### Products (12 entries)

| product_id | name | category | manufacturer | npk_ratio | restricted_use | pre_harvest_interval_days | reentry_interval_hours |
|---|---|---|---|---|---|---|---|
| prod_001 | Urea 46-0-0 | FERTILIZER | Nutrien | 46-0-0 | false | 0 | 0 |
| prod_002 | DAP 18-46-0 | FERTILIZER | Nutrien | 18-46-0 | false | 0 | 0 |
| prod_003 | Potash 0-0-60 | FERTILIZER | Mosaic | 0-0-60 | false | 0 | 0 |
| prod_004 | 10-34-0 Starter | FERTILIZER | Yara | 10-34-0 | false | 0 | 0 |
| prod_005 | Roundup PowerMAX | HERBICIDE | Bayer | — | false | 14 | 4 |
| prod_006 | Liberty 280 SL | HERBICIDE | BASF | — | false | 24 | 12 |
| prod_007 | Warrior II | INSECTICIDE | Syngenta | — | true | 21 | 24 |
| prod_008 | Priaxor | FUNGICIDE | BASF | — | false | 21 | 12 |
| prod_009 | Force 3G | INSECTICIDE | Amvac | — | true | 30 | 24 |
| prod_010 | Gramoxone SL 2.0 | HERBICIDE | Syngenta | — | true | 60 | 12 |
| prod_011 | Mancozeb 75 WG | FUNGICIDE | UPL | — | false | 14 | 24 |
| prod_012 | 2,4-D Amine 4 | HERBICIDE | Nufarm | — | false | 30 | 12 |

### Equipment (8 entries)

| name | type | tank_capacity_gallons | working_width_feet | horsepower |
|---|---|---|---|---|
| John Deere 8295R | TRACTOR | — | — | 295 |
| Case IH 9250 | SPRAYER | 1200 | 90 | 280 |
| John Deere S770 | HARVESTER | — | 35 | 471 |
| Kinze 3660 | PLANTER | — | 40 | — |
| John Deere 625F | HARVESTER | — | 30 | 375 |
| Ammonia Applicator | TILLAGE | — | 45 | — |
| Case IH Patriot 4440 | SPRAYER | 1200 | 100 | 300 |
| Valley Pivot | IRRIGATION | — | — | — |

### Workers (4 entries)

| first_name | last_name | role | pesticide_license_number | pesticide_license_expiry |
|---|---|---|---|---|
| John | Farmer | FARMER | CA-12345 | 2026-12-31 |
| Maria | Agronomo | AGRO | CA-23456 | 2025-06-30 |
| Bob | Operator | OPERATOR | CA-34567 | 2024-03-15 |
| Carlos | Garcia | LABOR | null | null |

### Soil Types (7 entries)

| code | description | typical_ph_range |
|---|---|---|
| SANDY_LOAM | Sandy loam — well drained, low OM | 5.5-7.0 |
| SILT_LOAM | Silt loam — moderate drainage, moderate OM | 6.0-7.5 |
| CLAY_LOAM | Clay loam — slow drainage, moderate OM | 5.5-7.0 |
| LOAM | Loam — ideal texture, good drainage | 6.0-7.5 |
| SAND | Sand — very well drained, low OM | 5.0-6.5 |
| CLAY | Clay — poor drainage, high OM | 5.5-7.0 |
| PEAT | Peat — organic soil, acidic | 4.0-6.0 |

### BBCH Principal Growth Stages (cereals)

| code | name | description |
|---|---|---|
| 0 | Germination | Dry seed through emergence |
| 1 | Leaf development | 1st leaf through 9+ leaves |
| 2 | Tillering | Side shoot formation |
| 3 | Stem elongation | Node formation through flag leaf |
| 4 | Booting | Flag leaf sheath swelling |
| 5 | Inflorescence emergence | Head emerges from boot |
| 6 | Flowering | Anthesis |
| 7 | Fruit development | Grain fill stages |
| 8 | Ripening | Dough stages through maturity |
| 9 | Senescence | Plant death/dormancy |

### Activity Type to BBCH Stage Allowances

| activity_type | allowed_bbch_start | allowed_bbch_end | notes |
|---|---|---|---|
| LAND_PREPARATION | 0 | 9 | Before planting |
| PLANTING | 0 | 9 | At or before emergence |
| SPRAYING (pre-emerge herbicide) | 0 | 9 | Before crop emerges |
| SPRAYING (post-emerge herbicide) | 10 | 19 | Cereal leaf stages |
| SPRAYING (fungicide T1) | 30 | 32 | 1st node detectable |
| SPRAYING (fungicide T2) | 37 | 39 | Flag leaf stage |
| SPRAYING (fungicide T3) | 51 | 59 | Head emergence |
| FERTILIZING (N sidedress) | 12 | 16 | V4-V6 corn |
| SCOUTING | 0 | 99 | Any stage |
| IRRIGATION | 10 | 89 | After emergence through maturity |
| HARVESTING | 80 | 99 | Ripened crop |

---

## 9. Sources

1. **Farmable API Documentation** (docs.farmable.tech) — Entity definitions for farms, fields, treatments, equipment, spray/fertilizer jobs, members, sales. Regulatory compliance with Spanish SIEX codes.
2. **xarvio Field Manager Public API** (developer.xarvio.com) — Comprehensive farm management endpoints: crop seasons, tasks (spraying, fertilizing, harvesting, soil sampling, land preparation, water management), growth stage predictions, risk assessment. Crop-season-as-primary-entity model.
3. **farmOS Data Model Documentation** (farmos.org/model/type) — Entity types: Asset (land, plant, animal, equipment), Log (activity, observation, input, harvest, seeding, transplanting, lab test). Log status lifecycle (pending→done→abandoned). Planting, harvesting, and equipment tracking patterns.
4. **Cropwise Open Platform** (open-platform.cropwise.com) — Season/Farm/Field/CropZone entity model with uniqueness constraint (Season×Field). Operation types and lifecycle (PLANNED→IN_PROGRESS→COMPLETED→ARCHIVED). Agronomic info, varieties, geometry.
5. **John Deere Operations Center / Develop with Deere** (developer.deere.com) — Field Operations API for harvest/seeding/application layers. Equipment classification (machine vs implement), measurement data, shapefile exports.
6. **KisanHub API Documentation** (docs.kisanhub.com) — Plot management, crop schedules, operations, soil testing, crop quality assessments, variety tracking.
7. **BBCH Monograph** (julius-kuehn.de) — Complete BBCH growth stage scale definition. Principal stages 0-9, secondary stages 0-9. Used by BASF, Bayer, Syngenta for timing recommendations.
8. **USDA Pesticide Recordkeeping 7 CFR §110** (law.cornell.edu/cfr/text/7/110.3) — Requirements: records within 14 days, 2-year retention, data fields (EPA reg number, location, date, applicator), spot treatment exceptions.
9. **Pre-Harvest Interval Regulations** (canada.ca — Health Canada PHI guidelines; npic.orst.edu — NPIC PHI facts) — PHI definition, REI distinction, tank mix rule (longest PHI applies), legal consequences of violation.
10. **USDA Organic Regulations 7 CFR §205** (govinfo.gov, justia.com) — 3-year transition period, buffer zones, crop rotation requirements, prohibited substances. Land requirements §205.202.
11. **USDA NRCS Conservation Crop Rotation Standard (Code 328)** (nrcs.usda.gov) — Minimum 2 crops in rotation, purposes (erosion control, soil health, pest management, nutrient management).
12. **Soil Testing Guidelines** (University of Georgia Extension, Michigan State Extension, BC Ministry of Ag) — Sampling procedures, depth (6-8"), pH range 0-14, NPK measurement, CEC, organic matter. Fertilizer recommendation based on crop removal rates.
13. **NPK Fertilizer Labeling** (en.wikipedia.org/wiki/NPK_rating; Mississippi State Extension P2500) — Convention: N-P2O5-K2O percentages. Conversion factors. Common formulations.
14. **Crop Rotation Planning** (Penn State Extension, SARE) — Rotation groups by botanical family, nitrogen needs, disease cycles. Minimum rotation gaps recommended.