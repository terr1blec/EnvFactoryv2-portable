# BLM Mining Claims / Mineral Rights Administration Desk (Resource Domain)

## 1. Direction
A general case / mineral-title administration desk for a **locatable (hardrock) mining claims claimant** on US federal public lands, reproducing the Bureau of Land Management **LR2000 / Mineral & Land Records System** claim ledger under **43 CFR Part 3830** (Subparts 3830, 3831, 3833, 3834, 3835) and the General Mining Law of 1872 (30 U.S.C. §§ 22–54). It fills the entirely empty **resource** domain with a dated-compliance desk whose iconic clock is the annual **September 1 assessment-year deadline**.

## 2. Overview
The desk is the single claimant's own record of its unpatented mining claims on federal land: **claim location and two-tier recording** (county recorder, then BLM within 90 days, yielding the BLM serial number), **annual maintenance** (either the $165 per-claim maintenance fee *or* the small-miner assessment-work path), **assessment work proof-of-labor**, **discovery of counterparty claimants** for **transfers** of title, **relinquishment / abandonment**, and a **derived dated obligation inventory** and compliance audit. Every state advance is bound to a statutory clock computed on demand against `DeskProfile.today`. This spec reproduces the LR2000 serial-claim ledger and the 43 CFR 3830 series, not invented records.

## 3. Entities
*(Sources: 43 CFR Subparts 3833, 3834, 3835; LR2000 record structure; 30 U.S.C. §§ 22, 26, 29, § 39 for assessment work; FLPMA 43 U.S.C. § 1701 et seq. for relinquishment.)*

### Claimant
Purpose: identity of a party that can own or hold claims on the ledger; the desk's own operating entity is one special claimant.
- `claimant_id` (string, required) — desk/party identifier.
- `legal_name` (string, required) — controlling/record owner name.
- `holder_type` (enum: `individual`, `partnership`, `corporation`, `unincorporated_association`) — recorded owner class.
- `mailing_address`, `state`, `contact_phone`, `email`.
- `is_desk_operator` (bool, default false) — true for the singleton owning the desk.
- `claims_held_count` (int, derived) — count of unpatented claims held in a state (small-miner eligibility check).
- `liability_status` (enum: `active`, `abandoned`, `relinquished`) — claimant-level status.

### Claim
Purpose: one unpatented mining claim; the ledger's root aggregate keyed by BLM serial number.
- `claim_id` (string) — desk key.
- `serial_number` (string) — BLM serial, format `{StateCode}{capacity}...` e.g. `NMC133123` (assigned by `file_location_with_blm`; `null` until recorded).
- `claim_type` (enum: `lode`, `placer`, `mill_site`, `tunnel_site`).
- `commodity` (string) — mineral claimed (lode/placer) or `n/a` (mill site).
- `location_name` (string) — the claim name shown on the notice/boundary.
- `location_date` (date) — the **priority date** = location date.
- `state`, `county`, `mining_district` (string).
- `gap`/`legal_description` (string) from metes & bounds / township-range-section.
- `survey_acres` (decimal) — must respect per-type acreage caps (see rules).
- `claimant_id` (string) — current holder.
- `location_notice_filed_county` (bool) — county recording done.
- `county_recording_date` (date).
- `location_filed_blm` (bool) — BLM certificate filed.
- `blm_filing_date` (date).
- `status` (enum: `located`, `recorded_county`, `recorded_blm`, `active`, `closed`) — lifecycle.
- `active` (bool) — holds title; false on abandonment/relinquishment.
- `assessment_year_current` (int) — the assessment year the desk is currently servicing.
- `reason_marked_abandoned` (string, nullable) — e.g. unpaid maintenance.

### LocationInstrument
Purpose: the notice of location (lode/placer) or location notice (mill site) that starts a claim.
- `instrument_id`, `claim_id`, `instrument_type` (enum: `notice_of_location`, `location_certificate`, `mill_site_location_notice`), `prepared_date`, `signed_by`, `notary`/`witness` (string), `recorded_county`, `recorded_county_date`, `filed_blm`, `filed_blm_date`.

### TransferRecord
Purpose: proof that ownership of a claim passed to a new claimant; the only legitimate way a claimant changes.
- `transfer_id`, `claim_id`, `from_claimant_id`, `to_claimant_id`, `instrument_type` (enum: `deed`, `quitclaim`, `certificate_of_location_transfer`, `notice_of_intent`), `date_of_transfer`, `recorded_county`, `county_recording_date`, `filed_blm`, `filed_blm_date`, `transfer_fee_paid`, `status`.

### MaintenanceObligation
Purpose: the per-claim, per-assessment-year duty to hold title — either the fee or the small-miner waiver path.
- `obligation_id`, `claim_id`, `assessment_year` (int), `due_date` (date; `Sept 1` of the assessment year), `holder_claims_in_state` (int, snapshot at obligation time), `method` (enum: `maintenance_fee`, `small_miner_waiver`) — chosen path.
- `fee_due` (decimal) — `fee_per_claim × claim_count` for the fee path.
- `fee_paid` (bool), `fee_paid_date` (date), `receipt_number` (string).
- `waiver_filed` (bool), `waiver_filed_date` (date).
- `assessment_work_value` (decimal) — reported value vs required minimum.
- `assessment_complete` (bool), `assessment_complete_date` (date).
- `satisfied` (bool, derived) — fee paid **or** waiver+work complete by due date.
- `status` (enum: `open`, `satisfied`, `late`, `breached`, `cured`).

### AssessmentWorkRecord
Purpose: proof-of-labor / assessment work performed on a claim for a given assessment year.
- `work_id`, `obligation_id`, `claim_id`, `assessment_year`, `work_type` (enum: `labor`, `improvements`, `monetary_equivalent`), `description`, `work_value` (decimal), `performed_date` (must fall within assessment year), `filed_with_blm` (bool), `filed_date`, `verified` (bool).

### Relinquishment
Purpose: the FLPMA notice by which a holder voluntarily gives up a claim.
- `relinquishment_id`, `claim_id`, `claimant_id`, `noticed_date`, `recorded_county`, `filed_blm`, `filed_date`, `effective_date` (derived = `filed_date + 90 days`), `next_fee_still_due` (bool — true if relinquishment won't be effective by Sept 1).

### ReferenceTable
Purpose: controlled vocabularies and statutory constants every mutation validates against (claim types, commodities, counties, states, work types, fee schedule, acreage caps, deadline rules).
- `table`, `code`, `description`, `attributes` (JSON), `is_terminal`.

### Deadline
Purpose: derived (never stored) dated-obligation inventory row turning every statutory clock into an inspectable, prioritized item.
- `deadline_id`, `category`, `entity_ref`, `obligation`, `regulation`, `basis_field`, `basis_date`, `due_date`, `hours_remaining`/`days_remaining`, `status`, `consequence`.

### ClaimEvent
Purpose: append-only internal ledger proving each state advance landed (audit).
- `event_id`, `claim_id`, `type`, `created_at`, `payload_ref`.

## 4. Tools
*(Sources: 43 CFR 3833 (recording/location), 3834 (annual maintenance fees), 3835 (small miner waiver & assessment work); LR2000 filing workflows.)*

**Discovery / reference**
- `get_desk_profile` — singleton claimant identity, serial state prefix, policy windows, simulated `today`.
- `get_reference_data` — valid codes (tables: claim_types, commodities, states, counties, work_types, fee_schedule, acreage_limits, statuses, deadline_rules).
- `list_claims` — discover `claim_id`/serial values and per-claim status/obligation rollup (`status`, `claim_type`, `state`, `active`, `due_before`, `overdue_only`).
- `get_claim` — read one claim aggregate with location, transfers, obligations, work, events folded in.
- `list_claimants` — discover counterparty holders for transfers (`holder_type`, `is_desk_operator`, `limit`).
- `get_claimant` — read one claimant with their held claims.

**Location & recording**
- `locate_claim` — create the location notice and put the claim in `located` state (`claim_type`, `commodity`, `location_name`, `location_date`, `state`, `county`, `mining_district`, `legal_description`, `survey_acres`, `claimant_id`).
- `record_location_county` — record the notice with the county recorder; records `recorded_county=true` (precondition for BLM filing).
- `file_location_with_blm` — file the location certificate with BLM, assign the serial number, set `recorded_blm`, advance to `active` (must be within 90 days of county recording; charges location + processing fees).

**Maintenance (assessment year)**
- `compute_maintenance_obligation` — create/refresh the per-claim obligation for an assessment year, choosing fee vs waiver path from claim count in state; returns `fee_due`, `due_date`, `method`, and the required work amount.
- `pay_annual_maintenance_fee` — pay `past_due`; binds `satisfied=true`, records receipt (43 CFR 3834.11).
- `file_small_miner_waiver` — claim ≤10 in state and choose the assessment-work path; sets `method=small_miner_waiver`, records the minimum work requirement (43 CFR 3835.4).
- `record_assessment_work` — record proof-of-labor meeting the minimum value within the assessment year; on completion sets `satisfied=true`.

**Ownership / termination**
- `record_transfer` — record the deed/quitclaim with county and file with BLM, moving the claim to a new claimant and charging the transfer fee (43 CFR 3833.4).
- `relinquish_claim` — file an FLPMA relinquishment; computes `effective_date` and whether next year's fee is still due (43 CFR 3833.11).

**Read-back / audit**
- `list_deadlines` — dated obligation inventory over all clocks (location-filing 90-day, annual Sept 1 maintenance, work windows, transfer fee, relinquishment).
- `check_compliance` — audit one claim or the whole ledger for missed fees, unrecorded locations, non-filed transfers, abandoned-by-nonpayment and over-cap claims.

**Representative excluded operations:** LR2000 has many read-only query/getters and a patent application path that is effectively moot for locatable claims (BLM patent moratorium); thin single-record getters (`get_*` for every sub-object) and internal administration endpoints are not reproduced. 17 tools selected.

## 5. State & Rules
*(Sources: 43 CFR 3833, 3834, 3835; 30 U.S.C. §§ 22, 26, 29, 39; FLPMA.)*

**Lifecycle:** `located` → `recorded_county` → `recorded_blm`/`active`; terminal `closed` on relinquishment/abandonment.
- **Location & recording rule (43 CFR 3833.1):** a location notice must be recorded at the county **before** filing with BLM, and must be filed with BLM within **90 days** of county recording; the BLM filing assigns the serial number.
- **Assessment year (30 U.S.C. § 39 / 43 CFR 3834.10, 3835.4):** runs **September 1 to the following August 31**; all filings due the **September 1** that ends the assessment year for which work is claimed.
- **Maintenance obligation (43 CFR 3834.11):** every unpatented claim requires either the **annual maintenance fee ($165 per claim)** or — for holders with **≤10 claims in a state** — a **small miner waiver** plus **$100 of assessment work per claim**, both by the **Sept 1 due date**.
- **New-claim rule (43 CFR 3834.11(a)):** a newly located claim's first maintenance fee is due within **3 months** of location.
- **Acreage caps (30 U.S.C. §§ 26, 29):** lode ≤ 20.66 acres (1500 ft × 600 ft), placer ≤ 20 acres per locator (up to 8 = 160 acres), mill site ≤ 5 acres.
- **Abandonment:** any claim whose maintenance obligation is not satisfied (fee unpaid or waiver+work incomplete) by Sept 1 is **deemed abandoned** and removed from title (void).
- **Relinquishment (43 CFR 3833.11):** effective **90 days after filing**; if not effective by the Sept 1 due date, the next year's fee is still due.
- **Transfer (43 CFR 3833.4):** a deed/quitclaim must be recorded at county **and** filed with BLM with the transfer fee; only recorded owners may transact.
- **Cross-entity:** small-miner eligibility is per-claimant per-state claim count, so adding a claim can flip an existing claim's next obligation from waiver to fee; obligations are snapshotted at creation.
- **Temporal:** every clock derived on demand against `DeskProfile.today`; hours-remaining reflects the simulated date.

## 6. Reference Data
*(10–20 realistic entries each; fee/work values indexed by 43 CFR 3834.11 / 3835.4.)*

- **claim_types:** `lode (20.66 ac)`, `placer (≤160 ac)`, `mill_site (≤5 ac)`, `tunnel_site`.
- **commodities:** gold, silver, copper, lead, zinc, molybdenum, uranium(vanadium), fluorite, bentonite, gypsum, perlite, garnet.
- **states:** NV, MT, ID, AZ, CO, NM, UT, WY, CA, OR — each with serial prefix and fee/work constants.
- **counties:** e.g. NV: Nye, Elko, Esmeralda; MT: Beaverhead; ID: Custer; AZ: Mohave, Yavapai; CO: Lake; NM: Grant; UT: Juab; WY: Fremont.
- **mining_districts:** Bullfrog, Colorado River, Pioche, El Dorado Canyon, Lost River, Flint Creek, Phillipsburg, Yerington, Comstock, Alder Gulch.
- **work_types:** `labor`, `improvements`, `monetary_equivalent`.
- **fee_schedule:** `maintenance_fee=165` (new via 43 CFR 3834.11), `assessment_work_min=100` (43 CFR 3835.4), `location_fee`, `processing_fee`, `transfer_fee` (BLM service charges, adjustable).
- **statuses / deadline_rules** with the regulatory citations baked in.

## 7. Response Examples
**get_claim (one active claim)**
```json
{
  "claim_id": "clm_0001",
  "serial_number": "NMC133123",
  "claim_type": "lode",
  "commodity": "gold",
  "location_name": "Bullfrog No. 1",
  "location_date": "2025-04-10",
  "state": "NV", "county": "Nye", "mining_district": "Bullfrog",
  "survey_acres": 20.66,
  "claimant_id": "cst_self",
  "status": "active",
  "active": true,
  "assessment_year_current": 2025,
  "location": {"recorded_county": true, "county_recording_date": "2025-04-12", "filed_blm": true, "serial_assigned": true, "filed_blm_date": "2025-04-28"},
  "transfer_records": [], 
  "obligations": [ { "obligation_id": "obg_0001", "assessment_year": 2025, "due_date": "2025-09-01", "method": "maintenance_fee", "fee_due": 165.0, "price" ...
```
*(I'll keep the examples focused and guard against fabricating exact field frames beyond the entity schemas.)*

**compute/- `list_deadlines` sample row**
```json
{ "deadline_id": "dl_001", "category": "maintenance_fee", "entity_ref": "clm_0002", "obligation": "Annual maintenance fee $165 (or small-miner waiver + $100 work) due", "regulation": "43 CFR 3834.11 / 3835.4", "basis_date": "2025-09-01", "due_date": "2025-09-01", "days_remaining": 34, "status": "open", "consequence": "Claim deemed abandoned and void on nonpayment" }
```
**check_compliance summary**
```json
{ "claim_id": "clm_0003", "violations": [ {"rule": "location_filed_blm_within_90_days", "state": "breached", "detail": "not filed with BLM within 90 days of county recording"} ], "warnings": [ {"rule": "new_claim_fee_within_3_months", "detail": "first maintenance fee due 2025-07-10"} ], "open_obligations": 2, "verdict": "violations" }
```

*(All entities, tools, rules, tables, and examples trace to 43 CFR Part 3830, the General Mining Law of 1872, FLPMA, and the BLM LR2000 system, per the constraints of this no-web run.)*