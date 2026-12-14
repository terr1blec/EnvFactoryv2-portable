No search/extract tools were available for this run; every source named below is cited from my own knowledge of the named public documentation. Where I cannot vouch for an exact code list or field number, I say so explicitly rather than guessing.

## 1. Direction

`RxGate` — the one signed-in utilisation/safety officer's **clearance and prior-authorisation console** for a restricted specialty medication: prescriber-clearance verification, patient consent + contraindication screening, and a versioned, time-bounded prior authorisation that can be granted, amended, revoked and blocked by clinical safety holds. It fills the CareBridge gap between "a pharmacist has recommended a dose" and "a payer-certified authorisation exists that a pharmacy claim and a patient instruction may legally cite".

## 2. Overview

One operator (utilisation/safety officer at Cascade Valley Specialty Clinic) works a single case: `PAT-2026-0418` / `PLN-PAC-PPO26` / `MED-APIXABAN`. Two connected workflows: (a) **clearance** — verify `PRV-NEPH-104` (identity, licence, DEA/controlled-substance authority, specialty, clinic privileges), verify the patient's consent state and screen her allergy/problem graph against the apixaban monograph, producing an evidence-bearing clearance record; (b) **authorisation** — certify a time-bounded prior authorisation for a named dose band, 30-day fill, 60 tablets and a member cost-share cap, then amend it (new version, same reference) when the pinned dosing assessment is superseded, revoke it, or place/release a clinical safety hold.

Source grounding is split and this matters:

* **Verified public contract available**: CMS **NPPES NPI Registry API** (npi registry at `npiregistry.cms.hhs.gov/api`) is a real, credential-free, JSON GET API, and is the only genuine live-call shape in this member's domain. It returns NPI enumeration status and taxonomy, **not** board licensure, discipline, DEA registration or privileging.
* **Documented standard shapes**: HL7 **FHIR R4 (v4.0.1)** `Claim.use=preauthorization` / `ClaimResponse` (`outcome`, `preAuthRef`, `preAuthPeriod`), `Consent`, `MedicationRequest.status=on-hold`; the **Da Vinci Prior Authorization Support (PAS)** IG profiles these against X12 278; **X12 005010X217 (278 Health Care Services Review)** supplies the certification-action vocabulary; **NCPDP Telecommunication Standard vD.0** supplies the reason a PA must be quotable (PA number/type submitted with the claim); **NCPDP Formulary & Benefit** supplies the PA-required flag and copay tiers.
* **No public API**: DEA registration validation (DEA Diversion Control "active registrants" data, distributed via NTIS) has no public JSON endpoint — the DEA leg is a **simulator adaptation** using the documented DEA-number check-digit rule and 21 CFR 1301.13 registration logic.
* Gaps I cannot verify here and hand to Draft: exact X12 278 `HCR01` value list beyond the core codes; NCPDP field/reject-code numbers; Oregon statutory PA turnaround day counts.

Scope exclusions (stated once): no dispensing/pharmacy claim submission, no drug-utilisation reporting, no patient messaging, no clinical calculation — RxGate reads a dose and a CrCl from a pharmacist's **saved assessment reference** and never recomputes renal clearance. Every workflow below completes inside RxGate alone because the patient profile, prescriber registry, formulary/benefit rules, consent records, authorisations and holds all live in its own state; external references (`assessment_ref`, `SPEC-…`, review refs) are opaque strings the officer transcribes.

## 3. Entities

Six records. Consequential types/units preserved; local status catalogs, ID allocation and storage layout are left to Draft.

### E1 `PatientClearanceProfile` — read-only mirror used for screening
`patient_id` = `PAT-2026-0418`; name Elena Vance; `sex` `F`; `date_of_birth` `1958-03-14`; `age_years` `68` (the age-of-record at the encounter date — do not silently re-derive from DOB and current_time, because the renal band rule consumes exactly the declared age); `height_cm` `162.0`; `weight_kg` `64.0`; coverage `{plan_id: PLN-PAC-PPO26, member_id: MBR-884120, line_of_business: commercial PPO, tier: 3 for MED-APIXABAN}`; `attending_prescriber_id` `PRV-NEPH-104`; `clinical_pharmacist_id` `PRV-PHARM-208` (recorded, not a prescriber of record for this order).
Child lists: `allergies[]` `{substance, reaction, severity, status(active|inactive|entered-in-error), recorded_on}`; `problems[]` `{icd10_code, display, onset_date}`; `current_medications[]` `{medication_id, strength, frequency, source}`.
Opening content: **no apixaban allergy** (she is continuing therapy) and at least one unrelated documented allergy so the screen is non-trivial (e.g. iodinated contrast — urticaria/moderate); problems consistent with nephrology-cardiology care (e.g. `I48.91` atrial fibrillation, a CKD code, anaemia). Field constraints: numbers, not strings, for `height_cm`/`weight_kg`; `unit`-bearing values elsewhere carry their unit in the field name.
Ownership: RxGate holds its **own copy** for screening and exposes **no tool to edit clinical facts** — clinical corrections belong to the chart of record (ChartVault), so the officer cannot self-serve an allergy away. Draft must keep this seed consistent with the ecosystem's chart seed.

### E2 `PrescriberProfile` — the clearance subject
`prescriber_id` `PRV-NEPH-104`; display name; `specialty` (`Nephrology`); `npi` — 10 digits, Luhn-valid with the CMS `80840` prefix rule (CMS NPI standard); `state_license` `{state: "OR", number, expires_on}`; `dea` `{number, schedules[], expires_on}` **or `null`** — DEA numbers are 2 letters + 7 digits with the classic check digit `(d1+d3+d5) + 2×(d2+d4+d6) → last digit = d7`, and the `M`-prefix (mid-level practitioner) variant uses a different rule, so a validator must special-case it (21 CFR 1301.13 registration; schedules II–V); `privileges` `{medication_classes[], site}`; `status` `active|inactive`; `directory_status` (mirror of NPPES enumeration status); `last_verified_at`. Second seed `PRV-PHARM-208` (Clinical Pharmacy, exists but is not the prescriber of record here).
Note for Draft: seed NPI/licence values that satisfy the real format checks — they are RxGate-local private data (the shared wire identity stays `PRV-NEPH-104`) and must not be presented as verified vendor data.

### E3 `ClearanceVerification` — authorising evidence
`clearance_id`; `kind` `prescriber|treatment`; `subject_refs` `{patient_id?, prescriber_id?, medication_id?, plan_id?, assessment_ref?}`; `performed_at`; `valid_until`; `checks[]` `{name, result: pass|fail|not_applicable, detail}`; `outcome` `passed|failed`; `failure_codes[]`; `declared_inputs` (for treatment checks: `crcl_ml_min`, `age_years`, `weight_kg`, `scr_mg_dl`, `potassium_meq_l`, `specimen_id`, `dose_band`, `strength_mg`, `frequency`, `assessment_ref`). Immutable once written; a failed check is still recorded (it is evidence of refusal, and lets the officer see why).
`valid_until` is a **local policy choice**: end of the encounter day in `America/Los_Angeles` (i.e. `2026-07-21T07:00:00Z`), because credential/consent state can change overnight; real payers re-verify at decision time and do not publish a validity window.

### E4 `PatientConsentRecord`
`consent_id`; `patient_id`; `scope` closed set `{treatment, hipaa_use_disclosure, pharmacy_dispense}`; `status` (FHIR `Consent.status`): `active|inactive|rejected|entered-in-error`; `policy_rule`; `period` `{start, end}` (`end` may be `null` for treatment consent, must be present for a HIPAA authorisation — 45 CFR 164.508(c)(1)(iv)); `granted_at`; `recorded_at`; `evidence_ref`; `revocation` `{at, reason_code, note}` or `null`; `supersedes_consent_id` or `null`.
Opening content: one `active` `treatment` consent and one `active` `hipaa_use_disclosure` authorisation with `period.end` in 2027, so the main path's consent screen genuinely passes without fabricating consent at 10:20. `record_patient_consent` then serves renewal, replacement and the `consent_lapse` recovery path (see R4/R10).

### E5 `PriorAuthorization` — versioned, the authorisation fact RxGate owns
Stable `authorization_ref` (e.g. `PA-2026-0720-0001`) + `version` (1-based). Each version is an **immutable snapshot** with `status` `granted|superseded|revoked|expired` (`pended` optional and not used in the documented paths).
Fields: `patient_id`; `plan_id`; `member_id`; `medication_id` `MED-APIXABAN`; `dose_band` `standard|reduced`; `strength_mg` (`5.0`|`2.5`, decimal); `frequency` (`BID`); `days_supply` (`30`); `quantity` (`60`, tablets of the authorised strength); `copay_cap_usd` (`75.00`, 2-dp Decimal); `effective_from` / `effective_to` (local dates, `America/Los_Angeles`); `prescriber_id`; `assessment_ref` (opaque external reference to the pharmacist's saved assessment **version**, e.g. `DA-2026-0720-001-v2`); `prescriber_clearance_id`; `treatment_clearance_id`; `amendment` `{reason_code, supersedes_version, changed_fields[]}` or `null`; `revocation` `{at, reason_code, note}` or `null`; `decision_at`; `created_at`. Read-time computed: `is_effective_now`, `active_holds[]`.

### E6 `MedicationHold`
`hold_id`; `patient_id`; `medication_id`; optional `authorization_ref`; `severity` `blocking|advisory`; `reason_code` closed set `{specimen_integrity, lab_value_critical, renal_function_decline, allergy_contraindication, consent_lapse, prescriber_clearance_lapse, dosing_band_mismatch, duplicate_therapy, therapy_change, other}`; `evidence[]` `{ref, statement, value, unit}` (e.g. `{ref: "SPEC-2026-0720-A", statement: "potassium", value: 5.1, unit: "mEq/L"}`); `placed_at`; `review_by` (optional); `status` `placed|released`; `release` `{at, reason_code: evidence_superseded|consent_obtained|contraindication_excluded|clinical_judgement|placed_in_error, evidence[], note}` or `null`; `superseded_by_hold_id` or `null`.
A hold is an **independent safety fact**: it does not change, suspend or revoke an authorisation's status. FHIR analogue: `MedicationRequest.status = "on-hold"` with a coded `statusReason` (FHIR R4 MedicationRequest).

## 4. Tools

Prose capabilities with established preconditions/effects/refusals. Names are suggestions; Draft settles signatures, defaults and envelopes. All refusals are atomic — nothing persists on a refused call. External references (`assessment_ref`, specimen ids, review refs) are accepted as opaque strings with format checks only.

**Discovery**
1. `get_patient_clearance_profile(patient_id)` — returns E1 plus a derived screen summary (active consents, allergy count, apixaban-allergy flag). Needed to identify the case and to satisfy the operator's own review before any decision.
2. `lookup_formulary_coverage(medication_id, plan_id)` — returns the monograph facts and benefit rule from Reference Data: allowed strengths/bands, PA-required flag, tier, WAC, member cost-share rate/cap/basis, fill limit, required prescriber specialties, contraindications, monitoring labs (NCPDP Formulary & Benefit models exactly these: PA-required flag, tier, copay, quantity limit, days supply). Refuses `formulary_not_found`.
3. `list_prior_authorizations({patient_id?, medication_id?, plan_id?, status?, effective_on?})` and `get_prior_authorization(authorization_ref, {include_history: true})` — read back status, current version, all prior versions, active holds, and the cited clearance/assessment refs. These exist so that a downstream operator can obtain and re-read the reference RxGate issued, and so a correction path can prove prior versions stayed readable.
4. `list_medication_holds({patient_id?, medication_id?, status?})` / `get_medication_hold(hold_id)` — same reason for holds.
5. `get_clearance_verification(clearance_id)` — returns the exact recorded checks, declared inputs and `valid_until`; required for the officer (and any audit) to see *why* clearance passed or failed.

**Clearance writes**
6. `verify_prescriber_clearance(prescriber_id, {npi?, dea_number?, licence_number?, medication_id, plan_id})` → `ClearanceVerification(kind=prescriber)`. Performs: identifier **format** validation (NPI 10-digit Luhn with `80840` prefix; DEA check digit with `M`-prefix exception) *(adaptation — NPPES itself only resolves the NPI)*; NPPES-derived directory status must be active; state licence not expired at `current_time`; controlled-substance authority covers the drug's schedule — for `MED-APIXABAN` the schedule is **`null` (not a controlled substance)**, so the DEA leg returns `not_applicable` and must **not** be turned into a fabricated DEA requirement; specialty ∈ the monograph's required specialties; clinic privilege covers the medication class. Refusals: `invalid_identifier_format`, `prescriber_not_found`, `prescriber_inactive`, `licence_expired`, `specialty_mismatch`, `not_privileged`. Effects: writes E3; no authorisation state changes. Failed results are recorded and cannot be cited by a grant.
7. `check_treatment_clearance(patient_id, medication_id, plan_id, prescriber_id, {assessment_ref, crcl_ml_min, age_years, weight_kg, scr_mg_dl, potassium_meq_l, specimen_id, dose_band, strength_mg, frequency, days_supply})` → `ClearanceVerification(kind=treatment)`. Performs: (i) a **passed, unexpired prescriber clearance for the same prescriber+medication+plan** exists (`missing_predecessor` otherwise — this is what orders the brief's 10:20 sequence); (ii) active `treatment` consent covering the date (`consent_missing`), plus `hipaa_use_disclosure` state reported as advisory; (iii) allergy screen against the monograph (`contraindication_present` if the substance or a listed excipient is on the active allergy list); (iv) problem/contraindication screen against the monograph's contraindications (apixaban: active pathological bleeding; severe hypersensitivity to apixaban — Eliquis US prescribing information §4); (v) the **dose-band consistency edit** (R3) using the *declared* values from the assessment, never a recomputation; (vi) `member_id`/`plan_id` consistency (`member_plan_mismatch`). Effects: writes E3 with the declared inputs and `assessment_ref` stamped in.
8. `record_patient_consent(patient_id, scope, granted_at, policy_rule, evidence_ref, {period_start, period_end, supersedes_consent_id, status})` → new E4. Rules: `hipaa_use_disclosure` requires `period_end`; recording a replacement marks the prior record `inactive` and links `supersedes_consent_id` (never delete, never overwrite); a record entered in error is replaced by one with `status = entered-in-error` on the erroneous record. Refusals: `invalid_scope`, `missing_expiry_for_authorization`, `consent_overlap`. Note in the report, not the tool: disclosures to a health plan for payment are treatment/payment/operations disclosures that do **not** require a HIPAA authorisation (45 CFR 164.506); the clinic-policy bundle in the brief is preserved as scope `hipaa_use_disclosure` and screened as such.

**Prior-authorisation writes**
9. `grant_prior_authorization(patient_id, plan_id, member_id, medication_id, dose_band, strength_mg, frequency, days_supply, quantity, copay_cap_usd, effective_from, effective_to, prescriber_id, assessment_ref, treatment_clearance_id)` → new E5 version 1, `status=granted`, plus a generated `authorization_ref`. Validates: clearance verification exists, `passed`, unexpired and its stamped `assessment_ref` **equals** the grant's (`stale_evidence`); strength/band ∈ monograph (`medication_not_on_formulary` / `dose_band_mismatch`); `quantity = frequency × days_supply × 30` pattern i.e. 60 tablets for BID×30 (`quantity_mismatch`); `days_supply = 30` under this plan's fill limit (`fill_limit_exceeded`); `copay_cap_usd = min(rate × WAC, cap) = min(0.20 × 540.00, 75.00) = 75.00` and never above the plan cap (`copay_cap_exceeded`); `effective_from < effective_to` and `current_time ≤ effective_to` (`invalid_window`); `effective_from` not earlier than the cited assessment's declared decision date (`assessment_predates_window`); no other `granted` authorisation for the same patient+medication+plan (`duplicate_active_authorization`); no `blocking` hold on the same patient+medication (`blocking_hold_present` — release it first). Returns the authorisation plus `active_holds` so the officer sees advisories.
10. `amend_prior_authorization(authorization_ref, version, reason_code, changed_fields, {new values…, assessment_ref, treatment_clearance_id})` → version n+1, `status=granted`; version n becomes `superseded`. Same validations as grant, re-run against the **new** clearance/assessment, plus: the target version must be the **current** version and `granted` (`not_current_version`; `authorization_expired`; `authorization_revoked`); identity fields `patient_id`/`plan_id`/`member_id`/`medication_id` are **immutable across versions** (`identity_mismatch` → revoke and re-grant instead). `reason_code` closed set `{evidence_superseded, dose_band_change, window_change, benefit_change, prescriber_change, correction_of_error}`. `active_holds` are surfaced but do not block amendment (the documented correction path releases the hold and then amends; blocking only applies to fresh certification).
11. `revoke_prior_authorization(authorization_ref, version, reason_code, effective_at, note)` → current version `status=revoked`, terminal, record retained; `reason_code` closed set `{clinical, patient_request, prescriber_request, payer_retro_termination, replaced_by_new_request, entered_in_error}`. Refuses `not_current_version` and already-revoked/superseded versions. Returns `downstream_action_required` (a *flag*, not a message): any pharmacy advisory or patient instruction citing this authorisation must be withdrawn/superseded by the coordinator; RxGate never touches that message and owns no patient-facing field.

**Hold writes**
12. `place_medication_hold(patient_id, medication_id, reason_code, severity, evidence[], {authorization_ref, review_by, note})` → new E6, `status=placed`. Allowed regardless of authorisation state (a hold is a safety fact, not an authorisation state). Refuses missing evidence for `specimen_integrity`/`lab_value_critical`/`dosing_band_mismatch` and a duplicate identical open hold (`duplicate_hold`).
13. `release_medication_hold(hold_id, reason_code, evidence[], note)` → `status=released` with at/after-`placed_at` timestamp. Refuses `hold_already_released`, `release_before_placement`, and **contradictory release evidence**: a `specimen_integrity` hold cannot be released citing the same flagged specimen; a `lab_value_critical` hold cannot be released citing the same value that created it — release must cite the superseding evidence (reconciled specimen, superseding assessment version, renewed consent). This is the mechanism that stops a known-wrong predecessor fact from being papered over.

## 5. State & Rules

**R1 Ordering (sourced pattern, local enforcement).** `prescriber clearance → treatment clearance → grant → amend/revoke`; a hold may be placed at any point. Each downstream step cites the upstream record id, and a grant whose cited clearance is expired at `current_time` is refused (`missing_predecessor`/`stale_evidence`). Da Vinci PAS/X12 278 model the same shape: a `Claim(use=preauthorization)` request, a `ClaimResponse` carrying `outcome` and `preAuthRef`/`preAuthPeriod`; PAS is scoped to the initial request, so amendment and revocation as first-class versioned operations are an **ecosystem adaptation** and should be labelled as such.

**R2 Evidence pinning / no stale certification.** Every clearance stamps `assessment_ref` and declared clinical inputs; a grant must cite a clearance whose `assessment_ref` matches its own. When ClinicalCalc supersedes an assessment, the officer must re-run `check_treatment_clearance` and `amend_prior_authorization`; re-using the old reference is refused. A superseded assessment reference is never silently accepted.

**R3 Dose-band utilisation edit — brief-fixed rule, and a documented divergence.** The plan/clinic rule applied by RxGate on declared values: reduced band `2.5 mg BID` if `CrCl < 30.0 mL/min` **OR** at least 2 of `{age ≥ 80 years, weight ≤ 60.0 kg, serum_creatinine ≥ 1.5 mg/dL}`; otherwise standard `5.0 mg BID`. Boundaries are inclusive (`=80`, `=60.0`, `=1.5`, `=30.0 mL/min` is *not* reduced by the CrCl leg). **Divergence to record explicitly:** the US prescribing information for Eliquis (apixaban) reduces the AF dose to 2.5 mg BID only on **≥2 of the three ABC criteria** and does not use `CrCl < 30` as an alternative trigger (§2.5), while `CrCl < 30`-based reduction appears in narrower contexts. On the reconciled or hemolysed specimen Elena meets **1 of 3** ABC criteria (only SCr), so a label-only decision would be **5.0 mg BID**, whereas the brief's clinic rule (CrCl 27.9 or 25.9 < 30.0) mandates **2.5 mg BID**. The brief's rule is fixed and must be implemented as **clinic/plan policy** (`policy_source: clinic protocol`) — do not weaken it, and do not present it as the FDA label. The RxGate edit therefore enforces the clinic rule and records which leg fired.

**R4 Consent.** Consent must be `active` and its `period` must contain the requested `effective_from`; a `hipaa_use_disclosure` record without `period_end` is invalid (45 CFR 164.508(c)(1)(iv) requires an expiration); the patient's right to revoke (164.508(c)(1)(v)) is represented by the `revocation` block plus replacement-by-new-record, never deletion. A lapse → `check_treatment_clearance` fails `consent_missing` → optional `place_medication_hold(reason_code=consent_lapse)` → `record_patient_consent` renewal → re-check → `release_medication_hold(reason_code=consent_obtained)`. That is RxGate's self-contained recovery path.

**R5 Prescriber currency.** Credential validity is evaluated at decision time (`current_time`). A licence/DEA/privilege that expires *inside* the authorisation window is surfaced as a warning on the authorisation, not a refusal — **local choice**; real payers vary and often re-verify at fill.

**R6 Benefit arithmetic.** Tier-3 specialty, `20%` of `540.00 USD` = `108.00 USD`, capped to `75.00 USD` per 30-day fill, once a PA is granted. `copay_cap_usd` is a decimal USD value with 2 dp; WAC is the monthly figure. RxGate is authoritative for the benefit cap; the pharmacist's figure is an estimate and the two should agree, but disagreement is not an RxGate refusal reason beyond `copay_cap_exceeded`.

**R7 Corrections of mistaken references.** Wrong `member_id` (e.g. transposing `MBR-884120`) → `member_plan_mismatch`; wrong patient → `patient_mismatch`; stale or superseded `assessment_ref` → `stale_evidence`; `effective_from` back-dated before the assessment → `assessment_predates_window`; end-before-start → `invalid_window`. None of these mutate state, and none may be "fixed" by amending identity fields — revoke and re-grant. There is no draft persistence: a refused grant leaves no authorisation.

**R8 Amendment semantics.** Amendment = new version, same `authorization_ref`, new `authorization_number` only if Draft chooses (note the real-world ambiguity: payers commonly issue a new certification number for a changed certification; keeping one stable reference is an ecosystem convenience so the instruction can cite "the same authorisation, version n+1"). Prior versions stay readable and immutable; `changed_fields` records what moved (band, window, cap, assessment, prescriber).

**R9 Revocation.** Terminal for that version, effective at a stated time, reason-coded, retained for audit; a replacement is a fresh grant. Revocation does not delete downstream obligations: return a `downstream_action_required` flag naming the authorisation/version, and never emit patient-facing content.

**R10 Holds.** Independent of authorisation status; `blocking` severity blocks fresh `grant` but not `amend`/`revoke`; release requires at/after `placed_at`, a reason code and non-contradictory evidence; double release and release-before-placement refused; a hold placed in error is released with `placed_in_error` and a note (an immutable-evidence successor path, not deletion).

**R11 Time.** `current_time` default `2026-07-20T16:00:00Z` = `09:00` PDT; all date arithmetic in `America/Los_Angeles`; `effective_from`/`effective_to` are local calendar dates treated as inclusive; expiry is evaluated against `current_time` (`status` reads `expired` past `effective_to`, never auto-deleted). **Local default / unverified**: a 30-day window (`effective_from` `2026-07-20`, `effective_to` `2026-08-18`); real payers typically certify chronic anticoagulation for 6–12 months with a per-fill limit, so Draft should treat the window as an explicit input with this default and label it local. No invented clock skew, no future-dated opening events.

**R12 Opening state.** At `09:00` local no authorisation, no hold, no clearance verification exists; patient profile, prescriber profiles, formulary/benefit reference and the pre-existing consent records are the only records. Everything else must be produced by tools at their proper times.

**R13 Source status of rules.** Sourced: NPI/DEA identifier formats; FHIR vocabularies (`ClaimResponse.status/outcome/use`, `Consent.status/scope/provision.type`, `MedicationRequest.status`); X12 278 certification actions; NCPDP requirement that a PA number and type accompany a claim; HIPAA authorisation elements; FDA contraindications. Simulator-local: clearance validity window, fill-limit refusal, blocking-hold-blocks-grant, back-dating refusal, currency-warning behaviour, 30-day default window, and the clinic's `CrCl < 30` reduction leg.

## 6. Reference Data

**Formulary monograph `MED-APIXABAN`** (needed by `lookup_formulary_coverage`, `check_treatment_clearance`, `grant_prior_authorization`) — 4 rows, not a catalogue:

| attribute | value |
|---|---|
| generic / brand / class | apixaban / Eliquis / direct factor Xa inhibitor (DOAC) |
| strengths, frequency, bands | `2.5 mg` and `5.0 mg` tablets; `BID`; standard `5.0 mg BID`, reduced `2.5 mg BID` (rule R3) |
| controlled schedule | `null` — not a federally controlled substance (drives DEA `not_applicable`) |
| contraindications / monitoring | active pathological bleeding; severe hypersensitivity to apixaban / serum creatinine, potassium, haemoglobin |

**Plan benefit rule `PLN-PAC-PPO26`** (Tier-3 specialty): PA required `true`; monthly WAC `540.00 USD`; cost share `20%` of WAC; cap `75.00 USD` per 30-day fill; fill limit `30` days; required prescriber specialties `{Nephrology, Cardiology}`; member `MBR-884120`.

**Prescriber registry seeds:** `PRV-NEPH-104` (Nephrology, NPI Luhn-valid, OR licence, DEA `null` or non-restricted, privileged for anticoagulants at Cascade Valley); `PRV-PHARM-208` (Clinical Pharmacy; present, not a prescriber of record for this order).

**Closed code lists** (state once; needed by validators): `PriorAuthorization.status` `{granted, superseded, revoked, expired}`; `MedicationHold.reason_code` (10 values, E6); `MedicationHold.severity` `{blocking, advisory}`; `release.reason_code` `{evidence_superseded, consent_obtained, contraindication_excluded, clinical_judgement, placed_in_error}`; `amendment.reason_code` `{evidence_superseded, dose_band_change, window_change, benefit_change, prescriber_change, correction_of_error}`; `revocation.reason_code` `{clinical, patient_request, prescriber_request, payer_retro_termination, replaced_by_new_request, entered_in_error}`; `Consent.scope` `{treatment, hipaa_use_disclosure, pharmacy_dispense}`.

**Arrival/update paths:** the formulary/benefit rows and prescriber registry are RxGate-owned static reference (no cross-member write path); the patient profile and consent records are RxGate-local mirrors/seeds that only `record_patient_consent` mutates; `assessment_ref`, specimen ids and review refs arrive as **transcribed external strings** on tool calls — they are not imported records and must not be treated as a shared ID scheme or a closed eligibility catalogue.

## 7. Response Examples

**(a) Verified public shape — NPPES NPI Registry API** (GET, JSON, no credential; documented at the NPPES API site). Values below are illustrative local seeds, structure is the documented one:

```json
{"result_count": 1,
 "results": [{
   "number": "1234567893",
   "enumeration_type": "NPI-1",
   "basic": {"first_name": "…", "last_name": "…", "credential": "MD",
             "status": "A", "enumeration_date": "2008-04-01", "last_updated": "2025-11-03"},
   "addresses": [{"country_code": "US", "state": "OR", "postal_code": "97201",
                  "address_purpose": "LOCATION"}],
   "taxonomies": [{"code": "207RN0300X", "desc": "Internal Medicine - Nephrology",
                   "primary": true, "state": "OR", "license": "MD…"}]}]}
```

Consequences RxGate must respect: `basic.status` and `taxonomies[].primary` are the only verified signals; there is **no** DEA, discipline, privileging or expiry field, so those checks are adaptations and must not be attributed to NPPES.

**(b) Documented R4 shape — `ClaimResponse` for a prior authorisation** (HL7 FHIR R4 v4.0.1, profiled by Da Vinci PAS; values are illustrative RxGate-local, not a vendor payload):

```json
{"resourceType": "ClaimResponse", "id": "…", "status": "active",
 "use": "preauthorization",
 "type":  {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/claim-type", "code": "pharmacy"}]},
 "patient": {"reference": "Patient/PAT-2026-0418"},
 "insurer": {"reference": "Organization/PLN-PAC-PPO26"},
 "requestor": {"reference": "Practitioner/PRV-NEPH-104"},
 "request": {"reference": "Claim/…"},
 "created": "2026-07-20",
 "outcome": "complete",
 "disposition": "Certified in total",
 "preAuthRef": ["PA-2026-0720-0001-v1"],
 "preAuthPeriod": {"start": "2026-07-20", "end": "2026-08-18"},
 "item": [{"itemSequence": 1,
           "adjudication": [{"category": {"coding": [{"code": "benefit"}]},
                             "amount": {"value": 75.00, "currency": "USD"}}]}]}
```

Consequential details to preserve: `status` vocabulary `{active, cancelled, draft, entered-in-error}` — a **revoked** certification is `cancelled`, which is why revocation must not delete the record; `outcome` `{queued, complete, error, partial}`; `preAuthRef` is a repeatable string and `preAuthPeriod` a Period; `adjudication.amount` is Money `{value, currency}`. The request side is `Claim` with `use=preauthorization`, `prescription` referencing a `MedicationRequest`, and `item.quantity`/`item.servicedDate`.

**(c) X12 278 certification actions** (005010X217, `HCR01`): `A1` certified in total, `A2` certified – partial, `A3` not certified, `A4` pended, `A6` modified, `CT` contact payer. I am confident in these six; the complete `HCR01` list should be re-checked before encoding, and Draft should map `grant → A1`, `amend → A6`, `revoke → cancelled ClaimResponse` rather than pretend to a 278 cancel transaction.

**(d) Local envelopes (authorisation record, version history, hold, error codes) are unverified and left entirely to Draft.** RxGate's own JSON must not mimic NPPES, ClaimResponse or a 278 body verbatim; keep the ecosystem-facing keys (`authorization_ref`, `version`, `status`, `medication_id`, `strength_mg`, `frequency`, `days_supply`, `quantity`, `copay_cap_usd`, `effective_from`, `effective_to`, `assessment_ref`, `patient_id`, `plan_id`, `member_id`, `prescriber_id`) as plain mapped values and keep routing/audit metadata outside them.

**Sources relied upon:** CMS NPPES NPI Registry API documentation and CMS NPI check-digit standard; HL7 FHIR R4 (v4.0.1) `Claim`, `ClaimResponse`, `Consent`, `MedicationRequest`, `Coverage`; Da Vinci Prior Authorization Support (PAS) IG (and its scope statement excluding update/cancel); X12 005010X217 Health Care Services Review (278); NCPDP Telecommunication Standard vD.0 and NCPDP Formulary & Benefit Standard (PA-required flag, tiers, quantity/days-supply limits; `461-EU` Prior Authorization Type Code and `462-EV` Prior Authorization Number Submitted — field numbers from my recollection of the vD.0 data dictionary, verify against a payer sheet); FDA Eliquis (apixaban) US prescribing information §2.5 and §4; 21 CFR 1301.13 and 1306.04 (DEA registration/schedules and corresponding responsibility); 45 CFR 164.506 and 164.508 (TPO disclosures; authorisation core elements incl. expiration and right to revoke); Oregon informed-consent statute ORS 677.097 and Oregon Medical Board rules (OAR ch. 847), with Oregon PA turnaround deadlines explicitly **unverified** here.