# AppalachianArchaeometryLab — Research Handoff

## 1. Direction

**AppalachianArchaeometryLab** is the archaeometry laboratory console for **FAC-AAL-05** in the Cumberland Culture Review. It receives Cumberland CRM’s versioned sample orders, accessions the physical samples, records radiocarbon, residue, XRF and petrography analyses, and exports versioned **FINAL**, **CORRECTED** or **VOID** lab reports that name the exact sample-order version. It fills the lab-analysis gap between CRM’s field/sample work and the SHPO/THPO/clearance chain; it does not survey, determine eligibility, consult tribes, or clear construction.

## 2. Overview

The signed-in operator is the **laboratory director** at Appalachian Archaeometry Lab. The core workflows are:

1. **Intake** — import a versioned `SampleOrder` from Cumberland CRM, preserve every received version verbatim, verify which version is current, and accession the physical sample against that exact version.
2. **Analysis and reporting** — record bench evidence for one or more requested analyses, draft a `LabReport`, and export **FINAL**; later corrections export **CORRECTED** versions and terminal withdrawals export **VOID** versions, all bound to the exact sample-order version.

**Source product/version:** none verified. No public LIMS or vendor API specification was retrieved. The only authoritative wire contract is the shared CumberlandCultureReview brief. Vendor endpoint names, error codes, and response envelopes are unknown. Published archaeometry reporting conventions are used only for result semantics, not as a vendor API.

**Scope and exclusions:** the lab holds **samples**, not artifacts. CRM retains artifacts. The lab does not own project/segment records, survey reports, SHPO eligibility, THPO concurrence, or project clearance. It does not bill, schedule field crews, or maintain an artifact catalog. Lab reports are analytical evidence, not approvals, and a lab report does not transfer artifacts or samples.

**Opening:** reference rows only. No `SampleOrder`, accession, analysis, draft or `LabReport` exists. The shared `AAL-SO-2026-0044` / `AAL-LR-2026-0022` wires are illustrative future records, not opening data.

**Research limitation:** the search and extract quota was exhausted before any primary source could be retrieved. The citations below are to published standards from domain knowledge, not to a verified vendor API. Local models, tool names, defaults and envelopes remain Draft’s design.

**Research basis (not retrieved this session):** Stuiver & Polach (1977), *Radiocarbon* 19(3):355–363; Reimer et al. (2020), *Radiocarbon* 62(4):725–757; Shackley (2011), *X-Ray Fluorescence Spectrometry (XRF) in Geoarchaeology*; Quinn (2013), *Ceramic Petrography*; Evershed (2008), *Archaeometry* 50(6):895–924.

## 3. Entities

**Wire-shape note:** the `SampleOrder` and `LabReport` wire shapes are fixed by the shared contract. The notes below define semantics and constraints; they do not replace or extend the contract.

### 3.1 ReceivedSampleOrder

Peer-owned wire record. **Cumberland CRM** is the producer; Appalachian Archaeometry Lab is a verbatim holder.

- **Purpose:** request analysis of one sample from one site.
- **Identity:** `sample_order_id` + `version`. Versions are immutable, all remain readable, and the current version is the highest version for that business ID.
- **Fields:**
  - `project_id`, `site_id` — opaque strings; not closed local catalogs.
  - `material_type` — closed enum: `CHARCOAL`, `SEDIMENT`, `CERAMIC`, `LITHIC`.
  - `collected_at` — America/New_York calendar date; not a date-time.
  - `analyses_requested` — non-empty array of closed enum: `RADIOCARBON`, `RESIDUE`, `XRF`, `PETROGRAPHY`.
  - `status` — `ISSUED` or `WITHDRAWN`.
- One order describes one sample/material. Multiple analyses are requested in the array, not by multiple orders.
- The lab never edits, merges or relabels a received order.

### 3.2 SampleAccession

Local custody record for the physical sample.

- **Purpose:** evidence that the sample arrived, its condition, and the exact order version/material it represents.
- **Minimum facts:** local accession number; `sample_order_id`; `sample_order_version`; received date in America/New_York; condition; weight in grams; pretreatment/storage; analyst; local status.
- **Relationship:** normally one accession per received order version. The accession is the only sample-custody event in this environment. It is not an artifact record.
- If a corrected order changes `project_id`, `site_id`, `material_type` or `collected_at` after accession, the accession is **stale**: block new reporting and re-verify/re-accession. If only `analyses_requested` changes, the accession can stand, but the report must use the new request list.
- Accession cannot precede `collected_at` or the order’s import.

### 3.3 AnalysisRecord

Local bench evidence.

- **Purpose:** retain the measurements from which the single wire result is summarized.
- **Key facts:** local `analysis_id`, `accession_id`, `analysis_type`; method/instrument; analyst; run date; local status.
- **Type-specific evidence:**
  - `RADIOCARBON` — pretreatment (e.g., ABA), δ13C in ‰ VPDB, Fm or conventional age, 1σ uncertainty in years, calibration curve/version, calibrated range.
  - `XRF` — element/line, concentration, unit, instrument/mode, reference-material checks.
  - `PETROGRAPHY` — point count, modal mineralogy, texture/classification.
  - `RESIDUE` — method (e.g., GC-MS/FTIR), detected/not detected, marker or quantification.
- The wire can carry only one numeric result; the analysis record is where the full multi-value evidence lives.
- No material/analysis compatibility matrix is sourced; do not invent one.

### 3.4 LabReportDraft

Unsent local draft.

- **Purpose:** stage a new **FINAL**, a **CORRECTED** version, or a **VOID** version.
- Holds intended `lab_report_id`, next `version`, intended `status`, bound `sample_order_id`/`sample_order_version`, `analysis_type`, and result fields.
- Editable and discardable; invisible to the peer. Discarding a draft leaves the last exported report untouched.

### 3.5 LabReport

Lab-owned wire record.

- **Identity:** `lab_report_id` + `version`; current = highest version; all versions readable.
- **Binding:** `sample_order_id` + exact `sample_order_version`. `project_id`, `site_id`, `material_type` and `analysis_type` must match that order version; `analysis_type` must be in `analyses_requested`.
- **Fields:** `result_value` number or null; `result_unit` string or null; `result_interpretation` string; `status` `FINAL`, `CORRECTED` or `VOID`.
- `result_value` and `result_unit` are null together; a numeric value requires a unit.
- One report carries one `analysis_type` and one numeric result. Multiple analyses on one order require multiple reports. Multi-analyte XRF or petrography results cannot be fully represented in one wire record; see §5.6 and §5.10.
- **No report date exists in the wire.** Local issuance time is audit metadata outside the payload.
- A report does not transfer artifacts or samples.

### 3.6 ReferenceRow

Local stable lookup for project, site, facility, material and analysis. Not an eligibility catalog.

### 3.7 Relationships

One received order version → one accession (normally) → one or more analysis records → one or more `LabReport`s. A `LabReport` binds exactly one order version; a later order version does not silently re-bind it. A report is identified independently of the order; multiple reports can share the same order/version/analysis_type when the method yields multiple discrete results, subject to Draft’s modeling choice.

## 4. Tools

The only wire-producing/receiving tools are the declared handoff pair. Local tool names, signatures, defaults and response envelopes are Draft’s.

### 4.1 `import_sample_order`

Receives the complete `SampleOrder` payload; `payload_path` is empty.

- Accepts every legal `version >= 1` and both statuses.
- Preserves every wire value, including prior versions. Recomputes current = highest version.
- **Exact duplicate** (all values identical) returns a native duplicate error and writes nothing.
- **Same `sample_order_id` + `version` with different values** is a version conflict: error, no write; preserve the existing row.
- Unknown `material_type`, `analysis_type`, status, or non-integer/`<1` version fails validation.
- `collected_at` in the future or outside the project season fails temporal validation.
- Unknown `project_id` or `site_id` is not by itself a rejection: those are opaque strings, not a closed reference catalog.
- **Effect:** the order version becomes readable; no accession or report is created automatically.

### 4.2 `export_lab_report`

Emits the complete `LabReport` payload; `payload_path` is empty.

- **New report:** order must exist, be current, and be `ISSUED`; `analysis_type` must be in its `analyses_requested`; an active accession must match the order/version/material; analysis must be complete; result pair must be well formed. Effect: version 1, `FINAL`.
- **Correction:** prior exported report exists; same `lab_report_id`; next version; status `CORRECTED`; same `sample_order_id`, `sample_order_version`, `project_id`, `site_id`, `material_type`, `analysis_type`; only result fields may differ. Effect: new current version; prior versions remain readable.
- **Void:** prior exported report exists and is not already `VOID`; same identity; next version; status `VOID`; terminal. Effect: new current version; no later version for that `lab_report_id`.
- Any refusal writes nothing; the draft remains a draft.

### 4.3 Local capabilities

- List/get received sample orders by `sample_order_id`, version, status or current-only; return all wire values for every version.
- Create/amend/void an accession; list accessions by order/version/current.
- Record/amend/void an analysis; list bench evidence by accession/analysis_type.
- Save/update/discard report drafts; preview export readiness (current order, requested analysis, accession, result shape).
- List/get `LabReport`s by `lab_report_id`, version, `sample_order_id`, status or current-only; return all wire values.
- Get/list reference rows.

Any local date-time exposed in a public schema (for example `received_at` or `issued_at`) should be `format: date-time`. The wire’s only temporal field is `collected_at`, a calendar date, and it must not be normalized to a date-time. Local date-time readbacks may normalize offset spelling while preserving the instant; `collected_at` must not be shifted by timezone conversion.

## 5. State & Rules

**Labels:** **[Contract]** = fixed by the shared brief; **[Convention]** = published archaeometry reporting practice; **[Simulator]** = local rule for Draft; **[Unknown]** = not verified.

### 5.1 Version and currentness — [Contract]

Every wire record has `version` integer `>= 1` and `status`. Current = highest version for the business ID. The predecessor is the immediately lower version of the same business ID. Prior versions remain readable. There is no separate `supersedes` field. Order versions and report versions are separate sequences. A local change never silently updates a peer; import and export are the only crossings.

### 5.2 Import acceptance — [Contract] + [Simulator]

Accept every legal version and status. Validate the closed enums and the integer version. Accept unknown `project_id`/`site_id` as opaque values; do not auto-add them as reference rows. Do not create sample orders locally. A later version is a new row, not an edit; the prior version remains readable and is not treated as retroactively changed.

### 5.3 Accession — [Simulator]

The order must be imported and current, with status `ISSUED`. The accession binds the exact order version and its material/site. The received date must be on or after `collected_at`; `collected_at` must fall within the 2026 field season, **2026-04-15 through 2026-10-31**; the received date must not be in the future relative to the current America/New_York date.

If a newer order version changes `project_id`, `site_id`, `material_type` or `collected_at`, mark the accession stale and block new reports until re-verification/re-accession. If only `analyses_requested` changes, no re-accession is required, but the report must use the new request list.

Void an accession only while no current report depends on it. If an exported report rests on the accession, correct or void the report first, or leave the accession as historical evidence. No artifact custody is recorded.

### 5.4 Analysis — [Simulator] + [Convention]

The analysis type must be in the bound order version’s `analyses_requested`; the accession must be active; the run date must be on or after the received date.

- **Radiocarbon:** the conventional age is reported in **BP** (before AD 1950), normalized to δ13C = −25‰ VPDB. The measured δ13C and 1σ uncertainty belong in local evidence and in the interpretation string. Calibration should name the curve; for Northern Hemisphere terrestrial charcoal, IntCal20 is the appropriate curve, and the calibrated range belongs in `result_interpretation` (Stuiver & Polach 1977; Reimer et al. 2020).
- **XRF:** report one element/line concentration; unit `ppm` or `wt%`; interpretation names the element and instrument mode (Shackley 2011).
- **Petrography:** modal abundances by point counting, reported in volume percent; interpretation summarizes the modal mineralogy (Quinn 2013).
- **Residue:** qualitative detected/not-detected is normally null/null; if quantified, use a numeric value and unit; interpretation names the method (Evershed 2008).

No material/analysis compatibility gate is sourced. Do not refuse a legal enum pair merely because it seems unusual.

### 5.5 Report issuance — [Contract]

A new report requires the current `ISSUED` order, the exact `sample_order_version`, an analysis type present in `analyses_requested`, an active accession, complete analysis evidence, and a well-formed result pair. Export version 1 as `FINAL`.

If a newer order version arrives before export, the draft is stale: refuse and require rebinding to the current version, or discard. If the current order is `WITHDRAWN`, refuse. If the report is already exported, the order version is frozen for that report; a later order version does not mutate it.

A report is not a clearance, eligibility determination, or tribal concurrence.

### 5.6 Result semantics — [Contract] + [Convention]

- `result_value` is a JSON number or null; `result_unit` is an exact string or null; they are null together. Never encode “1280 ± 30” as the value or unit.
- **BP** means conventional radiocarbon years before AD 1950, not calendar years and not cal BP. Do not convert BP to cal BP or calendar dates in the wire.
- The wire has no uncertainty, δ13C, calibration-curve, element, mineral or analyte fields. Put those in local analysis evidence; put the human-readable summary and calibrated range in `result_interpretation`.
- Units are free strings per contract; recommended exact strings are `BP`, `ppm`, `wt%`, `%`, `µg/g`. No conversion or normalization.
- **Multi-analyte limitation:** one numeric result per report. For XRF with several elements or petrography with a full mode, Draft must either issue one report per reported analyte (same order/version/analysis_type, distinct `lab_report_id`, analyte named in interpretation) or choose one headline value and explain the rest. This is a simulator modeling choice, not a vendor API fact.
- Qualitative or not-reported analyses use null/null; examples include residue not detected, insufficient material, and failed pretreatment.

### 5.7 Corrections and voids — [Contract]

- **CORRECTED:** same `lab_report_id`; version = current maximum + 1; status `CORRECTED`; same `sample_order_id`, `sample_order_version`, `project_id`, `site_id`, `material_type`, `analysis_type`; may change only `result_value`, `result_unit` and `result_interpretation`. Multiple corrections are allowed.
- **VOID:** same `lab_report_id`; version = current maximum + 1; status `VOID`; terminal. Result fields may be null/null or repeat prior values. There is no `void_reason` wire key; a reason, if retained, is local audit metadata. Prior versions remain readable.
- A wrong sample, material, site, order or `analysis_type` is **not** a correction: export `VOID`, then a new report with a new `lab_report_id` binding the current order version.
- A correction preserves the original `sample_order_version` even if a later order version exists. It corrects the historical report, not a new analysis on the new version. A report on the new version requires a new `lab_report_id`.
- A later order version or withdrawal does not retroactively change an exported report. Whether a withdrawal also blocks a correction is not specified; Draft should choose and document, but it must not silently rebind the report.
- No direct `VOID` of a never-exported draft; discard the draft. No editing an exported version; create a correction or void draft.
- An exact duplicate export of the same draft is refused/no-op; it does not create a duplicate version.
- A current report must rest on active accession and analysis evidence. If the underlying accession or analysis is voided, correct or void the report in the same workflow, or refuse the accession/analysis void.

### 5.8 Temporal and scope — [Contract] + [Simulator]

Opening `current_time` is `2026-04-06T13:00:00Z`. All local timestamps must be at or before `current_time`; no clock skew and no future-event tolerance.

`collected_at` must be a calendar date in America/New_York within **2026-04-15 through 2026-10-31**. The received date cannot precede `collected_at`; the analysis date cannot precede receipt; export cannot precede analysis. Analysis and reporting may continue after 2026-10-31; only field collection is season-bound.

The wire carries no date-time. Local `received_at` and `issued_at` are audit metadata, not wire fields. The shared institution identifier `CUMBERLAND-138KV-2026` and USD currency are not wire fields in this member’s records; no billing or fee records exist.

### 5.9 Ownership and exclusions — [Contract]

AAL owns sample accession, bench evidence, drafts and `LabReport`s. Cumberland CRM owns `SampleOrder`s and artifacts. SHPO owns eligibility; THPO owns concurrence; Claiborne owns project/segment/clearance. This environment contains no artifact catalog, survey report, determination, consultation or clearance record.

The shared `ClearanceReport` keys do not cite `lab_report_id`; do not assert that a lab report is a direct clearance prerequisite.

### 5.10 Open points for Draft

- Multi-analyte representation for XRF and petrography given the single numeric result field.
- Whether uncertainty/δ13C are stored only locally, summarized in `result_interpretation`, or both.
- Exact re-accession rules when a corrected order changes sample identity.
- Contents of result fields on a `VOID` version.
- `lab_report_id` format and numbering.
- Whether the season window is a hard import gate or a warning; if a warning, never allow accession before collection.
- Local mapping of the reference row `PROJECT-TNP-138KV-2026-03` to wire `project_id` `TNP-138KV-2026-03`; preserve both and do not reject the wire value because it differs from the reference-row key.

## 6. Reference Data

These rows are stable. They are not a closed eligibility catalog: a new `project_id` or `site_id` on a legal wire is preserved verbatim, not rejected or auto-added as a reference row. `material_type` and `analysis_type` are closed enums by contract and must validate.

### Project, site and facility

| Reference ID (as stated) | Display name | Use |
|---|---|---|
| `PROJECT-TNP-138KV-2026-03` | Cumberland Plateau 138-kV Transmission Project | Project lookup. Note: wire `project_id` is `TNP-138KV-2026-03`; preserve both values. |
| `SITE-SC-142` | Rock Shelter 142 | Site lookup for sample orders and reports. |
| `FAC-AAL-05` | Appalachian Archaeometry Lab | Laboratory facility identity. |

### Material types

| Wire value | Display name |
|---|---|
| `CHARCOAL` | charcoal |
| `SEDIMENT` | sediment |
| `CERAMIC` | ceramic |
| `LITHIC` | lithic |

### Analysis types

| Wire value | Display name |
|---|---|
| `RADIOCARBON` | radiocarbon |
| `RESIDUE` | residue |
| `XRF` | XRF |
| `PETROGRAPHY` | petrography |

No `SEG-SC-07` row is needed: the lab’s wires carry no route segment. No artifact, eligibility or clearance reference is needed.

**Prerequisite to any workflow:** one imported `SampleOrder`. None exists at opening; the first order must arrive through `import_sample_order`. The illustrative `AAL-SO-2026-0044` / `AAL-LR-2026-0022` are not seed rows.

## 7. Response Examples

No verified vendor response shapes were retrieved. The authoritative shapes are the fixed `SampleOrder` and `LabReport` payloads in the shared contract; refer to those rather than copying or extending them. The `LabReport` example `AAL-LR-2026-0022` v1 `FINAL` (radiocarbon, charcoal, `SITE-SC-142`, result `1280` `BP`) is an illustrative future wire, not an opening record.

Operation-specific differences, all within the same fixed key set:

- First export: `version: 1`, `status: "FINAL"`.
- Correction: higher version, `status: "CORRECTED"`, same `lab_report_id`, `sample_order_id` and `sample_order_version`.
- Void: higher version, `status: "VOID"`, same identity, terminal.

`result_value` and `result_unit` must be nullable for every status, including `FINAL` and `CORRECTED`; they are null together. A `VOID` version may also carry null/null. Do not add `issued_at`, `delta_13c`, `uncertainty`, `calibration_curve`, `element`, `void_reason` or any other key to the wire; those are local audit/evidence fields.

Local record, list, pagination and error JSON is left to Draft because no source response envelope was verified. Import duplicate/conflict and export refusal errors should be native tool errors with no partial writes.