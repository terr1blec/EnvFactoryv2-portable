## 1. Direction

**DonorHospital** is the hospital-side organ-donation referral environment for the Lakeshore Organ Alliance. It makes the ICU liaison’s unsent referral, brain-death documentation, authorization record, submission, and withdrawal independently operable before any OPO, laboratory, transplant-center, or courier record exists.

## 2. Overview

A signed-in ICU donation liaison nurse at **Spectrum Butterworth Hospital (HOSP-GR-004)** in Grand Rapids manages donor referrals for the summer 2026 activity window. The core workflow is: maintain the opening draft referral **DR-2026-0142** for donor **DN-2026-0088**, correct any hospital-recorded value before first send, submit the fixed referral wire to OrganProcurement, and later withdraw a sent referral with a coded reason when the donor does not progress, authorization is withdrawn, a medical exclusion arises, or another reason applies. Readback must retain every wire value and distinguish the unsent draft from a sent referral.

The environment is limited to the hospital’s referral/authorization responsibility. It does **not** model clinical brain-death testing, HLA typing, organ allocation, recipient selection, transport, or transplant outcomes, and it has no receive operations or external registry calls. The closest real system is **UNOS DonorNet**, which is an OPO/transplant-center organ placement system rather than a public hospital-to-OPO referral API; no OpenAPI/Swagger or public vendor endpoint for this hospital referral transaction was verified. The shared LAO wire is therefore a simulator adaptation of the real hospital notification obligation, not a vendor API reproduction.

## 3. Entities

### DonorReferral

The hospital’s record of a potential organ-donor notification to OrganProcurement. It is the aggregate the liaison edits and the source of the fixed wire payload.

| Field | Type / unit | Contract |
|---|---|---|
| `referral_id` | string | Business key; immutable; unique. Examples use `DR-YYYY-NNNN`. |
| `donor_id` | string | Business key; immutable; examples use `DN-YYYY-NNNN`. One active non-terminal referral per donor. |
| `hospital_id` | string | Must be `HOSP-GR-004` (Spectrum Butterworth Hospital) in this member. |
| `patient_age` | integer, whole years | Donor age at referral. |
| `blood_type` | enum | One of the eight shared blood types. Hospital-recorded; not a laboratory confirmation. |
| `ventilator_since` | ISO 8601 UTC datetime | Start of mechanical ventilation. Must not follow the brain-death declaration or referral time. |
| `brain_death_declared_at` | ISO 8601 UTC datetime | Time the clinical brain-death determination was completed and documented. Required in this brain-death referral scope. |
| `authorization_status` | enum | `PENDING`, `AUTHORIZED`, or `DECLINED`. This is the recorded hospital authorization state, not the referral status. |
| `referral_time` | ISO 8601 UTC datetime | The hospital’s referral decision/documentation time. It is **not** the wire transmission time; local `sent_at` records transmission. This distinction reconciles the opening draft’s `2026-07-20T13:40:00Z` value with its unsent state at `14:00:00Z`. |
| `status` | enum | Shared referral status. DonorHospital uses `PENDING` for draft/sent referrals and `WITHDRAWN` after withdrawal. `ELIGIBLE` and `INELIGIBLE` are OPO-owned and must never be set locally. |
| `submission_state` | local enum | `DRAFT`, `SENT`, or `DISCARDED`. Not a wire field. Distinguishes an unsent draft from a sent referral that still has `status: PENDING`. |
| `sent_at` | UTC datetime, nullable | Local audit timestamp of successful wire submission; absent from the wire. |
| `withdrawn_at` | UTC datetime, nullable | Local projection of the withdrawal event; also carried in the withdrawal wire. |
| `created_at`, `updated_at` | UTC datetime | Local audit metadata. |

Relationships: one donor subject, one hospital reference, zero or one authorization evidence record, zero or one brain-death documentation record, and zero or one withdrawal event. The opening record is handoff 1 exactly, in `DRAFT` state, with all wire values preserved; `sent_at` and `withdrawn_at` are null. No OPO record exists for it at opening.

### AuthorizationRecord

Local evidence behind `authorization_status`. Michigan’s Revised Uniform Anatomical Gift Act governs who may make, refuse, or revoke an anatomical gift [3][4].

Consequential fields: local `authorization_id`; `donor_id` or `referral_id`; `status`; `recorded_at`; `recorded_by`; decision-maker relationship/source note; evidence reference; `revoked_at` if applicable. The latest record by `recorded_at` governs. A later revocation or refusal supersedes an earlier authorization. The opening `AUTHORIZED` value is fixed, but its decision-maker/source is **not specified**; do not invent a family conversation or registry check for it.

### BrainDeathDocumentation

Local evidence behind `brain_death_declared_at`. Brain death is a clinical determination; the liaison records the determination, not the diagnosis [5].

Consequential fields: local `documentation_id`; `donor_id`; `declared_at`; `declared_by`; `documented_at`; optional note/reference. The detailed AAN criteria, apnea testing, and ancillary studies are out of scope. The opening declaration time is fixed; the declaring physician and test details are unspecified and must not be fabricated.

### ReferralWithdrawal

Immutable local record of a sent withdrawal wire. Fields: local `withdrawal_id`; `referral_id`; `donor_id`; `reason`; `withdrawn_at`; local transmission timestamp. One withdrawal per referral. There is no withdrawal version or correction wire.

### Hospital reference

Static shared reference: `HOSP-GR-004` = **Spectrum Butterworth Hospital**, timezone `America/Detroit`. `TXCTR-GR-001`, `GR-KIDNEY-A`, recipients, offers, shipments, and outcomes are outside this member’s records.

## 4. Tools

The two fixed produce operations use an empty `payload_path`; the payload is the whole body. Local tool names, signatures, defaults, and response envelopes remain for Draft.

### Fixed produce operations

**`submit_donor_referral`** — emits the handoff 1 key set exactly: `referral_id`, `donor_id`, `hospital_id`, `patient_age`, `blood_type`, `ventilator_since`, `brain_death_declared_at`, `authorization_status`, `referral_time`, `status`. No routing, audit, `sent_at`, or other local key may be added.

- Preconditions: a `DRAFT` referral exists and has not been sent; `hospital_id` is `HOSP-GR-004`; all enums and units are valid; a brain-death declaration is present; `ventilator_since <= brain_death_declared_at <= referral_time <= now`; the donor has no other active referral; the referral is not already withdrawn or discarded.
- Effect: records local `sent_at`, moves `submission_state` to `SENT`, keeps wire/local `status` at `PENDING`, and emits the exact payload. Success means the hospital produced the wire; it does **not** mean OrganProcurement evaluated, accepted, or recorded the donor.
- Refusals: invalid or missing required field; wrong hospital; time inversion or future timestamp; duplicate active donor; already sent; discarded referral. A repeated exact submit is a conflict and must not create a second wire or mutate the existing one.

**`withdraw_donor_referral`** — emits the handoff 11 key set exactly: `referral_id`, `donor_id`, `reason`, `withdrawn_at`. It must not add `status`, `hospital_id`, or a version.

- Preconditions: the referral exists and is `SENT`; `donor_id` matches; it is not already withdrawn; `reason` is one of the four shared values; `withdrawn_at >= sent_at` (local) and `>= referral_time`, and is not in the future.
- Effect: creates an immutable withdrawal event, sets local `status` to `WITHDRAWN`, and records `withdrawn_at`. The withdrawal is terminal.
- Refusals: draft/unsent referral; unknown referral; donor mismatch; already withdrawn; invalid reason; future or too-early `withdrawn_at`. A repeated withdrawal is a conflict with no second event.

### Local draft and readback capabilities

- **Create/edit draft** — accepts the referral fields before first send: `donor_id`, `patient_age`, `blood_type`, `ventilator_since`, `brain_death_declared_at`, `authorization_status`, `referral_time`, and the hospital reference. It creates or updates a `DRAFT` only; no wire is emitted. Any wire value may be corrected before first send, including a mistyped time or authorization status. `referral_id` and `donor_id` are immutable after draft creation; if either is wrong, discard and create a new draft. Editing after `SENT` is refused.
- **Discard draft** — local-only, `DRAFT`-only, sets `submission_state` to `DISCARDED` and preserves audit history. It is the correct path for an unsent draft that must never reach OrganProcurement, including a declined authorization or a wrong donor identity. It is not a substitute for withdrawing a sent referral.
- **Get referral** — lookup by `referral_id`, returning every wire value plus local `submission_state`, `sent_at`, `withdrawn_at`, withdrawal reason, and audit timestamps. It must show the unsent opening draft and must not invent OPO status.
- **List referrals** — paginated filtering by `submission_state`, `status`, `donor_id`, and `referral_time` or `withdrawn_at` date range. Date filters evaluate in `America/Detroit`; stored values remain UTC.

No `receive_*`, HLA, offer, recipient, shipment, or outcome operation belongs in this member.

## 5. State & Rules

### Sourced requirements

- Hospitals must have a written agreement with a designated OPO and must notify the OPO of potential organ donors; families must be informed of the option to donate and the option to decline, with the decision documented [1]. In this simulator, the notification is the fixed referral wire, and the family option is represented by the authorization status/evidence rather than a modeled conversation.
- OPTN Policy 2 places hospital-agreement and donor-referral responsibilities in the OPO’s controlled process [2]. The LAO OrganProcurement is the counterparty; DonorHospital does not control OPO evaluation.
- Authorization, refusal, and revocation follow Michigan’s Revised Uniform Anatomical Gift Act [3][4]. The liaison must record the legally authorized decision-maker and evidence when creating or changing an authorization status. Do not infer authorization from a registry or family discussion that was not recorded.
- Brain death is a clinical determination with a documented time; the liaison records that determination but does not perform it [5]. AAN criteria and testing details are outside this environment.

### Simulator lifecycle and transitions

1. `DRAFT` → `SENT` / `PENDING` via `submit_donor_referral`.
2. `DRAFT` → `DISCARDED` via local discard.
3. `SENT` / `PENDING` → `WITHDRAWN` via `withdraw_donor_referral`.
4. No other transitions. There is no un-withdraw, un-discard, or re-send of the same `referral_id`.

`ELIGIBLE` and `INELIGIBLE` are OPO-owned values. DonorHospital must not set them merely because a referral was sent or because time passed. A sent referral remains `PENDING` locally until the hospital withdraws it. There is no automatic expiry during the activity window.

### Submission and authorization

- Submission is notification, not a warranty of authorization. The wire may carry `PENDING`, `AUTHORIZED`, or `DECLINED`, because the hospital must be able to notify the OPO of a potential donor before authorization is complete. The OPO must not treat `PENDING` or `DECLINED` as permission to recover.
- For this brain-death referral scope, `brain_death_declared_at` is required and must be documented before `referral_time`. Imminent-death referrals without a declaration are out of scope.
- The opening `AUTHORIZED` value is accepted as already recorded. The source is unknown and must not be fabricated. For any later status change, local evidence is required.
- If authorization changes before first send, correct the draft. If it changes after send, do not send a second referral as an “update”; withdraw the sent referral with `AUTHORIZATION_WITHDRAWN` and, only if the case is to be re-notified, create a new `referral_id`.

### Correction, replacement, and terminal paths

- **Unsent draft:** every wire field may be corrected before first send. If the draft is known wrong, do not send it; correct it or discard it. A discarded draft never appears to OrganProcurement.
- **Sent referral:** there is no referral version in the shared contract. Once sent, the ten wire values are immutable. A known-wrong sent referral must be withdrawn and replaced with a new `referral_id`; the old referral remains `WITHDRAWN`. This applies to wrong donor identity, wrong blood type, wrong `referral_time`, wrong declaration time, and wrong authorization status.
- **Wrong withdrawal:** there is no withdrawal version. A mistaken withdrawal reason or time cannot be edited on the sent event. If the case must proceed, create a new referral after the old one is withdrawn; do not send a second withdrawal for the same referral.
- **Wrong hospital reference:** reject; only `HOSP-GR-004` is valid in this member.
- **Duplicate donor:** only one active non-terminal referral per `donor_id`. A new referral for the same donor is allowed only after the prior referral is `WITHDRAWN` or `DISCARDED`, and it must use a new `referral_id`.

### Temporal and evidence rules

- All wire timestamps are ISO 8601 UTC. Local date windows and deadlines evaluate in `America/Detroit`. There is no clock skew and no future-event tolerance.
- `now` at opening is `2026-07-20T14:00:00Z`. The opening draft’s `referral_time` is `2026-07-20T13:40:00Z`; that is valid because it is the referral decision/documentation time, not the send time. Do not rewrite it to the send time.
- `ventilator_since <= brain_death_declared_at <= referral_time <= now` is required at submit. `withdrawn_at` must be at least the local `sent_at` and `referral_time`, and must not be in the future.
- Changed authorization evidence supersedes earlier evidence by `recorded_at`; a stale `AUTHORIZED` record cannot override a later refusal or revocation. Changed brain-death documentation may correct a draft; after send it requires withdrawal and a new referral.
- Caller assertions cannot contradict known local predecessor events, such as a later revocation, an existing withdrawal, or a declaration earlier than `ventilator_since`.

### Opening facts

The only opening referral is the unsent handoff 1 draft for `DN-2026-0088`, with the exact shared values, `status: PENDING`, `submission_state: DRAFT`, and no `sent_at` or withdrawal. OrganProcurement has no donor record for that donor; no typing, offer, acceptance, or shipment exists. The handoff 11 withdrawal for `DR-2026-0143` / `DN-2026-0089` is a future illustrative case, not an opening record. Do not seed it.

## 6. Reference Data

| Domain | Values | Use |
|---|---|---|
| Shared hospital | `HOSP-GR-004` = Spectrum Butterworth Hospital | Required `hospital_id`; fixed display name. |
| Alliance | `LAO` | Shared alliance identity; not a wire field. |
| Time zone | `America/Detroit` | Local date/deadline evaluation; wire values remain UTC. |
| Blood type | `A+`, `A-`, `B+`, `B-`, `AB+`, `AB-`, `O+`, `O-` | `blood_type` validation. |
| Authorization status | `PENDING`, `AUTHORIZED`, `DECLINED` | Authorization state; may be sent as notification. |
| Referral status | `PENDING`, `ELIGIBLE`, `INELIGIBLE`, `WITHDRAWN` | DonorHospital sets only `PENDING` and `WITHDRAWN`; the middle values are OPO-owned. |
| Withdrawal reason | `DONOR_DID_NOT_PROGRESS`, `AUTHORIZATION_WITHDRAWN`, `MEDICAL_EXCLUSION`, `OTHER` | Closed reason catalog for the withdrawal wire. |
| ID convention | `DR-YYYY-NNNN`, `DN-YYYY-NNNN` | Example convention for referral and donor business keys; uniqueness is mandatory, exact allocation is local. |

Prerequisite data: one hospital reference row and the opening draft. No prior referral history, recipient, candidate group, offer, shipment, or outcome fixture is needed. `organ`, `requested_tests`, offer status, shipment status, graft function, and outcome status are outside this member and should not be seeded as local reference tables.

## 7. Response Examples

No verified public API response shape exists for this workflow. UNOS DonorNet does not publish a public hospital referral OpenAPI, and the LAO wire is the simulator’s contract. Accordingly, no source JSON is reproduced or invented here.

The fixed wire shapes are the shared handoff 1 submission and handoff 11 withdrawal; handoff 1 is the only opening record, and handoff 11 is illustrative future data. Local readback should return the exact wire keys and values plus local state without adding keys to the produce payloads. A successful submission has no defined OPO acceptance response in the shared contract; Draft owns the local readback, list, pagination, and error envelopes.

**Verification note:** live search/extraction was unavailable in this session because the API quota was exhausted. The named instruments below are the authoritative sources for the stated rules; exact 2026 OPTN subsection numbering, hospital-specific notification SLAs, and EHR/API integration details were not verified and are marked unknown rather than invented.

### Sources

1. 42 C.F.R. § 482.45, *Condition of participation: Organ, tissue, and eye procurement*, eCFR, https://www.ecfr.gov/current/title-42/section-482.45.
2. OPTN Policies, Policy 2 (Organ Procurement Organization Responsibilities), https://optn.transplant.hrsa.gov/policies-bylaws/policies/.
3. Revised Uniform Anatomical Gift Act (2006), §§ 8–11, Uniform Law Commission, https://www.uniformlaws.org/.
4. Michigan Revised Uniform Anatomical Gift Act, MCL 333.10101 et seq., https://www.legislature.mi.gov/.
5. American Academy of Neurology, *Determination of Brain Death/Death by Neurologic Criteria: Evidence-Based Guideline* (2023), https://www.aan.com/.
6. UNOS, *DonorNet* (organ placement system), https://www.unos.org/.