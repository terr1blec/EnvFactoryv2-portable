## 1. Direction

**PawSecure** is the insurer-side claims-adjudication workspace for the FrontRangeVet network in Colorado. It fills the missing payer/counterpart role implied by Cascade Animal Hospital’s outbound pet-insurance claim handoff: receiving versioned claims, applying policy terms, and exporting versioned claim decisions.

## 2. Overview

The operator is a claims adjuster at **PawSecure Pet Insurance (INS-207)** in Denver. The two connected workflows are: (1) receive and preserve each versioned claim wire from Cascade Animal Hospital, and (2) adjudicate the current claim revision against policy **POL-2026-7781**, then export a versioned decision naming the exact claim revision evaluated. The adjuster can correct a decision, handle a corrected or withdrawn claim, and read back every received and exported revision.

PawSecure is a fictional insurer; no public PawSecure API, OpenAPI document, SDK, or vendor response envelope exists. The workflow is grounded in disclosed U.S. pet-insurance practice—itemized invoices, medical records/SOAP notes, annual deductibles, reimbursement percentages, annual limits, reasonable-and-customary charges, waiting periods, pre-existing conditions, and a 90-day filing window—but those sources are market examples, not PawSecure’s contract. The fixed wire keys and values come from the supplied ecosystem contract, not from a real vendor.

Scope is policy/benefit adjudication only. Excluded: policy sales, underwriting, premium billing, renewals/cancellations, payment/ACH/check issuance, appeals, fraud investigation, provider-network management, and medical-record attachment processing. The shared claim wire carries no diagnosis, SOAP notes, or attachments; PawSecure’s review is therefore limited to identity, policy eligibility, service coverage, R&C, deductible, reimbursement, and annual-limit calculations. Every workflow completes inside PawSecure; Cascade is a counterparty record, not a caller.

At **2026-07-20T14:00:00Z**, PawSecure holds the policy reference but **no received claims, no decisions, and no decision drafts**. The later claim **CLM-2026-0034** and decision **CLD-2026-0034** are workflow examples, not opening records; they must be created only after their respective submission/decision times. Cascade’s opening unsent draft **CLM-2026-0033** is not visible to PawSecure.

## 3. Entities

### ReceivedClaimRevision

PawSecure’s verbatim copy of each claim wire from Cascade. Cascade owns the claim content and status; PawSecure preserves every value and never edits a received revision.

| Field | Type / constraint |
|---|---|
| `claim_id` | string; stable across revisions |
| `revision` | integer ≥ 1 |
| `supersedes_revision` | integer or null; null only for revision 1; revision N > 1 must name N−1 |
| `status` | `DRAFT`, `SUBMITTED`, `APPROVED`, `PARTIAL`, `DENIED`, `WITHDRAWN`; preserve exactly. In this handoff, `SUBMITTED` is actionable and `WITHDRAWN` is terminal; the other values are stored but not actionable as new submissions |
| `policy_id` | string |
| `patient_id`, `patient_name` | strings |
| `owner_id` | string |
| `provider_id`, `provider_name` | strings |
| `service_date` | calendar date in America/Denver |
| `service_lines` | non-empty array of `{service_code, description, amount}`; `service_code` ∈ `EXAM`, `LAB`, `RX`, `PROCEDURE`; `amount` > 0, USD to 2 decimals |
| `total_amount` | USD to 2 decimals; must equal the sum of `service_lines[].amount` within 0.01 |
| `currency` | `USD` |
| `submitted_at` | ISO 8601 UTC |
| local overlay | `received_at`, `adjudication_state`, `current`, `decision_ids`; not part of the wire |

Relationships: one `claim_id` has many revisions; a decision names exactly one `claim_revision`. The claim status enum includes `APPROVED`/`PARTIAL`/`DENIED`, but those are decision outcomes; PawSecure does not rewrite a received claim’s status to its own decision.

### ClaimDecisionRevision

PawSecure’s adjudication outcome for one claim revision, exported to Cascade. The decision wire is fixed and must not be extended with line-level adjudication, CARC/RARC, payment, or check fields.

| Field | Type / constraint |
|---|---|
| `decision_id` | string; PawSecure-owned; stable across corrections of the same adjudication thread |
| `revision` | integer ≥ 1 |
| `supersedes_revision` | integer or null; null for revision 1; revision N > 1 names N−1 |
| `status` | `APPROVED`, `PARTIAL`, `DENIED` |
| `claim_id`, `claim_revision` | the exact claim revision evaluated |
| `policy_id` | must match the claim’s policy |
| `approved_amount` | decimal USD ≥ 0, 2 decimals |
| `deductible_applied` | decimal USD ≥ 0, 2 decimals |
| `currency` | `USD` |
| `reason` | non-empty free text; the human-readable explanation of the benefit, adjustment, or denial |
| `decided_at` | ISO 8601 UTC |
| local overlay | `exported_at`, `current`, `stale_upstream`, `calculation_snapshot`; not part of the wire |

Relationships: one `decision_id` has many revisions; each revision names one claim revision and one policy. A decision authorizes only the named claim revision; a later claim revision makes it stale.

### Policy

PawSecure’s policy authority record. The shared contract fixes only `policy_id`; the terms below are PawSecure-local reference values, modeled on disclosed market practice and chosen to reproduce the supplied example.

| Field | Value / meaning |
|---|---|
| `policy_id` | `POL-2026-7781` |
| `insurer_id`, `insurer_name` | `INS-207`, PawSecure Pet Insurance |
| `owner_id`, `owner_name` | `OWN-2026-0456`, Morgan Ellis |
| `patient_id`, `patient_name` | `PAT-2026-0456`, Biscuit |
| `species`, `breed`, `sex`, `age_years`, `weight_kg` | `DOG`, Labrador retriever mix, `M`, 6, 28.4 kg |
| `status` | `ACTIVE` (local enum: `ACTIVE`, `LAPSED`, `CANCELLED`) |
| `term_start_date`, `term_end_date` | 2026-06-01 through 2027-05-31, America/Denver |
| `continuous_coverage_since` | 2025-06-01 |
| `annual_deductible` | 25.00 USD |
| `reimbursement_percentage` | 100.00% |
| `annual_limit` | 10,000.00 USD |
| `copay_percentage` | 0.00% |
| `filing_limit_days` | 90 |
| `waiting_periods` | accident 2 days; illness 15 days; orthopedic 30 days; pre-existing 365 days |
| `coverage_rules` | `EXAM`, `LAB`, `RX`, `PROCEDURE` covered; preventive/wellness not covered |
| `exclusions` | pre-existing conditions within the disclosed waiting period; preventive care; elective/cosmetic procedures; breeding-related conditions |

Derived, not stored as mutable counters: `deductible_used`, `deductible_remaining`, `annual_limit_used`, `annual_limit_remaining` for the policy term containing `service_date`. Only current exported decision revisions count; drafts and superseded decisions do not.

### DecisionDraft

An unsent, local decision under construction. It consumes no decision revision and has no effect on policy accumulators. Fields: local `draft_id`, optional `decision_id`, `claim_id`, `claim_revision`, proposed `status`, `approved_amount`, `deductible_applied`, `reason`, `decided_at`, and a local `calculation_snapshot` (allowed per line, deductible, limit). It can be updated or discarded; export creates the wire revision.

## 4. Tools

No PawSecure source endpoint or SDK exists to cite. The capabilities below are the necessary workflow surface; local names, signatures, defaults, pagination, and error envelopes are left to Draft.

### Receive claim — `import_claim`

Accepts the exact claim wire from Cascade. Preconditions and effects:

- Validate the revision chain: revision 1 has null `supersedes_revision`; revision N > 1 names N−1; no gaps; no revision after a `WITHDRAWN` revision.
- Validate `currency=USD`, `total_amount` equals the sum of service-line amounts within 0.01, known service codes, positive amounts, and non-empty service lines.
- Validate temporal assertions: `submitted_at` ≤ recipient current time; `service_date` ≤ `submitted_at`’s America/Denver date; a later revision’s `submitted_at` is not earlier than the prior revision’s.
- Store the wire verbatim. Set the local adjudication state to unreviewed for a current `SUBMITTED` revision. A current `WITHDRAWN` revision closes the claim.
- Refuse with a native error and no write: exact duplicate, same `claim_id`/`revision` with different values, revision gap, wrong predecessor, malformed total/currency/service code, future-dated submission, or a revision after withdrawal.
- Do **not** reject a claim merely because the policy is unknown or the patient/owner does not match; those are adjudication failures, not intake failures.

### Read claims

Public readback of every received revision by `claim_id`, `policy_id`, `patient_id`, `status`, submitted-date window, and history flag. Return all wire values, currentness, terminality, local adjudication state, and linked decision IDs. Never mutate received values.

### Read policy

Return the policy terms, coverage/R&C schedule, waiting periods, and derived deductible/annual-limit usage for the term containing a given service date. The adjuster needs this before calculating a decision.

### Review / preview claim

A local calculation capability, no wire write. For a current `SUBMITTED` claim revision, compute eligibility, allowed amount per service line, remaining deductible, reimbursement, remaining annual limit, proposed status, and proposed `approved_amount`/`deductible_applied`/`reason`. The preview must use the same rules as export; a preview is not evidence that a decision was issued.

### Draft decision

Create, update, or discard an unsent decision under a local draft. The draft may propose `decision_id`, but no decision revision is consumed until export. Discarding a draft has no effect on the claim, policy accumulators, or history.

### Export decision — `export_claim_decision`

Emits the exact shared decision wire for one current claim revision.

Preconditions:

- The claim revision is the current revision and its status is `SUBMITTED`.
- The claim has not been withdrawn.
- The draft’s `policy_id`, `claim_id`, and `claim_revision` match the claim.
- The decision revision chain is valid: revision 1 has null `supersedes_revision`; revision N > 1 names N−1; a correction names the current claim revision.
- `approved_amount` and `deductible_applied` obey the calculation rules and policy limits.
- `decided_at` is ≥ the claim’s `submitted_at`, ≤ the recipient’s current time, and ≥ the prior decision revision’s `decided_at` for a correction.

Effects: store the decision revision, mark it current, make any prior decision revision under the same `decision_id` historical, set the claim’s local adjudication state to decided, and update derived policy accumulators.

Refuse with no write: stale claim revision, withdrawn claim, duplicate unchanged export, missing policy, invalid amount/status, or temporal violation.

### Read decisions

Public readback of all decision revisions by `decision_id`, `claim_id`, status, decided-date window, and history flag. Return all wire values, the claim revision named, current/stale flags, and policy attribution.

### Read reference data

Return the shared organization IDs, service-code catalog, coverage/R&C rules, policy terms, and example reason phrases. This is how the operator discovers the valid inputs for a draft without inventing codes.

### Correct a decision

No separate wire operation is required: create a new draft revision under the same `decision_id`, superseding the prior revision, and export it. A correction may fix amount, status, or reason for the same claim revision, or name a new current claim revision after a claim correction.

## 5. State & Rules

### R1. Policy authority and term

PawSecure owns the policy record and the adjudication decision. `POL-2026-7781` is `ACTIVE` for `OWN-2026-0456` / `PAT-2026-0456`, term **2026-06-01 through 2027-05-31** America/Denver, with continuous coverage since **2025-06-01**. Benefits are attributed to the policy term containing `service_date`; the annual deductible and annual limit reset at term start. The shared contract fixes only the policy ID; the term, deductible, reimbursement, limit, and R&C values are local reference data and simulator choices, not a real PawSecure policy.

### R2. Claim intake and preservation

PawSecure stores each received claim wire verbatim. It validates only structural and temporal legality: revision chain, status enum, USD currency, total equal to the sum of service lines within 0.01, known service codes, positive amounts, `submitted_at` not in the future, `service_date` not after the submission date, and monotonic `submitted_at` across revisions. Exact duplicates, conflicting same-revision payloads, revision gaps, wrong predecessors, malformed totals, and revisions after withdrawal are refused with no write. An unknown policy or mismatched patient is stored and handled in adjudication, not rejected at intake.

### R3. Currentness and terminality

The highest received claim revision controls. A current `SUBMITTED` revision is actionable. A `WITHDRAWN` revision is terminal: it closes the claim and does **not** revive an earlier `SUBMITTED` revision. This reads the brief’s “terminal” designation as controlling over the general currentness sentence; otherwise a withdrawal revision would be ineffective. Other status values are stored but are not actionable as new submissions.

A decision is current only if it is the highest revision under its `decision_id` **and** names the current claim revision. A decision naming a lower or withdrawn claim revision is historical/stale, even if it is the latest decision revision.

### R4. Decision authority

Only a current `SUBMITTED` claim revision may be decided. A decision names exactly one `claim_revision` and authorizes only that revision. No decision may be exported for a `WITHDRAWN`, `DRAFT`, or superseded claim revision. When a later claim revision arrives, the prior decision becomes stale and a new decision revision is required for the new revision.

### R5. Eligibility

The claim is eligible for benefit calculation only when:

- the policy exists and is `ACTIVE` on `service_date`;
- `patient_id` and `owner_id` match the policy;
- `service_date` is within the policy term;
- the applicable waiting period is satisfied: accident **2 days**, illness **15 days**, orthopedic **30 days**, pre-existing **365 days**. With continuous coverage since 2025-06-01, all are satisfied by the example service date 2026-07-22;
- the claim is submitted within **90 days** of `service_date`, using America/Denver calendar dates. The later example is one day after service and is timely.

These waiting-period and filing-limit values are PawSecure policy terms modeled on disclosed market practice: Fetch requires a paid itemized invoice and medical records/SOAP notes and applies a 90-day filing limit; Pin Paws/MetLife also states a 90-day limit; PetPartners discloses annual deductible, co-pay, waiting periods, and incident/annual limits; the NAIC Pet Insurance Model Act permits pre-existing-condition exclusions with disclosure and caps ordinary waiting periods at 30 days, though Colorado’s adoption of that model was not verified here.

Provider identity is captured, but no network restriction is modeled: the policy does not specify one, and the shared claim wire does not carry a network status. A failure of policy/patient/term/waiting/filing eligibility produces `DENIED` with `approved_amount=0` and `deductible_applied=0`.

**Medical limitation:** the claim wire has no diagnosis, SOAP notes, or attachments. PawSecure cannot verify medical necessity or pre-existing status from the wire alone. A pre-existing denial, if used, must be driven by a policy/underwriting flag on the policy record, not by an invented claim field. The shared service-line descriptions are not a diagnosis.

### R6. Coverage and reasonable-and-customary amount

The service-code set is closed: `EXAM`, `LAB`, `RX`, `PROCEDURE`. All four are covered under this policy when not excluded. For each line:

`allowed_line = min(billed_amount, r_and_c_cap)`

Local R&C caps: `EXAM` 110.00, `LAB` 180.00, `RX` 80.00, `PROCEDURE` 1,500.00 USD. These caps are simulator reference values chosen so the example’s 95.00 exam and 150.00 lab are fully allowed; they are not a published fee schedule. The R&C concept follows the disclosed practice of limiting payment to typical regional veterinary fees ([PetPartners](https://petpartners.com/california-residents)). A non-covered or excluded line contributes 0.

### R7. Benefit calculation and decision status

For a current eligible claim:

1. `allowed = sum(allowed_line)`.
2. `remaining_deductible = annual_deductible − deductible_used(term)`.
3. `deductible_applied = min(remaining_deductible, allowed)`.
4. `post_deductible = allowed − deductible_applied`.
5. `calculated = post_deductible × reimbursement_percentage / 100`.
6. `remaining_limit = annual_limit − annual_limit_used(term)`.
7. `approved_amount = min(calculated, remaining_limit)`, rounded to cents.

Status convention:

- `APPROVED`: `approved_amount > 0`, all service lines were fully allowed (`allowed == total_amount`), and no annual-limit reduction occurred (`approved_amount == calculated`). The deductible may still reduce payment below the billed total.
- `PARTIAL`: `approved_amount > 0`, but at least one line was reduced/excluded or the annual limit capped the payment.
- `DENIED`: `approved_amount == 0`. A covered claim fully consumed by the deductible is recorded as `DENIED` with reason “Applied to annual deductible” and `deductible_applied > 0`; this is a simulator status convention because the enum has no `APPLIED_TO_DEDUCTIBLE`. Other denials have `deductible_applied=0`.

The formula—deductible subtracted from the covered amount, then the reimbursement percentage applied, subject to annual limits—follows the disclosed pet-insurance payment formula ([PetPartners](https://petpartners.com/california-residents); [Fetch](https://www.fetchpet.com/claims)). The 100% reimbursement and 25.00 USD deductible are fixture choices required to reproduce the supplied example, not market norms.

### R8. Supplied example arithmetic

For the later workflow example `CLM-2026-0034`:

- `EXAM` 95.00, cap 110.00 → allowed 95.00.
- `LAB` 150.00, cap 180.00 → allowed 150.00.
- allowed total = 245.00; remaining deductible = 25.00; post-deductible = 220.00; 100% reimbursement = 220.00; annual limit remaining 10,000.00 → approved 220.00.
- status `APPROVED`; reason “Covered accident and illness benefits after deductible”; `deductible_applied=25.00`; `decided_at=2026-07-25T16:30:00Z`.
- After export: deductible used 25.00, remaining 0.00; annual limit used 220.00, remaining 9,780.00.

This reproduces the supplied decision values exactly. It does not imply that `CLM-2026-0034` or `CLD-2026-0034` exists at opening.

### R9. Decision revisions and corrections

PawSecure uses one `decision_id` per claim adjudication thread, stable across corrections. Revision 1 has `supersedes_revision=null`; revision N > 1 names N−1. A correction may name the same claim revision (fixing amount, status, or reason) or the new current claim revision (after a claim correction). The prior decision revision remains in history; only the current decision revision counts toward policy accumulators. A correction’s `decided_at` must be ≥ the prior decision revision’s `decided_at`. An unsent draft consumes no revision and does not affect policy accumulators.

### R10. Claim corrections

A corrected claim is a new claim revision from Cascade; PawSecure never edits a received claim. The prior decision becomes stale. A new decision revision naming the new current claim revision is required. A draft built on the old revision must be updated or discarded; export against the stale revision is refused. If the correction arrives before any decision, only the new current revision may be decided.

### R11. Withdrawals

A `WITHDRAWN` claim revision is terminal. No decision may be created or exported for it. A pending decision draft cannot be exported. A previously exported decision remains in history but is stale; no new decision revision may be exported after the withdrawal. For the derived policy accumulators, PawSecure excludes decisions whose claim is withdrawn; this is a simulator convention because the environment has no payment/recoupment record. Do not invent a payment reversal record.

### R12. Mistaken identity, reference, or time inputs

- Wrong `patient_id`/`owner_id`/`policy_id`: store the claim, then `DENIED` with a patient/policy mismatch reason. Cascade must send a corrected claim revision; PawSecure does not alter the received claim.
- Wrong `service_date` outside the policy term or waiting period: `DENIED` with the applicable reason; Cascade must correct by revision.
- Wrong `total_amount`: refuse intake; Cascade must correct by revision.
- Wrong decision amount/status/reason: create a new decision revision superseding the prior one; do not force dispatch of a known-wrong original.
- Wrong claim content: Cascade must issue a new claim revision; the insurer may discard its draft or supersede its prior decision.
- Unsent decision drafts: editable or discardable without wire or accumulator effect.

### R13. Temporal rules

All wire timestamps are ISO 8601 UTC. Calendar dates and deadlines are evaluated in **America/Denver**. There is no clock-skew or future-event tolerance. `submitted_at` must not be after the recipient’s current time; `service_date` must not be after the submission date; `decided_at` must be ≥ `submitted_at` and ≤ the export current time. A claim cannot be received before it was submitted; a decision cannot be exported before the claim was received.

### R14. Duplicate and refusal behavior

An exact duplicate claim import returns a native error and writes nothing. The same `claim_id`/`revision` with different values is a conflicting duplicate and is refused without overwriting the original. An unchanged duplicate decision export is a no-op/refusal; a correction requires a higher revision. A stale or withdrawn claim cannot receive a decision. These refusals are not acknowledgments.

### R15. Readback

PawSecure retains every received claim revision and every exported decision revision with all wire values, plus current/stale/terminal flags, local adjudication state, and policy-term attribution. Readback supports lookup by business ID, upstream claim/policy/patient, status, and date range, with history included on request. Received wire values are immutable.

## 6. Reference Data

### Policy terms — `POL-2026-7781`

| Item | Value |
|---|---|
| Insurer | `INS-207` PawSecure Pet Insurance, Denver, CO |
| Owner / patient | `OWN-2026-0456` Morgan Ellis / `PAT-2026-0456` Biscuit, DOG, Labrador retriever mix, M, 6 years, 28.4 kg |
| Status | `ACTIVE` |
| Term | 2026-06-01 to 2027-05-31, America/Denver |
| Continuous coverage since | 2025-06-01 |
| Annual deductible | 25.00 USD |
| Reimbursement | 100.00% |
| Annual limit | 10,000.00 USD |
| Copay | 0.00% |
| Filing limit | 90 days from `service_date` |
| Waiting periods | accident 2 days; illness 15 days; orthopedic 30 days; pre-existing 365 days |
| Coverage | `EXAM`, `LAB`, `RX`, `PROCEDURE`; preventive/wellness not covered |

### Service coverage and R&C caps

| Service code | Description | Covered | R&C cap | Subject to deductible | Subject to annual limit |
|---|---|---:|---:|---:|---:|
| `EXAM` | Examination / consultation | yes | 110.00 USD | yes | yes |
| `LAB` | Laboratory / diagnostics | yes | 180.00 USD | yes | yes |
| `RX` | Prescription medication | yes | 80.00 USD | yes | yes |
| `PROCEDURE` | Procedure / surgery | yes | 1,500.00 USD | yes | yes |

### Waiting-period schedule for the current policy

| Condition | Days | Satisfied for this policy |
|---|---:|---|
| Accident | 2 | 2026-06-03 |
| Illness | 15 | 2026-06-16 |
| Orthopedic | 30 | 2026-07-01 |
| Pre-existing | 365 | 2026-06-01 (continuous coverage since 2025-06-01) |

These dates are derived from the local policy term and continuous-coverage date. They are not opening claim records.

### Example decision reason phrases

These are free-text examples, not a closed wire enum. The decision wire has only one `reason` string.

| Situation | Example reason |
|---|---|
| Approved after deductible | `Covered accident and illness benefits after deductible` |
| Partial due to R&C | `Partially covered: reasonable and customary limit applied` |
| Pre-existing denial | `Denied: pre-existing condition within waiting period` |
| Policy inactive | `Denied: policy not active on service date` |
| Identity mismatch | `Denied: patient/policy mismatch` |
| Late filing | `Denied: claim submitted after 90-day filing limit` |
| Annual limit exhausted | `Denied: annual limit exhausted` |
| Fully applied to deductible | `Denied: applied to annual deductible` |

### Organizations and enums

| ID | Name | Role |
|---|---|---|
| `INS-207` | PawSecure Pet Insurance | Insurer / payer, Denver, CO |
| `SP-002` | Cascade Animal Hospital | Provider, Boulder, CO |

| Enum | Values |
|---|---|
| Claim status | `DRAFT`, `SUBMITTED`, `APPROVED`, `PARTIAL`, `DENIED`, `WITHDRAWN` |
| Decision status | `APPROVED`, `PARTIAL`, `DENIED` |
| Service code | `EXAM`, `LAB`, `RX`, `PROCEDURE` |

## 7. Response Examples

**No verified PawSecure response shape exists.** PawSecure is fictional; there is no public API specification, OpenAPI document, SDK, or vendor envelope to reproduce. Do not invent a PawSecure-specific list/pagination/error schema; leave those local shapes to Draft.

The only fixed response contract is the shared **claim decision** wire. It must use exactly the supplied keys, types, nullability, enums, and units. Do not add line-level adjudication, CARC/RARC codes, payment dates, check numbers, or medical-record fields.

The later example **CLD-2026-0034** is an illustrative workflow output:

- `status`: `APPROVED`
- `claim_id`: `CLM-2026-0034`
- `claim_revision`: 1
- `policy_id`: `POL-2026-7781`
- `approved_amount`: 220.00
- `deductible_applied`: 25.00
- `currency`: `USD`
- `reason`: `Covered accident and illness benefits after deductible`
- `decided_at`: `2026-07-25T16:30:00Z`

Its arithmetic is `245.00 − 25.00 = 220.00` at 100% reimbursement. It must not be seeded at opening; it is created after Cascade exports the claim and PawSecure adjudicates it.

For domain precedent only, **FHIR R4 ClaimResponse** models adjudication as categories such as `submitted`, `eligible`, `deductible`, `benefit`, and `copay`, with amounts and reasons ([HL7 FHIR R4B ClaimResponse](https://hl7.org/fhir/R4B/claimresponse.html)), and **X12 835** carries claim payment/remittance advice with CARC/RARC adjustment codes ([Stedi EDI 835](https://www.stedi.com/edi/hipaa/transaction-set/835-W1)). PawSecure’s fixed wire intentionally collapses these into `approved_amount`, `deductible_applied`, `status`, and `reason`; those standard fields must not be added to the shared payload.