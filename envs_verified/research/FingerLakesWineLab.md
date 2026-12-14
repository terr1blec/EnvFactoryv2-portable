# FingerLakesWineLab — Research Report

## 1. Direction

FingerLakesWineLab fills the sample-evidence role in the KeukaHarvest 2026 crush network: a wine-analysis laboratory console that receives Keuka Crush House’s versioned sample orders for named lots, accessions the sample, records BRIX/TA/PH/YAN evidence, and exports FINAL, CORRECTED or VOID result versions. It owns accession and analytical-result records only; it owns no lot, release, registration, purchase order or custody record.

## 2. Overview

The signed-in operator is the laboratory director of FingerLakesWineLab, a commercial wine-analysis laboratory serving the Finger Lakes crush. Two connected workflows are in scope: (1) receive sample order SO-2026-0112 v1 for LOT-2026-031, accession the juice, record the four ordered analytes, and export a FINAL result; and (2) correct or void that result through a higher `result_version` when a transcription error, re-analysis or invalid analysis is documented.

FingerLakesWineLab is a fictional laboratory. There is no verified vendor product, public API, OpenAPI document, SDK or developer portal to reproduce. The business basis is commercial wine-laboratory practice modeled on ISO/IEC 17025:2017 accession and report-amendment requirements, the OIV Compendium methods for total acidity, pH and density at 20 °C, and Megazyme’s guidance that yeast assimilable nitrogen (YAN) is primary amino nitrogen plus ammonia. The supplied wire contract fixes the `sample_order` and `lab_result` payloads; accession, measurement, drafting and readback structures are simulator-local.

Scope exclusions: the laboratory does not own or validate vineyard blocks, harvest tickets, crush lots, label registrations, SLA decisions, distributor purchase orders, order confirmations, release/sale authority or carrier custody. It holds a sample aliquot, not the wine lot. A laboratory result is lot evidence and authorizes no release, registration, sale or shipment. At opening, received SO-2026-0112 v1 is present; no accession, measurement, draft or result exists. The supplied LR-2026-0388 example is future illustrative output, not an opening record.

Opening `current_time` is `2026-09-09T13:00:00Z` (09:00 EDT). Calendar display uses America/New_York; wire timestamps are timezone-aware ISO 8601 instants and may read back with an equivalent offset.

## 3. Entities

### ReceivedSampleOrder — peer-owned, held verbatim

One version of Keuka Crush House’s sample order. Business key `sample_order_id`; `order_version` is an integer ≥ 1; `previous_version` is null only on version 1 and otherwise names the immediately preceding version number; `status` is `SUBMITTED` or `CANCELLED`; `lot_id` and `ticket_id` are exact opaque peer references; `sample_type` is `JUICE` or `WINE`; `collected_at` is a date-time instant; `analytes` is an array of `BRIX`, `TA`, `PH`, `YAN`; `rush` is boolean.

The laboratory preserves every received version and treats the highest received `order_version` as current. It does not edit, merge or renumber peer records. It does not own the lot or harvest ticket; `lot_id` and `ticket_id` are references only, and the laboratory has no lot master. Opening record: SO-2026-0112 v1, LOT-2026-031, ticket HT-2026-0040, `JUICE`, collected `2026-09-08T15:05:00-04:00`, analytes `[BRIX, TA, PH, YAN]`, `rush` false. A re-import of that exact payload is an exact duplicate and must error without a write.

### SampleAccession — local

The laboratory’s receipt record for one sample against one exact received order version. Local `accession_id`; links `sample_order_id` and the exact `order_version` analyzed; copies `lot_id`, `ticket_id`, `sample_type` and `collected_at` from the order; `received_at` is a date-time instant; receipt condition and acceptance decision are recorded (for example, acceptable/abnormal with a note, accepted/rejected); local status is the laboratory’s own. Its purpose is unambiguous sample identification and condition-on-receipt evidence, consistent with ISO/IEC 17025:2017 clause 7.4 [1]. It records custody of the sample aliquot, not the wine lot.

Working simulator rule: one accepted accession per sample-order version. A rejected sample requires a new order or producer-issued version because the laboratory cannot alter `collected_at` or `lot_id`.

### Measurement — local

Bench evidence for one analyte on one accepted accession. Local `measurement_id`; `analyte_code`; numeric `value`; `unit` and `method` from the fixed mapping; `measured_at` date-time; optional `determination_count` (pH requires at least two determinations by the OIV method [2]); optional local instrument/note; local active/voided status. One active measurement per analyte per accession. A wrong measurement is voided and re-recorded before the result version is exported; after export, the correction path is a new result version, not a silent edit of the original evidence.

### ResultDraft — local

An unsent assembly for one `result_id`. Links the accession, `sample_order_id` and `lot_id`; carries `completed_at` and the analyte set; local draft status. No peer sees a draft. Discarding it leaves no wire record.

### LabResult — laboratory-owned, exported wire record

One version of the result for a `result_id`. Fields are exactly those supplied: `result_id`, `result_version` (integer ≥ 1), `previous_version` (null on version 1, otherwise the prior version), `status` (`FINAL`, `CORRECTED`, `VOID`), `sample_order_id`, `lot_id`, `completed_at`, `reported_at`, and `analytes`. Each analyte object has `code` (`BRIX`, `TA`, `PH`, `YAN`), numeric `value`, `unit` (`BRIX`, `G_PER_L`, `PH`, `MG_PER_L`) matching the code, and `method` (`DENSITOMETRY`, `TITRATION`, `PH_METER`, `ENZYMATIC`) matching the code.

A `FINAL` or `CORRECTED` result contains every ordered analyte. A `VOID` version repeats the values it retires and is terminal. No extra keys belong on the wire: no `order_version`, `ticket_id`, `sample_type`, `rush`, `accession_id` or instrument identifier.

### Relationships

Received order version → accepted accession → active measurements, one per ordered analyte → result draft → exported result versions. `result_id` is laboratory-local; `sample_order_id` and `lot_id` are peer business keys. The result cites the order ID and lot ID, not the order version. The exact `order_version` analyzed is kept on the accession/draft for local audit and must not be added to the result payload.

## 4. Tools

The two fixed handoff tools are `import_sample_order` (recipient side) and `export_lab_result` (producer side). Their names, payload keys and payload paths must not be changed. No other tool writes a shared wire.

### Import and readback

`import_sample_order` accepts a legal `sample_order` payload, preserves every received value, and stores it as a received version. It returns a native error and writes nothing for an exact duplicate (same `sample_order_id`, same `order_version`, identical payload). It also refuses a same-ID/same-version payload that differs from the stored version, a `previous_version` that is neither null on version 1 nor `order_version - 1`, an `order_version` below 1, an unknown analyte code, or a non-boolean `rush`. A higher version becomes current; a lower late version is retained as history but does not become current. A `CANCELLED` version is accepted and blocks further accession/export for that order. `get_sample_order` and `list_sample_orders` read back exact received values and support version-specific lookup so all received versions remain inspectable.

### Accession

`record_sample_accession` takes `sample_order_id`, the exact `order_version`, `received_at`, condition/acceptance, and an optional note. Preconditions: the version is held locally, is `SUBMITTED`, is current, has not been cancelled, `received_at` is not before `collected_at` and not after current time, and no accepted accession already exists for that order version. Effect: creates the local accession and copies lot, ticket, sample type and collection time. Refusals: cancelled or stale order, future receipt, duplicate accepted accession, or a rejected sample condition. `void_sample_accession` is the recovery for a wrong order/version/lot or a data-entry error; it is blocked once a result for that accession has been exported, and the result must be voided first. A rejected accession yields no measurements or result.

### Measurements

`record_measurement` takes `accession_id`, `analyte_code`, numeric `value`, `measured_at`, and optional determination count/note. Preconditions: accepted accession; analyte in the current order’s ordered set; unit/method exactly the fixed mapping in Reference Data; non-negative value for BRIX/TA/YAN and pH within 0–14; `measured_at` not before receipt and not after current time; no active measurement for that analyte. Effect: stores bench evidence. `void_measurement` retracts a wrong measurement before export. The laboratory cannot add an unordered analyte to the wire result.

### Draft and export

`create_result_draft`, `update_result_draft` and `discard_result_draft` assemble one `result_id` from an accepted accession. They require every ordered analyte to have an active measurement, and `completed_at` must be at or after every measurement’s `measured_at` and at or before current time. No wire output occurs.

`export_lab_result` validates the prepared draft against the current order: the order must be `SUBMITTED`, its `lot_id` must equal the result lot, and its ordered analyte set must equal the result set. It assigns the next `result_version`, sets `reported_at` to an explicit value at or after `completed_at` and at or before current time (defaulting to current time), and writes:

- `FINAL` for version 1 with `previous_version: null`;
- `CORRECTED` for a higher version, preserving `completed_at`, naming the prior `result_version` and carrying every ordered analyte;
- `VOID` for a higher version, repeating the retired analyte values, units, methods and `completed_at`, with a new `reported_at` for the void issuance.

An exact re-export of an already exported version errors without a new write. A correction or void is not visible to the crush house until exported; a local status change is not a peer update.

### Correction/void preparation and readback

`prepare_result_correction` and `prepare_result_void` (working names) create unsent next versions from a prior exported result. A correction may revise analyte values or methods based on documented re-analysis or data review while preserving `completed_at`. A void repeats the retired values exactly and is terminal. `get_lab_result` and `list_lab_results` read back all versions; `list_accessions`, `list_measurements`, `list_result_drafts` and `list_reference_data` cover local evidence.

There is no approve, release, register, sell or ship operation.

## 5. State & Rules

### 5.1 Order currentness and receipt

The current version of a sample order is its highest received `order_version`. A higher version supersedes earlier versions for the fields it changes; because the wire is a full snapshot, the laboratory uses the highest received version as the current full state. A late lower version is retained but does not revert current state. An exact duplicate import returns a native error without any write. A same-version payload that differs from the stored version is an illegal rewrite and is refused. `CANCELLED` is treated as terminal for that `sample_order_id`; the documented recovery for a different lot is a new `sample_order_id`, not a resurrection of the cancelled one. No peer write is visible until imported.

### 5.2 Accession and sample identity

The laboratory records unambiguous sample identity and condition on receipt, including abnormalities, consistent with ISO/IEC 17025:2017 clause 7.4 [1]. `lot_id`, `ticket_id`, `sample_type` and `collected_at` are copied from the exact order version and are not editable by the laboratory. `received_at` must be at or after `collected_at` and at or before current time. A wrong order/version/lot at accession is corrected by voiding the accession and re-accessioning the correct order; if a result has already been exported, the result must be voided first. The laboratory does not create or validate lots; it references `lot_id` as an opaque peer key.

### 5.3 Measurement methods and units

Use the fixed analyte/unit/method catalog in Reference Data. The house methods are:

- **BRIX / DENSITOMETRY:** density at 20 °C by electronic densimetry (OIV-MA-AS2-01 Method B) [3], displayed as °Brix by the density meter’s sucrose table. One degree Brix is 1 g sucrose per 100 g solution at 20 °C [4]. This is a simulator-local mapping: the OIV density method reports density, not °Brix, and the supplied method enum has no refractometry option.
- **TA / TITRATION:** OIV-MA-AS313-01: remove carbon dioxide, titrate potentiometrically to pH 7.0 at 20 °C, and express as g/L tartaric acid using `A' = 0.075 × (10n)` [5]. Some North American methods titrate to pH 8.2; the house method is pH 7.0. The wire’s `TITRATION` enum is broader than the named house method.
- **PH / PH_METER:** OIV-MA-AS313-15: glass electrode, pH meter calibrated at 20 °C, sample at 20–25 °C, at least two determinations averaged, reported to two decimal places [2].
- **YAN / ENZYMATIC:** YAN is primary amino nitrogen plus ammonia. The laboratory uses a NOPA/PANOPA enzymatic primary-amino-nitrogen assay plus an enzymatic ammonia assay, summed and reported as mg N/L [6]. A PAN-only value is FAN, not YAN, and must not be reported as YAN. Megazyme’s PANOPA detection limit is 2.59 mg/L [7].

One active measurement per analyte. Replicates are averaged into the reported value; pH uses at least two determinations. A measurement may be voided and re-recorded only before the result version is exported.

### 5.4 Result assembly and export

A `FINAL` or `CORRECTED` result must contain every ordered analyte, with the matching unit and method. The laboratory does not add unordered analytes to the wire because the order defines the reportable scope. `completed_at` is the analysis-completion instant; `reported_at` is the export instant. Enforce `collected_at ≤ received_at ≤ measured_at ≤ completed_at ≤ reported_at ≤ current time` for the relevant records. `rush` is recorded but does not change result content or bypass any rule.

`result_version` starts at 1 and is contiguous because the laboratory produces it. `previous_version` is null only on version 1 and otherwise names the immediately prior version. At export, the current sample order must be `SUBMITTED`, not `CANCELLED`; its lot must equal the result lot; its ordered analyte set must equal the result set. If a higher `SUBMITTED` version changes the analyte set, the result must be re-prepared; if it changes only `rush` or another non-analytical field, the result remains valid. A `CANCELLED` version blocks new accession and export.

The result cites `sample_order_id` and `lot_id` only. Do not add `order_version` to the payload; keep the exact order version in the local accession/draft for audit. An exact re-export errors; a new result version is the only way to change an exported result.

### 5.5 Correction and void

A correction changes information clearly, references the original through `previous_version`, preserves `completed_at`, and keeps `sample_order_id` and `lot_id` immutable. This follows ISO/IEC 17025:2017 clause 7.8.8.1, under which any change to an issued report must be clearly identified and, where appropriate, the reason included; amendments must relate to the item actually tested [8]. If the wrong lot was tested, the result cannot be “corrected” to another lot: VOID it and issue a new `result_id` against the correct order.

A `VOID` is terminal. It repeats the retired analyte values, units, methods and `completed_at`, and carries a new `reported_at` for the void issuance. No later version of that `result_id` is permitted. A replacement after VOID is a new `result_id` starting at version 1 `FINAL`, only if a valid sample/order exists and re-analysis is performed. An unsent draft is discarded with no wire record; a sent result cannot be deleted, only corrected or voided. A correction or void is peer-visible only when exported.

### 5.6 Cancellation and stale evidence

A `CANCELLED` order version is terminal for that sample order. If cancellation arrives before accession, no accession is created. If it arrives after accession but before export, the accession and draft are voided/discarded and no result is exported. If it arrives after export, the already exported result remains the crush house’s copy; cancellation alone does not silently retract it. The laboratory may issue a VOID result version if the analysis is nonconforming, but it must not pretend the peer’s copy changed. No local change updates a peer.

A higher `SUBMITTED` version that changes only non-analytical fields does not invalidate a result. A higher version that changes the ordered analyte set requires re-preparation. A `CANCELLED` version blocks. The laboratory cannot correct the order’s `lot_id`; only the crush house can cancel and submit a new `sample_order_id` for a different lot.

### 5.7 Mistake and recovery coverage

- **Wrong order version or lot at accession:** void the accession and re-accession the correct order; if a result was exported, void the result first.
- **Wrong analyte value or method before export:** void the measurement, re-record, and refresh or recreate the draft.
- **Wrong `completed_at` before export:** update or discard the draft.
- **Wrong `completed_at` after export:** a `CORRECTED` version cannot change it because the contract preserves `completed_at`; VOID the wrong result and issue a new `result_id` with the correct completion time.
- **Wrong `reported_at`:** a correction version may set a new `reported_at`, subject to the time bounds.
- **Wrong `result_id` before export:** discard the unsent draft and create a new one. After export, the ID is fixed; to change it, VOID and replace.
- **Unsent draft with wrong values:** discard it; no wire record.
- **Known-wrong original:** do not force-dispatch it; correct or void it through a new version, or VOID and replace.

### 5.8 Time, precision and identity

All date-time inputs (`collected_at`, `received_at`, `measured_at`, `completed_at`, `reported_at`) are timezone-aware ISO 8601 instants. Readback may normalize offset spelling while preserving the instant. IDs and ordinary strings are exact, including `sample_order_id`, `lot_id`, `ticket_id`, `result_id`, analyte codes, units and methods.

Record values at method precision: BRIX to one decimal, pH to two decimals, TA as a numeric g/L tartaric-acid value (OIV calculation is to two decimals; the supplied example reads back as 6.8), YAN as mg N/L (integer or one decimal). Do not round in a way that changes the supplied example values.

### 5.9 Authority boundary

A laboratory result is lot evidence only. It does not bottle, label, release, register, sell or ship wine, and it does not authorize the crush house to confirm a distributor order. The crush house’s registration gate and order confirmations are outside this environment. The laboratory does not own carrier custody, registrations, purchase orders or order confirmations.

### 5.10 Source versus simulator choices

Sourced: OIV total-acidity, pH and density methods; Megazyme’s YAN composition guidance; ISO/IEC 17025:2017 accession and report-amendment practice.

Simulator-local: accession IDs and statuses, one accepted accession per order version, measurement records, draft workflow, Brix density-meter display mapping, the pH 7.0 endpoint choice for TA, time bounds, exact-set result coverage, and a new `reported_at` on VOID. Unresolved for Draft: no vendor API or LIMS product exists to reproduce; no exact OIV edition year is asserted; the wire’s `TITRATION` and `DENSITOMETRY` enums are broader than the named house methods; no instrument-calibration or QC gate is specified in the supplied contract.

## 6. Reference Data

### Analyte / method catalog — closed wire vocabulary

| Code | Unit | Method | House method and evidence | Representative value |
|---|---|---|---|---|
| `BRIX` | `BRIX` | `DENSITOMETRY` | Density at 20 °C by electronic densimetry, OIV-MA-AS2-01 Method B [3], displayed as °Brix via sucrose table; 1 °Bx = 1 g sucrose/100 g solution at 20 °C [4] | 21.6 °Bx |
| `TA` | `G_PER_L` | `TITRATION` | OIV-MA-AS313-01, CO₂ removed, potentiometric titration to pH 7.0 at 20 °C; g/L tartaric acid = 0.075 × (10n) [5] | 6.8 g/L |
| `PH` | `PH` | `PH_METER` | OIV-MA-AS313-15, glass electrode, calibration at 20 °C, two determinations averaged, two decimals [2] | 3.18 |
| `YAN` | `MG_PER_L` | `ENZYMATIC` | NOPA/PANOPA primary amino nitrogen plus enzymatic ammonia, summed as mg N/L; PAN alone is FAN, not YAN [6] | 142 mg N/L |

### Sample types — closed wire vocabulary

| Code | Meaning | Workflow note |
|---|---|---|
| `JUICE` | Juice or must sample | Opening SO-2026-0112 is `JUICE`; same four analytes |
| `WINE` | Fermenting or finished wine sample | Same four analytes and method mapping; no different unit |

### Accession condition — local lookup

| Condition | Meaning | Effect |
|---|---|---|
| `ACCEPTABLE` | No abnormality recorded | Accession may be accepted |
| `ABNORMAL` | Departure recorded with note | Accept only if the analysis is not compromised; otherwise reject |
| `REJECTED` | Sample unsuitable | No measurements or result; new order/version needed |

### Prerequisite and opening data

The only opening peer record is received SO-2026-0112 v1. No lot master, grower/block, product, registration, purchase order or distributor reference is needed. The laboratory obtains `LOT-2026-031` and `HT-2026-0040` from the order. The supplied LR-2026-0388 result is a future illustrative record, not a reference row. Reference catalogs above are static; they do not expand the wire vocabulary.

## 7. Response Examples

No verified public response shape exists for FingerLakesWineLab. It is a fictional laboratory with no vendor API, OpenAPI/Swagger specification, SDK or developer portal to reproduce. The only fixed wire shapes are the shared `sample_order` and `lab_result` payloads in the supplied contract. Do not invent a vendor envelope, add keys, or replace the supplied examples.

The supplied SO-2026-0112 v1 payload is the opening received order and must be preserved exactly. The supplied LR-2026-0388 payload is an illustrative future FINAL result for that order, not an opening record; it must be produced through the normal accession, measurement, draft and export workflow at or after its stated times, not seeded. Local readback lists, accession records, measurements, drafts and native error envelopes are simulator-local and should be designed by Draft. The method facts that constrain result values are in Reference Data: TA is calculated as g/L tartaric acid from the titration volume, pH is the mean of two determinations to two decimals, and YAN is mg N/L from the sum of primary amino nitrogen and ammonia.

---

**Sources**

[1] ISO/IEC 17025:2017, clause 7.4, handling of test items — receipt, unambiguous identification and condition on receipt. Clause text summarized at https://elsmar.com/elsmarqualityforum/threads/iso-17025-2017-clause-7-4-1-requirements-for-procedures.77337/ and https://www.testlabiq.com/en/guides/iso-17025-test-item-handling.

[2] OIV, *Compendium of International Methods of Wine and Must Analysis*, “pH (Type-I),” OIV-MA-AS313-15, https://www.oiv.int/standards/annex-a-methods-of-analysis-of-wines-and-musts/section-3-chemical-analysis/section-3-1-organic-compounds/section-3-1-3-acids/ph-%28type-i%29.

[3] OIV, “Density and Specific Gravity at 20 °C (Type-I-and-IV),” OIV-MA-AS2-01, https://www.oiv.int/standards/compendium-of-international-methods-of-wine-and-must-analysis/annex-a-methods-of-analysis-of-wines-and-musts/section-2-physical-analysis/density-and-specific-gravity-at-20%C2%B0c-%28type-i-and-iv%29.

[4] Brix definition: 1 °Bx = 1 g sucrose per 100 g solution at 20 °C, https://taylorandfrancis.com/knowledge/Engineering_and_technology/Chemical_engineering/Brix and https://pmc.ncbi.nlm.nih.gov/articles/PMC8951823/.

[5] OIV, “Total Acidity (Type-I),” OIV-MA-AS313-01, https://www.oiv.int/standards/annex-a-methods-of-analysis-of-wines-and-musts/section-3-chemical-analysis/section-3-1-organic-compounds/section-3-1-3-acids/total-acidity-%28type-i%29.

[6] Megazyme, “Can the K-PANOPA kit be used to measure Free Amino Nitrogen (FAN)?,” 2021, https://support.megazyme.com/support/solutions/articles/8000055914-can-the-k-panopa-kit-be-used-to-measure-free-amino-nitrogen-fan-.

[7] Megazyme, “What is the detection limit of the Primary Amino Nitrogen Assay Kit (K-PANOPA)?,” https://support.megazyme.com/support/solutions/articles/8000029059-what-is-the-detection-limit-of-the-primary-amino-nitrogen-assay-kit-k-panopa-.

[8] European Accreditation FAQ 45.2, “Amendments to Test Reports, ISO/IEC 17025 Clause 7.8.8.1,” https://european-accreditation.org/sp_accordion_faqs/45-2-question-on-amendments-to-test-reports-iso-iec-17025-clause-7-8-8-1/.