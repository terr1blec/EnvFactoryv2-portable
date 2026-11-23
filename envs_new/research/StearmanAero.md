# StearmanAero — Part 145 repair-station project manager, Wichita (N742PC C-check)

## 1. Direction

Build **StearmanAero**, the Part 145 repair-station project-manager console for the 2026‑09‑14→09‑25 C-check of B737‑800BCF tail N742PC (WO‑2026‑0142). The member is supplied by the ecosystem brief, so no gap discovery is performed; its scope is fixed: receive the airline work order, open the work package, issue component/NDT/part orders to the three shops, receive their evidence, and export the aircraft maintenance release only against current received evidence.

## 2. Overview

The signed-in operator is Stearman Aero's project manager at repair station CRS‑145‑2214. Two connected workflows run in one store: **(a) order-out** — open a work package from the received work order, then issue a component order (CWO‑2026‑0117) to Mid‑Continent Gear, an NDT request (NDT‑2026‑0088) to Air Capital NDT, and a part order (PO‑2026‑0311) to Wichita Spares; **(b) release-in** — import the gear shop's component release, one NDT report per requested method, and a shipment confirmation per open part order, then export the maintenance release (MR‑2026‑0142) to Prairie Cargo Air, or a VOID version if a basis fails afterward.

**Source basis.** There is no vendor API. The governing source is Title 14 CFR and FAA guidance: §43.9 (maintenance-record content), §43.7(c) (repair-station return-to-service authority), §145.211(c)(1)(vii)–(viii) (final inspection/return to service; equipment calibration intervals), §145.161(a)(3) (roster of persons authorized to sign a maintenance release), §145.219 (repair-station recordkeeping, 2-year retention, copy of release to the operator), and FAA Form 8130‑3 block definitions as maintained by FAA Order 8130.21 (current revision **8130.21J**, "Completion of FAA Form 8130‑3 under Part 21") and FAA AC 43‑9D, *Maintenance Records and FAA Form 8130‑3 Return to Service* (issued 2025‑09‑22; it canceled AC 43‑9C and addresses Parts 43/91 plus Form 8130‑3). All JSON payloads and version/currentness policy come from the **supplied handoff contract**, not from an API; they are contract adaptations, not vendor endpoints.

**Scope boundary (stated once).** The station owns only its work package, task cards, installation records, its own three outbound orders, and its maintenance release. It does not own aircraft custody, the airline's due list, the gear shop's unit history, the NDT lab's method evidence or the supplier's stock; those arrive only as received wire versions.

## 3. Entities

### 3.1 Received peer records (immutable in this store; one row per received version)

| Record | Business ID / version | Consequential fields and constraints |
|---|---|---|
| Received maintenance work order | `work_order_id` + `version` — **WO‑2026‑0142 v1 held at opening, received but unprocessed** | Full opening wire values are fixed: `work_order_status` ISSUED, `operator_code` PCA‑01, `tail_number` N742PC, `aircraft_type` B737‑800BCF, `check_type` C_CHECK, `induction_date` 2026‑09‑14, `due_date` 2026‑09‑25 (all `YYYY-MM-DD`, America/Chicago), `scope_codes` [LANDING_GEAR_OVERHAUL, NDT, AIRFRAME_STRUCTURE], `planned_labor_hours` 6400.0 (decimal hours), `currency` USD, `issued_at` 2026‑09‑14T13:30:00Z (an instant, before the opening instant). |
| Received component release | `component_release_id` + `version` | Cites `component_order_id`/`component_order_version`, `form_tracking_number`, `part_number`, `serial_number`, `work_status` (OVERHAULED / REPAIRED / INSPECTED_TESTED / MODIFIED), `approved_data_reference`, `certificate_number` (issuing station's certificate — CRS‑145‑0773 for the gear shop), `release_status` RELEASED or VOID, `released_at`. |
| Received NDT report | `inspection_report_id` + `version` | Cites `inspection_request_id`/`inspection_request_version`, `subject_type`, `subject_serial_number` (null for AIRCRAFT_STRUCTURE), **one** `method`, `result` (ACCEPTED / REJECTED / INCONCLUSIVE / VOID), `indication_count` (int ≥0), `finding_note` (null exactly when `indication_count`=0, else states the indication and the acceptance limit applied), `level_iii_certification`, `equipment_calibration_due`, `completed_at`. |
| Received shipment confirmation | `shipment_confirmation_id` + `version` | Cites `part_order_id`/`part_order_version`, `shipment_status` SHIPPED or CANCELLED, `part_number`, `quantity_shipped` (int), `unit` (EA), `lot_number`, `airworthiness_tag_number`, `carrier`, `tracking_number` (null only for supplier's own driver), `shipped_at`. |

### 3.2 Records StearmanAero owns

- **Work package** — opened from *one pinned* `work_order_id` + `work_order_version`; carries check type, scope codes, induction/due dates and the local open/closed state. Basis: a certificated repair station's manual must describe how an article is received, inspected, worked, approved for return to service and released (§145.205 requirements as summarized from Part 145 text; §145.211(c)(1)(ii) preliminary inspection).
- **Task card** — local per-scope work item (landing-gear overhaul, NDT coordination, airframe structure) with planned vs actual decimal hours. Feeds `total_labor_hours`. Not a wire object.
- **Installation record** — local certification that the serialized unit was installed. Required because **Form 8130‑3 blocks 13a/14a do not constitute installation certification**; "aircraft maintenance records must contain an installation certification issued … by the user/installer before the aircraft may be flown" (form's own user/installer note). This is the station's own §43.9(a) record, distinct from both the gear release and the aircraft release.
- **Component order** (CWO‑2026‑0117) — `order_status` OPEN/CANCELLED, `part_number` 65‑46102‑12, `serial_number` LG‑4471, `component_name` MAIN_LANDING_GEAR_LEFT, `overhaul_reason` SCHEDULED/UNSCHEDULED_DAMAGE, `due_date`, `issued_at`; always carries `work_order_id` + `work_order_version`.
- **NDT request** (NDT‑2026‑0088) — `request_status` OPEN/CANCELLED, subject (`subject_type`, null-or-string `subject_serial_number`), `zone`, `inspection_area`, `methods[]` (subset of FLUORESCENT_PENETRANT, EDDY_CURRENT, MAGNETIC_PARTICLE), `requested_by_date`, `requested_at`, plus the pinned work-order reference.
- **Part order** (PO‑2026‑0311) — `order_status` OPEN/CANCELLED, `part_number`, `description`, `quantity` (int), `unit` EA, `certification_required` 8130_3/NONE, `required_by`, `issued_at`, plus pinned work-order reference.
- **Maintenance release** (MR‑2026‑0142) — `work_order_id`/`work_order_version`, `tail_number`, `release_status` RELEASED/VOID, `logbook_entry_number`, `approved_data_reference`, `total_labor_hours` (decimal), `open_discrepancies` (int ≥0), `certificate_number` (CRS‑145‑2214 — the station's own), `released_at`.

### 3.3 Mapping to §43.9 content

§43.9(a)(1) description of work → `approved_data_reference` plus the cited work-order version's scope; (a)(2) date of completion → `released_at` (Form 8130‑3 block 14e carries "the date the original work was completed"); (a)(4) signature, certificate number and kind of certificate → `certificate_number`, under §43.7(c) (a repair-station certificate holder may approve for return to service). **The individual authorized signer's identity and the "person performing the work" (§43.9(a)(3)) have no wire key** — they are local audit detail and must stay outside the payload. §43.9(a)(4) also states the signature "constitutes the approval for return to service only for the work performed", which is why a release authorizes N742PC only for the cited `work_order_version`.

## 4. Tools (capabilities; names/signatures/envelopes left to Draft)

**Receiving.** Adopt each peer wire exactly: `import_maintenance_work_order`, `import_component_release`, `import_ndt_report`, `import_shipment_confirmation`. An **exact duplicate import returns a native error and writes nothing**; a legal later version of the same business ID is stored as a new immutable row.

**Open the work package.** One operation converts the received-but-unprocessed work order into a local work package pinned to that ID+version. Precondition: the cited work-order version is current in this store and `work_order_status` = ISSUED. A WITHDRAWN version must not open a package, and no child order or release may cite it.

**Order-out.** Three export operations produce `export_component_order`, `export_ndt_request`, `export_part_order`. Each requires (i) a processed work package on the *current* `work_order_id`/`work_order_version`, (ii) a producer-assigned business ID that has not been used before, version 1 for a new object, (iii) `issued_at` an instant at or after the opening instant and not later than current time, and (iv) exact-string part/serial/zone/area values. Each also needs a cancellation path (export a new version of the same ID with `order_status`/`request_status` = CANCELLED) because a wrong part number or area must not circulate as an open order without a traceable withdrawal. Refusal cases: unprocessed or superseded work order, blank/mismatched scope (e.g. an NDT request whose subject is not in the work order's scope), unknown shared reference code.

**Evidence review.** Read-only views of received releases/reports/shipments joined to their cited upstream order and to the release gate, so the operator can see exactly which of the three gate conditions is unmet. This is the readback surface: retain every received wire value and expose it by business ID + version.

**Release.** `export_maintenance_release` produces MR versions to Prairie Cargo Air. Preconditions in §5.3. The release must also support a **VOID** version (`release_status` VOID, terminal) when a basis collapses after a RELEASED version was already exported, and a **correction** version when only a measurement value (`total_labor_hours`, `open_discrepancies`) or a text field was wrong. Refusals are native errors with no write and no partial state; a successful no-op acknowledgment is not a refusal.

**Omit**: a CRUD matrix over task cards and installation records, admin getters, and any endpoint that would let this console act on a peer's record.

## 5. State & Rules

### 5.1 Version and currentness (supplied contract)
Each business object is identified by business ID + integer version ≥ 1; **the highest version held is current**; only the owner exports versions of its object. Every wire acting on an upstream object carries that upstream business ID *and version*. A correction preserves the ID and increments version. A **duplicate** import is refused without writing.

### 5.2 Acceptance test on import (supplied contract + §145 integrity)
Receive a wire only when its cited upstream record is **current in this store** and the named subject matches local records; otherwise record a discrepancy and do not treat the wire as satisfying anything. Concretely for this station:
- Component release: its `component_order_id`/`version` must be the current version of a local component order and that current version must not be CANCELLED; `part_number`/`serial_number` must equal the order's; `certificate_number` must be CRS‑145‑0773 (the gear shop's own certificate).
- NDT report: `inspection_request_id`/`version` must be current and OPEN; `method` must appear in that version's `methods[]`; `subject_type`/`subject_serial_number` must match. **The report wire does not restate `zone`/`inspection_area`**, so area compliance is established through the request version it cites — the receiver must not demand those keys on the report.
- Shipment confirmation: `part_order_id`/`version` must be current and OPEN; `part_number` must match; if the part order's `certification_required` = 8130_3 then `airworthiness_tag_number` must be non-null (contract: it is null only when certification_required is NONE); `tracking_number` may be null for own-driver delivery.
- Optional integrity check with a real regulatory basis: an NDT report whose `equipment_calibration_due` precedes its `completed_at` shows equipment used outside its calibration interval, contrary to §145.211(c)(1)(viii). Surface this as a discrepancy/warning; do **not** rewrite the peer's report and do **not** silently convert it to REJECTED. (Example values are consistent: completed 2026‑09‑17, calibration due 2027‑03‑31.)

### 5.3 The release gate (supplied contract, the station's central rule)
A **RELEASED** maintenance release may be exported only when *all* of the following are current in this store and cited to the same `work_order_id` + `work_order_version` being released:
1. a current **RELEASED** component release for serial **LG‑4471** citing **CWO‑2026‑0117 v1**;
2. a current **ACCEPTED** NDT report **for every method on NDT‑2026‑0088 v1** — with two methods requested, that is two distinct report objects; key currentness by *(inspection_request_id, method)*, not by report ID alone;
3. a current **SHIPPED** shipment confirmation **for every open part order**.

An `order_status`/`request_status` of CANCELLED removes an order from "open" and therefore from condition 3, and cancels conditions 1–2 when the cancelled object was their basis. INCONCLUSIVE and REJECTED reports never satisfy condition 2; **VOID conveys no acceptance**. The release authorizes return to service of N742PC **only for the cited work-order version** (§43.9(a)(4) "only for the work performed"; the work order authorizes the check, not any component installation, and the gear release authorizes only the named serial-numbered unit and stated work status).

### 5.4 Invalidation, correction and retirement
- If a later **VOID** component release, a **REJECTED/VOID** NDT report, or a **CANCELLED** shipment confirmation arrives for a required item, the station must **not** release; if it already released, it must export a **VOID** version of the release (`release_status` VOID, terminal). A local acceptance by the airline never changes this obligation, and a local edit never silently updates a peer.
- **Correction vs new ID** (supplied contract): correcting a measurement or text preserves the business ID and increments version **and preserves the original `released_at`** (Form 8130‑3 block 14e remains the original work-completion date). Changing the **event time itself**, or the **subject** (`tail_number`, `work_order_id`/`work_order_version`) or location, requires a terminal **VOID** of the old ID plus a **new ID** recording corrected facts — the old contribution is retired, never rewritten. A correction version must re-pass §5.3 at export time.
- **Retention** (§145.219(a),(c),(d)): records must be retained in English at least **2 years from the date the article was approved for return to service**, and made available to the FAA and NTSB. A VOID version does not delete the earlier RELEASED version; retention runs from the original release date, and every received wire version is preserved for the audit trail.
- **Copy to operator** (§145.219(b)): the repair station must provide a copy of the maintenance release to the owner/operator — this is the basis for the MR export to Prairie Cargo Air.

### 5.5 Time, units, and identity rules
Timestamps are timezone-aware ISO 8601 instants (equivalent offset spellings accepted on readback only when they denote the same instant); calendar dates are `YYYY-MM-DD` in America/Chicago; money is USD; hours are decimal; `quantity`/`quantity_shipped` integer each; `unit` is EA. No event time may precede its cited predecessor or the opening instant 2026‑09‑14T14:00:00Z, and no future-dated event may be processed early — there is no clock-skew tolerance.

### 5.6 Stated unknowns / Draft decisions (not vendor facts)
- The contract does not condition the release on `open_discrepancies` = 0, so a nonzero value is a **disclosure** the operator types; Draft must not silently zero it, block on it, or treat it as a peer field. (Discrepancy lists are referenced in AC 43‑9D only as record content.)
- The contract's gate names only "SHIPPED"; a `quantity_shipped` short against `quantity` is therefore a local reconciliation item to surface, and whether it blocks release is a **Draft choice that must be stated explicitly** — not something the peer field is required to enforce.
- Whether a CANCELLED order may later be re-opened by a new version is unstated; the wire must never rewrite the earlier version either way.
- Relationship between a child order's `due_date`/`requested_by_date` and the work order's `due_date` is unstated; do not invent a hard cutoff.
- `aircraft_type`, `part_number`, `certificate_number`, `level_iii_certification` etc. are exact strings; this station holds no NDT examiner roster, so it cannot validate `level_iii_certification` beyond exact-string storage.

## 6. Reference Data

**Shared rows (stable, ID + display name only — required at opening).** `PCA-01` Prairie Cargo Air (operator on the work order); `N742PC` (aircraft); `CRS-145-2214` Stearman Aero (own certificate — appears as MR `certificate_number`); `CRS-145-0773` Mid-Continent Gear (validates component-release `certificate_number`); `NDT-118` Air Capital NDT; `SUP-0412` Wichita Spares. Work-order/order/report/release numbers are **never** reference rows.

**Local lookups needed by the workflows** (source-grounded closed vocabularies; keep ≤10 rows per table):
- `check_type`: C_CHECK, A_CHECK, LINE (work-package opening).
- `scope_codes`: LANDING_GEAR_OVERHAUL, NDT, AIRFRAME_STRUCTURE (validates the NDT request's subject and the work package's task set).
- `ndt_methods`: FLUORESCENT_PENETRANT, EDDY_CURRENT, MAGNETIC_PARTICLE (drives "one report per method"; note the PT example credential `NAS410-PT-L3-2214`).
- `work_status` — Form 8130‑3 **block 11 Status/Work** vocabulary: OVERHAULED, REPAIRED, INSPECTED_TESTED, MODIFIED (the form also allows "new" and "see block 12"; `new` is out of scope here because this station receives maintenance releases, not production conformities).
- `release_status`: RELEASED, VOID; `ndt_result`: ACCEPTED, REJECTED, INCONCLUSIVE, VOID.
- Authorized release signers roster (§145.161(a)(3)) — local only, never on a wire; supports the §43.9(a)(4) signature requirement whose identity the payload omits.
- Approved-data references used as exact strings on records (e.g. "Boeing CMM 32-21-11 Rev 42", "Boeing 737-800 AMM Rev 61").

## 7. Response Examples

**Limitation:** these are regulatory form semantics, not an API. No public OpenAPI/SDK or vendor response envelope exists for a Part 145 station's release or for Form 8130‑3; the JSON shapes are the supplied handoff contract and must be used as given (do not copy the illustrations as fixtures — only WO‑2026‑0142 v1 exists at opening). Local record/list/pagination/error JSON is left to Draft.

Verified **FAA Form 8130‑3 block** correspondence for the component release (documented block meanings; field names are contract-local):

| Form block | Meaning (source) | Contract field |
|---|---|---|
| 3 | Form tracking number | `form_tracking_number` (e.g. 8130-3-4471-26) |
| 8 / 10 | Part No. / Serial No. | `part_number` / `serial_number` |
| 11 | Status/Work — new, overhauled, repaired, inspected/tested, modified, or "see block 12" | `work_status` |
| 12 | Remarks | `approved_data_reference` context |
| 14a | Return-to-service certification (14 CFR 43.9) — expressly **not** installation certification | `release_status` RELEASED |
| 14b / 14d | Authorized signature / name | local audit detail (no wire key) |
| 14c | Certificate/approval reference number | `certificate_number` (CRS-145-0773) |
| 14e | Date — the date the original work was completed | `released_at` |

Sources: 14 CFR §43.9 and §43.7(c) (https://www.law.cornell.edu/cfr/text/14/43.9, https://www.law.cornell.edu/cfr/text/14/43.7); §145.211 (https://www.law.cornell.edu/cfr/text/14/145.211); §145.219 (https://www.law.cornell.edu/cfr/text/14/145.219); §145.161 (https://www.law.cornell.edu/cfr/text/14/145.161); FAA AC 43‑9D, issued 2025‑09‑22, canceling AC 43‑9C (https://www.faa.gov/regulations_policies/advisory_circulars/index.cfm/go/document.information/documentID/1044416); FAA Order 8130.21J, *Completion of FAA Form 8130‑3 under Part 21* (https://www.faa.gov/regulations_policies/orders_notices/index.cfm/go/document.information/documentID/1044438); Form 8130‑3 block 11 vocabulary and block 14e date rule (FAA 8130‑3 QA material, https://www.faa.gov/sites/faa.gov/files/other_visit/aviation_industry/designees_delegations/resources/8130-3QA.pdf); installer/installation-certification note printed on Form 8130‑3. Note: eCFR.gov blocked automated access, so CFR text was read from the Cornell LII mirror; AC 43‑9D and Order 8130.21J full text are PDFs that could not be opened, so their **detailed correction/void instructions for an erroneous issued form were not verified** — the VOID-withdraws-the-8130‑3 behavior is a supplied-contract rule (a defensible records practice), not a quoted FAA procedure. AC 43‑9D's stated audience is Parts 43/91, whereas this station's recordkeeping duty is §145.219; do not present the AC as the Part 145 recordkeeping rule.