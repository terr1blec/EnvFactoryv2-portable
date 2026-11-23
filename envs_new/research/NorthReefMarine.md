# NorthReefMarine — Research Report

## 1. Direction

NorthReefMarine is the marine underwriting desk that converts a condition-and-valuation survey into a versioned renewal coverage confirmation for Sable Point Marina. It fills the coverage-authorization gap between KeelLineSurvey’s inspection evidence and the marina’s launch gate.

## 2. Overview

The operator is the underwriter at NorthReefMarine in Sable Point Harbor, Maine, during the 2026 spring commissioning. The desk holds the policy register, orders condition surveys from KeelLineSurvey, imports versioned survey reports, and exports versioned coverage confirmations to SablePointMarina with `BOUND`, `BOUND_WITH_REQUIREMENTS`, `DECLINED`, or `WITHDRAWN` status. The core renewal is **POL-2026-4412** for **VSL-0107 Aster / OWN-0231**, expiring **2026-05-31**, for which survey order **SO-2026-0003** was already issued on **2026-04-02** and remains unprocessed at the opening.

No public API, OpenAPI specification, SDK, or vendor response envelope for NorthReefMarine was found. ACORD forms are document standards, not APIs. The field semantics below are grounded in the ACORD 82 (2013/09) watercraft application guide and ACORD 75 (2016/03) binder guidance, the Maine Insurance Code’s definition of a policy, and published insurer/surveyor guidance. The shared wire contract controls all IDs, enums, units, versioning, and payload keys.

**Scope:** policy readback; survey-order drafting/export; survey-report import and revision history; coverage-confirmation drafting/export; withdrawal and reissue; local audit readback. **Exclusions:** claims, mid-term policy endorsements, policy declarations issuance, premium accounting/remittance, certificate issuance to third parties, survey performance, launch scheduling, haul-out or yard work, and direct edits to KeelLineSurvey or SablePointMarina records. The operator acts on counterparties as records; they are not callers with their own permissions.

**Source/brief boundaries:** ACORD 82 defines the effective date as the date policy terms commence and the expiration date as the date terms expire, and includes hull premium, date of last survey, and present value fields ([ACORD 82 field guide](https://www.formsboss.com/help/acord-82.html)). The brief requires integer cents in `_cents` fields, whereas ACORD 82 describes whole-dollar amount fields. The brief also fixes the revision/currentness model and status enums, which are not ACORD codes. ACORD 82 is a watercraft application; its guide notes that yacht policies use ACORD 210, which was not inspected here. Use ACORD 82 only for generic term, premium, and survey-date semantics, not as a claim about ACORD 210’s exact fields.

## 3. Entities

### 3.1 Policy

NorthReef’s own policy register record. A policy is the written contract of insurance, including its clauses, riders, and endorsements ([Maine Rev. Stat. tit. 24-A, §2402](https://legislature.maine.gov/statutes/24-A/title24-Asec2402.html)). It is held reference data, not created by a survey-order or coverage-confirmation wire.

| Field | Contract |
|---|---|
| `policy_id` | String, shared pattern `POL-YYYY-####`; business key. |
| `vessel_id` | Reference to the shared vessel register; must match the insured vessel. |
| `owner_id` | Reference to the shared owner register; must match the named insured. |
| `effective_date` | Calendar date in America/New_York; start of the policy term. |
| `expiration_date` | Calendar date in America/New_York; end of the policy term. |
| Coverage attributes | Hull value/limit, liability limit, deductible, navigation territory, lay-up, and current-term premium may exist locally, but the brief fixes none of these values. Do not infer a premium or coverage limit from the survey’s market value. |
| Local status | Draft chooses the status catalog; do not present it as an ACORD or Maine statutory enum. |

Opening policy: **POL-2026-4412** covers **VSL-0107 / OWN-0231** from **2025-06-01** through **2026-05-31** and is due for renewal. It is the only policy stated at opening. A coverage confirmation references this policy and authorizes its renewal; it does not create or amend the policy record. Whether the policy register’s term is advanced after renewal is a local design choice; the exported coverage confirmation is the authoritative renewal wire.

### 3.2 Vessel and owner references

Read-only shared register; NorthReef does not create vessels, owners, slips, or policies from a wire.

| Record | Values |
|---|---|
| VSL-0107 | **Aster**, 32.5 ft sloop, owner **OWN-0231**, home slip **B-14**; insured by POL-2026-4412. |
| VSL-0114 | **Gull**, 27 ft powerboat, owner **OWN-0288**, home slip **C-06**. Visible reference only; no NorthReef policy is stated for it at opening. Do not invent one or issue a coverage confirmation for it. |

A coverage confirmation whose `vessel_id` or `owner_id` does not match the named policy must be refused.

### 3.3 Survey order

NorthReef’s outbound request commissioning a survey from KeelLineSurvey. It is not a binder, certificate, or coverage authorization.

| Field | Type / constraint |
|---|---|
| `survey_order_id` | String business ID, shared pattern `SO-YYYY-####`. |
| `revision` | Integer starting at 1. |
| `previous_revision` | `null` for revision 1; otherwise the immediately prior revision of the same `survey_order_id`. |
| `policy_id` | Must identify a policy held by NorthReef. |
| `vessel_id` | Must match the policy’s insured vessel. |
| `owner_id` | Must match the policy’s named owner. |
| `survey_type` | Closed enum: `CONDITION_AND_VALUATION`, `PRE_PURCHASE`, `DAMAGE_CLAIM`. |
| `due_date` | Calendar date in America/New_York; target completion date, not a hard expiry. |
| `ordered_at` | ISO 8601 UTC timestamp ending in `Z`; the export/order time. |

Opening record: **SO-2026-0003**, revision **1**, `previous_revision: null`, **POL-2026-4412**, **VSL-0107**, **OWN-0231**, `survey_type: CONDITION_AND_VALUATION`, `due_date: 2026-05-01`, `ordered_at: 2026-04-02T15:00:00Z`. It was exported to KeelLineSurvey and is held identically by both sides; KeelLineSurvey has not processed it. NorthReef has no survey report under it at opening.

A survey order is a request, not evidence of coverage, condition, or completion. It does not authorize a launch.

### 3.4 Survey report

KeelLineSurvey’s versioned, immutable report received by NorthReef. It is the underwriting evidence that a coverage confirmation relies on.

| Field | Type / constraint |
|---|---|
| `survey_report_id` | String business ID, shared pattern `SR-YYYY-####`. |
| `revision` | Integer starting at 1. |
| `previous_revision` | `null` for revision 1; otherwise the immediately prior revision of the same `survey_report_id`. |
| `survey_order_id` | Must identify a survey order held by NorthReef. |
| `survey_order_revision` | Integer; must identify a revision of that survey order. |
| `policy_id` | Must match the survey order’s policy. |
| `vessel_id` | Must match the survey order’s vessel. |
| `survey_date` | Calendar date in America/New_York; the inspection date. |
| `overall_condition` | Closed enum: `EXCELLENT`, `GOOD`, `FAIR`, `POOR`. |
| `market_value_cents` | Integer count of US cents; nonnegative. Not a dollar amount. |
| `recommendation` | Closed enum: `BIND`, `BIND_WITH_REQUIREMENTS`, `DECLINE`. |
| `findings` | Array; may be empty. Each item has `finding_code` (opaque string), `severity` (`REQUIRED`, `RECOMMENDED`, `ADVISORY`), and `note` (string). |
| `surveyor_license` | Opaque string identifying the licensed surveyor. No external license lookup is available in this environment. |
| `finalized_at` | ISO 8601 UTC timestamp ending in `Z`; when the report was finalized. |

The payload does **not** carry `owner_id`; derive the owner from the survey order and policy. Do not add owner, length, or coverage fields to the wire. A report fulfils the named survey order at the named revision. The highest revision held is current, regardless of arrival order or timestamps. The report has no `WITHDRAWN` or `VOIDED` status in the supplied contract; revisions supersede, and earlier revisions remain as history.

### 3.5 Coverage confirmation

NorthReef’s outbound versioned record authorizing renewal of the named policy for a term. It is not a certificate of insurance and does not itself prove physical completion or launch readiness. ACORD 75 guidance distinguishes a binder—a temporary insurance contract issued only with binding authority—from a certificate, which communicates existing coverage but does not create it ([ACORD 75 guide](https://www.hedgespecialty.com/insurance-form-guides/acord-75-insurance-binder)). NorthReef’s coverage confirmation is a local underwriting authorization modeled on that evidence function, not an ACORD 75 form.

| Field | Type / constraint |
|---|---|
| `coverage_confirmation_id` | String business ID, shared pattern `CC-YYYY-####`; fixed across revisions. |
| `revision` | Integer starting at 1. |
| `previous_revision` | `null` for revision 1; otherwise the immediately prior revision of the same `coverage_confirmation_id`. |
| `policy_id` | Must identify a policy held by NorthReef. |
| `vessel_id` | Must match the policy’s insured vessel. |
| `owner_id` | Must match the policy’s named owner. |
| `status` | Closed enum: `BOUND`, `BOUND_WITH_REQUIREMENTS`, `DECLINED`, `WITHDRAWN`. |
| `effective_date` | Calendar date in America/New_York; start of the proposed renewal term. |
| `expiration_date` | Calendar date in America/New_York; end of the proposed renewal term. |
| `annual_premium_cents` | Integer count of US cents; annual premium for the term. Not a dollar amount. |
| `survey_report_id` | The survey report relied on. |
| `survey_report_revision` | The revision of that survey report relied on. |
| `issued_at` | ISO 8601 UTC timestamp ending in `Z`; time this revision was exported. |

The wire carries no findings, requirement text, hull limit, liability limit, deductible, navigation territory, or launch date. Those stay in local policy/audit records or in the survey report. The marina sees only the status and term, so the desk must not assume the marina can inspect the requirements behind `BOUND_WITH_REQUIREMENTS`.

At opening NorthReef has issued **no coverage confirmation** and holds no coverage-confirmation draft. The shared `CC-2026-0088` payload is a future illustrative record, not an opening event; create it only through the normal workflow after a survey report is imported at the proper time.

## 4. Tools

No source API endpoints exist to reproduce. The following are workflow capabilities, not a vendor endpoint catalogue; Draft chooses local names, signatures, response envelopes, and pagination.

- **Policy and reference readback.** Look up a policy by `policy_id`; show its vessel, owner, term, renewal-due state, survey orders, and coverage confirmations. Read-only. Refuse a policy/vessel/owner mismatch rather than creating a reference record.
- **Survey-order preparation and export.** Select a held policy and its matching vessel/owner; choose `survey_type` and a `due_date`; save a local draft; export through the shared `export_survey_order` capability. Export is the only action that creates a survey-order wire. A draft that is known to be wrong must be discarded before export. The opening SO-2026-0003 is already exported; do not create a duplicate original under the same business ID.
- **Survey-report import and readback.** Receive through the shared `import_survey_report` capability. Validate the order reference, order revision, policy, vessel, enums, types, and predecessor. Preserve every received revision and its exact wire values. Provide current-vs-history readback. Do not edit, delete, or “correct” a received report locally.
- **Coverage-confirmation preparation.** Choose the current survey report for the policy/vessel; record a status, renewal term, and annual premium; preview whether the evidence and references are sufficient; save or discard a local draft. A draft is not visible to the marina.
- **Coverage-confirmation export.** Export through the shared `export_coverage_confirmation` capability. Assign the next revision and `issued_at`, validate the evidence and term, and make the exported revision immutable. Refuse a second export of the same draft/revision.
- **Withdrawal and reissue.** Withdraw only the current confirmation revision by exporting the next revision with `status: WITHDRAWN`; then, if appropriate, prepare and export a corrected reissue at the next revision under the same business ID. Do not withdraw a superseded revision; do not make a withdrawn revision current again.
- **Audit readback.** List/get coverage confirmations by policy, vessel, or business ID; show every revision, the current revision, and the relied-on survey report. Preserve all wire values and do not mutate received survey reports.

## 5. State & Rules

### 5.1 Opening state and temporal boundary

At **2026-04-06T12:00:00Z** (08:00 EDT), NorthReef holds **POL-2026-4412** and **SO-2026-0003 revision 1**. It holds no survey report, no coverage confirmation, and no coverage-confirmation draft. The survey order is exported and unprocessed by KeelLineSurvey. The future **SR-2026-0012** and **CC-2026-0088** examples are not opening records; their event times are later, and they must not be seeded or processed early.

`due_date: 2026-05-01` is a future target at opening. `ordered_at: 2026-04-02T15:00:00Z` is in the past. No report exists yet, so no coverage confirmation can be exported under this desk’s evidence rule.

### 5.2 Survey-order lifecycle

- A survey order starts as a local draft, then becomes an exported wire. Export sets `ordered_at` to the actual export time and starts at revision 1 with `previous_revision: null`.
- `due_date` must be a valid America/New_York calendar date. A due date before the order date is incoherent and should be refused. A due date is a target, not a validity cutoff: a report arriving after the due date is accepted, but flagged as late.
- The order must match a held policy’s vessel and owner. It does not create a policy, vessel, owner, or coverage.
- An exported order is immutable in NorthReef. A wrong unsent draft is discarded. If an exported order is wrong, the shared contract provides no `WITHDRAWN`/`VOIDED` status for survey orders; a correction would require a new order or a locally defined revision, which is unresolved and should not be invented as if it were a source API. In the core flow, avoid sending a known-wrong order.
- SO-2026-0003 remains the sole survey order at opening. Do not create a duplicate original under the same ID.

### 5.3 Survey-report receipt and currentness

- Import must validate the full wire: required keys, types, enums, `previous_revision` rule, and the referenced `survey_order_id` / `survey_order_revision`.
- A report whose `policy_id` or `vessel_id` does not match the survey order is not valid evidence and must be refused. Do not store it as a valid report and do not “fix” it locally.
- `survey_date` should not precede the order’s local order date. `finalized_at` should not precede `survey_date` in America/New_York, and neither `finalized_at` nor the import may be after the desk’s current time. These are simulation consistency rules, not ACORD rules.
- Revision 1 has `previous_revision: null`; revision N has `previous_revision: N-1`. The predecessor must name a revision of the same report, never another object.
- Revisions may arrive out of order. A revision 3 may arrive before revision 2; accept it and make revision 3 current. Do not require the predecessor to be present at import time. Later arrival of revision 2 must not displace revision 3.
- **Currentness is by highest revision held, not by `finalized_at`, `issued_at`, or arrival order.** Do not invent clock-skew tolerance or a future-event tolerance.
- An exact duplicate import returns a native error and writes nothing. A same-revision import with different content is a conflicting duplicate: reject it; only a later revision may change content.
- Received reports are immutable. There is no local void. A later revision supersedes; the prior revision remains visible as history.
- Importing a newer report does **not** automatically mutate an existing coverage confirmation. It creates a review obligation.

### 5.4 Coverage decision and eligibility

- A coverage confirmation must reference a held policy that matches the vessel and owner, and a current survey report that fulfils a held survey order for that policy/vessel.
- The fixed payload requires `survey_report_id` and `survey_report_revision`, so this desk does not export a coverage confirmation without a current survey report. Real binders can sometimes be issued pending survey, but that is not representable in the supplied wire; treat this as a simulator adaptation.
- The report’s recommendation informs, but does not mechanically dictate, the underwriting decision. For a coherent desk policy:
  - `BOUND` is appropriate for an acceptable risk with no outstanding requirements.
  - `BOUND_WITH_REQUIREMENTS` is appropriate when the report recommends `BIND_WITH_REQUIREMENTS` or at least one `REQUIRED` finding remains. The requirement details stay in local audit notes; the wire carries only the status and relied-on report.
  - `DECLINED` is appropriate when the report recommends `DECLINE` or the risk is outside the desk’s appetite.
  - A `BOUND`/`BOUND_WITH_REQUIREMENTS` export against a current `DECLINE` recommendation should be refused. A `DECLINED` export against a `BIND` recommendation may be allowed as underwriting discretion, but must be justified in local audit notes.
  These mappings are a proposed simulator policy, not an ACORD or Maine statutory rule.
- `effective_date` and `expiration_date` must be valid America/New_York dates with `expiration_date` after `effective_date`. They may be future. For the seeded renewal, a term beginning **2026-06-01** and ending **2027-05-31** is natural, but the dates are underwriting inputs, not automatically derived from the old policy. The marina’s gate treats the boundary dates inclusively: effective on or before the launch date, expiration on or after it.
- NorthReef does not receive a launch date and cannot certify a launch. A current `BOUND` or `BOUND_WITH_REQUIREMENTS` confirmation with a term covering the launch date is the coverage half of the marina’s two-evidence gate; the marina still needs a current `READY` launch-readiness report.
- `annual_premium_cents` is an explicit underwriting input, not a formula from `market_value_cents`. ACORD 82 has a hull premium field ([ACORD 82 field guide](https://www.formsboss.com/help/acord-82.html)), but no public rate table or appetite manual supports deriving this premium. Do not invent one. If a draft omits the premium, refuse export. Whether `DECLINED` or `WITHDRAWN` revisions carry `0` or the last quoted premium is unresolved; keep the value an integer count of cents and preserve the prior value on a withdrawal where possible.
- Exporting a confirmation does not amend the policy record, issue a policy declarations page, or create a certificate. Those are outside this desk.

### 5.5 Corrections, withdrawal, and reissue

- A known-wrong draft is fixed or discarded before export. Never send a known-wrong original first.
- An exported coverage confirmation is immutable. To correct it, export a withdrawal revision under the same business ID with `status: WITHDRAWN`, then export a corrected reissue at the next revision. `WITHDRAWN` is terminal for that revision, not for the business ID; a later reissue can become current.
- Only the current revision may be withdrawn. A superseded revision cannot be withdrawn; it is already replaced. A withdrawal revision must name the current revision in `previous_revision`.
- The withdrawal should preserve the business identity, policy, vessel, owner, term, premium, and relied-on survey reference of the revision it retracts where possible. If the defect is a mistyped date, vessel, or survey scope, the corrected reissue under the same business ID may correct that content through the withdrawal-plus-reissue path; normal revisions must not silently change the fixed references.
- If the business ID itself was used for the wrong policy/object, withdraw that confirmation and open a new business ID for the correct object. Do not recycle a business ID across unrelated policies.
- A later survey report that changes the recommendation, a `REQUIRED` finding, or the market value makes the existing confirmation’s evidence stale. Under this desk’s policy, the confirmation must be reviewed; if the change is material, withdraw it and reissue a corrected confirmation. If the change is immaterial, the existing confirmation may remain, but the stale-evidence review should be recorded locally.
- Do not automatically withdraw or rewrite a confirmation merely because a newer survey report arrived. NorthReef is the author of its own confirmation; the correction must be an explicit exported revision.

### 5.6 Terminal and recovery paths

- `DECLINED` is a final underwriting outcome for that confirmation unless it is withdrawn and replaced. It does not authorize coverage.
- `WITHDRAWN` is terminal for that revision and does not authorize coverage. A later reissue can become current; the withdrawn revision never becomes current again.
- A replaced revision never becomes current again, regardless of timestamps.
- Policy expiration is a date boundary, not a coverage-confirmation status. An expired policy can still be the subject of a renewal confirmation, but the confirmation’s term and status determine whether the marina has coverage for a launch date.
- A survey report has no terminal withdrawal status in the supplied wire. A corrected report is a later revision; a mismatched report is refused rather than stored as valid evidence. If the survey scope/date itself was wrong, the desk should require a corrected report revision; the exact terminal-withdrawal representation for survey reports is unresolved.

### 5.7 Time, units, and identity

- Every wire timestamp is ISO 8601 UTC ending in `Z`. Every calendar date is evaluated in **America/New_York**.
- Money values are integer counts of US cents in fields ending `_cents`; no decimals. Lengths are decimal feet; quantities are integer `ea`. The relevant NorthReef payloads use money cents; they do not carry lengths or quantities.
- `issued_at`, `ordered_at`, and `finalized_at` are actual event times, not future placeholders. `due_date`, `effective_date`, and `expiration_date` may be future attributes. `survey_date` is an actual inspection date and must be consistent with `finalized_at`.
- Currentness is by revision number, not by arrival time or timestamp. Do not invent clock skew or early-processing tolerance.
- IDs are fixed business keys. `previous_revision` names the prior revision of the same business object only. A caller assertion that contradicts a held policy, survey order, survey report, or prior revision must be refused.

### 5.8 Sourced rules vs. simulator choices vs. unknowns

**Sourced:** a policy is a written insurance contract ([Maine §2402](https://legislature.maine.gov/statutes/24-A/title24-Asec2402.html)); effective/expiration dates, hull premium, date of last survey, and present value are recognized watercraft-application fields ([ACORD 82 field guide](https://www.formsboss.com/help/acord-82.html)); a binder is a temporary insurance contract requiring binding authority, and a certificate does not create coverage ([ACORD 75 guide](https://www.hedgespecialty.com/insurance-form-guides/acord-75-insurance-binder)); insurers may require a survey for used, older, larger, or higher-value boats, and the survey documents condition, seaworthiness, and value ([Progressive](https://www.progressive.com/answers/boat-survey-for-insurance/)); marine surveys commonly cover hull, fittings, equipment, electronics, safety, galley, engines, electrical, and firefighting systems and report replacement/insurable/market value ([IRMI](https://www.irmi.com/term/insurance-definitions/marine-survey)).

**Shared brief:** all IDs, policy/vessel/owner values, enums, revision/currentness rules, wire keys, cents units, time zone, and the marina’s coverage gate.

**Simulator/local:** exact status-to-recommendation consistency policy; requiring a current survey report before export; premium as an explicit input rather than a rate calculation; late-report flagging; stale-evidence review; local audit notes; local status catalogs and list/error envelopes.

**Unknown / unresolved:** public API response shapes (none found); exact yacht-specific ACORD 210 fields; premium values for `DECLINED`/`WITHDRAWN`; post-export survey-order correction; terminal withdrawal representation for survey reports; whether a coverage confirmation could ever be bound pending survey outside this wire.

## 6. Reference Data

### 6.1 Policy and vessel prerequisites

| Record | Values | Workflow use |
|---|---|---|
| POL-2026-4412 | Vessel VSL-0107; owner OWN-0231; term 2025-06-01 through 2026-05-31; due for renewal | The only policy stated at opening. Every survey order and coverage confirmation for Aster must match it. |
| VSL-0107 | Aster; 32.5 ft sloop; OWN-0231; slip B-14 | Insured vessel for the opening renewal. |
| VSL-0114 | Gull; 27 ft powerboat; OWN-0288; slip C-06 | Shared vessel reference; no NorthReef policy stated at opening. Do not create a policy or coverage confirmation for it. |

### 6.2 Closed enums

| Field | Values | Notes |
|---|---|---|
| `survey_type` | `CONDITION_AND_VALUATION`, `PRE_PURCHASE`, `DAMAGE_CLAIM` | Exact uppercase wire values. |
| `overall_condition` | `EXCELLENT`, `GOOD`, `FAIR`, `POOR` | Exact uppercase wire values. |
| finding `severity` | `REQUIRED`, `RECOMMENDED`, `ADVISORY` | Exact uppercase wire values. |
| `recommendation` | `BIND`, `BIND_WITH_REQUIREMENTS`, `DECLINE` | Surveyor’s recommendation; not an insurer coverage status. |
| coverage `status` | `BOUND`, `BOUND_WITH_REQUIREMENTS`, `DECLINED`, `WITHDRAWN` | NorthReef’s own status. `WITHDRAWN` is terminal for the revision, not the business ID. |

### 6.3 Units and formats

| Concept | Format |
|---|---|
| Money | Integer US cents in `*_cents`; no decimal point. |
| Length | Decimal feet in `vessel_length_ft`; vessel register only, not a NorthReef wire field. |
| Quantity | Integer with unit `ea`; not used in the core NorthReef payloads. |
| Timestamps | ISO 8601 UTC ending in `Z`. |
| Calendar dates | America/New_York. |
| Revision | Integer `>= 1`; `previous_revision` is `null` for revision 1, otherwise the immediately prior integer revision of the same business ID. |

No premium-rate table, coverage-limit table, or approved-surveyor panel is established by the sources or the brief. `surveyor_license` is an opaque string on the report; do not invent a license-validity catalog merely to make the workflow work.

## 7. Response Examples

No verified public API response envelope exists for NorthReefMarine. ACORD 82 and ACORD 75 are form/document standards, not API schemas. This report therefore does not present a source JSON response, pagination shape, or error body.

Use the supplied shared wire payloads exactly:

- Opening **SO-2026-0003 revision 1** is already held and must retain every supplied value.
- Future **SR-2026-0012 revision 1** and **CC-2026-0088 revision 1** are illustrative later events, not opening records. They establish payload keys and business meanings only; create them only through the normal import/export workflow at the proper time.
- Do not copy or replace the shared payload keys, enums, ID shapes, or `previous_revision` semantics with local aliases.

Local policy/list/detail/error JSON, pagination, and audit metadata are left to Draft. Readback must preserve all received wire values, every revision, and a clear current-vs-history distinction.