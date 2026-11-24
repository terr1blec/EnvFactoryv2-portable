## 1. Direction

**PennsylvaniaMilkSanitation** is the Pennsylvania dairy-sanitation officer’s farm-shipping determination desk for the Pequea Creek milk shed. It fills the regulatory-authority gap in PequeaMilkShed: it turns Conestoga Creamery’s versioned intake reports into the CLEARED, WARNING, SUSPENDED or REINSTATED determination that Pequea Milk Cooperative gates new tenders on, without taking milk custody, testing samples or accepting loads.

## 2. Overview

The signed-in operator is a Pennsylvania Milk Sanitation dairy-sanitation officer working the 2026-27 Pennsylvania milk year. The operator imports Conestoga Creamery’s versioned intake reports, reviews the reported farm/load evidence, records a local review, and exports a versioned compliance determination to Pequea Milk Cooperative. A later creamery correction does not silently rewrite the determination: the officer must issue a corrected determination version, a withdrawal, or a new determination as the evidence and regulatory event require. The console also exposes a farm-level shipping-status projection so the officer can see the current determination, any future-effective determination, any active suspension and any visible warning.

The governing business basis is Pennsylvania’s Grade A milk sanitation framework in **7 Pa. Code ch. 59, Milk and Dairy Products**, which is the state-law implementation layer for the FDA **Grade “A” Pasteurized Milk Ordinance (PMO)**. The PMO is a model ordinance, not a federal API or directly operating federal permit system; Pennsylvania’s program is the legal authority. See [7 Pa. Code ch. 59](https://www.pacodeandbulletin.gov/Display/pacode?file=/secure/pacode/data/007/chapter59/chap59toc.html) and [FDA PMO](https://www.fda.gov/food/milk-guidance-documents-regulatory-information/milk-safety-grade-pasteurized-milk-ordinance-pmo). No public API, OpenAPI document, or vendor JSON contract for Pennsylvania milk-sanitation determinations was found or retrievable in this session; the determination wire is a simulator contract, not a vendor endpoint.

The console’s scope is deliberately narrow: intake-report review, farm-level shipping determinations, corrections, withdrawals and readback. It does not dispatch tankers, record farm pickup or plant delivery custody, accession or test samples, accept or reject milk at the plant, issue permits or licenses, conduct on-site farm inspections, set milk prices or make payments. The creamery owns plant acceptance and physical custody; the laboratory owns analytical evidence; the cooperative owns member and tender records; the hauler owns custody receipts. PA owns only the farm shipping determination and the review record behind it.

At the shared opening instant, **2026-07-20T13:00:00Z**, PA holds reference rows only. It has no intake report, review, draft or determination. `FARM-0142` is therefore `NO_DETERMINATION`, not `CLEARED`. The later `IR-2026-0719-01` and `CD-2026-0042` examples are future workflow illustrations and must not be seeded as opening records. Primary-source text retrieval became unavailable during this session; the citations identify the governing instruments, and PA-specific durations, hearing rights and form numbers are marked unknown rather than invented.

## 3. Entities

### ReceivedIntakeReportVersion

A verbatim, read-only copy of a Conestoga Creamery intake-report wire addressed to Pennsylvania Milk Sanitation. PA must not edit, normalize away or overwrite any received value. Each imported version is retained, including superseded and `VOID` versions. This is the only inbound evidence record in the console.

Wire fields, exact:

| Field | Type / constraint |
|---|---|
| `intake_report_id` | exact string; business ID |
| `version` | integer ≥ 1 |
| `creamery_id` | exact reference string; `PLANT-CON-01` in this network |
| `delivery_receipt_id` | exact string reference to hauler custody evidence |
| `delivery_receipt_version` | integer ≥ 1 |
| `farm_id` | exact reference string; `FARM-0142` in the opening catalog |
| `lab_result_id` | exact string reference to laboratory evidence |
| `lab_result_version` | integer ≥ 1 |
| `received_at` | `format: date-time`; plant intake instant |
| `received_pounds` | integer lb, non-negative |
| `accepted_pounds` | integer lb, non-negative, ≤ `received_pounds` |
| `temperature_f` | number, °F, one decimal |
| `acceptance_status` | `ACCEPTED` \| `HELD` \| `REJECTED` |
| `hold_reason` | `null` only when `ACCEPTED`; otherwise `ANTIBIOTIC_RESIDUE` \| `TEMPERATURE_EXCURSION` \| `SEAL_TAMPER` \| `OTHER` |
| `report_status` | `FINAL` \| `CORRECTED` \| `VOID` |

Local metadata, not part of the wire: `imported_at`, `predecessor_version`, `is_current`, `is_terminal`, `review_state`, `evidence_flags`. Local names are Draft’s choice.

Important evidence boundary: the intake report carries **references** to the delivery receipt and lab result, but not the lab values, seal ID, tank ID or hauler readings. PA cannot independently verify SCC, butterfat, protein, antibiotic-residue interpretation, seal integrity, tank identity or custody. It sees the creamery’s reported `acceptance_status`, `hold_reason`, `temperature_f`, pounds and the lab-result reference. PA’s determination is a regulatory decision on that evidence, not a laboratory result or a plant acceptance decision.

### ComplianceReview

A PA-local review of one exact intake-report version. It supplies the auditable bridge between imported evidence and a determination draft. It has no wire and is never sent to a peer.

Representative fields: `review_id`, `intake_report_id`, `intake_report_version`, `farm_id`, `reviewed_at` (`date-time`), `reviewer_id`, `findings`, `observed_temperature_f`, `observed_hold_reason`, `recommended_determination`, `reason_code`, `review_outcome` (local `NO_ACTION` or `DETERMINATION`), `superseded_by_review_id`.

A review binds the exact report version. A later review of the same report version may supersede an earlier local review; only the latest current review for a report version may ground a new draft or export. A review of a superseded report version cannot ground a new determination.

### DeterminationDraft

An unsent PA-local draft. It consumes no exported business ID and produces no wire. It can be edited or discarded freely before export.

Representative fields: `draft_id`, `review_id`, `farm_id`, `coop_id`, `creamery_id`, `related_intake_report_id`, `related_intake_report_version`, `determination`, `effective_at` (`date-time`), `expires_at` (`date-time` or null), `reason_code`, `draft_status`, `notes`.

The draft derives farm, creamery and report identity from the selected review; the officer does not get to overwrite those with an unrelated farm or report. A draft whose review or cited report version has become stale is blocked until updated to a current review and current report version, or discarded.

### ComplianceDeterminationVersion

A PA-owned, versioned determination exported to Pequea Milk Cooperative. Every version is retained, including corrected and terminal withdrawn versions. The wire payload is the supplied fixed contract; no wire fields may be added, removed or renamed.

Wire fields, exact:

| Field | Type / constraint |
|---|---|
| `determination_id` | exact string; business ID |
| `version` | integer ≥ 1 |
| `coop_id` | exact string; `COOP-PEQ-01` |
| `farm_id` | exact string; farm-level subject |
| `creamery_id` | exact string; must match the cited intake report |
| `related_intake_report_id` | exact string |
| `related_intake_report_version` | integer ≥ 1 |
| `regulator_id` | exact string; `REG-PA-01` |
| `determination` | `CLEARED` \| `WARNING` \| `SUSPENDED` \| `REINSTATED` |
| `effective_at` | `format: date-time` |
| `expires_at` | `format: date-time` or null |
| `reason_code` | `ROUTINE_REVIEW` \| `ANTIBIOTIC_RESIDUE` \| `TEMPERATURE_EXCURSION` \| `SEAL_TAMPER` \| `OTHER` |
| `determination_status` | `FINAL` \| `CORRECTED` \| `WITHDRAWN` |

Local metadata outside the wire: `exported_at`, `predecessor_version`, `is_current`, `is_terminal`, `delivery_state`, `source_draft_id`, `correction_note`, `withdrawal_note`. Local withdrawal or correction notes must not be inserted into the wire.

The determination is **farm-level**, even though it cites one load’s intake report. The cited report is evidence, not the scope of the decision. The intake report does not carry `bulk_tank_id` or `milk_class`, so the console cannot and must not create tank-specific or milk-class-specific shipping statuses.

### FarmShippingStatus

A derived read model, not a stored wire record. It projects the farm’s gate state from the retained determination versions as of a supplied `as_of` instant.

Representative fields: `farm_id`, `as_of`, `current_determination_id`, `current_determination_version`, `current_determination`, `current_effective_at`, `current_expires_at`, `active_suspension_id`, `active_suspension_version`, `active_suspension_expires_at`, `warning_visible`, `warning_ids`, `blocked`, `gate_state`, `lapsed_suspension_id`, `future_determination`, `evidence_flags`.

Local `gate_state` labels may be `NO_DETERMINATION`, `CLEARED`, `WARNING`, `SUSPENDED` or `LAPSED`; these are readback labels, not wire tokens. `current_determination` is the latest effective determination record by `(effective_at, version)`, while `active_suspension` is the separate gate state. They can differ when a later `WARNING` sits alongside an unexpired suspension.

### SharedReferenceRow

A read-only shared catalog row for institutions, farms, tanks, tankers and drivers. PA uses `COOP-PEQ-01`, `PLANT-CON-01`, `REG-PA-01` and `FARM-0142` directly; the other shared rows are display/reference data. PA does not own or mutate these rows, and no declared handoff updates them. Do not add an `eligible` or `cleared` flag to the farm reference; shipping status is derived only from determinations.

### RegulatoryStandard

A read-only guideline row used for officer review, not an automatic decision engine. Representative: `PA-GRADE-A-RAW-2026`, `max_temperature_f = 45.0`, `antibiotic_residue_allowed = false`, `somatic_cell_limit_cells_per_ml = 750000` (context only), `source = PMO § 7 / app. N; 7 Pa. Code ch. 59`. The PMO § 7 Grade A raw-milk standard is 45°F (7°C) or less and 750,000 somatic cells/mL; the PMO’s drug-residue appendix is app. N. PA’s exact adopted revision and any stricter state limit are unverified in this session. The intake report carries no SCC value, so SCC cannot be automatically checked from this console’s evidence.

## 4. Tools

No verified source endpoints or SDK operations exist. The following are the workflow capabilities Draft should expose, stated as business operations rather than vendor routes. Tool names, local signatures and response envelopes remain Draft’s choice within the fixed wire contract.

### Import and read intake reports

**`import_intake_report`** accepts exactly the 16 flat intake-report wire fields, with `payload_path: []`. It validates known references, enum tokens, integer/number types, `version ≥ 1`, non-negative pounds, `accepted_pounds ≤ received_pounds`, and `hold_reason` null exactly when `acceptance_status = ACCEPTED`. It stores every wire value verbatim and returns the stored version plus local currentness/terminal metadata.

Refusals and edge behavior:

- Exact duplicate of the same `intake_report_id` + `version`: native error, no write.
- Same ID and version with a different payload: conflicting duplicate, native error, no write; never overwrite.
- Lower or equal version than the highest held for that ID: stale, native error, no write.
- A version after a `VOID` version of the same ID: refused; `VOID` is terminal for that business ID.
- A higher version is accepted even if the immediately preceding version is not held; flag `predecessor_missing` rather than inventing the missing wire or backfilling it.
- `received_at` later than the console’s `current_time`: refused. The shared facts forbid inventing clock skew or a future-event tolerance; a plant intake event cannot be imported before it occurred.
- Unknown or inactive farm, creamery or other reference: refused.
- A report with `acceptance_status = HELD` or `REJECTED` is accepted and retained; plant acceptance is the creamery’s decision, not a PA import gate.

**`get_intake_report` / `list_intake_reports`** read by `intake_report_id`, `farm_id`, `version`, `report_status`, `current_only` and `include_history`. They must return every wire field, preserve equivalent-offset timestamps, and expose `predecessor_version`, `is_current`, `is_terminal` and evidence flags. A `VOID` report is readable history but is never reviewable.

### Record a compliance review

**`record_compliance_review`** binds a review to an exact `intake_report_id` + `intake_report_version`. It accepts findings, observed temperature/hold reason, a recommended determination, a reason code and a local no-action outcome.

Preconditions:

- The report is held by PA.
- It is the current non-`VOID` version of that report ID.
- Its `report_status` is `FINAL` or `CORRECTED`.
- `reviewed_at` is stamped at or after the report’s import and at or after the report’s `received_at` instant.
- The report is not stale because a newer `CORRECTED` or `VOID` version has arrived.

A `HELD` or `REJECTED` report is reviewable; the officer may review the creamery’s stated reason without treating it as PA’s own finding. A `VOID` or superseded report is refused. A no-action review creates no determination and sends no wire.

### Draft, update and discard a determination

**`save_determination_draft`** takes `review_id`, `determination`, `reason_code`, `effective_at` and optional `expires_at`. It derives `farm_id`, `coop_id`, `creamery_id`, `related_intake_report_id` and `related_intake_report_version` from the review. It refuses a draft whose review is stale, whose report is no longer current, or whose report is `VOID`.

Additional draft constraints:

- `effective_at` must not precede the cited report’s `received_at`.
- `expires_at` is null or strictly later than `effective_at`.
- `REINSTATED` requires an active `SUSPENDED` determination for the same farm at the draft’s `effective_at`; it cannot be a first determination or a release after the suspension has already lapsed. If there is no active suspension, use `CLEARED`.
- A new determination for the same farm and same cited report version is refused if a current non-withdrawn determination already cites that exact report version; the officer must correct the existing determination or use a different report version. This is a simulator anti-duplication rule, not a quoted PA rule.
- Changing `farm_id`, `creamery_id`, `coop_id` or `related_intake_report_id` in place is not allowed. Discard and recreate the draft. Changing to a newer version of the **same** report ID is allowed only with a current review of that newer version.
- `update_determination_draft` and `discard_determination_draft` operate only on unsent drafts. Discard leaves no wire and consumes no `determination_id`.

### Export a new determination

**`export_compliance_determination`** takes a ready `draft_id`, allocates a `determination_id` if one is not already reserved, and emits exactly one new determination version with `version = 1`, `regulator_id = REG-PA-01`, `determination_status = FINAL`, and the draft’s farm, cooperative, creamery and exact related-report identity.

Refusals:

- No draft, stale draft, stale review or non-current/`VOID` report.
- `effective_at` before the cited report’s `received_at`.
- Invalid expiry.
- `REINSTATED` without an active suspension at `effective_at`.
- A current determination already cites the same report version.
- Any attempt to add wire fields or alter fixed identity values.

Export is idempotent per draft: re-exporting an already exported version must not create a second version or duplicate wire. A retry sends the same stored version. Local `exported_at` and delivery state are audit metadata, not wire fields.

### Correct, withdraw and replace

**`prepare_determination_correction`** takes the current `determination_id` + base version, and creates `version = current_max + 1` with `determination_status = CORRECTED`, through the same handoff. It may change `determination`, `reason_code`, `expires_at`, and advance `related_intake_report_version` to a newer current version of the **same** `related_intake_report_id`, provided a current review supports the new evidence version.

It must preserve `effective_at` from the version being corrected. If `effective_at` itself was wrong, or the farm, creamery, cooperative or report ID was wrong, correction is refused; the officer withdraws the old ID and creates a new ID with the correct identity/time. This follows the shared rule that a wrong event time or identity retires the old version and requires a new business ID.

**`prepare_determination_withdrawal`** takes the current ID + base version and creates `version = current_max + 1` with `determination_status = WITHDRAWN`, through the same handoff. It is terminal for that business ID; no later version may be created. It preserves the business fields, including the `effective_at` of the determination being withdrawn, so the invalid determination is removed from the farm projection from that effective time. A local `withdrawal_note` explains the administrative reason but is not placed on the wire. An unsent draft is discarded, not withdrawn.

**`get_compliance_determination` / `list_compliance_determinations`** read by `determination_id`, `farm_id`, `version`, `current_only`, `status` and `include_history`, returning every wire field plus predecessor, terminal, currentness and evidence flags. **`get_farm_shipping_status`** evaluates the projection at a supplied `as_of` and shows the current determination, active suspension, visible warnings, future determination, lapse and blockers. **`list_reference_data`** exposes the shared rows and the regulatory guideline/closed vocabularies.

## 5. State & Rules

### Intake-report currentness and review eligibility

A `VOID` intake report is terminal. Its version is retained as audit history, but it cannot ground a review or determination, and no later version of that report ID may be imported. The current report is the highest version that is not `VOID`. A `FINAL` or `CORRECTED` report is reviewable only while it is current. When a newer `CORRECTED` version arrives, the prior version becomes stale even if its status was `FINAL`.

A creamery correction does not automatically rewrite PA’s determination. PA flags the determination’s cited report version as superseded. The officer must issue a corrected determination version citing the new current report version, or withdraw/replace the determination. Until PA exports a new version, the existing determination remains the cooperative’s current gate record. If the cited report becomes `VOID`, the determination is flagged for mandatory review; it is not silently voided, but the officer should withdraw it or replace it promptly with a determination based on current evidence. This preserves the shared rule that no peer silently updates another peer’s record.

### Determination version lifecycle

`determination_id` is the business ID. Version starts at 1. The first exported version is `FINAL`. A correction or withdrawal uses the same ID and increments version; the immediately prior version is the predecessor. The current version is the highest non-withdrawn version. A `WITHDRAWN` version is terminal for that ID; no later correction or withdrawal version may be created. A new determination event uses a new ID, not a new version of the old decision.

A future-effective determination is legitimate and visible, but it is not current or blocking until `effective_at`. A determination with `expires_at = null` has no scheduled expiry. A non-null `expires_at` must be later than `effective_at`.

### Farm shipping-status projection

Evaluate a farm at `as_of`:

1. Collect all non-`WITHDRAWN` determination versions for the farm.
2. Ignore versions whose `effective_at` is later than `as_of`.
3. Order the remaining versions by `(effective_at, version, exported_at, determination_id)` for deterministic same-instant handling. The wire does not define cross-ID precedence; the later local tie-breaks are implementation details, not regulatory meaning.
4. Apply them chronologically as a gate state machine:
   - `CLEARED`: state becomes `CLEARED`; any active suspension is cleared.
   - `WARNING`: warning is recorded and visible. If the state is not `SUSPENDED`, state becomes `WARNING`. If the state is `SUSPENDED`, the state remains `SUSPENDED`; a warning never releases an active suspension.
   - `SUSPENDED`: state becomes `SUSPENDED`; record the active suspension and its `expires_at`.
   - `REINSTATED`: valid only from an active `SUSPENDED` state; state becomes released (`REINSTATED`/`CLEARED` local label), and the suspension is cleared.
5. If the state is `SUSPENDED` and `as_of` is at or after its `expires_at`, the suspension has lapsed: state becomes `LAPSED`, and it is not a block. A prior suspension does not resurrect after lapse unless a new `SUSPENDED` determination is effective later.
6. A later `WARNING` after a lapse produces `WARNING`, not a block. A later `SUSPENDED` produces a new block.

`blocked = true` only for an active, unexpired `SUSPENDED` state. `WARNING` never blocks but must remain visible in the projection and in determination history. `CLEARED` and `REINSTATED` do not block. `NO_DETERMINATION` is not an affirmative clearance, but it also is not a suspension; under the supplied cooperative rule, only a current `SUSPENDED` determination blocks a new tender. Do not seed a false `CLEARED` record at opening just to make the gate pass.

The **current determination record** is the latest effective, non-withdrawn, unexpired determination by `(effective_at, version)`. It can be a `WARNING` while the **gate state** remains `SUSPENDED`. The readback must show both rather than forcing one to impersonate the other. This reconciles the supplied rules that a warning “does not block but must be visible” with the rule that a suspension releases only on a later `REINSTATED`/`CLEARED` determination or by lapse.

Withdrawal removes the withdrawn version from the projection. If the withdrawn determination was the only active suspension, the farm is no longer blocked because no valid suspension remains; this is correction of an invalid record, not a `REINSTATED`/`CLEARED` event. If a releasing `CLEARED` is later withdrawn, the projection is recomputed from the remaining non-withdrawn versions, and a prior unexpired suspension can become current again.

### Correction and replacement matrix

| Situation | Required path |
|---|---|
| Wrong measured value, temperature, reason code, expiry, or cited evidence version | Same `determination_id`, `version + 1`, `CORRECTED`; preserve `effective_at`; may advance to a newer current version of the same report ID with a current review. |
| Wrong farm, creamery, cooperative, related report **ID**, or `effective_at` | Withdraw the current ID (`version + 1`, `WITHDRAWN`) and create a new ID with the correct identity/time. Do not “correct” identity in place. |
| New regulatory event: warning after clearance, suspension after warning, reinstatement after suspension, clearance after suspension based on a later report | New `determination_id`, version 1. This is a later decision, not a correction of the earlier decision. |
| Existing decision was wrong on the evidence it cited; same farm/load and same effective time | Same ID correction, even if the determination token changes (for example `CLEARED` to `SUSPENDED`). |
| Unsent draft is wrong | Update it; if identity is wrong, discard and recreate. No wire, no business ID. |
| Mistaken imported report time/identity | PA cannot edit the creamery’s wire. The creamery must correct or replace its report under its own rules. PA withdraws or replaces any determination that relied on the bad report identity. |
| Withdrawal is desired | Same ID, `version + 1`, `WITHDRAWN`; terminal. Preserve the withdrawn determination’s `effective_at` (simulator design choice). |
| Correction after a terminal withdrawal | Refused. Create a new ID if a new determination is needed. |

A withdrawal note, correction note or review finding is local audit metadata and stays outside the fixed wire payload. The wire’s `reason_code` remains the business reason for the determination, not an administrative withdrawal code.

### Temporal and evidence constraints

- All wire timestamps are timezone-aware ISO 8601 instants; readback may normalize offset spelling only while preserving the instant.
- `received_at` is the plant intake instant. PA will not import a report whose `received_at` is later than the console’s `current_time`; no clock-skew tolerance is invented.
- A review cannot precede the report’s import or `received_at`.
- A determination’s `effective_at` cannot precede the cited report’s `received_at`. It may be future-effective; it may be retroactive to the report time if the officer chooses, but it cannot precede the evidence.
- `expires_at`, when present, must be strictly later than `effective_at`.
- A corrected determination preserves `effective_at`. If the effective time was wrong, withdrawal + new ID is required.
- A later upstream correction does not silently change a determination. PA’s readback flags the superseded/voided evidence, and a new PA version is required if PA’s determination is to rely on the changed evidence.
- Caller assertions cannot contradict the cited report: farm, creamery and report ID must match; `REINSTATED` cannot be asserted without an active suspension; a draft cannot cite a `VOID` or stale report; a withdrawal cannot be applied to an unsent draft.

### Authority and scope

PA’s determination is the cooperative’s sole regulatory gate. It is not a laboratory result, a plant acceptance decision, a permit, a license or a custody record. PA does not take milk custody, does not dispatch, does not sample or test, and does not accept or reject a load at the plant. The creamery’s `ACCEPTED`/`HELD`/`REJECTED` status remains the creamery’s custody decision; PA may review it but cannot alter it. The laboratory’s result remains analytical evidence; PA sees only its reference in the intake report, not its values.

The determination is farm-level. The intake report does not carry `bulk_tank_id` or `milk_class`, so PA cannot create tank-specific, load-specific or milk-class-specific statuses. Do not infer a Grade A versus manufacturing-grade scope from the shared tender’s `milk_class`; that field is not on the regulator’s inbound wire.

PA does not export determinations to the creamery or laboratory, and it does not notify the hauler. The cooperative’s tender gate is the declared enforcement handoff. PA also does not maintain permit applications, license renewals, hearing records or appeal records; the console records shipping-status determinations only.

### Unknowns and non-inventions

The exact Pennsylvania suspension durations, reinstatement testing requirements, warning-before-suspension escalation, hearing/appeal rights and official notice/form numbers were not verified. The console does not hard-code them: the officer chooses `SUSPENDED` versus `WARNING`, and `expires_at` encodes any duration the officer determines. The PMO Appendix N drug-residue framework is the recognized reference for producer warning/suspension/reinstatement actions, but its exact escalation is not restated as a PA rule here. PA’s adopted PMO revision at the 2026-27 milk year is also unverified.

## 6. Reference Data

### Shared reference rows

These are read-only shared rows. PA uses the cooperative, plant, regulator and farm rows directly; the others are display/reference data. They are not transaction records and do not imply a future load, sample or determination.

| `ref_id` | `ref_type` | Name | PA use |
|---|---|---|---|
| `COOP-PEQ-01` | cooperative | Pequea Milk Cooperative | Outbound determination recipient |
| `HAULER-LMT-01` | hauler | Lancaster Milk Transit | Shared display/reference only |
| `PLANT-CON-01` | plant/creamery | Conestoga Creamery | Intake-report producer and determination `creamery_id` |
| `LAB-KEY-01` | laboratory | Keystone Milk Laboratory | Shared display/reference only |
| `REG-PA-01` | regulator | Pennsylvania Milk Sanitation | Fixed outbound `regulator_id` |
| `FARM-0142` | farm | Pequea Valley Farm | Determination subject and intake-report farm |
| `TANK-0142` | bulk tank | Pequea Valley Farm bulk tank 2 | Shared display/reference only; not on the intake wire |
| `TRK-208` | tanker | Tanker 208 | Shared display/reference only |
| `DRV-114` | driver | Driver 114 | Shared display/reference only |

No declared handoff updates these rows. The cooperative owns member farm/tank references; PA must not invent a farm-update tool or a local eligibility classification to make a determination work. Absence of a `SUSPENDED` determination is not a static reference attribute.

### Determination and reason catalogs

| Token | Meaning | Gate effect |
|---|---|---|
| `CLEARED` | No shipping restriction / affirmative clearance | Does not block; can release a prior suspension when effective later |
| `WARNING` | Advisory compliance concern | Does not block; must remain visible |
| `SUSPENDED` | Farm shipping suspension | Blocks new tenders while active and unexpired |
| `REINSTATED` | Suspension lifted after an active suspension | Does not block; requires a prior active suspension |

| `reason_code` | Use |
|---|---|
| `ROUTINE_REVIEW` | Routine clearance/reinstatement review |
| `ANTIBIOTIC_RESIDUE` | Reported antibiotic-residue hold/rejection or related finding |
| `TEMPERATURE_EXCURSION` | Reported or reviewed temperature exceedance |
| `SEAL_TAMPER` | Reported seal-tamper hold/rejection |
| `OTHER` | Other documented compliance reason |

### Intake-report interpretation catalogs

| `acceptance_status` | Meaning for PA review |
|---|---|
| `ACCEPTED` | Creamery took the milk into its custody/acceptance; `hold_reason` must be null |
| `HELD` | Creamery is holding the milk; `hold_reason` required; cooperative retains commercial responsibility |
| `REJECTED` | Creamery rejected the load; `hold_reason` required |

| `hold_reason` | Meaning |
|---|---|
| `null` | No hold/rejection reason; only with `ACCEPTED` |
| `ANTIBIOTIC_RESIDUE` | Creamery reports a residue hold/rejection |
| `TEMPERATURE_EXCURSION` | Creamery reports a temperature hold/rejection |
| `SEAL_TAMPER` | Creamery reports a seal-integrity hold/rejection |
| `OTHER` | Other creamery-reported reason |

| `report_status` | Review consequence |
|---|---|
| `FINAL` | Reviewable only while current |
| `CORRECTED` | Reviewable only while current; prior version becomes stale |
| `VOID` | Terminal; never reviewable; no later version of that report ID |

### Determination status catalog

| `determination_status` | Meaning |
|---|---|
| `FINAL` | First exported version |
| `CORRECTED` | Later version correcting value/evidence of the same business ID |
| `WITHDRAWN` | Terminal withdrawal of the entire business ID; no later version |

### Regulatory guideline

| `standard_id` | Value | Use |
|---|---|---|
| `PA-GRADE-A-RAW-2026` | `max_temperature_f = 45.0`; `antibiotic_residue_allowed = false`; `somatic_cell_limit_cells_per_ml = 750000` (context only) | Officer review guideline from PMO § 7 / app. N and 7 Pa. Code ch. 59. Not an automatic decision rule; the intake report carries no SCC value and PA does not own the lab result. |

## 7. Response Examples

No verified source response shape exists: Pennsylvania Milk Sanitation does not publish an OpenAPI/Swagger contract or a vendor JSON response for these determinations, and primary-source retrieval was unavailable in this session. The fixed wire is the supplied shared contract; the `CD-2026-0042` v1 payload in the brief is a **later workflow example**, not an opening record and not a vendor API response. Likewise, `IR-2026-0719-01` v1 is a later creamery export, not an opening PA record.

Do not invent pagination, list-envelope or error JSON. Draft should define local readback shapes that retain every wire field plus local predecessor/currentness/terminal/evidence flags, using documented lookup arguments such as `intake_report_id`, `farm_id`, `version`, `determination_id`, `current_only` and `include_history`. Date-time readback may normalize offset spelling only while preserving the instant.

The one non-negotiable response behavior is import idempotency: an exact duplicate `intake_report_id` + `version` returns a native error with no write; a conflicting same-version payload also errors without overwrite. A successful import is a write, not a quiet no-op. All successful reads must preserve the exact wire values, including null `hold_reason` only for `ACCEPTED`, null `expires_at` only when no expiry is scheduled, and the exact related-report version cited by a determination.