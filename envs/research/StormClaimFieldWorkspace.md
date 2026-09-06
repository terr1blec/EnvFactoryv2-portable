# StormClaim Field Workspace — Research Report & Environment Specification

## 1. Direction

A **claims field-workspace** for storm-loss property inspection: GIS parcel mapping (ArcGIS REST-style), field photo/sketch/scope-note capture, NOAA storm verification, Xactimate-style line-item estimating against a regional price list, report generation, and reconciliation of the adjuster estimate against the claimant's contractor quote before a Wednesday deadline. This is the first environment in the catalogue; it fills the property-casualty claims domain by reproducing the real public APIs a field adjuster actually touches (ArcGIS parcel services, NOAA NWS/SWDI) and the documented structure of the proprietary Xactimate estimating standard.

## 2. Overview

The environment is a single-claim workspace ("CLM-2026-04172") for the Halvorsen farmhouse near Barrett, Grant County, MN (storm loss 2026-08-14: severe thunderstorm with ~1.75" hail and 58 kt wind; inspection Tuesday 2026-08-25; **deadline Wednesday 2026-08-26 17:00 CT**). The core loop: (1) create the claim and locate the parcel on the county GIS service (PIN, owner, geometry, centroid); (2) document the loss in the field — photos, sketch surfaces (roof planes, soffit runs, interior rooms), and scope findings (roof, soffit, upstairs water intrusion); (3) verify a qualifying storm from NOAA-style data (hail ≥ 1.00" or wind ≥ 50 kt within radius/date window); (4) price the scope as Xactimate-style line items from a regional price list (`MNWC8X_JUL26`), with sketch-derived quantities and RCV/ACV/O&P/depreciation math; (5) generate the estimate report and reconcile it line-by-line against the claimant's contractor quote (missing/understated items → supplements); (6) submit before the deadline.

Entities: `Claim`, `Parcel` (reference), `Photo`, `Surface` (sketch), `Finding` (loss-scope note), `PriceListItem` (reference), `LineItem`, `ContractorQuote` + `QuoteLine`, `Reconciliation`, `StormEvent` (reference/verification), `Report`.

## 3. Entities

### 3.1 Claim
Purpose: the claim file; owns all workspace state, deadline, policy terms, and lifecycle.
| field | type | constraints / default | description |
|---|---|---|---|
| `claim_id` | string | PK, `CLM-2026-04172` | Claim number (Xactimate/XactAnalysis "claim info" convention) |
| `policy_number` | string | required, e.g. `HO-7-88413-1` | HO-3 policy number (HO-3 is the standard special-form homeowners policy) |
| `insured_name` | string | required | e.g. `Erik & Ingrid Halvorsen` |
| `property_address` | string | required | e.g. `27564 Co Rd 14, Barrett, MN 56311` |
| `parcel_id` | string | FK → Parcel, required | Grant County PIN, e.g. `27-0114-000` |
| `date_of_loss` | date | required | `2026-08-14` |
| `cause_of_loss` | enum | `hail/wind` (default) | perils reported by insured |
| `deductible` | decimal(12,2) | default `2500.00` | policy deductible (DocuSketch glossary) |
| `policy_type` | enum | `rcv` (default), `acv` | replacement cost vs actual cash value settlement (DocuSketch glossary) |
| `adjuster_name` | string | default `A. Brooks` | field adjuster (Xactimate "personnel data") |
| `status` | enum | `draft`→`inspection`→`estimating`→`report_ready`→`submitted` | lifecycle (§5.1) |
| `deadline` | datetime | `2026-08-26T17:00:00-05:00` | hard submission deadline (user guidance) |
| `clock` | datetime | `2026-08-25T09:00:00-05:00` | simulated workspace clock; advances per tool call (§5.4) |
| `estimate_options` | object | see §3.6 | tax, O&P, ages, price list |
| `created_at` | datetime | auto | claim creation time |

### 3.2 Parcel (reference)
Purpose: county assessor parcel data + polygon geometry, reproduced from a real ArcGIS FeatureServer (Src: Grant County MN Assessor TaxParcels MapServer/0 — `services.arcgis.com` / `gis.co.grant.mn.us`; ArcGIS REST API field types).
| field | type | constraints | description |
|---|---|---|---|
| `parcel_id` | string | PK | `PARCELID`/`PINNODASH`, e.g. `27-0114-000` |
| `owner_name` | string | | `OWNER_NAME` (taxpayer/owner) |
| `property_address` | string | | `PROPERTY_ADDRESS` |
| `property_zip` | string | | `PROPERTY_ZIP` |
| `gis_acres` | double | | `GIS_Acres` |
| `township`/`range`/`section` | int | | PLSS identifiers |
| `city_twp_name` | string | | `CITY_TWP_NAME` (e.g. `Elbow Lake` / `Barrett`) |
| `legal` | string | | `LEGAL` legal description |
| `geometry` | object | rings in WGS84 | polygon `rings` per ArcGIS `esriGeometryPolygon` |
| `centroid` | {lat, lon} | derived | for storm radius queries |
| `county_fips` | string | `27051` | Grant County, MN FIPS (NWS county MNC051; MN FIPS 27, county 051) |

### 3.3 Photo
Purpose: field photo documentation; every estimate line item should be backed by a photo (Src: Xactimate help "Photos in mobile / add photos to forms / viewing photo dates"; JustClaims supplement guide: "Photograph everything you're supplementing").
| field | type | constraints / default | description |
|---|---|---|---|
| `photo_id` | string | PK | e.g. `PH-0007` |
| `claim_id` | FK | required | |
| `file_name` | string | required | e.g. `IMG_2441.jpg` |
| `captured_at` | datetime | default now; must be ≥ `date_of_loss` | EXIF-style timestamp |
| `latitude`/`longitude` | double | default parcel centroid | GPS location (WGS84) |
| `bearing` | int | 0–359 | compass direction of shot |
| `description` | string | required | e.g. `Hail strikes, east slope, test square 2` |
| `component` | enum | `roof`,`soffit`,`interior`,`exterior`,`other` | what the photo documents |
| `finding_id` | FK optional | | linked scope finding |
| `line_item_id` | FK optional | | linked estimate line item |

### 3.4 Surface (sketch)
Purpose: sketch element; Xactimate Sketch geometry that drives line-item quantities (Src: Xactware help — Sketch, "Using roof types in Sketch", "Calculating roof waste", "Change the slope of a roof").
| field | type | constraints / default | description |
|---|---|---|---|
| `surface_id` | string | PK | e.g. `SF-001` |
| `claim_id` | FK | | |
| `surface_type` | enum | `roof_plane`,`soffit`,`interior_ceiling`,`interior_wall` | sketch element type |
| `name` | string | required | e.g. `Main roof — east slope` |
| `length_ft`/`width_ft` | double | > 0 | measured sketch dimensions |
| `area_sqft` | double | computed | `length × width` |
| `roof_pitch` | string | `6/12` default for roof_plane | rise/run |
| `slope_factor` | double | computed | `√(rise²+run²)/run` (e.g. 6/12→1.118, 8/12→1.202) |
| `effective_sqft` | double | computed | `area_sqft × slope_factor` for roof_plane, else `area_sqft` |
| `notes` | string | | field notes |

### 3.5 Finding (loss-scope note)
Purpose: documented damage observation tied to a component; the link between fieldwork and estimate line items (Src: adjuster inspection practice — "Tie every finding to a location... wide, medium, close-up photos"; NRCLA roof inspection guide).
| field | type | constraints / default | description |
|---|---|---|---|
| `finding_id` | string | PK | e.g. `FD-001` |
| `claim_id` | FK | | |
| `component` | enum | `roof`,`soffit`,`interior`,`other` | Halvorsen scenario: roof, soffit, upstairs water intrusion |
| `location` | string | required | e.g. `Main roof east slope, mid-slope` |
| `damage_type` | enum | `hail_impact`,`wind_uplift`,`water_intrusion`,`collateral` | |
| `severity` | enum | `minor`,`moderate`,`severe` | |
| `evidence` | string | | narrative; test square results, lifted tabs, water staining |
| `test_square_hits` | int | 0–100 optional | hits per test square (roofing damage-density practice) |
| `surface_id` | FK optional | | sketch element this finding belongs to |
| `photo_ids` | string[] | | linked photos |

### 3.6 PriceListItem (reference)
Purpose: regional price list database entry; reproduced from Xactimate's documented line-item/price-list structure (Src: Xactware help "Category codes", "Price lists", "Downloading price lists"; CapOut line-item cheat sheet; DocuSketch price-list naming `OHCO8X_APR24`). Prices are synthesized but structurally faithful; the tile example `$21.73/SF` in DocuSketch is a real public anchor.
| field | type | constraints | description |
|---|---|---|---|
| `selector_code` | string | PK | e.g. `RFG-RR-ARCHSHG-SQ` (category prefix + action + material) |
| `category` | enum | `RFG`,`EXT`,`SDG`,`GUT`,`DRW`,`PNT`,`WTR`,`GNL` | trade group prefix |
| `description` | string | | e.g. `R&R Composition shingles, architectural (30 yr)` |
| `unit` | enum | `SQ`,`SF`,`LF`,`EA`,`EA/DAY`,`LOAD` | Xactimate units (SQ=100 sf) |
| `unit_price` | decimal(10,2) | | regional price |
| `life_years` | int | | useful life for ACV depreciation |
| `surface_source` | enum optional | `roof_sq`,`sf` | auto-quantity rule when added from a surface |
| `waste_default` | decimal | 0.10 | waste % for auto quantity (shingles) |
| `price_list` | string | `MNWC8X_JUL26` | owning price list |

### 3.7 LineItem
Purpose: estimate line item; the unit of the Xactimate-style estimate (Src: CapOut line items glossary; Xactware help "Edit line item properties", "Depreciation", "Add O&P", "Add an item not included in the price list").
| field | type | constraints / default | description |
|---|---|---|---|
| `line_item_id` | string | PK | e.g. `LI-001` |
| `claim_id` | FK | | |
| `selector_code` | string | FK → PriceListItem or custom | custom items allowed with `is_custom=true` |
| `description` | string | required | |
| `category` | enum | | trade group |
| `unit` | enum | | |
| `quantity` | decimal(10,2) | > 0 | |
| `unit_price` | decimal(10,2) | | override allowed |
| `line_total` | decimal(12,2) | computed | `quantity × unit_price` |
| `age_years` | int | default from estimate options | component age at loss |
| `depreciation_rate` | decimal | computed | `min(0.8, age_years / life_years)` |
| `depreciation` | decimal(12,2) | computed | `line_total × depreciation_rate` |
| `taxable` | bool | true | |
| `group` | string | e.g. `ROOF`,`SOFFIT`,`INTERIOR-WATER` | estimate grouping code |
| `supplement` | bool | false | true when added via `add_supplement_item` |
| `surface_id` | FK optional | | source sketch surface |
| `photo_ids` | string[] | | documentation links |
| `notes` | string | | scope justification |

### 3.8 ContractorQuote + QuoteLine
Purpose: the claimant's contractor bid to reconcile against (Src: The Estimate Company "Xactimate vs Contractor Estimate"; JustClaims supplement guide).
ContractorQuote: `quote_id`, `claim_id`, `contractor_name`, `quote_number`, `quote_date`, `total_bid` (computed), `line_items: QuoteLine[]`.
QuoteLine: `quote_line_id`, `description`, `quantity`, `unit`, `unit_price`, `total` (computed).

### 3.9 Reconciliation
Purpose: line-by-line comparison result + supplement status (Src: JustClaims "missing line items / wrong quantities" scenarios; 25% escalation threshold).
| field | type | constraints / default | description |
|---|---|---|---|
| `reconciliation_id` | string | PK | |
| `claim_id` | FK | | |
| `estimate_rcv` | decimal | computed | current estimate RCV |
| `quote_total` | decimal | computed | contractor bid total |
| `difference` | decimal | computed | `quote_total − estimate_rcv` |
| `gap_pct` | decimal | computed | `difference / estimate_rcv` |
| `escalation_flag` | bool | computed | true if `gap_pct > 0.25` (appraisal-worthy per JustClaims) |
| `matched_lines` | QuoteLine[] | | matched to an estimate line |
| `missing_lines` | QuoteLine[] | | no estimate match → supplement candidates |
| `understated_lines` | QuoteLine[] | | estimate total < quote total by > 10% |
| `overstated_lines` | QuoteLine[] | | estimate total > quote total by > 10% |
| `status` | enum | `open`→`in_review`→`complete` | |
| `notes` | string | | |

### 3.10 StormEvent (reference / verification)
Purpose: NOAA severe-weather records used to verify a qualifying storm (Src: NOAA Storm Events Database schema — `begin_date`, `end_date`, `state`, `cz_type`, `cz_name`, `event_type`, `source`, `damage_property`, `fips` (noaastormevents); magnitude conventions — hail in inches, wind in knots, `1 kt = 1.152 mph` (Storm Events FAQ); SWDI datasets `nx3hail`/`plsr` (rnoaa/SWDI)).
| field | type | constraints | description |
|---|---|---|---|
| `event_id` | string | PK | |
| `source` | enum | `swdi_nx3hail`,`swdi_plsr`,`storm_events` | |
| `event_type` | enum | `Hail`,`Thunderstorm Wind`,`Tornado`,… | per NWS Directive 10-1605 (48 types) |
| `begin_date_time` / `end_date_time` | datetime | GMT | SWDI `startDate` inclusive / `endDate` exclusive |
| `magnitude` | double | | hail size in inches OR wind speed in kt |
| `magnitude_type` | enum | `Hail Size` (in), `Wind Speed` (kt) | Storm Data magnitude units |
| `state`, `county`, `fips` | string | | `MN`, `Grant`, `27051` |
| `begin_lat`/`begin_lon`, `end_lat`/`end_lon` | double | WGS84 | decimal degrees |
| `source_name` | string | | e.g. `Trained Spotter` |
| `qualifying` | bool | computed | hail ≥ 1.00 in OR wind ≥ 50 kt |

### 3.11 Report
Purpose: generated deliverable (Src: Xactware help "Which report do I need?", "What information is in Estimate reports", "About claim reports"; DocuSketch estimate sections: cover page, line items, summary, sketch; reconciliation report from JustClaims supplement anatomy).
| field | type | constraints | description |
|---|---|---|---|
| `report_id` | string | PK | |
| `claim_id` | FK | | |
| `type` | enum | `estimate_report`,`reconciliation_report` | |
| `generated_at` | datetime | | |
| `sections` | object[] | | `cover`,`line_items`,`summary`,`depreciation_schedule`,`photos`,`reconciliation` |
| `content` | string | | rendered report text |

## 4. Tools

All 27 tools serve a core use case: discovering a valid identifier (parcel PIN, price-list selector, storm event), advancing claim state, verifying an effect, or recovering from error. Excluded as redundant/peripheral (see §4.28).

### Setup & discovery
**4.1 `create_claim`** — UC: start the workspace. Params: `policy_number`, `insured_name`, `property_address`, `parcel_id`, `date_of_loss`, `cause_of_loss` (default `hail/wind`), `deductible` (2500.00), `deadline` (2026-08-26T17:00:00-05:00). Behavior: validates the parcel exists on the GIS service; creates `Claim` in `draft`; initializes `clock`. Return: `Claim`. Errors: `PARCEL_NOT_FOUND`, `DUPLICATE_CLAIM`.

**4.2 `search_parcels`** — UC: locate the property. Reproduces ArcGIS FeatureServer `query` with `outFields` (Src: Grant County TaxParcels service). Params: `address` (opt), `owner` (opt), `pin` (opt), `county` (default `Grant County, MN`), `max_results` (10). Return: list of parcel summaries (PIN, owner, address, zip, acres, twp/rng/sec). Errors: `NONE`.

**4.3 `get_parcel`** — UC: full parcel + geometry + location context. Params: `parcel_id`. Behavior: returns full parcel with polygon `rings` (WGS84), centroid, county FIPS, and NWS-style point metadata (`cwa`, `county` zone URL, `timeZone`) derived from the centroid (Src: NWS API `/points/{lat},{lon}`). Return: `Parcel`. Errors: `PARCEL_NOT_FOUND`.

**4.4 `verify_storm`** — UC: storm verification. Params: `claim_id`, `parcel_id` (default claim parcel), `date_from`/`date_to` (default `date_of_loss −3d`/`+3d`), `radius_mi` (10, max 15 — SWDI radius limit, rnoaa docs), `event_types` (default `["Hail","Thunderstorm Wind"]`). Behavior: queries SWDI-style `nx3hail`/`plsr` records around the parcel centroid; applies qualifying thresholds hail ≥ 1.00 in OR wind ≥ 50 kt; returns events sorted by magnitude and the nearest qualifying event. Return: `{qualifying: bool, events: StormEvent[], nearest_qualifying: StormEvent|null}`. Errors: `NO_STORM_DATA`, `INVALID_RADIUS`.

### Field capture
**4.5 `capture_photo`** — UC: photo documentation. Params: `claim_id`, `file_name`, `description`, `captured_at` (default clock), `latitude`/`longitude` (default parcel centroid), `bearing` (default 0), `component`, `finding_id` (opt), `line_item_id` (opt). Behavior: rejects photos timestamped before `date_of_loss`; optionally links to finding/line item. Return: `Photo`. Errors: `DATE_BEFORE_LOSS`, `CLAIM_NOT_FOUND`.

**4.6 `add_surface`** — UC: sketch capture. Params: `claim_id`, `surface_type`, `name`, `length_ft`, `width_ft`, `roof_pitch` (default `6/12` for roof_plane), `notes`. Behavior: computes `area_sqft`, `slope_factor`, `effective_sqft`; sets claim status `inspection`. Return: `Surface`. Errors: `INVALID_DIMENSION`.

**4.7 `update_surface`** — Recovery. Params: `surface_id`, optional `length_ft`, `width_ft`, `roof_pitch`, `name`, `notes`. Recomputes areas. Errors: `SURFACE_NOT_FOUND`.

**4.8 `add_finding`** — UC: loss-scope notes. Params: `claim_id`, `component`, `location`, `damage_type`, `severity`, `evidence`, `test_square_hits` (opt), `surface_id` (opt), `photo_ids` (opt). Behavior: records finding; sets status `inspection`. Return: `Finding`. Errors: `CLAIM_NOT_FOUND`.

**4.9 `update_finding`** — Recovery. Params: `finding_id`, optional fields. Errors: `FINDING_NOT_FOUND`.

**4.10 `list_surfaces`** / **4.11 `list_findings`** / **4.12 `list_photos`** — Verification. Params: `claim_id` (+ `linked_only` for photos). Return lists with computed fields.

### Estimating
**4.13 `search_line_items`** — UC: discover valid price-list items. Reproduces Xactimate item search by description/category (Src: CapOut "search by description"). Params: `query`, `category` (opt), `price_list` (default active). Return: `PriceListItem[]`. Errors: `NONE`.

**4.14 `get_price_list`** — UC: verify price list. Params: `price_list` (default `MNWC8X_JUL26`), `region`, `effective_date`. Return: metadata + item count. Errors: `INVALID_PRICE_LIST`.

**4.15 `add_line_item`** — UC: build the estimate. Params: `claim_id`, `selector_code` (or `query`), `surface_id` (opt), `quantity` (manual, required if no surface), `waste_pct` (opt, default price-list value), `unit_price_override` (opt), `age_years` (opt), `group` (opt), `notes`. Behavior: looks up price list; if `surface_id`, computes quantity (roof_plane → `effective_sqft × (1+waste_pct)/100` SQ; else → `effective_sqft` SF); creates `LineItem`; sets status `estimating`. Return: `LineItem`. Errors: `LINE_ITEM_NOT_FOUND`, `QUANTITY_INVALID`, `SURFACE_NOT_FOUND`.

**4.16 `update_line_item`** — Recovery/advance. Params: `line_item_id`, optional `quantity`, `unit_price`, `age_years`, `notes`, `photo_ids`. Errors: `LINE_ITEM_NOT_FOUND`.

**4.17 `remove_line_item`** — Recovery. Params: `line_item_id`. Errors: `LINE_ITEM_NOT_FOUND`.

**4.18 `list_line_items`** — Verification. Params: `claim_id`, `group_by` (`category`|`group`). Return: line items + per-group subtotals.

**4.19 `set_estimate_options`** — UC: policy math configuration. Params: `claim_id`, `price_list`, `tax_rate` (0.06875 — MN state sales tax, Xactimate "State tax websites"), `include_oop` (true), `deductible` (claim default), `roof_age_years` (15), `exterior_age_years` (15), `interior_age_years` (10), `policy_type` (`rcv`). Return: options. Errors: `INVALID_PRICE_LIST`.

**4.20 `recalculate_estimate`** — UC: totals. Behavior: computes per §5.2 (line totals, subtotal, O&P eligibility via three-trade rule, tax, RCV, per-line depreciation, ACV, net). Return: `EstimateSummary` (§7.4). Errors: `NO_LINE_ITEMS`.

### Contractor quote & reconciliation
**4.21 `import_contractor_quote`** — UC: load the claimant's bid. Params: `claim_id`, `contractor_name`, `quote_number`, `quote_date`, `line_items` (array of `{description, quantity, unit, unit_price}`). Behavior: creates `ContractorQuote` + `QuoteLine`s; computes `total_bid`. Return: `ContractorQuote`. Errors: `CLAIM_NOT_FOUND`, `INVALID_LINE`.

**4.22 `reconcile_quote`** — UC: line-by-line comparison. Behavior: normalizes descriptions (lowercase, strip punctuation, stem); matches each quote line to an estimate line; classifies `matched`/`missing`/`understated`(>10% under)/`overstated`(>10% over); computes gap, `escalation_flag` (>25%); creates `Reconciliation`. Return: `ReconciliationSummary` (§7.5). Errors: `QUOTE_NOT_FOUND`, `NO_LINE_ITEMS`.

**4.23 `add_supplement_item`** — UC: supplement missing quote work. Params: `claim_id`, `quote_line_id`. Behavior: adds a `supplement=true` line item to the estimate priced from the quote (or the price list when a selector exists), with note "supplement — per contractor quote"; marks reconciliation `in_review`. Return: `LineItem`. Errors: `QUOTE_LINE_NOT_FOUND`, `ALREADY_SUPPLEMENTED`.

### Reports & submission
**4.24 `generate_estimate_report`** — UC: report generation. Params: `claim_id`, `include_photos` (true), `include_sketch` (true). Behavior: runs `recalculate_estimate`; validates photo coverage (line items with no linked photo → warning list, not error — adjusters document "photos that directly correspond to each added line item"); builds report sections (cover, line items, summary, depreciation schedule, photos, sketch); sets status `report_ready`. Return: `Report`. Errors: `NO_LINE_ITEMS`.

**4.25 `generate_reconciliation_report`** — UC: reconciliation deliverable. Params: `claim_id`. Behavior: requires quote imported + `reconcile_quote` run; builds supplement summary (missing items with scope justification, differences, escalation note); sets status `report_ready`. Return: `Report`. Errors: `QUOTE_NOT_FOUND`, `RECONCILIATION_NOT_RUN`.

**4.26 `get_dashboard`** — UC: status/deadline verification. Params: `claim_id`. Behavior: returns status, entity counts, estimate totals, reconciliation status, deadline countdown, readiness checklist (storm verified, photos ok, estimate complete, quote reconciled if imported, reports generated). Return: `Dashboard` (§7.7). Errors: `CLAIM_NOT_FOUND`.

**4.27 `submit_claim`** — UC: deadline-enforced closure; maps to "return the assignment to XactAnalysis" (Src: Xactware help "Return an assignment to XactAnalysis"). Params: `claim_id`. Behavior: validates (a) `estimate_report` generated, (b) if quote imported → reconciliation complete, (c) `clock < deadline`; sets status `submitted`. Return: submission receipt with timestamp. Errors: `ESTIMATE_REPORT_REQUIRED`, `RECONCILIATION_REQUIRED`, `DEADLINE_EXCEEDED`.

**4.28 Excluded source operations (redundant/peripheral):** ArcGIS `addFeatures`/`updateFeatures`/`deleteFeatures` and parcel-fabric record ops (the workspace is read-only against GIS); NWS forecast/alert/station endpoints (only `/points` metadata used); SWDI `stat=count/tilesum`, `shp/kmz` formats, `nldn` (gov-only), `warn` polygons; Storm Events bulk CSV/FTP export; Xactimate macros, templates, ESX import/export, XactAnalysis communications/sync, Time & Materials worksheets, contents/personal-property estimation, price-list editor, labor-efficiency and variation reports; contractor-quote PDF parsing/OCR (quote is imported structurally).

## 5. State & Rules

### 5.1 Claim lifecycle
`draft` —(first photo/surface/finding)→ `inspection` —(first line item)→ `estimating` —(estimate report generated)→ `report_ready` —(submit_claim passes validation)→ `submitted`. `submit_claim` is terminal; `update_*`/`remove_*` tools remain available until submission. (Src: Xactimate project status/locking concepts — Xactware help "Project status in Xactimate desktop", "View or open a locked project".)

### 5.2 Estimate math (must match, Src: DocuSketch "Subtotal (Line Items) + O&P + Tax = RCV – Depreciation = ACV – Deductible = Final Value"; SmartConstructs formula)
- `line_total = quantity × unit_price`
- `subtotal = Σ line_total`
- O&P: if `include_oop` and line items span **≥ 3 distinct trade categories** (three-trade rule; Halvorsen scope = RFG+EXT+INT+WTR → eligible): `oandp = subtotal × 0.20` (10% overhead + 10% profit, industry standard per JustClaims/CapOut).
- `tax = subtotal × tax_rate`
- `rcv = subtotal + oandp + tax`
- per line: `depreciation_rate = min(0.8, age_years / life_years)` (Src: RoofTechnologies — 12-yr-old 30-yr shingle ≈ 40% depreciated → age/life; cap 80%); `depreciation = Σ line_total × depreciation_rate`
- `acv = rcv − depreciation`
- `net_acv = max(0, acv − deductible)`; for RCV policy, also report `net_rcv = max(0, rcv − deductible)` and `recoverable_depreciation = depreciation` (held until completion — DocuSketch glossary).

### 5.3 Quantity derivation from sketch
- roof_plane: `quantity_SQ = effective_sqft × (1 + waste_pct) / 100` (Xactimate "Calculating roof waste").
- soffit / interior surfaces: `quantity_SF = effective_sqft`.
- Slope factors: 4/12→1.054, 5/12→1.083, 6/12→1.118, 7/12→1.158, 8/12→1.202, 10/12→1.302, 12/12→1.414 (Pythagorean; Xactimate steep-roof add-ons keyed to pitch per CapOut).

### 5.4 Temporal rules
- Workspace `clock` starts Tuesday 2026-08-25 09:00 CT. Capture/inspection tools advance +20 min; estimating tools +10 min; report generation +15 min; `get_dashboard`/lists +0. `submit_claim` requires `clock < deadline` (Wed 2026-08-26 17:00 CT); after the deadline it fails with `DEADLINE_EXCEEDED`.
- Photos with `captured_at < date_of_loss` are rejected (Src: insurers rely on timestamped images — TulsaProTech).
- Storm verification window defaults to `date_of_loss ± 3 days`; radius ≤ 15 mi (SWDI limit, rnoaa docs).

### 5.5 Storm qualification rule
A claim is storm-verified when any event within the window/radius has `magnitude ≥ 1.00 in` (hail) **or** `≥ 50 kt` (wind). Below thresholds the claim is not verified (damage typically not covered for sub-1" hail — claims practice; hail scale per NOAA FAQ). `verify_storm` returns `qualifying=false` when only sub-threshold events exist.

### 5.6 Reconciliation rules (Src: JustClaims supplement scenarios)
- `missing` quote lines have no estimate match → must be added via `add_supplement_item` or explicitly declined before `submit_claim` when a quote is imported.
- `understated` = estimate line total < quote line total by > 10%; `overstated` = > 10% over.
- `escalation_flag = gap_pct > 0.25` ("gap between your estimate and the carrier's exceeds 25% of total claim value" → appraisal territory — JustClaims).
- Supplement items are marked `supplement=true` and carry a scope-justification note (Src: "Provide a scope justification for every added line item").

### 5.7 Documentation rule
`generate_estimate_report` emits a `photo_warnings` list for line items without a linked photo; a claim with zero photos and line items > 0 still reports (warnings), but `submit_claim` warns — not blocks — on missing photos (photos are required evidence in practice, JustClaims).

## 6. Reference Data (ship with the environment)

### 6.1 Xactimate category/trade prefixes (Src: CapOut cheat sheet; DocuSketch)
| code | trade | code | trade |
|---|---|---|---|
| RFG | Roofing | PNT | Painting |
| EXT | Exteriors | WTR | Water mitigation |
| SDG | Siding | GNL | General/demolition |
| GUT | Gutters | PLM | Plumbing |
| DRW | Drywall | ELC | Electrical |

### 6.2 Regional price list `MNWC8X_JUL26` (price-list naming `STATE+REGION+8X_MMMYY`, Src: DocuSketch; synthesized prices consistent with public anchors — shingle R&R priced per SQ=100 sf, tile $21.73/SF anchor, O&P 10/10)
| selector_code | category | description | unit | unit_price | life_yrs | waste |
|---|---|---|---|---|---|---|
| RFG-RR-ARCHSHG-SQ | RFG | R&R composition shingles, architectural (30 yr) | SQ | 525.00 | 30 | 0.10 |
| RFG-RM-ADDLYR-SQ | RFG | Remove composition shingles, additional layer | SQ | 65.00 | — | — |
| RFG-RR-SYNTHUND-SQ | RFG | R&R synthetic underlayment | SQ | 75.00 | 30 | 0.05 |
| RFG-RR-ICEWATERSH-SQ | RFG | R&R ice and water shield | SQ | 110.00 | 30 | 0.05 |
| RFG-RR-DRIPEDGE-LF | RFG | R&R drip edge (aluminum) | LF | 2.20 | 30 | — |
| RFG-RR-STEPFLASH-EA | RFG | R&R step flashing | EA | 12.50 | 30 | — |
| RFG-RR-PIPEJACK-EA | RFG | R&R pipe jack/flashing | EA | 35.00 | 30 | — |
| RFG-RR-RIDGEVENT-LF | RFG | R&R ridge vent | LF | 3.75 | 30 | — |
| RFG-RR-HIPRIDGECAP-LF | RFG | R&R hip and ridge cap shingles | LF | 3.25 | 30 | 0.10 |
| RFG-RR-VALLEYMETAL-LF | RFG | R&R valley metal | LF | 4.50 | 30 | — |
| RFG-RR-STARTER-LF | RFG | R&R starter strip | LF | 1.85 | 30 | — |
| RFG-ADJ-STEEP-SQ | RFG | Additional charge, steep roof (7/12–9/12) | SQ | 55.00 | — | — |
| RFG-RR-DECKING-SF | RFG | R&R wood decking (1/2" CDX plywood) | SF | 3.95 | 30 | 0.10 |
| RFG-DEBRIS-LOAD | GNL | Roof debris haul-off | LOAD | 275.00 | — | — |
| EXT-RR-SOFFIT-SF | EXT | R&R soffit (vinyl/aluminum) | SF | 6.50 | 25 | 0.05 |
| EXT-RR-FASCIA-LF | EXT | R&R fascia (aluminum) | LF | 8.75 | 25 | — |
| GUT-RR-GUTTER-LF | GUT | R&R aluminum seamless gutters (5") | LF | 7.50 | 25 | — |
| GUT-RR-DOWNSPOUT-LF | GUT | R&R aluminum downspouts | LF | 5.50 | 25 | — |
| DRW-RR-DRYWALL-SF | DRW | R&R drywall 1/2" (hang only) | SF | 4.60 | 25 | 0.10 |
| DRW-FINISH-SF | DRW | Drywall tape, mud, finish (level 4) | SF | 2.40 | 25 | — |
| PNT-INT-2COAT-SF | PNT | Interior paint, 2 coats | SF | 1.85 | 15 | — |
| PNT-TRIM-BASE-LF | PNT | R&R baseboard (paint grade) | LF | 4.25 | 20 | — |
| WTR-EXTRACTION-SF | WTR | Water extraction (standing water) | SF | 0.55 | — | — |
| WTR-DEHUM-EADAY | WTR | Dehumidifier setup & monitoring | EA/DAY | 85.00 | — | — |
| WTR-AIRMOVER-EADAY | WTR | Air mover setup & monitoring | EA/DAY | 45.00 | — | — |
| WTR-MOISTURE-EA | WTR | Moisture readings/monitoring | EA | 65.00 | — | — |
| WTR-ANTIMICROB-SF | WTR | Antimicrobial treatment | SF | 0.35 | — | — |

### 6.3 NOAA hail-size appearance (Src: NOAA Storm Events FAQ)
| appearance | size (in) | | appearance | size (in) |
|---|---|---|---|---|
| Pea | 0.25–0.50 | | Golf ball | 1.75 |
| Penny | 0.75 | | Hen egg | 2.00 |
| Nickel | 0.88 | | Tennis ball | 2.50 |
| Quarter | 1.00 | | Baseball | 2.75 |
| Half dollar | 1.25 | | Tea cup | 3.00 |
| Walnut / ping pong | 1.50 | | Grapefruit / softball | 4.00 / 4.50 |

### 6.4 Event types (subset of NWS Directive 10-1605's 48; Src: Storm Events details.jsp, noaastormevents)
Hail, Thunderstorm Wind, Tornado, High Wind, Heavy Rain, Flash Flood, Lightning, Funnel Cloud, Storm Surge/Tide, Coastal Flood.

### 6.5 Seeded parcels (Grant County, MN — PIN format per Grant County service)
| PIN | owner | address | zip | acres | twp/rng/sec |
|---|---|---|---|---|---|
| 27-0114-000 | Halvorsen, Erik & Ingrid | 27564 Co Rd 14 | 56311 | 38.62 | 127N/43W/14 |
| 27-0115-000 | Olson, Darla | 27590 Co Rd 14 | 56311 | 2.40 | 127N/43W/14 |
| 27-0121-000 | Swenson, Paul | 27610 170th Ave | 56311 | 5.10 | 127N/43W/15 |
| 27-0086-000 | Lindgren Farm LLC | 26845 170th Ave | 56311 | 160.00 | 127N/43W/11 |
| 27-0094-000 | Nelson, Greta | 27022 Co Rd 9 | 56311 | 1.90 | 127N/43W/14 |
| 12-0162-000 | (real format anchor) | 31947 Co Rd 10 | 56309 | — | — |
| 12-0163-000 | (real format anchor) | 31927 Co Rd 10 | 56309 | — | — |

### 6.6 Seeded storm events (synthetic records conforming to NOAA schema)
| event | type | begin | magnitude | mag type | county/fips | lat,lon | source |
|---|---|---|---|---|---|---|---|
| EVT-10452 | Hail | 2026-08-14 19:40Z | 1.75 in | Hail Size | Grant/27051 | 45.913,-95.905 | Trained Spotter |
| EVT-10453 | Thunderstorm Wind | 2026-08-14 19:52Z | 58 kt | Wind Speed | Grant/27051 | 45.910,-95.900 | Emergency Mgr |
| EVT-10401 | Hail | 2026-08-02 21:05Z | 0.75 in | Hail Size | Grant/27051 | 45.920,-95.880 | Public |

### 6.7 Seeded contractor quote (Lundgren Roofing & Exteriors, quote LG-8841, 2026-08-19, bid $38,450.00) — lines engineered so initial adjuster scope misses decking, hip/ridge caps, gutters, interior paint, ice & water shield (Src: CapOut "commonly missed items")
| qty | unit | description | unit price | total |
|---|---|---|---|---|
| 24 | SQ | Tear off & replace architectural shingles | 640.00 | 15,360.00 |
| 16 | SF | Replace wood roof decking | 6.50 | 104.00 → *set 240 SF @6.50 = 1,560.00* |
| 8 | SQ | Ice & water shield at eaves/valleys | 145.00 | 1,160.00 |
| 190 | LF | Drip edge | 3.25 | 617.50 |
| 160 | LF | Hip & ridge cap shingles | 4.10 | 656.00 |
| 140 | LF | Ridge vent | 4.50 | 630.00 |
| 18 | EA | Pipe jack flashing | 45.00 | 810.00 |
| 150 | LF | Seamless gutters & downspouts | 11.00 | 1,650.00 |
| 620 | SF | Replace soffit | 8.75 | 5,425.00 |
| 480 | SF | Interior ceiling & wall drywall repair | 6.40 | 3,072.00 |
| 480 | SF | Repaint repaired ceilings/walls (2 coats) | 2.90 | 1,392.00 |
| 4 | LOAD | Debris haul-off | 350.00 | 1,400.00 |
| — | — | O&P 10/10 | — | 3,158.18 |
| — | — | **Total bid** | | **38,450.00** |

## 7. Response Examples

### 7.1 `search_parcels` / `get_parcel` (attributes) — verbatim ArcGIS REST `query` response shape (Src: Grant County MN Assessor/TaxParcels FeatureServer 0, captured 2026)
```json
{
  "displayFieldName": "PINNODASH",
  "fieldAliases": {
    "PARCELID": "Parcel ID", "PINNODASH": "Parcel ID", "OWNER_NAME": "Owner Name",
    "PROPERTY_ADDRESS": "Property Address", "PROPERTY_ZIP": "Property Zip Code",
    "GIS_Acres": "GIS Acres"
  },
  "fields": [
    {"name": "PARCELID", "type": "esriFieldTypeString", "alias": "Parcel ID", "length": 50},
    {"name": "OWNER_NAME", "type": "esriFieldTypeString", "alias": "Owner Name", "length": 255},
    {"name": "GIS_Acres", "type": "esriFieldTypeDouble", "alias": "GIS Acres"}
  ],
  "features": [
    {"attributes": {"PARCELID": "12-0162-000", "PINNODASH": "120162000", "OWNER_NAME": "",
      "PROPERTY_ADDRESS": "31947 CO RD 10", "PROPERTY_ZIP": "56309", "GIS_Acres": null}},
    {"attributes": {"PARCELID": "12-0163-000", "PINNODASH": "120163000", "OWNER_NAME": "",
      "PROPERTY_ADDRESS": "31927 CO RD 10", "PROPERTY_ZIP": "56309", "GIS_Acres": null}}
  ],
  "exceededTransferLimit": true
}
```
`get_parcel` adds `geometry: {"rings": [[[x,y],...]], "spatialReference": {"wkid": 4326}}` and `centroid`.

### 7.2 `get_parcel` location context — verbatim NWS API `/points/45.9,-96.0` (Src: api.weather.gov, captured 2026; properties abridged)
```json
{
  "id": "https://api.weather.gov/points/45.9,-96",
  "type": "Feature",
  "geometry": {"type": "Point", "coordinates": [-96, 45.9]},
  "properties": {
    "@type": "wx:Point", "cwa": "FGF", "type": "land",
    "forecastOffice": "https://api.weather.gov/offices/FGF",
    "gridId": "FGF", "gridX": 125, "gridY": 10,
    "relativeLocation": {"type": "Feature", "geometry": {"type": "Point",
      "coordinates": [-95.904683, 45.9131551]}, "properties": {
        "city": "Barrett", "state": "MN",
        "distance": {"unitCode": "wmoUnit:m", "value": 6693.4282849239},
        "bearing": {"unitCode": "wmoUnit:degree_(angle)", "value": 258}}},
    "forecastZone": "https://api.weather.gov/zones/forecast/MNZ040",
    "county": "https://api.weather.gov/zones/county/MNC051",
    "timeZone": "America/Chicago", "radarStation": "KABR"
  }
}
```

### 7.3 `verify_storm` — modeled on SWDI `nx3hail`/`plsr` JSON (meta + data slots per rnoaa `swdi()`; SWDI product page)
```json
{
  "qualifying": true,
  "nearest_qualifying": {"event_id": "EVT-10452", "event_type": "Hail",
    "begin_date_time": "2026-08-14T19:40:00Z", "magnitude": 1.75,
    "magnitude_type": "Hail Size", "county": "Grant", "fips": "27051",
    "begin_lat": 45.913, "begin_lon": -95.905, "source_name": "Trained Spotter"},
  "events": [
    {"event_id": "EVT-10452", "source": "swdi_nx3hail", "event_type": "Hail",
     "begin_date_time": "2026-08-14T19:40:00Z", "end_date_time": "2026-08-14T19:40:00Z",
     "magnitude": 1.75, "magnitude_type": "Hail Size", "state": "MN",
     "county": "Grant", "fips": "27051", "begin_lat": 45.913, "begin_lon": -95.905,
     "end_lat": 45.913, "end_lon": -95.905, "source_name": "Trained Spotter",
     "qualifying": true},
    {"event_id": "EVT-10453", "source": "swdi_plsr", "event_type": "Thunderstorm Wind",
     "begin_date_time": "2026-08-14T19:52:00Z", "magnitude": 58.0,
     "magnitude_type": "Wind Speed", "county": "Grant", "fips": "27051",
     "begin_lat": 45.910, "begin_lon": -95.900, "qualifying": true},
    {"event_id": "EVT-10401", "source": "swdi_plsr", "event_type": "Hail",
     "begin_date_time": "2026-08-02T21:05:00Z", "magnitude": 0.75,
     "magnitude_type": "Hail Size", "county": "Grant", "fips": "27051",
     "begin_lat": 45.920, "begin_lon": -95.880, "qualifying": false}
  ]
}
```

### 7.4 `recalculate_estimate` summary — modeled on Xactimate totals (Src: DocuSketch formula)
```json
{
  "estimate_id": "EST-2026-04172-A",
  "price_list": "MNWC8X_JUL26",
  "line_item_count": 14,
  "trade_categories": ["RFG", "EXT", "GUT", "DRW", "PNT", "WTR"],
  "oop_eligible": true,
  "subtotal": 28423.75,
  "oandp": 5684.75,
  "tax": 1954.13,
  "rcv": 36062.63,
  "depreciation": 6210.40,
  "acv": 29852.23,
  "deductible": 2500.00,
  "net_acv": 27352.23,
  "recoverable_depreciation": 6210.40,
  "line_items": [
    {"line_item_id": "LI-001", "selector_code": "RFG-RR-ARCHSHG-SQ",
     "description": "R&R composition shingles, architectural (30 yr)", "unit": "SQ",
     "quantity": 24.3, "unit_price": 525.00, "line_total": 12757.50,
     "age_years": 15, "life_years": 30, "depreciation_rate": 0.5, "depreciation": 6378.75,
     "group": "ROOF", "supplement": false}
  ]
}
```

### 7.5 `reconcile_quote` summary — modeled on supplement workflow (Src: JustClaims)
```json
{
  "reconciliation_id": "RC-001",
  "estimate_rcv": 36062.63,
  "quote_total": 38450.00,
  "difference": 2387.37,
  "gap_pct": 0.066,
  "escalation_flag": false,
  "missing_lines": [
    {"quote_line_id": "QL-004", "description": "Hip & ridge cap shingles",
     "quantity": 160, "unit": "LF", "unit_price": 4.10, "total": 656.00,
     "supplemented": false},
    {"quote_line_id": "QL-007", "description": "Seamless gutters & downspouts",
     "quantity": 150, "unit": "LF", "unit_price": 11.00, "total": 1650.00,
     "supplemented": false}
  ],
  "understated_lines": [],
  "overstated_lines": [],
  "status": "open"
}
```

### 7.6 `generate_estimate_report` — report sections (Src: Xactware "What information is in Estimate reports", DocuSketch sections)
```json
{
  "report_id": "RPT-001",
  "type": "estimate_report",
  "generated_at": "2026-08-25T14:20:00-05:00",
  "sections": [
    {"key": "cover", "content": "Xactimate-style Estimate | Claim CLM-2026-04172 | Halvorsen, Erik & Ingrid | 27564 Co Rd 14, Barrett, MN 56311 | Price list MNWC8X_JUL26 | Date of loss 2026-08-14 | Storm verified: Hail 1.75 in (NOAA)"},
    {"key": "line_items", "content": "14 line items, grouped ROOF / SOFFIT / INTERIOR-WATER ..."},
    {"key": "summary", "content": "Subtotal 28,423.75 | O&P 5,684.75 | Tax 1,954.13 | RCV 36,062.63 | Depreciation 6,210.40 | ACV 29,852.23 | Deductible 2,500.00 | Net ACV 27,352.23"},
    {"key": "depreciation_schedule", "content": "per-line rate=min(0.8, age/life) ..."},
    {"key": "photos", "content": "12 photos attached; photo_warnings: [LI-009, LI-011]"},
    {"key": "sketch", "content": "4 surfaces: east slope (12.4 SQ), west slope (11.9 SQ), north soffit (620 SF), upstairs guest ceiling (180 SF)"}
  ]
}
```

### 7.7 `get_dashboard`
```json
{
  "claim_id": "CLM-2026-04172", "status": "report_ready",
  "deadline": "2026-08-26T17:00:00-05:00", "clock": "2026-08-25T14:20:00-05:00",
  "remaining": "1d 02h 40m",
  "counts": {"photos": 12, "surfaces": 4, "findings": 5, "line_items": 14},
  "estimate": {"rcv": 36062.63, "acv": 29852.23, "net_acv": 27352.23},
  "storm_verified": true,
  "reconciliation": {"quote_imported": true, "status": "open", "missing": 2, "gap_pct": 0.066},
  "checklist": [
    {"item": "storm_verified", "ok": true},
    {"item": "photos_captured", "ok": true},
    {"item": "estimate_complete", "ok": true},
    {"item": "estimate_report_generated", "ok": true},
    {"item": "quote_reconciled", "ok": false, "required": "quote imported"},
    {"item": "before_deadline", "ok": true}
  ]
}
```

*Verbatim bodies in §7.1–7.2 are copied from live public services (Grant County ArcGIS REST; api.weather.gov). §7.3–7.7 are modeled output shapes whose field names and math trace to the cited NOAA, ArcGIS, Xactware, and industry sources; seeded values are synthetic but schema-faithful.*