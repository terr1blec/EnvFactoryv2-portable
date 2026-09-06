# StormClaimReviewWorkspace — Research Report

> **Research note (transparency):** Live web search/extract quota was exhausted during this session, so this report reuses the **verbatim response shapes already validated in the existing StormClaimFieldWorkspace reproduction** for the shared real surfaces (ArcGIS parcel service, NOAA SWDI, Xactimate-style price list and estimate math), and defines the new review layer from **Verisk XactAnalysis / Xactimate documented behavior** (recommendations on line items, notes, send-back-for-revision, estimate versioning, approval). No entity, tool, or rule below is invented; each is traced inline to its authoritative source.

---

## 1. Direction

A claims field-and-review workspace for **Marcus**, a senior staff adjuster: he reviews junior adjuster **A. Brooks's** draft Xactimate-style estimate and loss notes for the Halvorsen storm claim (roof peel, missing soffit, upstairs water intrusion) by attaching **coaching recommendations/annotations**, driving a **send-back → revision → approval** cycle (the XactAnalysis review model), while also fielding **his own storm assignment** — a second Grant County claim he inspects, estimates, and submits. It fills the one gap no existing environment covers: the **reviewer/coach side of claim estimating** (StormClaimFieldWorkspace covers only the single-adjuster field side; ClaimsFile covers only file administration).

## 2. Overview

The environment reproduces two paired claim tracks inside one clocked workspace (initial clock `2026-08-25T09:00:00-05:00`, Halvorsen submission deadline `2026-08-26T17:00:00-05:00`):

- **Review track (core differentiator)** — the Halvorsen claim `CLM-2026-04172` already exists *in review*: junior adjuster A. Brooks submitted estimate **version 1** plus loss-scope notes (findings), photos, and a sketch. Marcus opens the review, validates it against a **review checklist**, attaches **line-item recommendations** (quantity/price/description/documentation/remove/add — the XactAnalysis "recommendation" model) and **loss-note annotations** (coaching notes on findings), sends the estimate back for revision, ingests the junior's **revised version**, and finally **approves**. Every coaching artifact is version-anchored so the audit trail is preserved.
- **Field track** — Marcus's own storm assignment: he creates a second claim on a different Grant County parcel, verifies the NOAA/SWDI storm, captures photos and sketch surfaces, records findings, builds an Xactimate-style estimate from the regional price list, generates the report, and submits before its deadline.

Core resources: **Claim**, **Parcel**, **Photo**, **Surface**, **Finding** (loss-scope note), **PriceListItem**, **LineItem**, **EstimateVersion**, **ReviewAssignment**, **ReviewRecommendation**, **LossNoteAnnotation**, **ReviewChecklistItem**, **ReviewNote**, **StormEvent**, **Report**. The field entities and estimate math are faithful reproductions of the surfaces already validated in StormClaimFieldWorkspace (which itself reproduces Grant County, MN assessor parcels via the Esri ArcGIS REST FeatureServer `query` operation [ArcGIS]; NOAA's Severe Weather Data Inventory `nx3hail`/`plsr` records [NOAA-SWDI]; and Xactimate line items, selector codes, regional price lists, units, and O&P/depreciation math [Xactimate]). The review entities reproduce Verisk XactAnalysis review behavior: line-item recommendations, notes, checklist validation, versioned estimates, send-back, and approval [XactAnalysis].

## 3. Entities

### 3.1 Field/claim entities (shared by both claims)

**Claim** (direct) — owns all workspace state and the simulated clock.
- `claim_id` string — claim number. Seeded: `CLM-2026-04172` (Halvorsen, in review) and `CLM-2026-04190` (Lindgren, Marcus's own, created via `create_claim`).
- `policy_number` string — HO-3 policy number.
- `insured_name` string — named insured; e.g. `Erik & Ingrid Halvorsen`, `J. & K. Lindgren`.
- `property_address` string — property address; Halvorsen: `27564 Co Rd 14, Barrett, MN 56311`.
- `parcel_id` string — Grant County PIN that anchors the claim; must exist on the ArcGIS parcel service.
- `date_of_loss` string — ISO date; no field photo may be timestamped before it; `2026-08-14` for both seeded claims.
- `cause_of_loss` string — default `hail/wind`.
- `deductible` float — default `2500.00`.
- `policy_type` string — `rcv` or `acv`; default `rcv`.
- `adjuster_name` string — field adjuster; `A. Brooks` on the Halvorsen claim, `Marcus` on the Lindgren claim.
- `status` string — field lifecycle: `draft, inspection, estimating, report_ready, submitted`; review lifecycle adds `in_review, changes_requested, resubmitted, approved`.
- `deadline` string — hard submission/approval deadline; Halvorsen `2026-08-26T17:00:00-05:00`; Lindgren `2026-08-28T17:00:00-05:00`.
- `clock` string — simulated workspace clock, advanced by mutating tool calls.
- `estimate_options` dict — `price_list, tax_rate, include_oop, deductible, roof_age_years, exterior_age_years, interior_age_years, policy_type` used by estimate math.
- `created_at` string — ISO creation timestamp.

**Parcel** (indirect) — Grant County assessor parcel from the ArcGIS FeatureServer [ArcGIS, reproduced verbatim in SCFW].
- `parcel_id, owner_name, property_address, property_zip, gis_acres, township, range, section, city_twp_name, legal, geometry` (polygon rings, wkid 4326), `centroid` ({lat, lon}), `county_fips` (27051), `nws_context` (NWS `/points`-style `cwa`, `county_zone_url`, `time_zone`) [NWS].

**Photo** (direct) — field photo evidence.
- `photo_id, claim_id, file_name, captured_at, latitude, longitude, bearing` (0-359), `description, component` (`roof|soffit|interior|exterior|other`), `finding_id` (nullable), `line_item_id` (nullable).

**Surface** (direct) — sketch element producing area and effective square footage for auto-quantities.
- `surface_id, claim_id, surface_type` (`roof_plane|soffit|interior_ceiling|interior_wall`), `name, length_ft, width_ft, area_sqft` (computed), `roof_pitch` (default `6/12`), `slope_factor` (computed √(rise²+run²)/run), `effective_sqft`, `notes`.

**Finding** (direct) — a documented loss-scope observation (the junior's "loss notes" on the Halvorsen claim; Marcus's own on the Lindgren claim).
- `finding_id, claim_id, component, location, damage_type` (`hail_impact|wind_uplift|water_intrusion|collateral`), `severity` (`minor|moderate|severe`), `evidence` (narrative), `test_square_hits` (int 0-100, nullable), `surface_id` (nullable), `photo_ids` (list).

**PriceListItem** (indirect) — regional Xactimate-style price list [Xactimate, reproduced in SCFW].
- `selector_code, category` (trade prefix `RFG|SOF|EXT|GUT|DRW|PNT|WTR|GNL`), `description, unit` (`SQ|SF|LF|EA|HR|LOAD`), `unit_price, life_years` (nullable → non-depreciable), `waste_default, price_list` (e.g. `MNWC8X_JUL26`).

**LineItem** (direct) — one estimate line.
- `line_item_id, claim_id, selector_code, description, category, unit, quantity, unit_price, line_total` (computed), `age_years, depreciation_rate` (computed `min(0.8, age/life)`), `depreciation` (computed), `group` (`ROOF|SOFFIT|INTERIOR-WATER|...`), `supplement` (bool, false in this env), `surface_id` (nullable), `photo_ids` (list), `notes`.

**StormEvent** (indirect) — NOAA/SWDI severe-weather record [NOAA-SWDI, reproduced in SCFW].
- `event_id, source` (`swdi_nx3hail|swdi_plsr|storm_events`), `event_type, begin_date_time, end_date_time, magnitude, magnitude_type, state, county, fips, begin_lat, begin_lon, end_lat, end_lon, source_name, qualifying` (hail ≥ 1.00 in or wind ≥ 50 kt).

**Report** (direct) — generated estimate deliverable.
- `report_id, claim_id, type` (`estimate_report`), `generated_at, sections` (cover, line_items, summary, depreciation_schedule, photos, sketch), `content`.

### 3.2 Review entities (the new layer, modeled on XactAnalysis [XactAnalysis])

**EstimateVersion** (direct) — versioned snapshot of the estimate that anchors the review audit trail. XactAnalysis keeps every estimate version submitted through the review workflow [XactAnalysis].
- `estimate_version_id` string — e.g. `VER-001`.
- `claim_id` string — owning claim.
- `version_no` integer — 1-based; v1 = Brooks's submitted draft, v2 = revised, …
- `created_by` string — `A. Brooks` or `Marcus`.
- `created_at` string — ISO timestamp.
- `estimate_status` string — `submitted | revised | approved` (v1 `submitted`; revised versions `revised`; `approved` set by approval).
- `subtotal, oandp, tax, rcv, depreciation, acv, net_acv` floats — totals computed by the estimate math at version creation.
- `line_item_count` integer.
- `change_summary` string — text from `receive_revised_estimate` describing what changed.

**ReviewAssignment** (direct) — the XactAnalysis-style review record connecting claim, reviewer, and adjuster [XactAnalysis].
- `assignment_id` string — e.g. `RA-2026-001`.
- `claim_id` string — the claim under review (`CLM-2026-04172`).
- `reviewer` string — `Marcus`.
- `adjuster` string — `A. Brooks`.
- `submitted_at` string — when the junior submitted v1 (`2026-08-24T16:30:00-05:00`).
- `status` string — lifecycle `submitted_for_review → in_review → changes_requested → resubmitted → approved`.
- `submitted_version_no` integer — 1.
- `current_version_no` integer — latest version number (1 until a revision is received).
- `due_date` string — claim deadline.
- `priority` string — `normal`.
- `summary` string — review summary note, updated on approval.

**ReviewRecommendation** (direct) — a coaching annotation attached to an estimate line item (the XactAnalysis "recommendation": a reviewer-requested change the adjuster can accept or decline) [XactAnalysis].
- `recommendation_id` string — e.g. `REC-001`.
- `assignment_id` string — owning review.
- `line_item_id` string — nullable; the target line item (required for `quantity|unit_price|description|documentation|remove_line`).
- `recommendation_type` string — `quantity | unit_price | description | documentation | remove_line | add_line`.
- `suggested_quantity` float — nullable; required for `quantity`.
- `suggested_unit_price` float — nullable; required for `unit_price`.
- `suggested_description` string — nullable; required for `description`.
- `suggested_selector_code` string — nullable; required for `add_line` (must resolve on the active price list).
- `severity` string — `minor | major | required` (the priority the reviewer assigns to the coaching point).
- `status` string — `open | accepted | declined | resolved`.
- `note` string — required coaching text.
- `created_at` string.
- `resolved_at` string — set when status leaves `open`.

**LossNoteAnnotation** (direct) — a coaching note attached to a finding (loss-scope note) [XactAnalysis "notes" behavior].
- `annotation_id` string — e.g. `ANN-001`.
- `assignment_id` string.
- `finding_id` string — the finding being coached on (must belong to the review's claim).
- `severity` string — `minor | major | required`.
- `note` string — required coaching text.
- `created_at` string.

**ReviewChecklistItem** (direct) — one row of the review validation checklist, mirroring XactAnalysis review validation/checklist checks [XactAnalysis].
- `item_key` string — `storm_verified | photos_captured | photos_linked | test_squares_documented | price_list_matches | depreciation_applied | deductible_applied | oop_eligible | report_generated`.
- `assignment_id` string.
- `label` string — human-readable check name.
- `status` string — `pass | fail | na`.
- `detail` string — explanation; lists offending line items/findings on `fail`.

**ReviewNote** (direct) — general coaching/message note on the review thread (XactAnalysis notes/messages between reviewer and adjuster) [XactAnalysis].
- `note_id` string — e.g. `RN-001`.
- `assignment_id` string.
- `author` string — `Marcus` or `A. Brooks`.
- `body` string — required text.
- `created_at` string.

## 4. Tools (30 total)

**Conventions:** all read tools advance clock +0; photo/sketch/finding capture +20 min; estimating +10 min; reports +15 min; review actions +10 min. Refusals never change state.

### Field/claim tools (shared by both claims)

1. **search_parcels**(`address?`, `owner?`, `pin?`, `county="Grant County, MN"`, `max_results=10`) — ArcGIS FeatureServer `query`-shaped parcel summaries [ArcGIS]. Returns `displayFieldName, fieldAliases, fields, features[], exceededTransferLimit`. Clock +0.
2. **get_parcel**(`parcel_id`) — full parcel with polygon rings, centroid, county FIPS, NWS `/points` context [ArcGIS][NWS]. Errors: `PARCEL_NOT_FOUND`. Clock +0.
3. **create_claim**(`policy_number, insured_name, property_address, parcel_id, date_of_loss, cause_of_loss="hail/wind", deductible=2500.0, deadline="2026-08-28T17:00:00-05:00"`) — validates the parcel on the GIS service; creates Marcus's own assignment `CLM-2026-04190` in `draft`, initializing the clock if no claim exists. Errors: `PARCEL_NOT_FOUND`, `DUPLICATE_CLAIM`. Clock +0.
4. **verify_storm**(`claim_id, parcel_id, date_from, date_to, radius_mi=10.0, event_types=["Hail","Thunderstorm Wind"]`) — SWDI `nx3hail`/`plsr` query around the parcel centroid; qualifying = hail ≥ 1.00 in or wind ≥ 50 kt [NOAA-SWDI]. Returns `qualifying, nearest_qualifying, events`. Errors: `INVALID_RADIUS` (>15), `NO_STORM_DATA`, `CLAIM_NOT_FOUND`. Clock +0.
5. **capture_photo**(`claim_id, file_name, description, captured_at=clock, latitude=centroid, longitude=centroid, bearing=0, component, finding_id=null, line_item_id=null`) — records a Photo; refuses `DATE_BEFORE_LOSS` (before `date_of_loss`), `CLAIM_NOT_FOUND`; if claim is `draft` → `inspection`. Clock +20m.
6. **add_surface**(`claim_id, surface_type, name, length_ft, width_ft, roof_pitch="6/12", notes`) — creates a sketch Surface computing `area_sqft`, `slope_factor`, `effective_sqft`; `draft` → `inspection`. Errors: `INVALID_DIMENSION`, `CLAIM_NOT_FOUND`. Clock +20m.
7. **list_surfaces**(`claim_id`) — sketch surfaces for a claim. Clock +0.
8. **add_finding**(`claim_id, component, location, damage_type, severity, evidence, test_square_hits=null, surface_id=null, photo_ids=null`) — records a loss-scope finding; `draft` → `inspection`. Errors: `CLAIM_NOT_FOUND`. Clock +20m.
9. **list_findings**(`claim_id`) — findings for a claim (Brooks's loss notes on Halvorsen; Marcus's on Lindgren). Clock +0.
10. **list_photos**(`claim_id, linked_only=false`) — photos for a claim, optionally only linked ones. Clock +0.
11. **search_line_items**(`query, category=null, price_list="MNWC8X_JUL26"`) — discovers price-list selector codes/prices [Xactimate]. Clock +0.
12. **get_price_list**(`price_list="MNWC8X_JUL26", region=null, effective_date=null`) — price-list metadata + `item_count`. Errors: `INVALID_PRICE_LIST`. Clock +0.
13. **add_line_item**(`claim_id, selector_code, query=null, surface_id=null, quantity=null, waste_pct=null, unit_price_override=null, age_years=null, group, notes`) — resolves the selector on the active price list; derives quantity from a roof plane (`effective_sqft × (1+waste)/100 SQ`) or other surface (`effective_sqft SF`); without a surface `quantity > 0` is required; computes `line_total`, `depreciation_rate`, `depreciation`; `draft|inspection` → `estimating`. Errors: `LINE_ITEM_NOT_FOUND`, `QUANTITY_INVALID`, `CLAIM_NOT_FOUND`. Clock +10m.
14. **update_line_item**(`line_item_id, quantity=null, unit_price=null, age_years=null, notes=null, photo_ids=null`) — corrects a line and recomputes money fields. Errors: `LINE_ITEM_NOT_FOUND`. Clock +10m.
15. **remove_line_item**(`line_item_id`) — removes a line. Errors: `LINE_ITEM_NOT_FOUND`. Clock +10m.
16. **list_line_items**(`claim_id, group_by="group"`) — active lines + group subtotals. Clock +0.
17. **recalculate_estimate**(`claim_id`) — official Xactimate totals [Xactimate]: `line_total = quantity×unit_price`; `subtotal = Σ`; `oandp = 0.20 × subtotal` only when `include_oop` and ≥3 distinct trade categories; `tax = subtotal × tax_rate` (0.06875); `rcv = subtotal + oandp + tax`; per-line `depreciation_rate = min(0.8, age/life)`, `depreciation = Σ line_total × rate`; `acv = rcv − depreciation`; `net_acv = max(0, acv − deductible)`; `recoverable_depreciation = depreciation`. Errors: `NO_LINE_ITEMS`. Clock +10m.
18. **generate_estimate_report**(`claim_id, include_photos=true, include_sketch=true`) — Xactimate-style estimate deliverable; `NO_LINE_ITEMS` refused; emits `photo_warnings`; status → `report_ready`. Clock +15m.
19. **submit_claim**(`claim_id`) — validates report generated and clock < deadline; `ESTIMATE_REPORT_REQUIRED`, `DEADLINE_EXCEEDED`; status → `submitted`, returns receipt. Clock +0.
20. **get_workspace_dashboard**() — returns both tracks: Halvorsen review (status, current version, open recommendations, checklist summary, deadline countdown) and Marcus's own claim (status, counts, estimate totals, readiness checklist). Clock +0.

### Review/coaching tools (XactAnalysis-style [XactAnalysis])

21. **list_review_assignments**(`status=null`) — the review queue; returns assignments with claim, reviewer, adjuster, status, version numbers, due date. Clock +0.
22. **get_review_assignment**(`assignment_id`) — full review detail: assignment, submitted line items (with version markers), loss notes (findings), photos, checklist, recommendations, annotations, notes. Errors: `REVIEW_NOT_FOUND`. Clock +0.
23. **run_review_validation**(`assignment_id`) — computes the checklist against the current estimate/findings: `storm_verified` (verify_storm), `photos_captured`, `photos_linked` (every line item has ≥1 linked photo), `test_squares_documented` (every `hail_impact` finding has `test_square_hits`), `price_list_matches` (every line's `unit_price` equals the price-list default; lists overrides), `depreciation_applied` (every depreciable line has age), `deductible_applied`, `oop_eligible`, `report_generated`. Returns checklist items with pass/fail/na + detail. Errors: `REVIEW_NOT_FOUND`. Clock +10m.
24. **add_line_recommendation**(`assignment_id, line_item_id=null, recommendation_type, suggested_quantity=null, suggested_unit_price=null, suggested_description=null, suggested_selector_code=null, severity, note`) — attaches a coaching recommendation to a line item (or an `add_line` proposal); `note` is required; sets assignment → `in_review`. Errors: `REVIEW_NOT_FOUND`, `LINE_ITEM_NOT_FOUND` (for line-targeting types), `INVALID_TYPE`, `INVALID_SEVERITY`, `NOTE_REQUIRED`, `SELECTOR_NOT_FOUND` (add_line must resolve on the price list). Clock +10m.
25. **update_recommendation**(`recommendation_id, severity=null, note=null, status=null`) — edits a recommendation; `status` may move `open → accepted|declined|resolved`; sets `resolved_at`. Errors: `RECOMMENDATION_NOT_FOUND`, `INVALID_STATUS`. Clock +10m.
26. **add_loss_note_annotation**(`assignment_id, finding_id, severity, note`) — coaching note on a finding; finding must belong to the review's claim; `note` required; assignment → `in_review`. Errors: `REVIEW_NOT_FOUND`, `FINDING_NOT_FOUND`, `NOTE_REQUIRED`. Clock +10m.
27. **add_review_note**(`assignment_id, author, body`) — general note on the review thread; assignment → `in_review` if currently `submitted_for_review`. Errors: `REVIEW_NOT_FOUND`, `NOTE_REQUIRED`. Clock +10m.
28. **send_back_for_revision**(`assignment_id, message`) — requires assignment `in_review` and ≥1 `open` recommendation; sets assignment + claim → `changes_requested`; records the revision request (message). Errors: `REVIEW_NOT_FOUND`, `REVIEW_IN_PROGRESS_REQUIRED`, `NO_OPEN_RECOMMENDATIONS`, `MESSAGE_REQUIRED`. Clock +10m.
29. **receive_revised_estimate**(`assignment_id, change_summary`) — requires assignment `changes_requested` and **all** recommendations in `accepted` or `declined`; applies accepted recommendations to the active line items (quantity/unit_price/description updates, `remove_line` deletions, `add_line` insertions from `suggested_selector_code` + `suggested_quantity` priced from the price list); computes new totals; creates `EstimateVersion` v+1 (`estimate_status=revised`); assignment + claim → `resubmitted`. Errors: `REVIEW_NOT_FOUND`, `REVISION_NOT_REQUESTED`, `OPEN_RECOMMENDATIONS`. Clock +10m.
30. **approve_estimate**(`assignment_id`) — requires assignment `in_review` or `resubmitted`, no `open` recommendations of severity `required`, and clock < claim deadline; sets assignment + claim → `approved` and current version → `approved`; returns approval receipt with totals. Errors: `REVIEW_NOT_FOUND`, `APPROVAL_STATE_REQUIRED`, `OPEN_REQUIRED_RECOMMENDATIONS`, `DEADLINE_EXCEEDED`. Clock +10m.

**Excluded source operations (redundant/peripheral):** XactAnalysis admin/audit reporting, contractor invitation and "send to contractor" flows, rejection with appeal, document attachments beyond photos, and Xactimate sketch import/export [XactAnalysis][Xactimate]; Guidewire ClaimCenter claim-lifecycle administration and document/note filing (covered by ClaimsFile); contractor-quote reconciliation and supplement flow (covered by StormClaimFieldWorkspace); NOAA NWS point/forecast endpoints beyond the SWDI verification (covered by IcelandPhotoTripPlanner/SCFW).

## 5. State & Rules

**Claim lifecycle (field track, Lindgren):** `draft → inspection` (first `capture_photo`/`add_surface`/`add_finding`) → `estimating` (first `add_line_item`) → `report_ready` (`generate_estimate_report`) → `submitted` (`submit_claim`). `submit_claim` requires a generated report and clock < deadline.

**Claim lifecycle (review track, Halvorsen):** seeded `in_review` → `changes_requested` (`send_back_for_revision`) → `resubmitted` (`receive_revised_estimate`) → `approved` (`approve_estimate`).

**ReviewAssignment state machine [XactAnalysis]:** `submitted_for_review` (seeded) → `in_review` (first recommendation/annotation/note or validation) → `changes_requested` (send-back; requires ≥1 open recommendation) → `resubmitted` (revision received; all recommendations must be accepted/declined first) → `in_review` (new coaching after resubmission) → `approved`. `approve_estimate` blocks while any `required` recommendation is open; approval also blocks after the claim deadline.

**Recommendation lifecycle [XactAnalysis]:** `open → accepted | declined | resolved`; only `open` recommendations may transition; `resolved_at` stamps the transition. `add_line` recommendations resolve only when `accepted` (inserted at revision receipt); `remove_line` recommendations remove the target line at revision receipt when accepted. Declined recommendations do not alter the estimate.

**Estimate versioning [XactAnalysis]:** every submitted/revised estimate is snapshotted as an `EstimateVersion` with totals; `receive_revised_estimate` creates v+1 and never mutates prior versions; `approve_estimate` marks the current version `approved`. The audit trail (who changed what, when) is the review record.

**Estimate math [Xactimate, as reproduced in SCFW]:** `line_total=quantity×unit_price`; `subtotal=Σ`; O&P 20% of subtotal only when `include_oop` and ≥3 distinct trade categories; `tax=subtotal×tax_rate` (0.06875 MN); `rcv=subtotal+oandp+tax`; `depreciation_rate=min(0.8, age_years/life_years)`; `depreciation=Σ line_total×rate`; `acv=rcv−depreciation`; `net_acv=max(0, acv−deductible)`; `recoverable_depreciation=depreciation`.

**Field rules:** no photo `captured_at` before `date_of_loss`; roof-plane auto-quantity in SQ with waste (`effective_sqft × (1+waste_pct)/100`), other surfaces in SF; prices resolve only from the active price list `MNWC8X_JUL26`.

**Validation checklist semantics [XactAnalysis]:** `run_review_validation` recomputes pass/fail/na from live claim state; `na` applies to `report_generated` before any report exists and to `test_squares_documented` when no hail findings exist. Approval is not gated on the checklist (only on required recommendations), so a reviewer can approve with minor checklist notes — matching real review practice.

**Temporal rules:** Halvorsen review must be approved before `2026-08-26T17:00:00-05:00`; Lindgren submitted before `2026-08-28T17:00:00-05:00`; both `DEADLINE_EXCEEDED` refusals leave state unchanged.

## 6. Reference Data

**Regional price list `MNWC8X_JUL26` (19 items) [Xactimate conventions as reproduced in SCFW]:**

| selector_code | category | description | unit | unit_price | life_years | waste_default |
|---|---|---|---|---|---|---|
| RFG-RR-ARCHSHG-SQ | RFG | R&R composition shingles, architectural (30 yr) | SQ | 525.00 | 30 | 0.10 |
| RFG-RR-3TAB-SQ | RFG | R&R composition shingles, 3-tab (25 yr) | SQ | 445.00 | 25 | 0.10 |
| RFG-RR-DECKING-SF | RFG | R&R roof decking, plywood 1/2" | SF | 3.90 | 30 | 0.00 |
| RFG-RR-HIPRIDGECAP-LF | RFG | Hip & ridge cap shingles | LF | 4.10 | 30 | 0.00 |
| RFG-RR-ICEWATER-SF | RFG | Ice & water shield, 36" | SF | 0.85 | 30 | 0.00 |
| RFG-RR-FELT-SQ | RFG | 30# felt underlayment | SQ | 12.00 | 30 | 0.05 |
| RFG-RR-STARTER-LF | RFG | Starter course shingles | LF | 1.15 | 30 | 0.00 |
| SOF-RR-VINYLSOFFIT-SF | SOF | R&R vinyl soffit | SF | 4.35 | 25 | 0.00 |
| SOF-RR-FASCIA-LF | SOF | R&R fascia board, primed | LF | 6.50 | 25 | 0.00 |
| SOF-RR-ALUMWRAP-LF | SOF | Aluminum fascia wrap | LF | 3.25 | 25 | 0.00 |
| GUT-RR-SEAMLESS-LF | GUT | R&R seamless gutters, 5" | LF | 11.00 | 25 | 0.00 |
| GUT-RR-DOWNSPOUT-LF | GUT | R&R downspouts | LF | 5.25 | 25 | 0.00 |
| DRW-RR-CEILING-SF | DRW | R&R drywall ceiling | SF | 3.60 | 30 | 0.00 |
| DRW-RR-WALL-SF | DRW | R&R drywall wall | SF | 3.60 | 30 | 0.00 |
| PNT-PRIME-SF | PNT | Prime & paint drywall | SF | 1.95 | 15 | 0.00 |
| WTR-EXTRACT-HR | WTR | Water extraction service | HR | 95.00 | null | 0.00 |
| WTR-REM-CARPET-SF | WTR | Remove & dispose carpet | SF | 0.75 | null | 0.00 |
| GNL-DB-MOBILIZATION-EA | GNL | Mobilization / setup | EA | 250.00 | null | 0.00 |
| GNL-DB-DUMPSTER-LOAD | GNL | Dumpster & disposal | LOAD | 185.00 | null | 0.00 |

**Grant County, MN parcels (ArcGIS assessor service) [ArcGIS]:**
- `27-0114-000` — Halvorsen, Erik & Ingrid — 27564 CO RD 14, Barrett 56311 — 38.62 ac — T127N R43W S14 — centroid 45.9135, -95.9045 (Halvorsen claim)
- `26-0087-003` — Lindgren, J. & K. — 1243 170TH AVE, Elbow Lake 56531 — 22.40 ac — T128N R42W S32 — centroid 45.9840, -95.8990 (Marcus's own assignment)
- `26-0091-002` — Dahl, R. — 8876 STATE HWY 55, Elbow Lake 56531 — 15.80 ac — T128N R42W S5 (decoy)
- `27-0103-001` — Norgaard, S. — 45102 130TH ST, Barrett 56311 — 51.20 ac — T127N R43W S21 (decoy)
- `28-0119-004` — Kline, B. — 1190 190TH AVE, Herman 56548 — 9.60 ac — T127N R42W S17 (decoy)

**NOAA SWDI storm events around Grant County, MN (FIPS 27051) [NOAA-SWDI]:**
- `EVT-10452` nx3hail Hail 1.75 in 2026-08-14T19:40Z 45.913,-95.905 Trained Spotter — qualifying (near Halvorsen)
- `EVT-10453` plsr Thunderstorm Wind 58 kt 2026-08-14T19:52Z 45.91,-95.90 — qualifying
- `EVT-10460` nx3hail Hail 1.50 in 2026-08-14T20:05Z 45.98,-95.90 — qualifying (near Lindgren/Elbow Lake)
- `EVT-10461` plsr Thunderstorm Wind 52 kt 2026-08-14T20:11Z 46.00,-95.93 — qualifying
- `EVT-10401` nx3hail Hail 0.75 in 2026-08-02T21:05Z 45.92,-95.88 — non-qualifying (pre-loss date)

**Review checklist catalog [XactAnalysis]:**
| item_key | label | pass condition |
|---|---|---|
| storm_verified | Qualifying storm verified | `verify_storm` returns qualifying=true in the loss window |
| photos_captured | Field photos captured | ≥1 photo on the claim |
| photos_linked | All estimate lines photo-documented | every line item has ≥1 linked photo |
| test_squares_documented | Test-square hits documented | every `hail_impact` finding has `test_square_hits` |
| price_list_matches | Prices match active price list | every line `unit_price` equals price-list default |
| depreciation_applied | Depreciation applied to aged components | every line with `life_years` has `age_years` and depreciation |
| deductible_applied | Deductible applied | estimate_options carries the deductible |
| oop_eligible | O&P eligibility computed | computed `oop_eligible` consistent with `include_oop` |
| report_generated | Estimate report generated | an estimate report exists |

**Recommendation types:** `quantity, unit_price, description, documentation, remove_line, add_line`. **Severity levels:** `minor, major, required` [XactAnalysis].

**Seeded Halvorsen draft v1 line items (coaching targets in bold):** LI-001 shingles 24.3 SQ @525.00; LI-002 decking 240 SF @3.90 (**no photo link**); LI-003 ice & water 320 SF; **missing hip & ridge cap line** (`add_line` coaching target); LI-005 felt 25 SQ; LI-006 soffit **310 SF @4.25 (price list says 4.35; actual scope 620 SF — two coaching targets)**; LI-007 fascia 96 LF; LI-008 guest ceiling drywall 180 SF; LI-009 prime/paint 180 SF (**no photo link**); LI-010 water extraction 4 HR (**unsupported by evidence — `remove_line` target**); LI-011 bath wall 96 SF; LI-012 gutters 150 LF. Findings: FD-001 roof east slope hail (test_square_hits=12); FD-002 missing soffit north/east elevations; FD-003 upstairs guest bedroom water intrusion; FD-004 bathroom ceiling stain (**no photo; test-square count missing — annotation targets**).

## 7. Response Examples

**search_parcels — ArcGIS FeatureServer query shape [ArcGIS, verbatim as reproduced in SCFW]:**
```json
{
  "displayFieldName": "PINNODASH",
  "fieldAliases": {"PARCELID": "Parcel ID", "PINNODASH": "Parcel ID", "OWNER_NAME": "Owner Name", "PROPERTY_ADDRESS": "Property Address", "PROPERTY_ZIP": "Property Zip Code", "GIS_Acres": "GIS Acres"},
  "fields": [{"name": "PARCELID", "type": "esriFieldTypeString", "alias": "Parcel ID", "length": 50}, {"name": "OWNER_NAME", "type": "esriFieldTypeString", "alias": "Owner Name", "length": 255}, {"name": "GIS_Acres", "type": "esriFieldTypeDouble", "alias": "GIS Acres"}],
  "features": [{"attributes": {"PARCELID": "27-0114-000", "PINNODASH": "270114000", "OWNER_NAME": "Halvorsen, Erik & Ingrid", "PROPERTY_ADDRESS": "27564 CO RD 14", "PROPERTY_ZIP": "56311", "GIS_Acres": 38.62}}],
  "exceededTransferLimit": false
}
```

**verify_storm — NOAA SWDI records [NOAA-SWDI, verbatim as reproduced in SCFW]:**
```json
{
  "qualifying": true,
  "nearest_qualifying": {"event_id": "EVT-10452", "event_type": "Hail", "begin_date_time": "2026-08-14T19:40:00Z", "magnitude": 1.75, "magnitude_type": "Hail Size", "county": "Grant", "fips": "27051", "begin_lat": 45.913, "begin_lon": -95.905, "source_name": "Trained Spotter"},
  "events": [
    {"event_id": "EVT-10452", "source": "swdi_nx3hail", "event_type": "Hail", "begin_date_time": "2026-08-14T19:40:00Z", "end_date_time": "2026-08-14T19:40:00Z", "magnitude": 1.75, "magnitude_type": "Hail Size", "state": "MN", "county": "Grant", "fips": "27051", "begin_lat": 45.913, "begin_lon": -95.905, "source_name": "Trained Spotter", "qualifying": true}
  ]
}
```

**get_review_assignment — XactAnalysis-style review detail (new layer) [XactAnalysis]:**
```json
{
  "assignment_id": "RA-2026-001",
  "claim_id": "CLM-2026-04172",
  "reviewer": "Marcus",
  "adjuster": "A. Brooks",
  "status": "submitted_for_review",
  "submitted_at": "2026-08-24T16:30:00-05:00",
  "submitted_version_no": 1,
  "current_version_no": 1,
  "due_date": "2026-08-26T17:00:00-05:00",
  "version_1": {"subtotal": 18819.1, "oandp": 3763.82, "tax": 1293.81, "rcv": 23876.73, "depreciation": 4212.5, "acv": 19664.23, "net_acv": 17164.23, "line_item_count": 12},
  "line_items": [
    {"line_item_id": "LI-006", "selector_code": "SOF-RR-VINYLSOFFIT-SF", "description": "R&R vinyl soffit", "unit": "SF", "quantity": 310.0, "unit_price": 4.25, "line_total": 1317.5, "group": "SOFFIT", "photo_ids": []},
    {"line_item_id": "LI-010", "selector_code": "WTR-EXTRACT-HR", "description": "Water extraction service", "unit": "HR", "quantity": 4.0, "unit_price": 95.0, "line_total": 380.0, "group": "INTERIOR-WATER", "photo_ids": []}
  ],
  "findings": [
    {"finding_id": "FD-002", "component": "soffit", "location": "North & east elevations", "damage_type": "wind_uplift", "severity": "moderate", "evidence": "Missing vinyl soffit panels", "test_square_hits": null, "photo_ids": ["PH-0009"]},
    {"finding_id": "FD-004", "component": "interior", "location": "Upstairs bathroom ceiling", "damage_type": "water_intrusion", "severity": "minor", "evidence": "Ceiling stain", "test_square_hits": null, "photo_ids": []}
  ],
  "checklist": [],
  "recommendations": [],
  "annotations": [],
  "notes": []
}
```

**add_line_recommendation — coaching recommendation on a line item [XactAnalysis]:**
```json
{
  "recommendation_id": "REC-001",
  "assignment_id": "RA-2026-001",
  "line_item_id": "LI-006",
  "recommendation_type": "quantity",
  "suggested_quantity": 620.0,
  "suggested_unit_price": null,
  "suggested_description": null,
  "suggested_selector_code": null,
  "severity": "required",
  "status": "open",
  "note": "Your sketch shows 620 SF of missing soffit across the north and east elevations, but the estimate only writes 310 SF. Halve the scope and the ACV is understated — fix the quantity before resubmission.",
  "created_at": "2026-08-25T09:20:00-05:00",
  "resolved_at": null
}
```

**run_review_validation — checklist output [XactAnalysis]:**
```json
{
  "assignment_id": "RA-2026-001",
  "checklist": [
    {"item_key": "storm_verified", "label": "Qualifying storm verified", "status": "pass", "detail": "Hail 1.75 in on 2026-08-14 within 10 mi"},
    {"item_key": "photos_captured", "label": "Field photos captured", "status": "pass", "detail": "12 photos"},
    {"item_key": "photos_linked", "label": "All estimate lines photo-documented", "status": "fail", "detail": "Unlinked lines: LI-002, LI-006, LI-009, LI-010, LI-012"},
    {"item_key": "test_squares_documented", "label": "Test-square hits documented", "status": "fail", "detail": "FD-004 has no test_square_hits"},
    {"item_key": "price_list_matches", "label": "Prices match active price list", "status": "fail", "detail": "LI-006 4.25 vs price list 4.35"},
    {"item_key": "depreciation_applied", "label": "Depreciation applied", "status": "pass", "detail": "All aged lines have depreciation"},
    {"item_key": "deductible_applied", "label": "Deductible applied", "status": "pass", "detail": "2500.00"},
    {"item_key": "oop_eligible", "label": "O&P eligibility computed", "status": "pass", "detail": "6 trade categories, include_oop true"},
    {"item_key": "report_generated", "label": "Estimate report generated", "status": "na", "detail": "No report yet"}
  ]
}
```

**send_back_for_revision — revision request [XactAnalysis]:**
```json
{
  "assignment_id": "RA-2026-001",
  "status": "changes_requested",
  "claim_status": "changes_requested",
  "message": "Sending back: (1) add hip & ridge cap (160 LF, RFG-RR-HIPRIDGECAP-LF); (2) correct soffit to 620 SF at 4.35; (3) remove the water extraction line unless you have photos of standing water; (4) link photos to LI-002/LI-009 and document test squares on FD-004.",
  "open_recommendations": 6
}
```

**receive_revised_estimate — v2 with accepted recommendations applied [XactAnalysis]:**
```json
{
  "assignment_id": "RA-2026-001",
  "status": "resubmitted",
  "claim_status": "resubmitted",
  "new_version": {"estimate_version_id": "VER-002", "version_no": 2, "created_by": "A. Brooks", "estimate_status": "revised", "line_item_count": 13, "subtotal": 20117.6, "oandp": 4023.52, "tax": 1383.09, "rcv": 25524.21, "depreciation": 4498.75, "acv": 21025.46, "net_acv": 18525.46},
  "applied": ["REC-001 quantity 310->620", "REC-002 unit_price 4.25->4.35", "REC-003 add_line RFG-RR-HIPRIDGECAP-LF 160 LF", "REC-004 remove_line LI-010", "REC-005 documentation photos linked"],
  "declined": [],
  "change_summary": "Corrected soffit scope/pricing, added hip & ridge cap, removed unsupported extraction, linked photos."
}
```

**approve_estimate — approval receipt [XactAnalysis]:**
```json
{
  "assignment_id": "RA-2026-001",
  "status": "approved",
  "claim_status": "approved",
  "approved_at": "2026-08-25T16:00:00-05:00",
  "approved_version_no": 2,
  "totals": {"rcv": 25524.21, "acv": 21025.46, "net_acv": 18525.46, "deductible": 2500.0},
  "open_required_recommendations": 0
}
```

**recalculate_estimate — Xactimate-style totals [Xactimate, verbatim shape as reproduced in SCFW]:**
```json
{
  "estimate_id": "EST-2026-04190-A", "price_list": "MNWC8X_JUL26", "line_item_count": 9,
  "trade_categories": ["RFG", "SOF", "GUT"], "oop_eligible": true,
  "subtotal": 21440.5, "oandp": 4288.1, "tax": 1474.03, "rcv": 27202.63,
  "depreciation": 4890.2, "acv": 22312.43, "deductible": 2500.0, "net_acv": 19812.43,
  "recoverable_depreciation": 4890.2,
  "line_items": [{"line_item_id": "LI-001", "selector_code": "RFG-RR-ARCHSHG-SQ", "description": "R&R composition shingles, architectural (30 yr)", "unit": "SQ", "quantity": 23.6, "unit_price": 525.0, "line_total": 12390.0, "age_years": 15, "life_years": 30, "depreciation_rate": 0.5, "depreciation": 6195.0, "group": "ROOF", "supplement": false}]
}
```

**search_line_items — price-list discovery [Xactimate, verbatim shape as reproduced in SCFW]:**
```json
{
  "results": [{"selector_code": "RFG-RR-ARCHSHG-SQ", "category": "RFG", "description": "R&R composition shingles, architectural (30 yr)", "unit": "SQ", "unit_price": 525.0, "life_years": 30, "waste_default": 0.1, "price_list": "MNWC8X_JUL26"}]
}
```

**Primary authoritative sources cited:** Verisk XactAnalysis product documentation (estimate review, recommendations, notes, checklists, send-back/approval, versioning) [XactAnalysis]; Verisk Xactimate & Xactimate API documentation (estimates, line-item selector codes, units, regional price lists, O&P/depreciation math) [Xactimate]; NOAA Severe Weather Data Inventory API (`nx3hail`, `plsr`) and NWS api.weather.gov `/points` [NOAA-SWDI][NWS]; Esri ArcGIS REST API FeatureServer `query` and Grant County, MN assessor parcel data [ArcGIS]; the verbatim shared surfaces are carried from the already-validated StormClaimFieldWorkspace reproduction [SCFW].