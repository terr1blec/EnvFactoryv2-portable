1. **Direction**

WachapreagueShellfishLab fills the tissue-pathology gap in the Eastern Shore oyster ecosystem: it is the only member that receives the district’s `TISSUE` sample orders, accessions oyster tissue, and exports Vibrio/coliform evidence to the shellfish authority. It is the tissue counterpart to ShorelineWaterLab and an evidence source for EasternShoreShellfishAuthority’s harvest decision, without owning classification, harvest authorization or custody.

2. **Overview**

The operator is the laboratory manager at the state shellfish pathology laboratory in Wachapreague, Virginia, during the 2026 `ESVA-OYSTER-2026` season. The core workflow is: import a versioned `TISSUE` sample order from EasternShoreShellfishAuthority → accession the received oyster tissue → record tissue fecal-coliform MPN and *Vibrio parahaemolyticus* presence with QC → export a versioned lab result. The correction workflow is: correct a measurement as a new `CORRECTED` version of the same `lab_result_id`; retire a result with a `VOID` version; or, when sample identity or `sample_date` was wrong, void the old `lab_result_id` and create a new `lab_result_id` citing `replaces_lab_result_id`.

The business basis is Virginia’s NSSP-based shellfish sanitation program: the Virginia Administrative Code shellfish regulations at 12VAC5-150, the VDH Division of Shellfish Sanitation’s growing-area and dealer program, and FDA Bacteriological Analytical Manual methods for fecal coliforms and *V. parahaemolyticus*. No vendor product or public API specification was verified for this laboratory workflow. The seven-key sample-order wire and eleven-key lab-result wire are the ecosystem’s declared contract and a simulator adaptation, not vendor endpoints. The laboratory handles `TISSUE` only; `WATER` orders belong to ShorelineWaterLab. It sets no growing-area classification or harvest decision, takes no shellfish-lot custody, and holds no farm lease, dealer manifest or distributor record. At opening the laboratory holds only static laboratory, method, analyst and season reference data: no received tissue order, accession, QC batch, draft or result, and no handoff to or from it has been sent.

3. **Entities**

### ReceivedSampleOrder (wire record; authority-owned; held verbatim)

Purpose: the authority’s versioned request for a tissue sample; it supplies the only identifiers and dates the laboratory may use for accessioning and result reporting.

| Field | Type / null | Constraint |
|---|---|---|
| `sample_order_id` | string | business key; preserved verbatim |
| `version` | integer | positive; highest version is current |
| `predecessor_version` | integer or null | null only for version 1; otherwise names the immediately preceding version |
| `growing_area_id` | string | preserved verbatim, e.g. `GA-ES-0142` |
| `sample_date` | date | calendar date in `America/New_York` |
| `sample_type` | enum | `WATER` or `TISSUE`; this laboratory accepts only `TISSUE` |
| `status` | enum | `REQUESTED`, `COLLECTED`, `CANCELLED`; uppercase, never null |

Exactly these seven wire keys; no lease, species, quantity or reason field. Received versions are immutable local copies. Local audit metadata such as `received_at` and import ordinal stays outside the wire.

Relationships: one `sample_order_id` has many versions; the highest version is current. An accepted current order version may have one active `SampleAccession`; an accession may produce one or more `LabResultDraft` records and exported `LabResultVersion` records.

### SampleAccession (local record; proposed shape)

Purpose: the laboratory’s specimen-receipt and suitability record for one physically received tissue sample. It is specimen custody evidence only, not market or shellfish-lot custody.

Proposed fields: `accession_id` (local), `sample_order_id`, `sample_order_version`, `received_at` (ISO 8601 UTC), `received_local_date` (`America/New_York`), `condition` (`ACCEPTABLE` / `UNSATISFACTORY`), `received_temperature_c` (decimal °C), `container_intact` (boolean), `seal_intact` (boolean), `analyst_id`, `disposition` (`ACCEPTED` / `REJECTED`), `reason_code` (local), and `status` (`ACCESSIONED` / `VOID`). Draft may adjust local field names and status catalogs.

Constraints: the accession is tied to the exact order version received. `sample_order_id`, `sample_date` and `growing_area_id` must remain fixed for the life of a `lab_result_id`; if any is wrong, the result must use the void-and-replace path rather than mutate the accession or result.

### QualityControlBatch (local record; proposed shape)

Purpose: documents the method controls that make a tissue result reportable as `FINAL` or `CORRECTED`.

Proposed fields: `qc_batch_id`, `accession_id`, `method_id`, `control_type` (`POSITIVE`, `NEGATIVE`, `STERILITY`, `MATRIX`), `expected_result`, `observed_result`, `passed` (boolean), `performed_at` (UTC), `analyst_id`, and `status` (`RECORDED` / `VOID`). A failed or voided QC batch does not support a `FINAL` coliform/Vibrio result.

### ColiformMeasurement (local record; proposed shape)

Purpose: the bench examination and resolved tissue-homogenate fecal-coliform MPN for one accession.

Proposed fields: `measurement_id`, `accession_id`, `method_id`, `dilution_series`, `mpn_value` (integer ≥ 0), `confirmed_at` (UTC), `analyst_id`, `qc_batch_id`, and `status` (`RECORDED` / `VOID`). The wire value is an integer `fecal_coliform_mpn`. The shared contract defines it as the tissue-homogenate MPN per 100 mL; NSSP tissue standards are conventionally expressed per 100 g, so this is a shared-contract simplification, not a vendor fact. The district’s harvest gate does not use this value.

### VibrioObservation (local record; proposed shape)

Purpose: the *Vibrio parahaemolyticus* determination that supplies the required boolean wire field.

Proposed fields: `observation_id`, `accession_id`, `method_id`, `target` (`VP_SPECIES`, `TDH`, `TRH`), `result` (`PRESENT`, `ABSENT`, `NOT_TESTED`, `INVALID`), `confirmed_at` (UTC), `analyst_id`, and `status` (`RECORDED` / `VOID`). The wire boolean `vibrio_parahaemolyticus_present` is true when the current species-level observation is `PRESENT`; virulence-marker observations are local detail and are not added to the wire. A missing, invalid or not-tested species observation prevents a `FINAL` export because the wire boolean is non-null.

### LabResultVersion (wire record; laboratory-owned)

Purpose: immutable outbound evidence sent to the authority; every exported version is retained read-only.

| Field | Type / null | Constraint |
|---|---|---|
| `lab_result_id` | string | business key; fixed for the life of the result |
| `sample_order_id` | string | fixed for the life of the result |
| `version` | integer | positive; highest version is current |
| `predecessor_version` | integer or null | null only for version 1; otherwise version − 1 |
| `replaces_lab_result_id` | string or null | null for an original result; names the voided old result for a replacement; fixed for the replacement’s life |
| `growing_area_id` | string | fixed for the life of the result |
| `sample_date` | date | fixed for the life of the result; `America/New_York` calendar date |
| `fecal_coliform_mpn` | integer | ≥ 0; non-null |
| `vibrio_parahaemolyticus_present` | boolean | non-null |
| `result_date` | date | calendar date in `America/New_York`; issue date of that version |
| `status` | enum | `PRELIMINARY`, `FINAL`, `CORRECTED`, `VOID`; uppercase, never null |

Exactly these eleven wire keys. No `sample_type`, `accession_id`, analyst, method, QC, reason or local audit field is added to the wire.

### LabResultDraft (local record; proposed shape)

Purpose: an unsent composition of a prospective result version. It is not visible to the authority and consumes no wire `lab_result_id` until export.

Proposed fields: `draft_id`, `accession_id`, `base_lab_result_id` (for corrections/voids/replacements), `operation` (`ISSUE`, `FINALIZE`, `CORRECT`, `VOID`, `REPLACE`), proposed `fecal_coliform_mpn`, proposed `vibrio_parahaemolyticus_present`, `result_date`, `state` (`DRAFT`, `DISCARDED`, `EXPORTED`), and timestamps. Drafts can be edited or discarded freely; source evidence cannot be overwritten through a draft.

### Reference records

- **Laboratory**: `LAB-WACH-001`, “Wachapreague Shellfish Pathology Laboratory,” Wachapreague, VA, timezone `America/New_York`, program `ESVA-OYSTER-2026`. This is a local identifier, not a verified NSSP lab number.
- **LabMethod**: method code, name, analyte, matrix, unit, and whether the method is reportable in the wire.
- **Analyst**: analyst ID, name, qualified method codes, competency status and qualification expiry.
- **ProgramSeason**: `ESVA-OYSTER-2026`, activity window `2026-03-01` through `2026-11-30`, timezone `America/New_York`.

4. **Tools**

No vendor endpoints exist; the following are workflow capabilities. `import_sample_order` and `export_lab_result` are the fixed handoff names from the shared contract. Other names are proposals for Draft.

### Receive and read sample orders

- **`import_sample_order`** — fixed receive tool. Input exactly the seven wire keys. Effect: store a new immutable order version; currentness is the highest `version`. Refusals: `sample_type` not `TISSUE` (a `WATER` order belongs to ShorelineWaterLab); missing/extra key; malformed date or enum; new ID not at version 1; version gap; stale/lower version; `predecessor_version` not equal to current version; same ID and version with different payload. An exact duplicate import of the same ID/version/payload returns a native duplicate/conflict error with no write. A legal later version, including a `CANCELLED` version, is accepted and preserved. Local receipt timestamp is audit only.
- **Readback** — list/get sample orders with `sample_order_id`, `growing_area_id`, `status`, date range and `include_history`, returning every received wire value, version, predecessor and current flag. Readback must not drop prior versions.

### Accession tissue

- **`record_sample_accession`** — requires a current received `TISSUE` order whose status is `REQUESTED` or `COLLECTED` (not `CANCELLED`); requires `received_at` local date on or after `sample_date`; requires no active accession for that exact order version; requires a known active analyst. Effect: create the accession and its suitability/custody evidence. Refusals: `WATER` order, cancelled order, accession before `sample_date`, duplicate active accession, unknown analyst, invalid condition.
- **`amend_sample_accession` / `void_sample_accession`** — correct receipt details or retire the accession with a local reason. An accession cannot be amended to change `sample_order_id`, `sample_date` or `growing_area_id` after a result has been exported from it; that requires the result void/replacement path. Voiding an accession does not by itself void an already-exported result.
- **Readback** — list/get accessions with linked order version, measurements, observations, QC and current disposition.

### Record bench evidence

- **`record_qc_batch` / `amend_qc_batch`** — create or correct method controls. A `FINAL` or `CORRECTED` export requires a current passed QC batch for the method/accession. A later QC failure makes the prior result unsupported and requires a `CORRECTED` or `VOID` result.
- **`record_coliform_measurement` / `amend_coliform_measurement`** — record the dilution series and resolved integer MPN. Validate integer ≥ 0 and known method/analyst. A changed measurement after export requires a new `CORRECTED` result version on the same `lab_result_id`.
- **`record_vibrio_observation` / `amend_vibrio_observation`** — record species-level presence/absence and optional virulence markers. A `FINAL` export requires a current species observation of `PRESENT` or `ABSENT`; `NOT_TESTED` or `INVALID` blocks final reporting. A changed observation after export requires `CORRECTED` or `VOID`.
- **Readback** — list/get QC batches, measurements and observations, including voided and amended history.

### Compose and export results

- **`create_result_draft`** — compose an unsent result from an accepted accession and current bench evidence. Operations: new issue, preliminary-to-final, measurement correction, void, replacement. Refusals: rejected/void accession, cancelled order, missing current QC, missing coliform MPN, missing Vibrio species observation.
- **`update_result_draft` / `discard_result_draft`** — edit or discard an unsent draft; no wire version is consumed. A draft may be held while awaiting QC or a corrected order.
- **`validate_result_draft`** — preview whether a draft can legally export. Checks: current order is `TISSUE` and not `CANCELLED`; accession is active and its sample identity still matches the current order’s identity; QC passed; coliform integer present; Vibrio boolean present; `result_date` is on/after `sample_date` and not later than the current local date; correction/void/replacement version rules are satisfied. It writes nothing.
- **`export_lab_result`** — fixed export tool. Emits exactly the eleven wire keys. Effects by operation:
  - **ISSUE**: new `lab_result_id`, version 1, `predecessor_version` null, `replaces_lab_result_id` null, status `PRELIMINARY` or `FINAL`.
  - **FINALIZE**: same `lab_result_id`, version + 1, predecessor current, status `FINAL`, same sample identity and `sample_date`; `result_date` is the finalization date.
  - **CORRECT**: same `lab_result_id`, version + 1, predecessor current, status `CORRECTED`, same `sample_order_id`, `sample_date` and `growing_area_id`; updated measurements; `result_date` is the correction date.
  - **VOID**: same `lab_result_id`, version + 1, predecessor current, status `VOID`; preserves the last sample identity and `sample_date`; retires the result. `result_date` is the local date the void version is issued; the wire has no separate void date. `VOID` is terminal for that ID.
  - **REPLACE**: first export a `VOID` version of the old `lab_result_id`, then a new `lab_result_id` version 1, predecessor null, `replaces_lab_result_id` naming the old ID, corrected sample identity/`sample_date`, status `PRELIMINARY` or `FINAL`.
  Refusals: validation failure; version/predecessor mismatch; trying to `CORRECT` a `VOID`; trying to change sample identity on a `CORRECT`; duplicate export of an unchanged draft. The tool does not set classification, make a harvest decision, or transfer custody.
- **Readback** — list/get results by `lab_result_id`, `sample_order_id`, `growing_area_id`, `sample_date`, `status` and `include_history`, returning every wire value, all versions, predecessor, replacement link and current flag.

5. **State & Rules**

- **Jurisdiction and source basis.** Virginia’s shellfish sanitation regulations at 12VAC5-150 implement the NSSP Model Ordinance; VDH’s Division of Shellfish Sanitation classifies growing areas and licenses dealers. The laboratory supplies tissue evidence; it does not classify areas or issue harvest decisions. FDA BAM Chapter 4 covers fecal-coliform enumeration and Chapter 9 covers *V. parahaemolyticus* isolation/identification. The wire’s per-100 mL tissue-homogenate coliform unit and its blanket “any V. parahaemolyticus presence blocks” consequence are ecosystem contract choices, not verbatim NSSP criteria; they must be preserved as supplied.
- **Versioning and currentness.** The highest `version` for a business ID is current. All prior versions are retained read-only. `predecessor_version` is null only for version 1 and otherwise names the immediately preceding version. A correction/replacement is a new version with the same business ID and `version + 1`; a withdrawal/void is a new version with status `VOID`. `replaces_lab_result_id` is null for an original result and fixed for the life of a replacement result.
- **Order import.** The laboratory accepts legal later authority versions, including `COLLECTED` and `CANCELLED`, preserving every wire value. It does not require a particular status transition beyond refusing reactivation of a `CANCELLED` order. A `CANCELLED` current order blocks new accessions and new result exports; an already-exported result remains historical unless the program directs a `VOID`.
- **Accession timing and identity.** A tissue sample cannot be accessioned before its `sample_date`, and a result cannot be issued before its `sample_date` or with a `result_date` later than the current local date. `sample_order_id`, `sample_date` and `growing_area_id` are fixed for the life of a `lab_result_id`. If a later order version changes any of them, the old result is stale and must use the void-and-replacement path; the old result’s event times are not overwritten.
- **QC.** A `FINAL` or `CORRECTED` result requires a current passed QC batch for the method/accession. A failed QC batch permits only a draft or `PRELIMINARY` result. If QC is later amended to fail after a `FINAL` result, the laboratory must export a `CORRECTED` or `VOID` result; it cannot silently change the stored version.
- **Measurement correction.** A changed `fecal_coliform_mpn` or `vibrio_parahaemolyticus_present` after export is a new version of the same `lab_result_id` with status `CORRECTED`, same `sample_order_id`, same `sample_date`, same `growing_area_id`, `version + 1`, and `predecessor_version` naming the prior version. A changed `result_date` alone, where sample identity is unchanged, is also a `CORRECTED` version. Prior versions remain read-only.
- **Void and replacement.** A `VOID` version retires a result and is terminal for that `lab_result_id`. If `sample_order_id`, `sample_date` or `growing_area_id` was wrong, the laboratory must void the old `lab_result_id` and create a new `lab_result_id` with `replaces_lab_result_id` citing the old ID; the new result has its own correct sample identity and `sample_date`, and version 1. The old result keeps its original sample identity, `sample_date` and `result_date`.
- **Mistaken inputs and recovery.** A wrong received order cannot be edited; the authority must send a corrected order version. A wrong accession is voided; an unsent draft is discarded; an exported result is voided and replaced once the correct order/sample identity is available. A wrong measurement is corrected on the same result ID. A wrong result date is corrected on the same ID if sample identity is unchanged. A draft awaiting a corrected order may be held (not exported) or discarded.
- **Unsent drafts.** Drafts are local, editable and discardable; they never reach the authority and consume no wire version. A draft cannot be used to overwrite an exported result.
- **Duplicates.** An exact duplicate `import_sample_order` of the same ID/version/payload returns a native error with no write. A later legal version is not a duplicate. Re-exporting an unchanged draft is refused rather than creating a duplicate version; a correction draft is required.
- **No classification or custody.** The laboratory sets no growing-area classification, harvest decision, dealer manifest or market disposition. Accession is specimen custody only; it holds tissue specimens, not shellfish lots. The authority’s harvest gate may use the current usable `TISSUE` result, but the laboratory does not evaluate that gate.

6. **Reference Data**

| Category | Representative entries | Why needed |
|---|---|---|
| Laboratory | `LAB-WACH-001` — Wachapreague Shellfish Pathology Laboratory, Wachapreague, VA; `America/New_York` | Local identity and date evaluation; not a verified NSSP lab number |
| Program season | `ESVA-OYSTER-2026`; `2026-03-01`–`2026-11-30` | Scope reference; displayed with orders/results |
| Methods | `FC-MPN-5T` — fecal coliform multiple-tube MPN, FDA BAM Ch. 4 / SM 9221E; `VP-CULT-9` — *V. parahaemolyticus* culture, FDA BAM Ch. 9; `VP-PCR-TLH` — species confirmation; `VP-PCR-TDH/TRH` — virulence markers (local only) | Method selection, QC and reportable-value validation |
| Analysts | `A-001` — lead microbiologist; `A-002` — microbiologist; `A-003` — technician | Accession, bench work, QC and result signing |
| Sample types | `TISSUE` (accepted); `WATER` (not accepted; routed to ShorelineWaterLab) | Routing and import refusal |
| Sample-order status | `REQUESTED`, `COLLECTED`, `CANCELLED` | Closed wire enum; current order state |
| Lab-result status | `PRELIMINARY`, `FINAL`, `CORRECTED`, `VOID` | Closed wire enum; result lifecycle |
| QC control types | `POSITIVE`, `NEGATIVE`, `STERILITY`, `MATRIX` | QC batch composition |
| Growing area | `GA-ES-0142` — Seaside Growing Area 0142, Northampton County | Known reference; the laboratory accepts declared authority IDs and does not use this as a closed eligibility catalog |
| Local reason codes | `SAMPLE_IDENTITY_ERROR`, `SAMPLE_DATE_ERROR`, `GROWING_AREA_ERROR`, `ACCESSION_ERROR`, `QC_FAILURE`, `ORDER_CANCELLED`, `OTHER` | Local void/rejection audit only; never added to the wire |

7. **Response Examples**

No verified public API or vendor response specification was found. The only fixed response shapes are the ecosystem’s declared handoff payloads; the laboratory must not add fields or invent a vendor envelope.

- **Imported tissue order** — exactly the seven keys `sample_order_id`, `version`, `predecessor_version`, `growing_area_id`, `sample_date`, `sample_type`, `status`. The supplied future illustrative `SAMPLE-2026-0033` v1 is a `TISSUE` order and is not an opening record; it must arise through the declared authority `export_sample_order` → laboratory `import_sample_order` path.
- **Exported tissue result** — exactly the eleven keys `lab_result_id`, `sample_order_id`, `version`, `predecessor_version`, `replaces_lab_result_id`, `growing_area_id`, `sample_date`, `fecal_coliform_mpn`, `vibrio_parahaemolyticus_present`, `result_date`, `status`. The supplied future illustrative `LAB-2026-0140` v1 is not an opening record; it must arise through `export_lab_result`.
- **Correction shape** — same `lab_result_id`, `version` 2, `predecessor_version` 1, `status` `CORRECTED`, unchanged `sample_order_id`, `sample_date` and `growing_area_id`, updated measurement boolean/integer and a new `result_date`.
- **Void shape** — same `lab_result_id`, next version, `predecessor_version` naming the prior version, `status` `VOID`, unchanged sample identity and `sample_date`.
- **Replacement shape** — old `lab_result_id` receives a `VOID` version; a new `lab_result_id` starts at version 1 with `predecessor_version` null, `replaces_lab_result_id` naming the old ID, corrected `sample_order_id`/`sample_date`/`growing_area_id`, and status `PRELIMINARY` or `FINAL`.

Local record, list, pagination and error JSON are simulator-local and left to Draft. The fixed business fields, null meanings, enums, units and correction consequences above must be preserved.