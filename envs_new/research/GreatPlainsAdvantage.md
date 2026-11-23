**Evidence status (must be honored by Draft):** the research tools hit their daily quota on the first call, so no primary-source page was opened in this session. Facts below are labeled **[established]** where they are long-standing, widely published US payer/DMEPOS rules (CMS regulations, HCPCS, ANSI X12), **[brief]** where they come from the supplied shared contract/facts, and **[unverified]** where a specific identifier or figure could not be re-checked. Do not present **[unverified]** items as vendor-confirmed, and do not add a vendor API envelope: Great Plains Advantage is a fictional plan with no public API; the only wire contract is the shared one.

---

## 1. Direction

**GreatPlainsAdvantage** — the utilization-review nurse's console at the network payer (GPA-2026), the sole member that decides medical necessity and issues versioned prior-authorization decisions for BHDME-2026 DME orders. It fills the payer-decision gap between Prairie DME Supply's submitted auth request and the supplier's release-to-delivery gate.

## 2. Overview

The operator is the utilization-review nurse at Great Plains Advantage, a commercial health plan serving Rapid City and the Black Hills, South Dakota, during the 2026-27 respiratory season (2026-09-01 → 2027-03-31, America/Denver for calendar dates, ISO 8601 UTC for timestamps, USD). The console imports supplier prior-authorization requests verbatim, resolves the request's network `patient_reference` to a plan member, applies the plan's equipment benefit rules and eligibility dates, records a review, and exports versioned APPROVED / PARTIAL / DENIED decisions — with AMENDED and WITHDRAWN versions — back to Prairie DME Supply. No peer is updated silently and this member never orders, stocks, ships, delivers or sets up equipment.

The payer's real-world grounding is the DMEPOS prior-authorization institution: payers review specified HCPCS items for medical necessity and issue certification outcomes ("certified in total / certified partial / not certified") under turnaround deadlines [established: CMS DMEPOS prior authorization program, https://www.cms.gov/medicare/coverage/prior-authorization/durable-medical-equipment-dmepos; ANSI ASC X12N 278 Health Care Services Review]. Two limitations shape the scope:

- **No urgency field:** the fixed auth-request payload carries no expedited/urgent indicator, so only a standard review track exists.
- **No clinical-document channel:** the request carries a free-text `medical_necessity_summary`, not structured clinical evidence, and no other handoff delivers records to this member. Review therefore rests on the request's own attributes, the plan's own member/benefit/utilization data, and the reviewer's reading of that summary. Draft must not invent a document-upload or records-request tool.

**Out of scope:** order creation/correction (hospital), stock, serial assignment, purchase orders, shipments, deliveries, setup visits and reports, claims adjudication, payment, and any billing/fee-schedule calculation.

## 3. Entities

**Reference/lookup (plan-owned, mutable by the operator where noted)**

- **Plan** — the payer's product record. Fields: `payer_id` (fixed `GPA-2026`), plan code, plan name, product type, `network_id` (`BHDME-2026`), review turnaround policy in calendar days, max authorization period days. Seeded (1-2 rows); not editable in the core workflow.
- **EquipmentBenefit** — the plan's HCPCS-level benefit configuration: `equipment_code` (fixed closed codes), description, `covered` (bool), `prior_auth_required` (bool), `quantity_limit_per_period` (integer each), `max_authorization_days` (integer, 90 for PAP devices), unit basis (rental/purchase). This is the source attribute set the reviewer checks; the brief's equipment labels are authoritative for the seeded codes (E0470 Bi-level PAP, E1390 Oxygen concentrator, E0601 CPAP, E0302 Bariatric hospital bed) — the CMS HCPCS long descriptors for E0470/E1390/E0601 are [established], while the exact Level II wording for E0302 was not verified in this session [unverified], so prefer the brief's label.
- **DecisionReasonCode** — closed local catalog of primary reason codes: `reason_code`, `label`, `applies_to` (APPROVED/PARTIAL/DENIED/any), `description`. The wire carries exactly one code per decision version, so each decision names its single primary reason.
- **Reviewer** (optional) — nurse roster for assignment/attribution: reviewer ID, name, credential (RN), review scope. Attribution is local; the wire has no reviewer field.

**Member-side (plan-owned, local)**

- **PlanMember** — the plan's eligibility record. Fields: plan-local `member_id`, `patient_reference` (the network PT-… value this member is matched to), member name, date of birth, `plan_code`, `coverage_effective_date`, `coverage_termination_date` (nullable), eligibility status. The wire carries no member ID, so this match is how the payer knows who is being asked about — a legitimate local record, not a peer obligation. Eligibility (a benefit determination) is distinct from medical necessity (a review determination).
- **MemberUtilizationHistory** (optional but recommended) — plan claims/rental history usable as review evidence: `member_id`, `equipment_code`, service period, rental vs purchase, documented adherence/usage summary, source (plan claims). Real payers hold this and a PAP "CPAP failure" review depends on it; it is local evidence, never a peer wire.

**Received (verbatim peer records)**

- **ReceivedPriorAuthRequest** — one immutable record per received `auth_request_id` + `auth_request_version`, holding exactly the shared Prairie DME Supply → Great Plains Advantage contract keys and values (network_id, auth_request_id, auth_request_version, auth_request_status, order_id, order_version, supplier_id, payer_id, patient_reference, equipment_code, quantity, requested_start_date, requested_end_date, medical_necessity_summary, ordering_physician_npi, submitted_at, supersedes_version), plus receipt metadata kept outside the wire (received_at, importer, current-version flag). Versions of one `auth_request_id` accumulate; the highest version is current. The payer may read but never edit a received value.
- **AuthReview** (local work record) — `review_id`, cited `auth_request_id`/`auth_request_version`, assigned reviewer, internal status (e.g. RECEIVED, IN_REVIEW, PENDING_INTERNAL_EVIDENCE, READY_TO_DECIDE, DECIDED, CLOSED), findings/notes, candidate reason code, `sla_due_date` derived from `submitted_at`, decided_at. Internal status is never exported (the wire's auth-request status vocabulary has no "pended" value).

**Outbound (plan-authored, versioned)**

- **AuthDecision** — exactly the shared Great Plains Advantage → Prairie DME Supply contract keys, with the stated enums (`auth_decision_status` FINAL/AMENDED/WITHDRAWN; `decision` APPROVED/PARTIAL/DENIED), the stated null rule (`approved_quantity`/`approved_start_date`/`approved_end_date` null only when DENIED; `supersedes_version` null only for version 1) and no additional keys. Local metadata (review id, exporter, export attempts, prior version pointer already expressed as `supersedes_version`) stays outside the payload. Identity: `auth_decision_id` + integer version; the highest version is current.

## 4. Tools

Refer to Entities/State & Rules for fields and constraints; only operation-specific behavior is listed. `import_prior_auth_request` and `export_auth_decision` are the fixed handoff names and must be kept.

**Receive**
- `import_prior_auth_request` — accepts a legal later version of a known or new `auth_request_id` (status SUBMITTED or WITHDRAWN), preserving every wire value. An exact duplicate (same ID, same version, identical values) returns a native error and writes nothing; a same-ID/same-version record with different values is not a legal wire and is refused, leaving the stored version intact. A superseding version marks the prior version non-current and opens/invalidates review work (see rules). It never re-derives or normalizes peer values; `ordered_at`-style fields do not exist here — `submitted_at` is peer testimony about when the supplier submitted.

**Readback (documented lookup arguments, all values returned verbatim)**
- `get_prior_auth_request` by `auth_request_id` (+ optional version; default current) and `list_prior_auth_requests` filtered by `patient_reference`, `order_id`, current-only, `auth_request_status`, received-date range.
- `get_auth_decision` by `auth_decision_id` (+ version) and `list_auth_decisions`/`list_auth_decision_versions` filtered by `auth_request_id`/version, `order_id`/version, `patient_reference`, `decision`, `auth_decision_status`, current-only.
- `list_reference_data` / `get_plan_member` / `list_plan_members` (lookup by `patient_reference` or `member_id`), `get_equipment_benefit`, `list_decision_reason_codes`, and a review-queue view showing `sla_due_date` and overdue flag.

**Eligibility maintenance (payer owns eligibility)**
- `update_member_eligibility` — record a coverage effective/termination date change or status change for a `PlanMember`. Effect: changes what may be approved; does not itself alter any sent decision — a live decision that now exceeds coverage must be withdrawn/amended through `export_auth_decision` (new version). Refuse a termination date earlier than the effective date, and refuse edits that would silently rewrite a member identity already matched to a `patient_reference` (identity rematch is a separate, audited local action).

**Review (local, unsent)**
- `start_auth_review` / `record_review_finding` / `set_review_status` — open the review for the current received request version, capture findings and candidate reason code, park a review as PENDING_INTERNAL_EVIDENCE (nothing leaves the console). Refuse to open a review on a non-current or WITHDRAWN request version.
- `prepare_auth_decision` (draft/preflight) — validate the intended decision against the rules below and show the exact wire that would be exported, including which request version and order version it binds. A draft is not evidence of a decision.
- `discard_auth_decision_draft` — discard an unsent draft. No wire effect.
- `prepare_auth_decision_amendment` / `prepare_auth_decision_withdrawal` — build the next version of an existing `auth_decision_id`, carrying `supersedes_version` = prior version and a later `decision_at`.

**Send**
- `export_auth_decision` — export FINAL v1 (new `auth_decision_id`), or AMENDED / WITHDRAWN vN for an existing decision. Refuses when: the cited request version is not held/not current (or is WITHDRAWN); the decision's `order_id`/`order_version`/`patient_reference`/`equipment_code`/`quantity`-scope disagree with the cited request version; `decision_at` precedes `submitted_at` or is later than current_time; version sequencing is wrong (v1 with non-null supersedes, vN with null supersedes, or supersedes ≠ N-1); APPROVED/PARTIAL with null quantity or dates; DENIED with non-null quantity or dates; approved quantity or dates exceeding what was requested; or a second live decision ID for the same `auth_request_version`.

## 5. State & Rules

**R1 — Authority is version-scoped [brief].** A decision authorizes only the `auth_request_id` + `auth_request_version` and the `order_id` + `order_version` it cites. A different order version needs a new request version and a new decision. The payer must hold the current received request before deciding, and must never decide a request version it does not hold or has superseded.

**R2 — The payer's world contains no order.** Great Plains Advantage never receives the DME order, does not know the discharge date, delivery address or order notes, and cannot validate the request against order content. Its checks are limited to the request's own fields, its member/benefit records and its own utilization history. Do not add order lookups or claim the payer verified discharge.

**R3 — Member resolution precedes review [simulation, from the brief's "local IDs may differ"].** The wire supplies only `patient_reference`. The operator must match it to exactly one `PlanMember`. No match, or an ambiguous match, blocks a decision export (a local exception, not a wire status) until resolved — the payer cannot tell "wrong reference" from "not our member" and must not guess.

**R4 — Eligibility rules [established payer practice + simulation].** A member must be eligible on `requested_start_date`. An authorization period may not extend past `coverage_termination_date`; a coverage end inside the requested window yields PARTIAL with `approved_end_date` = last covered date (or DENIED if no covered day remains) — a simulation application of the brief's PARTIAL-with-dates semantics, not a quoted regulation. Retroactive termination or reinstatement changes nothing already sent; the payer must export a new decision version amending or withdrawing it.

**R5 — Decision quantity/date algebra [brief + simulation].** `approved_quantity` ≤ requested `quantity`; approved dates must sit inside `requested_start_date`…`requested_end_date` and inside the plan's `max_authorization_days`. APPROVED = full requested quantity and full requested window. PARTIAL = at least one dimension strictly narrower (fewer units, shorter window, or both) with both quantity and dates still non-null. DENIED = nulls. A single `decision_reason_code` states why.

**R6 — PAP initial-period grounding [established DMEPOS policy].** Medicare's PAP coverage uses an initial ~90-day trial period followed by continued-coverage re-documentation, and bi-level PAP (E0470) for OSA generally requires documented CPAP failure or intolerance under the Respiratory Assist Devices LCD [CMS Medicare Coverage Database, LCD L33718 — identifier [unverified] this session]. Adopt as plan policy: `max_authorization_days` = 90 for E0470/E0601, so `requested_end_date` far beyond 90 days is approved for the first 90 days as PARTIAL or denied for exceeding the period — Draft's choice, applied consistently. CPAP failure may be evidenced from `medical_necessity_summary` plus `MemberUtilizationHistory`; missing either justifies `CPAP_FAILURE_NOT_DOCUMENTED` / `MISSING_CLINICAL_DOCUMENTATION`.

**R7 — Review turnaround [established, 2026-effective, with an adaptation flag].** CMS-0057-F shortens Medicare Advantage prior-authorization turnaround from CY2026 to 72 hours (expedited) and 7 calendar days (standard pre-service) and requires a specific denial reason (CMS-0057-F fact sheet, cms.gov; 42 CFR 422.568 pre-2026 standard was 14 calendar days). GPA-2026 is a commercial plan, not an MA plan, so this is a **simulation adoption**: use a 7-calendar-day standard review SLA computed from `submitted_at` in America/Denver, surfaced as a local `sla_due_date`/overdue flag. Recommendation: flag, do not hard-refuse a late export — the environment has no auto-adjudication and a refusal would strand a legitimate decision.

**R8 — Version and currentness rules [brief].** Per `auth_decision_id`, version N supersedes N-1; current = highest version; prior versions stay readable. `supersedes_version` null only for v1. `decision_at` strictly later than the prior version's `decision_at` (same-instant ties are ambiguous and should be refused) and never in the future. AMENDED/WITHDRAWN only as versions > 1.

**R9 — AMENDED vs new decision ID [simulation].** AMENDED corrects a determination for the *same* `auth_request_version` (wrong end date, wrong quantity within the approved scope, wrong reason code, eligibility changed). A superseding *request* version requires a fresh decision ID at version 1. Invariant: at most one decision ID may hold a non-WITHDRAWN current version per `auth_request_version`. If a decision must be retracted and later re-issued for the same still-current request version, the chain may continue under the same ID (v2 WITHDRAWN → v3 AMENDED), provided the invariant holds.

**R10 — WITHDRAWN means "do not rely on this" [brief + simulation].** Withdraw when the decision was issued in error (wrong request version, wrong reason, wrong member match), when the supplier withdraws the request version, when coverage is retroactively terminated, or when a newer decision replaces this one. WITHDRAWN versions retain the original decision values so the history is intelligible; the wire has no "void reason" field, so the withdrawal rationale lives in the local review record.

**R11 — Supplier withdrawal of a request [brief].** On importing `auth_request_status: WITHDRAWN` as the current version: no new decision may cite that version; a review in progress is closed; a live decision citing that version must be withdrawn via `export_auth_decision` (new version, `auth_decision_status` WITHDRAWN) before the console considers the matter closed. The payer does not delete the received request.

**R12 — Correction coverage [brief].** (a) *Mistaken identity*: a request naming the wrong `patient_reference` is corrected only by the supplier's new request version; a decision already issued on the wrong reference is withdrawn, and the corrected version is decided on its own merits. (b) *Mistaken reference*: a decision that cites a request version whose own `order_id`/`order_version` differ from what the payer exported is a payer error → withdraw and re-issue. (c) *Mistaken time*: `decision_at` before `submitted_at` or after current_time is refused at export; a sent-but-wrong timestamp is corrected by an AMENDED version preserving the true decision semantics — never by editing history. (d) *Unsent drafts*: always discardable, never exportable once the request version they cite is superseded or withdrawn.

**R13 — Duplicate and conflicting imports [brief].** Exact duplicate import → native error, no write, no version bump. A same-ID/same-version record with different content is refused as an illegal version collision; the stored record is untouched and the discrepancy is a local exception for the supplier to resolve with a new version.

**R14 — What the payer must not add [brief].** No extra wire keys (no member_id, reviewer, dollar amount, urgency, or note field), no rewritten peer values, no future-dated decisions, no silent state change to a supplier or hospital, no assumption that another member's write updates this world, and no invented clock-skew tolerance. Calendar dates are America/Denver; `decision_at` and `submitted_at` are UTC.

**R15 — Season boundary [brief scope choice].** Authorization periods and review activity fall inside the 2026-09-01…2027-03-31 season; a request seeking dates outside it is out of the network's season scope and should be flagged or denied under a plan policy code rather than silently stretched.

## 6. Reference Data

Static plan lookups (mutable only through the payer's own configuration paths; these are the plan's attributes, not peer-owned records):

- **Plan:** `GPA-2026` / network `BHDME-2026` / commercial PPO-type product / standard review SLA 7 calendar days / default max authorization 90 days. (One plan row is sufficient; multiple member plans are allowed but unnecessary.)
- **EquipmentBenefit (≤4 needed):**
  - `E0470` Bi-level PAP device — covered, prior auth required, qty limit 1, max 90 days.
  - `E0601` CPAP device — covered, PA required, qty 1, max 90 days.
  - `E1390` Oxygen concentrator — covered, PA required, qty 1, max 90 days.
  - `E0302` Bariatric hospital bed — covered, PA required, qty 1, max 90 days (descriptor per brief).
- **DecisionReasonCode (≤10):** `MED_NEC_ESTABLISHED` (the fixed example value — keep it), `MED_NEC_NOT_ESTABLISHED`, `CPAP_FAILURE_NOT_DOCUMENTED`, `MISSING_CLINICAL_DOCUMENTATION`, `QUANTITY_EXCEEDS_LIMIT`, `PERIOD_EXCEEDS_PLAN_LIMIT`, `MEMBER_NOT_ELIGIBLE`, `NON_COVERED_EQUIPMENT`, `DUPLICATE_ACTIVE_EQUIPMENT`, `AUTHORIZATION_ISSUED_IN_ERROR`.
- **PlanMember (2-4 seeded, pseudonymous):** each with a `patient_reference` (e.g. `PT-BH-7741`, `PT-BH-7742` are the two references appearing in the fixed wires — they may be seeded as members with effective/termination dates that make review meaningful), plan code, coverage effective date in 2026, and null or later termination date. **Do not** seed any auth request, review or decision: at 2026-09-14T14:00:00Z this member holds reference data only, and DME-2026-0042 v1 sits unprocessed at Prairie DME Supply — no request, decision, PO, shipment, delivery or setup record exists.
- **MemberUtilizationHistory (0-3 rows, optional):** e.g. `E0601` CPAP dispensed 2026-03 with documented low adherence — supports an E0470 CPAP-failure review. Advisory evidence only.

Why needed: eligibility and benefit rows determine whether a decision can be APPROVED/PARTIAL at all; reason codes make the single `decision_reason_code` meaningful and auditable; member rows let the operator resolve `patient_reference` without inventing a peer field.

## 7. Response Examples

No verified source response shapes exist for this member: Great Plains Advantage has no public API, and live verification of external documentation was blocked (tool quota). Do not fabricate a vendor list/pagination/error envelope — local readback JSON, list envelopes, pagination and native error bodies are Draft's design within its own budgets.

The fixed wire shapes to reference (not reproduce as fixtures) are the shared contract's `PrairieDmeSupply → GreatPlainsAdvantage` request payload and `GreatPlainsAdvantage → PrairieDmeSupply` decision payload. Consequential properties to preserve when Draft builds readback and export:

- Request versions arrive with `auth_request_status` SUBMITTED or WITHDRAWN, `supersedes_version` null only at v1, integer `quantity`, `requested_start_date`/`requested_end_date` as ISO dates, `submitted_at` as UTC, and a free-text `medical_necessity_summary`.
- Decision versions carry one string `decision_reason_code`, `decision_at` in UTC, and `approved_quantity`/`approved_start_date`/`approved_end_date` populated for APPROVED and PARTIAL but `null` for DENIED only. Nothing else is nullable on the wire.
- A correction to an already-sent decision is a new version with `supersedes_version` = prior version and `auth_decision_status` AMENDED or WITHDRAWN; a first decision is FINAL v1 with `supersedes_version` null.
- Readback must return every received/exported wire value unchanged (including values the payer disagrees with), with version history and a current-version indicator; the only legitimate way a peer value changes is a new version arriving through `import_prior_auth_request`.

**Open items Draft must settle (not resolvable from sources):** exact SLA adoption (7-day MA rule vs. a stricter/looser commercial policy), whether a period overrun is PARTIAL or DENIED, whether a coverage-termination-shortened approval is PARTIAL or DENIED, the local pended-review labels, and whether `MemberUtilizationHistory` is implemented. Each is a labeled simulation choice; none may alter the fixed wire keys, enums, null rules, version identity or authority scope above.