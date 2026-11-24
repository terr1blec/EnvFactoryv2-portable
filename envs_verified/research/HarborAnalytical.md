## 1. Direction

**HarborAnalytical** — the asbestos analytical laboratory desk for the 2026 Hathaway Mill redevelopment. It fills the gap between Bayside Abatement's field work and the permit/approval chain: somebody must accession the mill's bulk materials and post-abatement air cassettes, produce defensible PLM/PCM results against Massachusetts thresholds, and issue versioned lab reports that the abatement contractor can rely on.

## 2. Overview

The signed-in operator is the laboratory manager/director of **Harbor Analytical Laboratories (LAB-0142)**, a Massachusetts-certified asbestos analytical service in the Fall River programme for project HMR-2026 at SITE-HMR-14. Two connected workflows:

1. **Bulk ACM determination** — receive Bayside Abatement's versioned BULK sample order (materials such as floor tile mastic and pipe insulation in the abatement scope), accession the submitted bulk samples, analyze by polarized light microscopy, and issue a versioned bulk lab report (FINAL / CORRECTED / VOID) stating material, asbestos percentage and POSITIVE/NEGATIVE against Massachusetts' 1% ACM definition.
2. **Post-abatement clearance air analysis** — receive the versioned AIR sample order, accession the submitted cassettes, analyze (phase-contrast microscopy by default in Massachusetts; transmission electron microscopy where specified), and issue a versioned clearance report (PASS / FAIL / VOID) against the 0.01 f/cc clearance criterion.

**Source status / API limitation.** No public vendor API, OpenAPI document or SDK exists for this workflow. Harbor Analytical's obligations are regulatory and documentary, not a REST contract: Massachusetts asbestos analytical services are certified and protocol-bound under 454 CMR 28.00 (Dept. of Labor Standards) [454 CMR 28.06](https://www.law.cornell.edu/regulations/massachusetts/454-CMR-28-06), and the abatement programme itself runs under MassDEP's 310 CMR 7.15 [310 CMR 7.15](https://www.law.cornell.edu/regulations/massachusetts/310-CMR-7-15). Report content below is therefore grounded in those rules plus EPA/600/R-93/116 and AHERA, with the wire payload fixed by the supplied ecosystem contract. **No verified response envelope exists to reproduce**; local record/list/error JSON is left to Draft.

**Scope/exclusions once:** the lab owns only its received order copies, accessions, bench/QC evidence and report versions. It does not own the project, site, work order, state notification/acknowledgement, permit decision, abatement completion or demolition inspection, and a lab PASS is not a reoccupancy or demolition authorization (Massachusetts requires a project-monitor visual inspection for that) [310 CMR 7.15(8)](https://www.law.cornell.edu/regulations/massachusetts/310-CMR-7-15). Nothing the lab writes updates a peer; every peer record enters only through the declared import tools.

## 3. Entities

### 3.1 Received sample order (peer-owned, held verbatim)
Business object produced by Bayside Abatement (`export_bulk_sample_order` / `export_clearance_sample_order`), received by the lab. Fixed fields come from the shared contract and are not redesigned here: `sample_order_id`, `version`, `supersedes_version`, `status` (OPEN | CANCELLED), `work_order_id`, `work_order_version`, `contractor_party_id`, `lab_id`, `sample_type` (BULK | AIR), `requested_at` (instant), `due_date` (calendar date, America/New_York), `site_id`, plus **`material_count` on BULK orders and `sample_count` on AIR orders** (integer ≥1). Each received version is retained with its exact values and ID; current = highest `version`. Duplicate import of the identical wire is a native error with no write.

Consequential reading of the counts (the contract does not spell it out, so this is a stated interpretation, not a vendor fact):
- BULK `material_count` = number of distinct materials the contractor is submitting for determination; the lab report wire carries exactly one `material`, so an order is fully reported when that many distinct bulk report IDs citing that order version exist.
- AIR `sample_count` = number of air cassettes in the submitted set. MassDEP's PCM clearance guidance describes a sample set as 5 samples inside and 5 outside the work area [MassDEP PCM Clearance FAQs](https://www.mass.gov/doc/pcm-clearance-faqs-2025/download); the wire's count is a cassette count and the lab must not infer, require or invent an inside/outside split.

### 3.2 Accession (lab-owned)
One physical sample/cassette becomes one accession. Required record content follows 454 CMR 28.06(10)(b): identity of the sender, **field identification number, laboratory identification number, date collected, location collected, method, analytical results**; for air samples also **sample start/end times, start/end flow rates and sample volume** [454 CMR 28.06](https://www.law.cornell.edu/regulations/massachusetts/454-CMR-28-06). Only the counts, material list intent and due date arrive on the wire — field IDs, collection dates, locations and air flow/volume data travel with the physical chain-of-custody, so the operator transcribes them at accession and must not fabricate them; a missing required element is recorded as an accession exception, not silently filled. An accession belongs to exactly one received order version and one lab sample number; accessioning is the point at which the lab takes custody of the sample (Harbor Analytical takes sample custody only, never site custody).

### 3.3 Analysis record (lab-owned bench/QC evidence)
Per accession: analyst, instrument, `analyzed_at` (instant), method string, and the measured evidence.
- **BULK**: material description, layers examined, asbestos types identified (chrysotile/amosite/crocidolite/anthophyllite/actinolite/tremolite), estimated percent per type, **total `percent_asbestos`** (number 0–100 inclusive), and whether the value came from visual estimation or point counting (EPA/600/R-93/116 permits both; 400- and 1000-point counts give ~0.25% resolution) [EPA/600/R-93/116](https://www.nist.gov/system/files/documents/nvlap/EPA-600-R-93-116.pdf).
- **AIR**: per-cassette fiber count, air volume, **`fibers_per_cc`** (number ≥0), field blank result, limit of detection; TEM analyses additionally carry structures/mm².

Analysis records are voidable locally (wrong cassette, QC failure, overloaded filter) without any wire leaving the lab; a voided analysis can no longer support an unexported report.

### 3.4 Lab report version (lab-owned, outbound)
One business object per reported result, identified by `report_id` plus integer `version`, with `supersedes_version` (null on v1). Two families, matching the shared contracts:

| | Bulk lab report | Clearance report |
|---|---|---|
| Fixed wire keys | `report_id, version, supersedes_version, status, sample_order_id, sample_order_version, sample_type, lab_id, material, result, percent_asbestos, fibers_per_cc, method, analyzed_at` | same keys |
| `status` | FINAL \| CORRECTED \| VOID (shared enum) | PASS \| FAIL \| VOID (shared enum) |
| `sample_type` | BULK | AIR |
| `result` | POSITIVE \| NEGATIVE | PASS \| FAIL |
| `material` | string (e.g. FLOOR_TILE_MASTIC) | null |
| `percent_asbestos` | 0–100 | null |
| `fibers_per_cc` | null | ≥0 |

Note the asymmetry: bulk corrections carry a `CORRECTED` status, while the clearance enum has no CORRECTED value, so **a corrected clearance report is expressed by version identity (`version` + `supersedes_version`) with status PASS or FAIL again**, and VOID is the terminal retirement. Every report version cites the exact `sample_order_id` + `sample_order_version` analyzed and is immutable once exported; all versions stay readable.

## 4. Tools

Names, signatures, defaults and envelopes are Draft's; the required capabilities and their preconditions/effects:

1. **Import bulk sample order** — accept a legal Bayside wire (`sample_type` BULK, `material_count` ≥1), freeze it verbatim, make it current by version identity. Refuse exact duplicates; refuse a wire that is not BULK on this path.
2. **Import clearance sample order** — same for AIR orders (`sample_count` ≥1). Refuse exact duplicates.
3. **Record sample accession** — requires a current OPEN order version and transcribed chain-of-custody identifiers; assigns lab sample numbers; captures the 454 CMR 28.06(10)(b) fields. Refuse if the order version is superseded/CANCELLED, if the number of accessions would exceed the order's `material_count`/`sample_count`, or if required custody fields are absent (record as an exception instead).
4. **Record bulk analysis** — requires an accession on the cited order version; stores material, asbestos types, percent, method and `analyzed_at`. Refuses `percent_asbestos` outside 0–100, null material, or an `analyzed_at` earlier than `requested_at`.
5. **Record air analysis** — requires a cassette accession; stores per-cassette `fibers_per_cc`, volume, blank/LOD and method. Refuses negative concentration or missing volume.
6. **Void accession / void analysis** — terminal local retirements (sample mix-up, insufficient material, QC failure, overloaded cassette). A voided evidence row cannot back an unexported report; already-exported versions are unaffected except through a correction/void report version.
7. **Prepare / update bulk lab report draft** — assembles one report version from the analyses of one material on one order version; recomputes `result` from `percent_asbestos` (operator cannot hand-set a contradictory result); enforces the null contract (material present, `fibers_per_cc` null).
8. **Prepare / update clearance report draft** — assembles the set-level result from the cassette analyses; computes PASS/FAIL from the measured concentrations; enforces `material`/`percent_asbestos` null and `fibers_per_cc` present.
9. **Discard draft** — unsent drafts disappear with no wire and no version consumed (a draft is never a version).
10. **Export bulk lab report** and **Export clearance report** — the produce tools for the two declared handoffs; validate order currentness/status, evidence completeness, version chain and null/enum contract; assign the next version number.
11. **Readback** — list/get received sample orders (all versions), accessions, analysis evidence, and report versions, retaining every wire value for the two declared lookup paths.

Refusals are ordinary validation errors, not silent no-ops. A successful import that changes nothing is still a receipt, not a refusal; an exact duplicate import is an error with no write.

## 5. State & Rules

**Versioning and currentness (shared contract).** Highest integer version is current; a correction is a new version of the same business ID naming `supersedes_version`; WITHDRAWN/VOID is a terminal version; a new object gets a new ID. The lab applies this identically to received orders and to its own report versions, ordering by version number only and imposing no other expectation on peer fields.

**Order lifecycle the lab observes.** OPEN is the only working status; CANCELLED is terminal. New accessions and new initial reports require the current OPEN version. A correction to an already-exported report remains possible after the order is cancelled (it restates work already performed) — a simulator choice, since the contract is silent.

**Bulk determination rule (Massachusetts).** ACM means material containing **1% or more** asbestos as determined by the protocols in EPA/600/R-93/116 [310 CMR 7.15(1)](https://www.law.cornell.edu/regulations/massachusetts/310-CMR-7-15); 454 CMR 28.02 phrases the same threshold as "more than 1%" [454 CMR 28.02](https://www.law.cornell.edu/regulations/massachusetts/454-CMR-28-02). The lab therefore reports **POSITIVE iff `percent_asbestos` ≥ 1.0**, NEGATIVE below 1.0; the reported percent is the total for the analyzed material (sum of identified asbestos types). Visual estimation is the method default; results below ~10% and non-friable organically bound materials (floor tile, mastic, roofing) are customarily confirmed by 400-point count or gravimetric reduction [EPA/600/R-93/116](https://www.nist.gov/system/files/documents/nvlap/EPA-600-R-93-116.pdf). `method` is an ordinary string, so it must name the protocol and technique actually used (e.g. "EPA/600/R-93/116 PLM visual estimate", "EPA/600/R-93/116 400-point count").

**Clearance rule (Massachusetts default, with AHERA alternative).** Massachusetts clearance is a 0.010 f/cc fiber standard for air monitoring [454 CMR 28.00 definitions](https://www.law.cornell.edu/regulations/massachusetts/454-CMR-28-00), analyzed by PCM per **NIOSH Method 7400** (Class C certification); a sample set comprises 5 samples inside and 5 outside the work area [MassDEP PCM Clearance FAQs](https://www.mass.gov/doc/pcm-clearance-faqs-2025/download). Under AHERA the parallel criteria are ≤0.01 f/cc for each of five samples by PCM, or an average ≤70 structures/mm² by TEM using the interim TEM methods of 40 CFR 763 Subpart E App. A [40 CFR 763.90(i)](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-R/part-763/subpart-E).
- **PASS** requires every analyzed inside cassette to be at or below the criterion; **FAIL** if any exceeds it.
- The wire carries one `fibers_per_cc` per report version. Simulation adaptation: that scalar is the **governing (highest) inside-cassette concentration**, with the per-cassette values held in local bench evidence; PASS iff that scalar ≤0.01 f/cc. For TEM analyses the regulatory criterion is the 70 s/mm² average, so a TEM report's `fibers_per_cc` is the lab-computed equivalent concentration — recorded as a modelling adaptation, not a vendor behavior.
- A FAIL cannot be converted into a PASS by editing: a failed set is recleaned and resampled by the contractor under a new order version. If a result is invalid for analytical reasons (blank contamination, overload, cassette damage, wrong cassette), the lab issues a **VOID** version rather than a result.

**Temporal rules.** `analyzed_at` must be at or after `requested_at` and after the accession was recorded; correction and void versions must be created after the version they supersede. `due_date` is a calendar date evaluated in America/New_York; a report exported after it is a genuine late report — record lateness, never re-date it, never refuse the analysis. The lab never processes a wire whose event time precedes the opening instant: at 2026-04-06T13:00:00+00:00 the lab holds **reference rows only** — no order, accession, evidence or report exists, and the sample orders/reports appearing in the shared wire examples are future events produced through these tools.

**Correction, withdrawal and stale evidence.** Report versions are immutable, so correction coverage is: FINAL → CORRECTED (new version citing the prior version) and FINAL/CORRECTED → VOID (terminal). A correction must name a prior version of the same `report_id` and keep the same `sample_order_id`/`sample_order_version`/`sample_type` — the identity of the analyzed item does not change, only its reported values; a different material, order version or sample type is a different report ID. VOID is never superseded and erases nothing. This mirrors the state rule that a false, inaccurate or misleading statement in a required report must be corrected rather than left standing [310 CMR 7.15(3)(h)](https://www.law.cornell.edu/regulations/massachusetts/310-CMR-7-15). Unsent drafts need no retirement wire: discarding a draft is the coverage for mistaken identity, wrong material, wrong order version or wrong time inputs before anything leaves the lab.

**Authority limits (must not be weakened).** The lab's PASS/FAIL is analytical evidence only. It does not authorize abatement outside the filed window, does not replace the project monitor's visual inspection, does not constitute abatement completion, and does not authorize demolition; those are other members' records. The lab cannot amend a peer's order, work order or notification, and a local correction never updates Bayside's records — only a new exported report version does.

**Records retention.** Analyses and reports are retained 30 years from project completion, with the sender identity, field and lab IDs, collection date/location, method and results available on request [454 CMR 28.06(10)](https://www.law.cornell.edu/regulations/massachusetts/454-CMR-28-06) — the readback surface must therefore include superseded and voided versions, not just current ones.

## 6. Reference Data

Prerequisite rows the lab needs before any workflow (max 10 per table; opening world contains these only).

**Parties/site (shared facts — identical in every member):** HMR-2026 (project), SITE-HMR-14 (14 Hathaway Street, Fall River, Bristol County, MA), OWN-0014 Hathaway Mills LLC, ABT-0007 Bayside Abatement Inc., LAB-0142 Harbor Analytical Laboratories, AHJ-FRB City of Fall River Building Department, MADEP-ASB MassDEP Asbestos Program. The lab needs only LAB-0142, ABT-0007, SITE-HMR-14 and HMR-2026 for its own workflows.

**Analytical certification classes** (454 CMR 28.06(2)) — used to check that the method offered matches the lab's certification:

| Class | Scope | Governing protocol |
|---|---|---|
| A | PLM, bulk, all facilities incl. AHERA schools | 40 CFR 763 App. A Subpart F, or EPA/600/R-93/116 |
| B | PLM, bulk, non-school facilities | same |
| C | PCM, air (incl. clearance air monitoring) | NIOSH 7400 |
| D | TEM, air and bulk | 40 CFR 763 Subpart E App. A |

Class A/B must hold NVLAP accreditation; Class C must hold AIHA PAT/AAR or IHLAP-PCM; Class D must hold NVLAP airborne fiber analysis accreditation [454 CMR 28.06(6)](https://www.law.cornell.edu/regulations/massachusetts/454-CMR-28-06), [NIST NVLAP Asbestos Fiber Analysis LAP](https://www.nist.gov/nvlap/asbestos-fiber-analysis-lap).

**Decision constants** — used when computing report results:

| Code | Value | Use |
|---|---|---|
| ACM_THRESHOLD | 1.0 % | POSITIVE/NEGATIVE boundary (310 CMR 7.15) |
| PCM_CLEARANCE | 0.01 f/cc | clearance PASS boundary, NIOSH 7400 |
| TEM_CLEARANCE | 70 structures/mm² (average) | AHERA alternative |
| PLM_POINT_COUNT_LOD | 0.25 % | 400-point count resolution |
| SAMPLE_SET | 5 inside + 5 outside | MassDEP PCM clearance guidance, informational |

**Bulk material pick-list** (local convenience vocabulary; `material` is a free string in the wire, so this is not a closed enum): FLOOR_TILE_MASTIC, PIPE_INSULATION, 9x9_VINYL_FLOOR_TILE, GYPSUM_JOINT_COMPOUND, SPRAY_FIREPROOFING, ROOFING_FELT. At minimum the first two mirror the abatement scope in the shared work order.

**Status vocabularies** come from the shared contract (order OPEN/CANCELLED; bulk report FINAL/CORRECTED/VOID; clearance report PASS/FAIL/VOID; sample_type BULK/AIR; result POSITIVE/NEGATIVE for bulk). Reference tables are static lookups; received orders are mutable peer-owned records that arrive only through the two import tools, and seeded examples are not an eligibility catalog — any legal order for LAB-0142 must be importable.

## 7. Response Examples

No verified source response shape exists: Massachusetts does not publish a REST/OpenAPI contract for asbestos laboratory reporting, and 454 CMR 28.06 specifies report *content* (sender, field ID, lab ID, collection date/location, method, results, air flow/volume/times) rather than JSON. Local record, list, pagination and error shapes are therefore left to Draft.

The authoritative wire shapes for the two outbound handoffs are the supplied shared examples — `export_bulk_lab_report` (report_id LAB-2026-0142 v1, FINAL, material FLOOR_TILE_MASTIC, POSITIVE, 12.5 %, method PLM, `fibers_per_cc` null) and `export_clearance_report` (report_id CLR-2026-0142 v1, PASS, material null, `percent_asbestos` null, fibers_per_cc 0.003, method TEM). They are the contract and are not copied or replaced here; they also do not exist at the opening instant, since no handoff has been sent or processed. Their production must satisfy the rules in §5 — in particular the bulk report's POSITIVE label is consistent with 12.5 % ≥ 1.0 %, and the clearance report's PASS is consistent with a governing concentration at or below 0.01 f/cc.