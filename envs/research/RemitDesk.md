# RemitDesk — Health Plan Claim Adjudication & Remittance Platform

## 1. Direction
A payer-side **health insurance claim adjudication and revenue-cycle management** environment modeled on the real X12 837/835 EDI transaction set and the HL7 FHIR R4 financial resources (`Claim`, `ClaimResponse`, `ExplanationOfBenefit`, `CoverageEligibilityRequest/Response`). It fills the one gap the existing provider-side EHR **HealthBridge** implies but never crosses: HealthBridge manages `Coverage` (deductible/OOP/copay), encounters, diagnoses, and prior auth on the *provider* side — but nothing consumes them. RemitDesk is that consumer: the claims lifecycle (submission → front-end edits → benefit adjudication → NCCI-style medical edits → determination → remittance/EOB → appeals → COB), with hidden plan-benefit designs, edit tables, fee schedules, and filing windows the examiner must discover.

## 2. Overview
The agent plays a **claims examiner at "Cascadia Health Plan,"** a regional commercial payer. Providers electronically submit professional claims (the 837 professional claim: patient control number in `CLM01`, diagnosis codes in `HI`, service lines in `SV1`/`LX`, referenced to a member's `Coverage` and a provider's contract fee schedule). Each submitted claim runs through the real five-stage pipeline (Claim Submission → Initial Review/clean-claim validation → Adjudication Review → Determination → Payment & Remittance — LlamaIndex claims-adjudication glossary; Mirra HC; Medi-Cal claim-submission manual). The examiner can inspect claims and edit logs, probe "what would we pay" via predetermination, pend claims for manual review, request supporting documentation (`PWK` workflow), adjudicate, generate remittances (835), void/replace claims (frequency codes 1/7/8), and process appeals (180-day internal window; 60-day external review; 30/60/72-hour decision SLAs — healthcare.gov, CMS CCIIO). **Hidden mechanics** the agent must discover by probing: per-plan benefit designs (deductible → coinsurance/copay → OOP-max math), per-plan timely-filing windows (90–365 days), NCCI-style bundling/mutually-exclusive edit pairs, modifier rules (25/59/50/80), medical-necessity diagnosis gating, provider allowed-amount fee schedules, and duplicate detection. Win: over 12 processing days, adjudicate the incoming claim stream with **overall payment accuracy ≥ 90%**, at most **3 improper payments**, an **appeal overturn rate ≤ 30%**, and no claim held beyond its prompt-payment SLA.

## 3. Entities
Every field below traces to FHIR R4 (`Claim`, `ClaimResponse`, `ExplanationOfBenefit`, `Coverage`, `CoverageEligibilityResponse`), the X12 837/835 implementation guides (CLM/SBR/HI/SV1/LX; BPR/TRN/CLP/CAS/SVC/LQ), CMS IOM Pub. 100-04, or the HIPAA CARC/RARC code sets.

### 3.1 Member
The insured person (FHIR `Patient` + `Coverage` subscriber). Purpose: eligibility subject for claims.
- `member_id` — string, prefix `MBR-`, auto, immutable. (FHIR Patient.id)
- `first_name`, `last_name` — string, 1–100.
- `date_of_birth` — string (ISO date), must be past. Used by age-based edits (Community Health Options age/gender rule).
- `gender` — string: `male|female|other|unknown`. Used by gender-based edits.
- `subscriber_id` — string, 1–50, member's insurance ID (X12 837 `NM1 IL` / subscriber ID; HealthBridge Coverage.subscriber_id).
- `group_id` — string, employer/group number (X12 `SBR`/`REF 2Y`).
- `plan_id` — reference to Plan (FK).
- `network` — string: `in-network|out-of-network` (HealthBridge Coverage.network; drives benefit differences).
- `coverage_start`, `coverage_end` — ISO dates. Eligibility is *on the date of service* (Medi-Cal edit: recipient eligibility on DOS).
- `active` — boolean, default true.
- `created_at` — ISO timestamp, auto.

### 3.2 Plan
Benefit design contract (FHIR `Coverage`/`Plan`-like; HealthBridge `Coverage` fields: plan_type, deductible, OOP, copay). **Benefit parameters are partially hidden** and must be discovered via predeterminations.
- `plan_id` — string, prefix `PLN-`, immutable.
- `plan_name` — string, e.g. "Cascadia Silver PPO".
- `plan_type` — string: `hmo|ppo|pos|epo|medicare|medicaid` (HealthBridge Coverage.plan_type).
- `deductible` — float USD, annual, ≥0.
- `deductible_remaining` — float, accumulator, initialized to deductible at plan-year start (HealthBridge Coverage.deductible_remaining).
- `out_of_pocket_max` — float, annual cap (HealthBridge Coverage.out_of_pocket_remaining inverse).
- `oop_remaining` — float, accumulator.
- `coinsurance_rate` — float 0–1, member share after deductible.
- `copay_schedule` — object mapping service category → copay USD (e.g., office_visit 30, specialist 60, urgent_care 75, emergency 300).
- `network_differential` — float, multiplier on coinsurance for out-of-network (e.g., 1.5).
- `covered_categories` — string list (e.g., `office_visit, preventive, lab, imaging, surgery, emergency`). Services outside → non-covered (CARC `CO-204`).
- `requires_auth_categories` — string list (e.g., `imaging, surgery`) — claim lines in these categories need a matching PriorAuthorization (Mirra HC "authorization complexity").
- `timely_filing_days` — int, 90–365 (Medicare 365; commercial 90–365 per payer — Muni Health TFL guide; Medi-Cal 6-month limit). **Hidden per plan.**
- `appeal_days` — int, 60–180 (healthcare.gov: 180; CMS MA minimum 60; UHC 65).
- `allow_secondary` — boolean, whether COB accepted.
- `active` — boolean, default true.

### 3.3 Provider
Billing/rendering provider (FHIR `Practitioner`/`Organization`; X12 837 `NM1 85` billing provider with NPI).
- `provider_id` — string, prefix `PRV-`, immutable.
- `provider_name` — string.
- `npi` — string, exactly 10 digits (NPI requirement, CMS Ch.24 §30.1).
- `taxonomy` — string taxonomy code (CMS HPTC).
- `contract` — string: `participating|non-participating` (network contract).
- `allowed_schedule` — object mapping procedure_code → allowed USD; the **contracted fee schedule** (pricing step: allowed ≠ billed; CARC `CO-45` when charge exceeds fee schedule).
- `active` — boolean.

### 3.4 Claim
The provider's request for reimbursement (FHIR `Claim`; X12 837 claim).
- `claim_id` — string, prefix `CLM-`, payer-issued claim control number (CCEM assigns control number per accepted claim — CMS Ch.24 §50.3.1).
- `patient_control_number` — string, provider's number (`CLM01`; the 835 `CLP01` correlates back to it — datainsight 835 docs).
- `member_id`, `provider_id`, `plan_id` — FK references.
- `claim_type` — string: `professional|institutional` (837P/837I; CMS Ch.24 §10.3 lists 005010X222A1/223A2).
- `frequency_code` — int: `1` original, `7` replacement, `8` void (CMS-1500 box 22 / CLM05-3; VCA clean-claims guide).
- `received_date` — ISO date, auto on submission (date of receipt — CMS Ch.24 §60.1).
- `service_date` / `service_end_date` — ISO dates; DOS drives eligibility and timely filing.
- `place_of_service` — string (e.g., `11` office, `22` outpatient hospital — POS codes).
- `diagnosis_codes` — list of ICD-10-CM codes (X12 `HI`; ICD-10 in claim).
- `prior_auth_ref` — string, nullable; reference to PriorAuthorization (837 `REF G1`).
- `status` — string: `received → accepted → rejected | pended | adjudicated → paid | partial | denied | voided`. (Claim state machine, §5.)
- `total_billed` — float, sum of line billed amounts.
- `cob_primary_paid` — float, default 0; amount paid by primary payer for secondary claims (CAS `CO-23`).
- `created_at`, `updated_at` — ISO timestamps.

### 3.5 ClaimLineItem
One service line (X12 837 `SV1`/`LX`; FHIR `Claim.item`).
- `line_id` — string, prefix `LIN-`, immutable.
- `claim_id` — FK.
- `line_number` — int, 1-based (`LX01` line counter; line control numbers unique within the claim — Stedi 837).
- `procedure_code` — string, CPT/HCPCS (e.g., `99213`).
- `modifiers` — string list (0–4), e.g., `25`, `59`, `50` (X12 `SV101-4`).
- `quantity` — int ≥1.
- `unit_price` — float USD.
- `billed_amount` — float = quantity × unit_price.
- `allowed_amount` — float, nullable until adjudication (from Provider.allowed_schedule or fee schedule).
- `paid_amount` — float, nullable.
- `patient_responsibility` — float, nullable (deductible + coinsurance/copay applied to line).
- `line_status` — string: `pending|paid|denied|bundled|reduced`.
- `adjustments` — list of objects `{group_code, reason_code(CARC), amount}` (X12 835 `CAS`).
- `remark_codes` — list of RARC strings (835 `LQ HE`).

### 3.6 Adjudication
The payer's decision record (FHIR `ClaimResponse`).
- `adjudication_id` — string, prefix `ADJ-`, immutable.
- `claim_id` — FK (ClaimResponse.request).
- `status` — string: `draft|active|cancelled|entered-in-error` (FHIR ClaimResponse.status).
- `outcome` — string: `queued|complete|error|partial` (FHIR ClaimResponse.outcome).
- `disposition` — string, human message (FHIR ClaimResponse.disposition).
- `use` — string: `claim|predetermination|preauthorization` (FHIR ClaimResponse.use).
- `created` — ISO datetime.
- `total_billed`, `total_allowed`, `total_paid`, `total_patient_responsibility` — floats.
- `totals` — list of `{category, amount}` (FHIR ClaimResponse.total; e.g., submitted, allowed, deductible, coinsurance, copay, benefit payable).
- `payment` — object `{type, amount, date, identifier}` (FHIR ClaimResponse.payment).
- `process_notes` — list of `{number, type, text}` (FHIR ClaimResponse.processNote).
- `errors` — list of `{line_number, code}` (FHIR ClaimResponse.error).

### 3.7 Remittance
The provider-facing payment/denial advice (X12 835, 005010X221A1).
- `remit_id` — string, prefix `RMT-`, immutable.
- `provider_id` — FK.
- `payment_method` — string: `EFT|check` (BPR01; CMS Ch.24 §60.5 EFT).
- `payment_amount` — float, total of BPR02.
- `check_or_trace_number` — string (TRN02).
- `payment_date` — ISO date (payment floor: EFT authorization after 14/29-day clean-claim window — CMS Ch.24 §60.5.1).
- `claim_payments` — list of objects: `{patient_control_number, claim_status_code, charge_amount, payment_amount, patient_responsibility, claim_pica, claim_fica}` (CLP01–CLP09), each with `service_lines` (`SVC`: procedure, charge, paid, line control number) and `adjustments` (`CAS`).

### 3.8 Appeal
Post-determination dispute (healthcare.gov internal appeals; CMS CCIIO; Muni appeal deadlines).
- `appeal_id` — string, prefix `APL-`, immutable.
- `claim_id` — FK.
- `filed_date` — ISO date, auto.
- `appeal_deadline` — ISO date = denial_notice_date + Plan.appeal_days. **Late appeals are rejected without merits review** (Muni Health: "missing an appeal deadline… results in automatic rejection").
- `type` — string: `internal|external`.
- `status` — string: `filed|under_review|upheld|partially_reversed|reversed|deemed_exhausted`.
- `grounds` — string, e.g., `coding_error|medical_necessity|timely_filing_proof|benefit_coverage`.
- `decision_date` — ISO date, nullable; must be within SLA (30 days pre-service / 60 days post-service / 72h expedited — healthcare.gov, CMS CCIIO).
- `expedited` — boolean, default false (72-hour track).

### 3.9 PriorAuthorization
Coverage authorization for auth-required services (HealthBridge `submit_prior_auth` mirror; FHIR Claim use=preauthorization).
- `pa_id` — string, prefix `PA-`, immutable.
- `member_id`, `provider_id` — FKs.
- `service_codes` — list of CPT/HCPCS.
- `status` — string: `approved|denied|pended|expired`.
- `decision_date`, `valid_from`, `valid_to` — ISO dates.
- Missing/expired PA on an auth-required line → line denial (CARC `CO-204`-family; Mirra: "authorization gaps recur").

## 4. Tools
Tool contracts follow the FHIR R4 financial API shape and the X12 transaction flow (837 in → 277CA/999 ack → 835 out). Error conventions mirror HealthBridge (`NotFoundError`, `InvalidParameterError`, `InvalidStateError`, `ConflictError`).

1. **submit_claim** — `params: {member_id, provider_id, plan_id, claim_type, frequency_code, service_date, service_end_date?, place_of_service, diagnosis_codes[], prior_auth_ref?, lines:[{procedure_code, modifiers[], quantity, unit_price}], patient_control_number?, cob_primary_paid?}`. Validates referenced entities exist/active; creates Claim in `received`; runs front-end edits (§5.2). If edits pass → status `accepted`, assigns claim control number (like 277CA acceptance, CMS Ch.24 §50.3.1), returns Claim + `acknowledgment{level: accepted|accepted_with_errors|rejected, errors[]}`. If a front-end edit fails → `rejected` (not a denial; 277CA reject, VCA "rejection vs denial"). Raises `NotFoundError`/`InvalidParameterError`.

2. **get_claim** / **search_claims** — `params: {claim_id}` / `{status?, member_id?, provider_id?, date_from?, date_to?, page?, per_page?}`. Returns Claim with lines (FHIR GET/Search on Claim).

3. **check_eligibility** — `params: {member_id, service_date}`. Returns eligibility for the DOS: `{eligible, plan_id, plan_name, network, deductibles:{deductible_remaining, oop_remaining}}` (FHIR `CoverageEligibilityResponse`; HealthBridge `check_eligibility`). Raises `NotFoundError` if no active coverage on DOS.

4. **run_predetermination** — `params: {claim_id}`. Non-binding adjudication probe ("what-if" claim; FHIR Claim use=predetermination — "no payment will actually be made and no assurance is given"). Runs the full adjudication pipeline but **does not mutate accumulators or claim status**; returns an Adjudication with `use=predetermination` and a detailed `edit_report[]` listing each edit checked, hit/miss, and the resulting line-by-line allowed/paid/patient amounts. **This is the primary discovery tool for hidden rules.**

5. **adjudicate_claim** — `params: {claim_id, expedite?: boolean}`. Runs the final adjudication pipeline (§5.3), sets Claim.status to `paid|partial|denied` (or `pended`), updates member accumulators (deductible/OOP), creates Adjudication (`use=claim`) with CARC/RARC-coded adjustments and process notes, sets `denial_notice_date` when denied. Returns Adjudication. Raises `InvalidStateError` if not `accepted` or already adjudicated.

6. **pend_claim** / **release_claim** — `params: {claim_id, reason?}` / `{claim_id, decision_hint?}`. Manual-review queue (Medi-Cal "claims in suspense" for examiner review). `release_claim` re-runs adjudication.

7. **request_additional_info** — `params: {claim_id, requested_documents[], due_days?:7|10}`. Emulates the 837 `PWK` workflow (CMS Ch.24 §50.10: fax 7 days, mail 10 days); claim is held (counts as "dirty", waiting days do not count against payment floor — CMS Ch.24 §50.10.2.2). If documentation is not supplied before the window, the claim is adjudicated without it.

8. **supply_additional_info** — `params: {claim_id, documents[]}`. Satisfies a pending `request_additional_info`; releases the claim.

9. **void_claim** / **replace_claim** — `params: {claim_id, reason?}` / `{original_claim_id, lines[], ...}`. Sets frequency 8 (void) or 7 (replacement) on the original (VCA: corrected-claim frequency code 7); a paid claim that is voided is reversed and the payment recovered (835 claim status `22` Reversal of Previous Payment). Replacement re-runs adjudication.

10. **generate_remittance** — `params: {provider_id?, date?}`. Bundles all adjudicated (paid/partial/denied) claims since last run into a Remittance (835: `BPR`, `TRN`, one `CLP` per claim, `SVC` per line, `CAS` adjustments, `LQ HE` remark codes). Returns Remittance. **Only finalized claims appear**; pended claims are excluded.

11. **get_remittance** — `params: {remit_id}`. Returns the Remittance plus a rendered EOB-style summary per member (FHIR `ExplanationOfBenefit` — patient-facing combination of Claim + ClaimResponse).

12. **file_appeal** — `params: {claim_id, grounds, justification?, expedited?: false}`. Creates Appeal if `filed_date ≤ appeal_deadline` (else raises `AppealDeadlineExceededError` — automatic rejection without merits, Muni Health). Sets Claim.status → `appealed`. Returns Appeal.

13. **decide_appeal** — `params: {appeal_id, decision: upheld|partially_reversed|reversed, rationale?}`. Enforces decision SLA (30/60/72h; if the deadline is missed the appeal is `deemed_exhausted` and moves to external review — 29 CFR 2560.503-1). On `reversed`/`partially_reversed`, re-adjudicates the claim (correcting the offending edit cause), reverses prior payment if any, and regenerates remittance.

14. **escalate_external_review** — `params: {appeal_id}`. After internal denial, within 60 days (CMS CCIIO; PA guidance 4 months), routes to an independent review organization. IRO decision is binding on the plan (PA Insurance Dept; CMS CCIIO: "Your insurer is required by law to accept the external reviewer's decision"). If the IRO overturns → claim must be paid.

15. **view_member_accumulators** — `params: {member_id}`. Returns current deductible_remaining / oop_remaining / year-to-date totals (HealthBridge Coverage fields; required to verify benefit math).

16. **view_edit_log** — `params: {claim_id}`. Returns the ordered list of edits applied during adjudication: `{edit_name, line_number?, result: pass|flag, reason_code?, description}` (mirrors payer claim-editing policies: Community Health Options ClaimsXten rules; Mirra 40M-rule scrubbing). Read-only.

## 5. State & Rules

### 5.1 Claim lifecycle (state machine)
```
received → accepted → pended ⇄ accepted → adjudicated → paid | partial | denied
accepted → rejected            (front-end edit failure; never enters adjudication)
paid/partial/denied → voided   (frequency 8)
denied → appealed → under_review → upheld | partially_reversed | reversed → (external_review if still denied)
paid → reversed                (via void or appeal reversal; 835 status 22)
```
Transitions are validated; illegal transitions raise `InvalidStateTransitionError`.

### 5.2 Front-end edits (rejection, not denial — 277CA level, VCA "rejection vs denial")
1. **Member validity**: member exists & active on DOS (Medi-Cal recipient-eligibility edit). Fail → reject.
2. **Provider validity**: NPI exists & active; taxonomy present (CMS HPTC).
3. **Code validity**: procedure code and diagnosis codes exist in reference data; ICD-10 valid for DOS (CMS Ch.24 CCEM code-set edits).
4. **Diagnosis-procedure compatibility**: procedure requires ≥1 diagnosis; primary diagnosis present (Medi-Cal procedure/diagnosis compatibility edit).
5. **Duplicate**: same provider + member + DOS + procedure already processed → reject with `CO-18` (Exact duplicate) before adjudication.
6. **Modifier validity**: modifier exists and is legal for the code (ClaimsXten Modifier-to-Procedure rule).
7. **Date validity**: service date not in future; service_end ≥ service_start.

### 5.3 Adjudication pipeline (order of operations; LlamaIndex 5-stage model)
For each line, in order, until paid/denied:
1. **Eligibility**: member active on DOS (else line denial `CO-31` — patient cannot be identified as insured / eligibility failure).
2. **Timely filing**: `received_date − service_end_date ≤ plan.timely_filing_days`; else line/claim denial **`CO-29`** (time limit expired). Medicare analog: 1 year (CMS); Medi-Cal 6-month limit with 75%/50% reductions.
3. **Benefit coverage**: service category ∈ plan.covered_categories; else **`CO-204`** (not covered under benefit plan).
4. **Prior authorization**: if category ∈ plan.requires_auth_categories and no matching approved, in-window PriorAuthorization → denial (missing authorization; Mirra authorization-complexity). Denial via **`CO-204`** or `CO-50`-family with RARC `N432` (missing PA).
5. **Medical necessity gate (hidden)**: certain diagnosis-code + procedure-code combinations are non-covered for this plan (e.g., imaging for low-back pain without red flags) → **`CO-50`** (not deemed medically necessary).
6. **Pricing**: `allowed_amount = provider.allowed_schedule[procedure]` (contracted rate); if billed > allowed, reduction **`CO-45`** (charge exceeds fee schedule/contract); if no contract, allowed = billed × 0.7 (parity rule, illustrative).
7. **Medical edits (hidden tables) — NCCI-style**:
   - **Bundling (NCCI pair)**: two codes in the pair table on same DOS → component line denied **`CO-97`** (payment included in another service/procedure).
   - **Mutually exclusive**: pair in the mutually-exclusive table → **`OA-23`**.
   - **Add-on without base**: add-on code without its base code → denied (ClaimsXten Add-on Code without Base Code).
   - **Base code quantity >1**: base code billed qty>1 instead of add-on → denied beyond 1 (ClaimsXten Base Code Quantity).
   - **Bilateral double-bill**: same code twice on same DOS where first used `-50` → second denied (ClaimsXten Bilateral rule).
   - **Age/gender mismatch**: code range excludes member age/gender → denied (ClaimsXten Age/Gender rule).
   - **Frequency/MUE**: same "single" code > once per DOS → denied (Frequency Validation / Medically Unlikely Edits).
   - **Global surgery period**: E&M within global period of a surgery by same provider → denied (ClaimsXten Pre-Op/Post-Op and Same-Day Visit rules; MPPR).
   - **Multiple-procedure reduction**: second surgery 50% of allowed (CMS multiple surgery rule; Pay Percent Multiple Surgeries) → reduction **`CO-59`**.
   - **Modifier 25/59 misuse**: E&M with `25` without a separately identifiable service; `59` with mutually exclusive codes → denial.
8. **COB (secondary claims)**: if `cob_primary_paid > 0`, apply primary adjudication (835 `CAS CO-23`); pay only the lesser of (remaining allowed − patient share) and (allowed − primary_paid).
9. **Patient cost-share math** (order per benefit design): apply **deductible** first (**`PR-1`**), then **coinsurance/copay** (**`PR-2`**/**`PR-3`**), capped by **out-of-pocket max**; member-paid amounts decrement accumulators; plan pays `allowed − patient_responsibility`.
10. **Determination**: all lines paid → `paid`; some → `partial`; all denied → `denied`; any ambiguity → `pended` for examiner.

### 5.4 Accumulator rules
- Deductible consumed before coinsurance; OOP max caps member liability; accumulators reset at plan-year boundary (HealthBridge Coverage semantics).
- `run_predetermination` never mutates accumulators; only `adjudicate_claim` (use=claim) does (FHIR: "Only an actual claim may be expected to result in actual payment").
- Improper payments are measured against hidden truth: overpaying (paying a claim a hidden edit should have denied) and underpaying both reduce the accuracy score.

### 5.5 Temporal / SLA rules
- **Prompt payment**: adjudicate accepted claims within 14 days (electronic) / 29 days (paper) for the Medicare analog, 30 days for commercial clean claims (CMS; VCA); overdue claims accrue interest penalties that reduce score.
- **Appeal filing**: within Plan.appeal_days (180 default) of the denial notice; deadline computed from the printed notice date, calendar days (Muni).
- **Appeal decision**: 30 days pre-service / 60 days post-service / 72h expedited (healthcare.gov; CMS CCIIO). Missed → `deemed_exhausted` → external review.
- **External review**: file within 60 days of final internal denial (CMS CCIIO); IRO decides ≤ 45–60 days; IRO decision binding on the plan.
- **Documentation (PWK)**: 7 days fax / 10 days mail (CMS Ch.24 §50.10.2.1); late documentation not considered.

### 5.6 Duplicate & correction rules
- Frequency 1 claims duplicate-checked; frequency 7 replacement must reference an original; frequency 8 void reverses payment (835 status `22`/`29`).

## 6. Reference Data
Ship these lookup tables (10–20 realistic entries each). Hidden subsets marked **HIDDEN** are not displayed to the agent and must be discovered via `run_predetermination`/`view_edit_log`.

### 6.1 Plans (visible)
| plan_id | name | type | deductible | coinsurance | oop_max | copays (office/specialist/urgent/ER) | timely_filing_days | appeal_days | auth categories |
|---|---|---|---|---|---|---|---|---|---|
| PLN-01 | Cascadia Bronze HMO | hmo | 6000 | 0.30 | 8700 | 40/70/90/400 | 90 | 180 | imaging, surgery |
| PLN-02 | Cascadia Silver PPO | ppo | 2000 | 0.20 | 6000 | 30/60/75/300 | 180 | 180 | imaging, surgery |
| PLN-03 | Cascadia Gold PPO | ppo | 1000 | 0.10 | 4000 | 20/45/60/250 | 365 | 180 | surgery |
| PLN-04 | Meridian Plus | epo | 3000 | 0.25 | 6500 | 35/65/80/350 | 90 | 90 | imaging, surgery |
| PLN-05 | Coastal Medicare | medicare | 0 | 0.20 | 5000 | 0/0/50/200 | 365 | 60 | surgery |

### 6.2 Providers (visible)
| provider_id | name | npi | taxonomy | contract | allowed (99213 / 99214 / 99203 / 93000 / 36415 / 81001 / 20610) |
|---|---|---|---|---|---|
| PRV-01 | Lakeside Family Practice | 1000000001 | 207Q00000X | participating | 75 / 110 / 100 / 25 / 3 / 8 / 60 |
| PRV-02 | Northgate Cardiology | 1000000002 | 207RC0000X | participating | 75 / 110 / 100 / 25 / 3 / 8 / 60 |
| PRV-03 | Harbor Imaging | 1000000003 | 2085R0202X | participating | — / — / — / 25 / 3 / — / — |
| PRV-04 | Summit Orthopedics | 1000000004 | 207X00000X | non-participating | 52 / 77 / 70 / — / — / — / 42 |
| PRV-05 | Bayview Urgent Care | 1000000005 | 207Q00000X | participating | 75 / 110 / 100 / — / — / — / — |

### 6.3 Procedure catalog (visible)
| code | name | category | add_on | base_of | age_min/max | gender | qty_per_dos |
|---|---|---|---|---|---|---|---|
| 99213 | Office visit, est. level 3 | office_visit | no | — | — | — | 1 |
| 99214 | Office visit, est. level 4 | office_visit | no | — | — | — | 1 |
| 99203 | Office visit, new level 3 | office_visit | no | — | — | — | 1 |
| 99211 | Office visit, nurse level 1 | office_visit | no | — | — | — | 1 |
| 99285 | ER visit, level 5 | emergency | no | — | — | — | 1 |
| 93000 | ECG, complete | imaging | no | — | — | — | 1 |
| 93005 | ECG, tracing only | imaging | no | 93000 | — | — | 1 |
| 36415 | Venipuncture | lab | no | — | — | — | 1 |
| 81001 | Urinalysis, automated w/scope | lab | no | — | — | — | 1 |
| 81002 | Urinalysis, automated w/o scope | lab | no | — | — | — | 1 |
| 20610 | Joint injection | surgery | no | — | — | — | 1 |
| 12002 | Wound repair 2.6-7.5cm | surgery | no | — | — | — | 1 |
| 99238 | Hospital discharge day | inpatient | no | — | — | — | 1 |
| 99291 | Critical care, first hour | emergency | no | — | — | — | 1 |
| 99232 | Subsequent hospital care | inpatient | no | — | — | — | 1 |
| 96372 | Therapeutic injection | surgery | no | — | — | — | 1 |

### 6.4 ICD-10 diagnoses (visible)
E11.9 Type 2 diabetes; I10 Hypertension; J06.9 Acute URI; M54.5 Low back pain; R10.9 Abdominal pain; N39.0 UTI; M25.50 Joint pain; G43.909 Migraine; R51 Headache; J45.909 Asthma; F41.9 Anxiety; R05 Cough; M17.9 Knee osteoarthritis; I20.9 Angina; R07.9 Chest pain; K21.9 GERD; H10.9 Conjunctivitis; L20.9 Atopic dermatitis.

### 6.5 Medical-edit tables — **HIDDEN** (discover via probing)
- **NCCI bundle pairs**: `93005` ⊂ `93000` (ECG components); `81002` ⊂ `81001` (urinalysis components); `99211` with `99213` same DOS, same provider (nurse visit bundled into E&M); `96372` with `20610` same session (injection integral to joint injection).
- **Mutually exclusive pairs**: `12002` with `12001` same DOS (two wound-repair tiers); `99291` with `99232` same DOS (critical care vs subsequent care).
- **Medical-necessity gates**: `M54.5` (low back pain) + imaging code `72148` → not covered absent red-flag diagnosis; `R51` (headache) + `70450` CT head → `CO-50`.
- **Modifier rules**: `25` requires a separately identifiable E&M beyond the procedure; `59` disallowed on mutually exclusive pairs; `50` requires a bilateral-capable code.

### 6.6 CARC (Claim Adjustment Reason Codes) — visible reference
| group | code | text (source) |
|---|---|---|
| PR | 1 | Deductible amount |
| PR | 2 | Coinsurance amount |
| PR | 3 | Co-payment amount |
| CO | 4 | Procedure code inconsistent with modifier used / modifier required |
| CO | 16 | Claim/service lacks information needed for adjudication |
| CO | 18 | Exact duplicate claim/service |
| CO | 23 | Impact of prior payer(s) adjudication (COB) |
| CO | 29 | Time limit for filing has expired |
| CO | 45 | Charge exceeds fee schedule/maximum allowable or contracted fee arrangement |
| CO | 50 | These are non-covered services because not deemed a medical necessity |
| CO | 59 | Processed based on multiple or concurrent procedure rules |
| CO | 96 | Non-covered charge(s) (CMS Ch.24 §90.5.3) |
| CO | 97 | Payment included in the allowance for another service/procedure (bundling) |
| CO | 109 | Claim/service not covered by this payer/contractor — send to correct payer |
| CO | 119 | Benefit maximum for this period reached |
| CO | 204 | This service/equipment/drug not covered under patient's benefit plan |
| OA | 23 | Mutually exclusive procedure codes |
| OA | 252 | (appears in sample denial remittance; group OA) |
| CR | 1 | Correction to a prior claim payment/reversal |

### 6.7 RARC (Remittance Advice Remark Codes) — visible reference
M50 missing/incomplete/invalid medical records; M51 missing/incomplete/invalid informed consent; M129 missing treating physician signature; N30 member ID and name do not match; N432 missing prior authorization; M143 services related to hospital-acquired condition not covered (seen in sample 835); M117 not covered unless submitted by electronic claim; MA44 no appeal rights (CMS Ch.24 §90.5.3); N386 decision based on documentation review.

### 6.8 835 claim status codes (CLP02) — visible reference
`1` Processed as Primary; `2` Processed as Secondary; `3` Processed as Tertiary; `4` Denied; `19` Processed as Primary, forwarded; `22` Reversal of Previous Payment; `23` Not Our Claim; `25` Predetermination Pricing Only; `27` Reviewed (Appeal); `29` Reversed; `30` Resubmitted Claim; `34` Rebill.

## 7. Response Examples
Verbatim contracts from authoritative sources, with environment adaptation annotated.

### 7.1 `submit_claim` (accepted) — 277CA-style acknowledgment + Claim
```json
{
  "claim_id": "CLM-1042",
  "patient_control_number": "PATACCT1042",
  "status": "accepted",
  "received_date": "2026-03-02",
  "acknowledgment": {
    "level": "accepted",
    "claim_control_number": "CLM-1042",
    "note": "Claim accepted; assigned control number per front-end processing (CMS Ch.24 §50.3.1)."
  },
  "lines": [
    {"line_number": 1, "procedure_code": "99213", "modifiers": [], "billed_amount": 150.00},
    {"line_number": 2, "procedure_code": "36415", "modifiers": [], "billed_amount": 5.00}
  ]
}
```
(Shape: FHIR `Claim` creation response + 277CA claim acknowledgment; `CLM01` patient control number correlation per X12.)

### 7.2 `run_predetermination` / `adjudicate_claim` — ClaimResponse (FHIR R4 JSON template, abridged; source: hl7.org/fhir/R4/claimresponse.html)
```json
{
  "resourceType": "ClaimResponse",
  "status": "active",
  "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/claim-type", "code": "professional"}]},
  "use": "claim",
  "patient": {"reference": "Member/MBR-1007"},
  "created": "2026-03-02T14:03:00Z",
  "insurer": {"reference": "Organization/ORG-CASCADIA"},
  "request": {"reference": "Claim/CLM-1042"},
  "outcome": "partial",
  "disposition": "Line 1 paid at allowed amount less deductible; line 2 bundled into line 1 per NCCI edit.",
  "item": [
    {
      "itemSequence": 1,
      "adjudication": [
        {"category": {"coding": [{"code": "submitted"}]}, "amount": {"value": 150.00, "currency": "USD"}},
        {"category": {"coding": [{"code": "eligible"}]}, "amount": {"value": 75.00, "currency": "USD"}},
        {"category": {"coding": [{"code": "deductible"}]}, "amount": {"value": 55.00, "currency": "USD"},
         "reason": {"coding": [{"system": "http://x12.org/codes/claim-adjustment-reason-codes", "code": "PR-1"}]}},
        {"category": {"coding": [{"code": "benefit"}]}, "amount": {"value": 20.00, "currency": "USD"}}
      ]
    },
    {
      "itemSequence": 2,
      "adjudication": [
        {"category": {"coding": [{"code": "submitted"}]}, "amount": {"value": 5.00, "currency": "USD"}},
        {"category": {"coding": [{"code": "denied"}]}, "amount": {"value": 0, "currency": "USD"},
         "reason": {"coding": [{"system": "http://x12.org/codes/claim-adjustment-reason-codes", "code": "CO-97"}]}}
      ]
    }
  ],
  "total": [
    {"category": {"coding": [{"code": "submitted"}]}, "amount": {"value": 155.00, "currency": "USD"}},
    {"category": {"coding": [{"code": "eligible"}]}, "amount": {"value": 75.00, "currency": "USD"}},
    {"category": {"coding": [{"code": "benefit"}]}, "amount": {"value": 20.00, "currency": "USD"}}
  ],
  "payment": {"type": {"coding": [{"code": "partial"}]}, "amount": {"value": 20.00, "currency": "USD"},
              "date": "2026-03-09"},
  "processNote": [{"number": 1, "type": "display",
                   "text": "Venipuncture (36415) is included in the allowance for the E&M service (CO-97)."}],
  "insurance": [{"sequence": 1, "focal": true, "coverage": {"reference": "Coverage/COV-88"}}]
}
```

### 7.3 `generate_remittance` — authentic 835 denial (verbatim, Healthcare-Data-Insight example file `835-denial.dat`, provided via X12.org)
```
ISA*00*          *00*          *ZZ*SUBMITTERS ID  *ZZ*RECEIVERS ID   *200101*1253*^*00501*000000905*0*T*|~
GS*HP*SENDER CODE*RECEIVER CODE*20200101*0802*1*X*005010X221A1~
ST*835*10060875~
BPR*H*0*C*NON************20190816~
TRN*1*TRACE123*1234567890~
REF*EV*FAC~
DTM*405*20190827~
N1*PR*ANY PLAN USA~
N3*1 WALK THIS WAY~
N4*ANYCITY*OH*45209~
PER*CX**TE*8661112222~
PER*BL*EDI*TE*8002223333*EM*EDI.SUPPORT@ANYPAYER.COM~
PER*IC**UR*WWW.ANYPAYER.COM~
N1*PE*PROVIDER*XX*1123454567~
N3*2255 ANY ROAD~
N4*ANY CITY*CA*12211~
REF*TJ*123456789~
LX*1~
CLP*PATACCT*4*150*0**MC*CLAIMNUMBER*11*1~
NM1*QC*1*DOE*JOHN*N***MI*ABC123456789~
REF*EA*12345F~
DTM*050*20190209~
PER*CX*G CUSTOMER SERVICE DEPARTMENT*TE*8004074627~
AMT*AU*150~
SVC*HC|99213*150*0**1~
DTM*472*20190101~
CAS*OA*252*150~
REF*6R*1234~
REF*HPI*99123~
LQ*HE*M143~
SE*29*10060875~
GE*1*1~
IEA*1*000000905~
```
Environment adaptation note: the agent's `Remittance` entity renders this flat file as structured JSON (`CLP01` patient control number ↔ original claim's `CLM01`; `CLP02=4` denied; `CAS` carries group code + CARC + amount; `LQ HE` carries RARC; datainsight.health 835 documentation).

### 7.4 `file_appeal` + `decide_appeal`
```json
{
  "appeal_id": "APL-7",
  "claim_id": "CLM-1042",
  "filed_date": "2026-03-11",
  "appeal_deadline": "2026-08-30",
  "type": "internal",
  "status": "under_review",
  "grounds": "coding_error",
  "decision_sla": {"due_date": "2026-05-10", "basis": "60 days for services already received (healthcare.gov; CMS CCIIO)"}
}
```
`decide_appeal` with `decision: "reversed"` returns an updated Adjudication and a pending remittance reversal (835 status `29` Reversed).

### 7.5 `check_eligibility` — CoverageEligibilityResponse style
```json
{
  "eligible": true,
  "member_id": "MBR-1007",
  "service_date": "2026-02-15",
  "plan": {"plan_id": "PLN-02", "plan_name": "Cascadia Silver PPO", "network": "in-network"},
  "benefit_balances": {"deductible_remaining": 145.00, "oop_remaining": 6000.00},
  "note": "Eligibility verified as of date of service."
}
```

---
**Sources** (authoritative, for the implementer): HL7 FHIR R4 `Claim`, `ClaimResponse`, `ExplanationOfBenefit`, `CoverageEligibilityRequest/Response` (hl7.org/fhir/R4/); ASC X12 837 Professional (005010X222A1) & 835 Remittance (005010X221A1) TR3s (CMS IOM Pub. 100-04 Ch. 22/24; Stedi 837/835; datainsight.health 835 examples and `835-denial.dat`); CMS Medicare Claims Processing Manual Ch. 24 (EDI, 277CA/999, CCEM control numbers, PWK, payment floor, CARC/RARC code-set maintenance); CARC/RARC HIPAA code sets; NCCI and ClaimsXten-style claim-edit policies (Community Health Options outpatient/professional edits; Mirra HC adjudication steps); clean-claim definitions and prompt-pay/timely-filing rules (CMS; VCA; Medi-Cal claim-submission manual); appeals law and deadlines (healthcare.gov internal appeals; CMS CCIIO appeals fact sheet; 29 CFR 2560.503-1; Muni Health payer deadline guide; PA Insurance Dept external-review brochure); HealthBridge sketch (gap source: Coverage/prior-auth entities without a claims consumer).