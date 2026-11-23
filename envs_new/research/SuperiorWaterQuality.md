1. **Direction**

SuperiorWaterQuality — the municipal industrial-pretreatment compliance desk for Northshore Textile Services’ account ACCT-PRET-0142 during the 2026 NSL-2026 season. It fills the authority-side gap between NorthshoreLinen’s self-monitoring reports and a versioned, enforceable compliance determination.

2. **Overview**

The signed-in operator is the industrial pretreatment compliance officer for the municipal water-quality authority. The core workflow is: import NorthshoreLinen’s versioned pretreatment monitoring report for ACCT-PRET-0142, record a desk review of the reported sample and calculated exceedances against the account’s local limits, then issue, correct, or withdraw a versioned compliance determination exported back to NorthshoreLinen. The setting is Duluth, Minnesota; calendar dates and reporting periods use America/Chicago, wire timestamps use ISO 8601 UTC, and the programme runs 2026-06-01 through 2026-09-30. The federal framework is 40 C.F.R. Part 403 — periodic compliance reports under §403.12(e), local limits under §403.5(c), and POTW program procedures under §403.8(f)(2); the numeric limits, monthly frequency, `CONDITIONAL` outcome and sample-review record are simulator-local permit/design choices. No public vendor API or OpenAPI contract was located for a municipal pretreatment compliance-determination service, so this is a simulator adaptation, not a vendor API reproduction; the only fixed wire shapes are the shared handoff payloads. Out of scope: linen custody, laundry operations, transport, customer receipt, fees/payments, independent sampling or inspections, enforcement penalties and significant-noncompliance declarations. No material contract conflict was found; the illustrative report and determination are future-dated relative to opening and are not opening records.

3. **Entities**

### PretreatmentAccount (reference; authority-owned)

The authority’s permit record for the laundry’s indirect discharge. It is reference data, not a received wire record, and the operator does not create or edit accounts in this workflow.

- `account_id`: string, fixed `ACCT-PRET-0142`.
- `facility_name`: string, fixed `Northshore Textile Services`.
- `facility_type`: string, commercial laundry.
- `permit_number`: local permit identifier, e.g. `IPP-2026-0142`.
- `discharge_point_id`: local sampling point, e.g. `OUT-001`.
- `reporting_frequency`: enum, `MONTHLY` for this account.
- `significant_industrial_user`: boolean, true. The reported flow of 0.045 MGD is 45,000 gpd, above the 25,000 gpd process-wastewater threshold in the federal SIU definition (40 C.F.R. §403.3), and the authority’s reference record designates the account as an SIU.
- `status`: enum, `ACTIVE`.

Relationship: one account has many received reports and many determination chains. This account is not a linen customer site: do not use `SITE-HARB-01`, `SITE-LAKE-04` or `PLANT-NSL-01` as the pretreatment account key. The authority’s only shared reference key is `ACCT-PRET-0142`.

### PretreatmentReport (received from NorthshoreLinen)

The exact versioned wire record received through `import_pretreatment_report`. It is immutable. Prior versions remain retrievable; currentness is the highest `version` for the same `report_id`.

- `report_id`: string, producer-owned business ID, e.g. `PRET-NSL-2026-06`.
- `version`: integer, at least 1.
- `supersedes_version`: integer or null; null on a first version, otherwise the immediately previous version of the same `report_id`.
- `account_id`: string, must equal `ACCT-PRET-0142`.
- `facility_name`: string, must equal `Northshore Textile Services`.
- `reporting_period_start`, `reporting_period_end`: `YYYY-MM-DD`, America/Chicago calendar dates. For this account the period is a calendar month within the 2026 season.
- `sampled_at`: ISO 8601 UTC timestamp.
- `flow_mgd`: decimal million gallons per day; reported average daily flow; non-negative.
- `ph`: decimal standard units; 0–14.
- `bod5_mg_l`, `tss_mg_l`, `oil_grease_mg_l`: decimal mg/L; non-negative.
- `status`: enum, `SUBMITTED`; the report wire has no other report status.
- `submitted_at`: ISO 8601 UTC timestamp.

Local metadata outside the wire: `received_at`, `is_current`, `superseded_by_version`. These are not wire keys and must not be added to the shared payload.

The wire does not carry a signature, laboratory method, sample type, maximum daily flow, or narrative compliance statement. The federal periodic report includes a certification and a statement of whether standards are consistently met (40 C.F.R. §403.12(e)), but this contract compresses that into monitoring values plus the authority’s determination. Record method/QA notes in the local sample review; do not extend the wire.

A report is the producer’s assertion of a monitoring result. It is not, by itself, proof that the reported sampling event or discharge occurred.

### SampleReview (local; authority-owned)

The officer’s desk-review evidence for one exact report version. It is not exported.

- `review_id`: local business ID chosen by Draft.
- `report_id`, `report_version`: must reference an existing report version.
- `reviewed_at`: ISO 8601 UTC timestamp.
- `reviewer`: signed-in officer’s local identity.
- `sample_accepted`: boolean; whether the reported sample is usable as compliance evidence.
- `period_complete`: boolean; whether the report covers the full reported period.
- `exceedance_codes`: array of finding codes, calculated deterministically from the report values and the account’s limits.
- `flow_above_reference`: boolean; local note because the wire has no flow finding code.
- `notes`: free text for method, QA/QC, flow or other review notes.
- `voided`: boolean; a voided review cannot support a determination.

Relationship: many reviews may exist for one report version. The usable review is the latest non-voided review for the exact current report version. A review of a superseded report version is retained for audit but is stale as decision evidence.

### ComplianceDetermination (authority-owned; exported to NorthshoreLinen)

The exact versioned decision exported through `export_compliance_determination`. It is immutable. Currentness is the highest `version` for the same `determination_id`.

- `determination_id`: string, authority-owned business ID, e.g. `DET-SWQ-2026-0042`.
- `version`: integer, at least 1.
- `supersedes_version`: integer or null; null on a first version, otherwise the immediately previous version of the same `determination_id`.
- `report_id`: string, the cited report.
- `report_version`: integer, the exact report version evaluated.
- `account_id`: string, `ACCT-PRET-0142`.
- `facility_name`: string, `Northshore Textile Services`.
- `determination`: enum, `COMPLIANT`, `NONCOMPLIANT` or `CONDITIONAL`.
- `finding_codes`: array of the closed finding-code set; empty when there is no finding.
- `corrective_action_due_date`: `YYYY-MM-DD` or null; null unless corrective action is required.
- `status`: enum, `ISSUED` or `WITHDRAWN`.
- `issued_at`: ISO 8601 UTC timestamp.

Local metadata outside the wire: `exported_at`, `is_current`, `review_id` used as the audit basis, and a local withdrawal/correction reason. These must not be added to the payload.

A determination covers only the cited `report_id`/`report_version` and its reporting period. It is not a facility-wide compliance rating, not an SNC declaration, and not evidence that the sampling event occurred. A `WITHDRAWN` version retains the determination and finding codes of the version being withdrawn, sets `corrective_action_due_date` to null, and is no longer operative.

### Optional local determination draft

If Draft includes an unsent draft, it is local only and is not a `ComplianceDetermination`. Discarding it leaves no wire record. The opening state has no report, review, determination or draft.

4. **Tools**

The fixed shared operations are `import_pretreatment_report` and `export_compliance_determination`. Other names below are capability labels; Draft chooses final local names, signatures and response envelopes. No source endpoint, SDK operation or API version is asserted.

### `import_pretreatment_report` (fixed receive operation)

Accepts the exact shared report payload, with no additional wire keys.

Preconditions and validation:
- `account_id` must be `ACCT-PRET-0142`; `facility_name` must be `Northshore Textile Services`.
- `status` must be `SUBMITTED`.
- The reporting period must be a calendar month within 2026-06-01 through 2026-09-30; start must not be after end.
- `sampled_at`, converted to America/Chicago, must fall within the reporting period. `sampled_at` must not be after `submitted_at`.
- `submitted_at` must not be before the local start of the reporting period, and must not be after `current_time`.
- Numeric fields must be present and in range: `flow_mgd` ≥ 0; `ph` 0–14; concentrations ≥ 0.
- A first version must have `version = 1` and `supersedes_version = null`.
- A later version must have the same `report_id`, `account_id`, `facility_name` and reporting period as the prior version; `version` must equal the current version plus one; `supersedes_version` must equal the current version; `submitted_at` must be later than the prior version’s `submitted_at`.
- A later version is refused if a current `ISSUED` determination exists for that report/period. The shared policy permits report corrections only before a determination is issued.
- A second, different `report_id` for the same account and reporting period is refused; corrections use the same `report_id` and a new version.

Effects: writes an immutable report version and returns a local receipt containing at least the business ID, version, `received_at` and current flag. It does not create a review or determination.

Refusals: exact duplicate of an existing `report_id`/`version` with identical wire values must return a native duplicate-version error and write nothing. Same ID/version with different values is a conflicting duplicate and is refused. Version gaps, wrong predecessors, unknown accounts, facility-name mismatches, future `submitted_at`, out-of-season periods, invalid numeric ranges and second report chains for the same period are refused without a write.

A report submitted before the reporting period ends is accepted, not rejected. The reviewer should normally mark `period_complete = false`; an exceedance confirmed on an accepted sample can still support `NONCOMPLIANT`.

### `record_sample_review` (local)

Records a review for an existing report version and computes `exceedance_codes` from that version’s values and the reference limits. The calculation is deterministic; the officer does not manually invent a finding code. If the officer believes a value is wrong, they can mark the sample not accepted and issue `CONDITIONAL`, or wait for a corrected report version before any determination.

Preconditions: the report version exists; the review timestamp is `current_time` or earlier; the report version is not already the subject of a current `ISSUED` determination if the review is intended as the basis for a new decision. Reviews of superseded versions may be recorded for audit but are marked stale for decision purposes.

Effects: writes a local review with `sample_accepted`, `period_complete`, calculated findings, `flow_above_reference` and notes. No wire export.

### `void_sample_review` (local, optional)

Marks a review as void. Refuse if the review is cited by a current `ISSUED` determination; the officer must first withdraw or correct that determination. A voided review remains readable for audit but cannot support a determination.

### `preview_compliance_determination` (local, optional)

Read-only preview of the suggested outcome for a report version: calculated findings, whether a usable review exists, whether the report is current, and whether the proposed determination is consistent with the evidence. Useful before export; Draft may omit it if `record_sample_review` already returns the calculated findings.

### `export_compliance_determination` (fixed produce operation)

Creates and exports a new determination version, a corrected version, or a withdrawal version. The exact shared payload is the wire; local review IDs and reasons stay outside it.

Preconditions:
- The cited report exists and `report_version` is the current version.
- A usable, non-voided `SampleReview` exists for that exact report version; the review was recorded no later than `issued_at`.
- For a first version: `version = 1`, `supersedes_version = null`, `status = ISSUED`.
- For a correction: a current determination exists; new `version = old version + 1`; `supersedes_version = old version`; `status = ISSUED`; `determination_id`, `report_id`, `account_id` and `facility_name` remain the same. A correction may cite a newer current `report_version` of the same `report_id` only if that version has a usable review.
- For a withdrawal: a current `ISSUED` determination exists; new `version = old version + 1`; `supersedes_version = old version`; `status = WITHDRAWN`; the prior `determination` and `finding_codes` are retained; `corrective_action_due_date` becomes null; a local withdrawal reason is required.
- `issued_at` must be at or before `current_time`, at or after the report’s `submitted_at`, at or after the review’s `reviewed_at`, and later than the prior version’s `issued_at` for a correction or withdrawal.
- `determination`/`finding_codes` must be consistent with the decision rules in section 5. `COMPLIANT` and `CONDITIONAL` carry an empty finding array; `NONCOMPLIANT` carries at least one supported finding.
- `corrective_action_due_date` is required for `NONCOMPLIANT` and `CONDITIONAL`, must be null for `COMPLIANT` and `WITHDRAWN`, and must be later than the America/Chicago date of `issued_at`.

Effects: writes an immutable determination version, exports the exact wire payload, and updates the current determination. It does not alter the report or the review.

Refusals: missing report; non-current report version; no usable review; stale or voided review; unsupported finding code; finding not supported by the cited report values; missing or premature due date; future `issued_at`; duplicate determination version; correction of a non-current version; withdrawal of an already withdrawn version; account/facility mismatch; changing `report_id` or `account_id` in a correction. A wrong report identity is handled by withdrawing the old chain and issuing a new chain for the correct report, not by changing `report_id` in place.

If an existing determination version is re-exported, the exact original wire values must be reproduced and no new version created. Draft may expose that as a separate read-only re-export capability.

### Readback capabilities

- `get_pretreatment_report(report_id, version?)` — returns the exact received wire values plus local receipt metadata; version omitted means current.
- `list_pretreatment_reports(account_id?, report_id?, period?, current_only?)` — includes superseded versions when requested.
- `get_sample_review(review_id)` and `list_sample_reviews(report_id, report_version?, include_voided?)`.
- `get_compliance_determination(determination_id, version?)` — returns the exact exported wire values plus local export metadata; version omitted means current.
- `list_compliance_determinations(determination_id?, report_id?, status?, current_only?)` — includes withdrawn and superseded versions when requested.
- `get_account_reference(account_id)` / `list_reference_data` — account, permit, limits, finding codes and programme calendar.

All lookups use business IDs and versions, not internal database IDs. Local pagination and list envelopes are Draft’s choice; no source pagination contract exists.

5. **State & Rules**

### Jurisdiction, programme and time

1. **Jurisdiction/version.** The federal framework is 40 C.F.R. Part 403, current for the 2026 programme: periodic compliance reports for SIUs under §403.12(e), POTW-specific local limits under §403.5(c), and POTW pretreatment programme procedures under §403.8(f)(2). The local programme is NSL-2026; the account is `ACCT-PRET-0142` under local permit `IPP-2026-0142`; the season is 2026-06-01 through 2026-09-30. The numeric limits in section 6 are scenario reference data for this fictional authority, not federal numbers and not a claim about any real utility’s limits.
2. **Time handling.** Reporting-period boundaries and corrective-action due dates are America/Chicago calendar dates. `sampled_at`, `submitted_at` and `issued_at` are ISO 8601 UTC. Convert to America/Chicago only to test period membership, date ordering and due-date validity.
3. **Opening and future examples.** The shared opening instant is `2026-06-15T13:00:00Z`. The authority holds reference data only: no report, review or determination. The illustrative report’s `submitted_at` is `2026-06-15T16:00:00Z`, three hours after opening, and its determination’s `issued_at` is `2026-06-20T15:00:00Z`; neither is present at opening. Do not import a future-dated report or issue a future-dated determination; do not add clock-skew tolerance.

### Report lifecycle

4. **First version and corrections.** A new `report_id` starts at version 1 with `supersedes_version = null`. A correction uses the same `report_id`, account, facility and reporting period; increments the version by exactly one; sets `supersedes_version` to the current version; and has a later `submitted_at`. Prior versions are immutable and remain readable.
5. **Currentness.** A report is current by highest `version` for its `report_id`. A later version does not overwrite the prior values; it adds a version. A review of a superseded version is stale as decision evidence.
6. **Duplicates and identity.** An exact duplicate `report_id`/`version` with identical values is refused with a native error and no write. Same ID/version with different values is a conflict and is refused. A version gap or a predecessor other than the current version is refused. A report for a different account or facility name is refused. A second, different `report_id` for the same account and reporting period is refused.
7. **Correction window.** A report correction is accepted only before a current `ISSUED` determination exists for that report/period. Once a determination is issued, the report is frozen for this workflow. The shared facts do not state whether withdrawal reopens the correction window; the conservative default is no. Draft must either keep this default or explicitly document a reopened path.
8. **Mid-period reports.** A report submitted before `reporting_period_end` is accepted. The reviewer should mark `period_complete = false`; a confirmed exceedance on an accepted sample can still support `NONCOMPLIANT`. This preserves the supplied example, which submits the June period on June 15.
9. **Immutability.** No local operation edits or deletes a received report value. A known-wrong report is handled by not accepting the sample as evidence, withdrawing/correcting the determination, and—if still before determination—accepting the producer’s corrected version. The authority never rewrites the peer record.

### Review and evidence

10. **Deterministic findings.** The review calculates exceedances from the cited report values and the section 6 limits. A finding code may be used only when the corresponding value actually exceeds the limit. Exact equality with a maximum limit is not an exceedance; pH outside the inclusive range is.
11. **Usable review.** A determination must be backed by the latest non-voided review of the exact current report version. If a corrected report version arrives before determination, any review of the prior version becomes stale; the officer must review the new version before deciding.
12. **Sample acceptance.** If `sample_accepted = false`, the authority cannot issue `NONCOMPLIANT` on that sample. It may issue `CONDITIONAL` with a corrective-action due date, or wait for a corrected report. A `NONCOMPLIANT` determination therefore requires an accepted sample and at least one supported exceedance.
13. **Period completeness and flow.** If the period is incomplete but an accepted sample shows an exceedance, `NONCOMPLIANT` is allowed; the period deficiency is a review note, not an additional finding code. If there is no exceedance but the period is incomplete, the sample is not accepted, or `flow_above_reference` is true, the outcome is `CONDITIONAL` with an empty finding array and a due date. The wire has no flow finding code; do not invent one.

### Determination decision rules

14. **Calculation.** Using the account limits:
    - `ph < 5.0` or `ph > 10.0` → `PH_EXCEEDANCE`.
    - `bod5_mg_l > 250.0` → `BOD5_EXCEEDANCE`.
    - `tss_mg_l > 200.0` → `TSS_EXCEEDANCE`.
    - `oil_grease_mg_l > 10.0` → `OIL_GREASE_EXCEEDANCE`.
    Use the canonical order `OIL_GREASE_EXCEEDANCE`, `BOD5_EXCEEDANCE`, `TSS_EXCEEDANCE`, `PH_EXCEEDANCE` when multiple findings apply.
15. **Outcome taxonomy.** `COMPLIANT`: accepted sample, complete period, no exceedance and no material review deficiency; empty findings; null due date. `NONCOMPLIANT`: accepted sample and at least one exceedance; non-empty findings; due date required. `CONDITIONAL`: no confirmed exceedance, but a review deficiency or flow-above-reference issue requiring action; empty findings; due date required. This `CONDITIONAL` meaning is a simulator-local taxonomy; the federal regulations do not define that term.
16. **Subject scope.** The determination covers only the cited report version and period. It does not cover other reports, other periods, the facility’s overall compliance history, or SNC status. A `NONCOMPLIANT` determination is a report-level decision, not an SNC declaration under 40 C.F.R. §403.8(f)(2)(viii); SNC and enforcement are out of scope.
17. **Event scope.** `issued_at` is the decision time; `corrective_action_due_date` is the deadline for the facility’s action; neither is the sampling time. The determination evaluates the report’s asserted values and does not establish that the sampling event, flow or discharge occurred.

### Determination lifecycle

18. **First issuance.** Start at version 1, `supersedes_version = null`, `status = ISSUED`. The `determination_id` is authority-owned and unique for the report/period chain.
19. **Correction.** A correction is a new version of the same `determination_id`, with `version = current + 1`, `supersedes_version = current`, `status = ISSUED`, and a later `issued_at`. It may change the determination, findings, due date, or `report_version` within the same `report_id` if the cited report version is current and reviewed. It may not change `report_id`, `account_id` or `facility_name`. Prior versions remain readable.
20. **Withdrawal.** A withdrawal is a new version of the same chain with `status = WITHDRAWN`, `version = current + 1`, `supersedes_version = current`, the prior determination and findings retained for audit, and `corrective_action_due_date = null`. It requires a local reason. A withdrawn current version is no longer operative.
21. **Reissue after withdrawal.** A new `ISSUED` version may supersede a `WITHDRAWN` current version only after a fresh usable review of the cited report version recorded after the withdrawal. This is the recovery path for a mistaken withdrawal. A wrong report identity requires withdrawing the old chain and issuing a new chain for the correct report.
22. **One chain per report.** Use one `determination_id` per report/period; a different ID for the same report is not a correction and is refused. The wire has no cross-ID replacement link, so cross-report replacement must be documented locally as withdrawal plus a new chain.
23. **Immutability.** Determination versions are never edited or deleted. Correction and withdrawal add versions; readback preserves all prior versions.

### Currentness, readback and errors

24. **Currentness.** Current report = highest version for its `report_id`; current determination = highest version for its `determination_id`. A `WITHDRAWN` determination remains the current version of its chain but is not operative.
25. **Readback.** Every received report value and every exported determination value must be readable by business ID and version, including `supersedes_version`, `status`, decimals and timestamps. Local `received_at`, `review_id`, `exported_at`, `is_current` and reasons are additive metadata, not wire keys.
26. **Errors.** Exact duplicate import → native error, no write. Conflicting duplicate, version gap, illegal correction, unknown account, future timestamp, invalid values, missing review, unsupported finding, premature due date, and non-current correction/withdrawal → refusal with no write. No-operation reads and successful legal writes are not refusals.

### Correction coverage and unresolved details

27. **Mistaken inputs.** Wrong account/facility or wrong reporting period is refused at import; the authority does not edit the peer record. A wrong report version cited in a determination is refused if not current; if already exported, correct the determination to the current version with a fresh review. A wrong due date is corrected by a new determination version. `issued_at` is the actual time of the version and cannot be backdated; a correction has a later `issued_at`, and the local reason records the intended time. A wrong determination ID or report identity is handled by withdrawal plus a new chain, not by mutating the old chain.
28. **Unsent drafts.** If Draft includes a determination draft, it is local only. Discarding it leaves no wire record and no determination. The opening state has none.
29. **Known-wrong report.** The authority cannot delete or rewrite it. Before determination, the producer may replace it with a corrected version. After determination, the authority marks the sample not accepted, withdraws or corrects the determination, and documents the report defect; the report remains retrievable as received evidence.
30. **Unresolved for Draft.** Whether a report correction is allowed after a determination is withdrawn; whether a mid-period report can ever be `COMPLIANT` without a completeness exception; the exact corrective-action interval (the example’s 2026-07-15 is illustrative, not a source rule); whether the authority uses independent sampling; and whether a mid-season limit change needs a limit-version key outside the wire. These are not fixed by the shared contract and should be documented as local choices.

6. **Reference Data**

### Programme calendar

| Key | Value | Use |
|---|---|---|
| programme_id | NSL-2026 | Season label; not a wire key |
| time_zone | America/Chicago | Reporting periods, local dates, due dates |
| season_start | 2026-06-01 | Earliest reporting period |
| season_end | 2026-09-30 | Latest reporting period |

### Pretreatment account

| Field | Value | Use |
|---|---|---|
| account_id | ACCT-PRET-0142 | Report and determination account key |
| facility_name | Northshore Textile Services | Must match wire values |
| facility_type | Commercial laundry | Context |
| permit_number | IPP-2026-0142 | Local permit reference |
| discharge_point_id | OUT-001 | Local sampling point |
| reporting_frequency | MONTHLY | Local permit term; more frequent than the federal semiannual minimum |
| significant_industrial_user | true | Account designation; 0.045 MGD = 45,000 gpd |

### Local limits and finding codes

| Parameter | Limit | Unit | Basis | Finding code |
|---|---|---|---|---|
| pH | 5.0–10.0 | standard units | Range at sample | `PH_EXCEEDANCE` |
| BOD5 | 250.0 | mg/L | Monthly average | `BOD5_EXCEEDANCE` |
| TSS | 200.0 | mg/L | Monthly average | `TSS_EXCEEDANCE` |
| Oil and grease | 10.0 | mg/L | Monthly average | `OIL_GREASE_EXCEEDANCE` |
| Flow | 0.050 | MGD | Monthly average reference | None; no flow code in the wire |

These are scenario-specific local permit limits for `ACCT-PRET-0142`, not federal numbers. The 10.0 mg/L oil-and-grease limit is deliberately below the illustrative future reading of 12.4 mg/L so that the supplied `NONCOMPLIANT`/`OIL_GREASE_EXCEEDANCE` example is internally feasible; a conventional 100 mg/L FOG limit would make that example compliant and would require correcting the example’s finding.

### Representative values (illustrative, not opening records)

The future report `PRET-NSL-2026-06` v1 carries flow 0.045 MGD, pH 7.8, BOD5 210 mg/L, TSS 185 mg/L and oil and grease 12.4 mg/L, sampled `2026-06-10T14:20:00Z`, for period `2026-06-01`–`2026-06-30`, submitted `2026-06-15T16:00:00Z`. Under the limits above, only `OIL_GREASE_EXCEEDANCE` applies. It is not present at opening and cannot be imported before `16:00Z`. The future determination `DET-SWQ-2026-0042` v1 is `NONCOMPLIANT`, `OIL_GREASE_EXCEEDANCE`, due `2026-07-15`, issued `2026-06-20T15:00:00Z`; the report is mid-period, so `period_complete` should be false, but the confirmed exceedance still supports `NONCOMPLIANT`.

Do not seed Harborview, Lakeside, courier or linen-category rows in this member. The only shared reference record relevant here is the pretreatment account.

7. **Response Examples**

No verified vendor response shape exists. No public API/OpenAPI specification for a municipal pretreatment compliance-determination service was located, so no source endpoint, SDK model, pagination contract or error envelope is asserted. The only fixed wire shapes are the shared handoff payloads for `import_pretreatment_report` and `export_compliance_determination`; refer to those supplied examples rather than replacing them.

Local import receipts, report/review/determination readback records, list envelopes, pagination and error JSON are Draft’s choice. They must preserve every wire key and value exactly, keep local metadata such as `received_at`, `review_id`, `exported_at`, `is_current` and reasons outside the shared payload, and use business IDs plus versions as documented lookup arguments rather than internal database IDs.