# PayerPriorAuthorizationDesk — a health plan's prior-authorization (utilization management) review desk on the HL7 Da Vinci PAS contract

## 1. Direction

A single regional health plan's **prior-authorization and utilization-management operations desk**: provider-submitted authorization requests are validated and priced against the member's coverage and the plan's medical policies, auto-certified or worked clinically, decided with the X12/HL7 review-action codes, and communicated as a PAS response bundle plus a regulatory decision notice — with appeal, external-review, and dated-obligation clocks driven by 29 CFR 2560.503-1, 42 CFR 422.568/438.210, 45 CFR 147.136 and CMS-0057-F.

**Gap filled:** the catalogue has exactly one health environment (a *site-side* clinical-trial regulatory ledger) and no payer/insurance-operations environment at all; nothing in the set owns a payer adjudication contract (FHIR `Claim`/`ClaimResponse` + X12 278) or the plan-vs-provider decision-notice and appeal clocks.

## 2. Overview

The desk is the **payer side** of prior authorization. Client systems (EHRs) POST a PAS request bundle to `[base url]/Claim/$submit`; the payer converts it to an ASC X12N 278/275, adjudicates, and returns a response bundle whose first entry is a `ClaimResponse` (HL7 Da Vinci PAS IG v2.2.1, *Technical Specification*, "Prior Authorization Submission"/"Prior Authorization Response"). This desk reproduces that contract internally and adds the operations around it: member/coverage and network verification, medical-policy (criteria) application, nurse and medical-director review, peer-to-peer, certification issuance, adverse-determination notices with their statutorily required content, internal appeals at two levels, external review referral, the PAS `Subscription`/notification path that delivers *pended* decisions, and a derived dated obligation inventory.

Core resources and how they relate: a **member** is covered by a **coverage** under one **plan product**, whose `plan_type` alone determines which decision clock applies. A **provider** submits an **authorization_request** (FHIR `Claim`, `use=preauthorization`) whose **service_lines** (FHIR `Claim.item`) each carry a `sequence` — "the main tracing identifier of items throughout requests and responses" (PAS IG §spec-34). A **medical_policy** supplies the clinical criteria. **clinical_reviews** produce per-line review action codes, which either create an **authorization** (the certification number returned as the adjudication extension `number`), a **decision_notice**, or a **pended** state over a **subscription**. Adverse outcomes open **appeals** and, after internal exhaustion, **external review**. Everything resolves into **deadlines**.

## 3. Entities

Field names are the desk's snake_case projection; the parenthetical is the authentic source element.

### 3.1 `plan_profile`
Purpose: the desk's own identity and the configuration that decides which clock applies to a request. Source: PAS IG "Systems"/endpoint-discovery rules (§spec-5/§spec-6: at most one endpoint per coverage, otherwise one endpoint for all coverages).

| field | type | constraints / default | description |
|---|---|---|---|
| payer_id | string | required | Payer identifier clients use for endpoint discovery (PAS §spec-10, PDex payer registry) |
| payer_name | string | required | "The organization listed on the member's insurance card" (PAS IG) |
| naic_company_code | string | required | State insurance-department company code |
| pas_base_url | string | required | Base URL whose `Claim/$submit` and `Claim/$inquire` endpoints are served |
| isa06_sender_identifier | string | required | X12 interchange sender id; the value used for subscription filtering (§spec-58) |
| plan_products | list[dict] | ≥1 | `{plan_id, product_name, plan_type, state, external_review_process, requires_pa_service_codes}` |
| medical_policy_set_version | string | required | Version of the criteria set shipped as `medical_policy` |
| medical_director_roster | list[dict] | ≥1 | `{reviewer_id, credentials, specialty, npi}`; denials and expedited reviews need a physician reviewer |
| extension_policy | dict | default `{max_extensions:1, notice_required_before_expiry:true}` | One extension only, notice before the initial period expires (29 CFR 2560.503-1(f)(2)(iii)(A)) |
| notification_channels | list[string] | default `["rest-hook","portal","fax","mail"]` | Delivery channels for decision notices |
| as_of_date | string | derived | Date all clocks are computed against |

### 3.2 `member`
Purpose: the Patient/subscriber whose coverage and network status gate every request. Source: PAS `Patient` profile; the PAS inquiry requires "a match on the patient member or subscriber id (identifier on the Claim.patient) plus the ordering and/or rendering provider identifier" (§spec-53).

| field | type | constraints / default | description |
|---|---|---|---|
| member_id | string | required, unique | Member identifier; PAS inquiry carries it as the `MB`-typed Patient identifier (PAS IG "Prior Authorization Inquiries") |
| name | dict | required | `{family, given}` |
| birth_date | string | required | `YYYY-MM-DD` |
| gender | string | enum | `male`, `female`, `other`, `unknown` |
| coverage | dict | required | `{coverage_id, payer_id, plan_id, plan_type, subscriber_id, relationship, network_status, effective_date, termination_date}` |
| benefit_state | dict | default `{}` | `{deductible_met, oop_max_met, benefit_categories_remaining}` copied from the plan's accumulators |
| pcp_npi | string | nullable | Assigned primary-care NPI |
| other_coverage | list[dict] | default `[]` | COB records, applied before the plan's own liability |
| state | string | required | Two-letter state — selects the external-review process (45 CFR 147.136(d)) |
| military_status | string | default `null` | PAS `militaryStatus` extension, X12 code list 584 (example value `RU`) |
| special_handling | list[string] | default `[]` | e.g. `sensitive_care` — suppresses case detail from unrelated providers (§spec-49) |

### 3.3 `provider`
Purpose: the requesting/ordering/rendering practitioner or organization and its network status. Source: PAS `Practitioner`/`Organization` profiles (NPI system `http://hl7.org/fhir/sid/us-npi`), X12 external code list 98 for organization/practitioner type codes (`X3` requestor org, `PR` payer org in the PAS examples).

| field | type | constraints / default | description |
|---|---|---|---|
| npi | string | 10 digits, required | National Provider Identifier |
| entity_type | string | enum | `individual`, `organization`; organization type code from X12 98 |
| name | dict | required | `{family, given}` or organization name |
| taxonomy | string | required | Specialty/taxonomy |
| network_status | string | enum | `in_network`, `participating_with_conditions`, `out_of_network` |
| state_license | string | required | License number and state |
| delegated_um | boolean | default false | Whether the entity runs delegated utilization management for the plan |
| subscription_org_identifier | string | nullable | The entity's sending-system identifier (ISA06) used to authorize its PAS subscription (§spec-59) |

### 3.4 `medical_policy` (clinical criteria)
Purpose: the plan's internal rule, guideline, protocol or criterion that the adverse notice must identify or offer to provide free of charge (29 CFR 2560.503-1(g)(1)(v)(A), (j)(5)(i)) and that the appeal reviewer must apply.

| field | type | constraints / default | description |
|---|---|---|---|
| policy_id | string | required | Policy identifier; the notice cites it verbatim |
| title | string | required | e.g. "Advanced Imaging — Lumbar Spine" |
| service_codes | list[string] | ≥1 | Covered service codes for the policy |
| applies_to_plan_types | list[string] | ≥1 | Plan types the criterion governs |
| criteria_type | string | enum | `medical_necessity`, `site_of_care`, `experimental_investigational`, `quantity_limit`, `step_therapy`, `pa_required_only` |
| version | string | required | Criterion version effective on the decision date |
| effective_from / effective_to | string | required / nullable | Validity window; the version in force at receipt governs |
| criteria_elements | list[dict] | ≥1 | `{element_id, text, required_evidence, mandatory:bool}` |
| auto_certifiable | boolean | default false | When every mandatory element is met, the request may be certified without clinician review |
| expedited_capable | boolean | default true | Whether the criterion can be applied within an expedited clock |
| citations | list[string] | derived | Plan provision(s) supporting the criterion |

### 3.5 `authorization_request` (FHIR `Claim`, `use=preauthorization`)
Purpose: the case. Source: PAS `Claim` profile — `use=preauthorization`, first entry of the request bundle (§spec-12), JSON only (§spec-11), `Claim.supportingInfo.sequence` unique (§spec-22).

| field | type | constraints / default | description |
|---|---|---|---|
| request_id | string | generated | Desk case identifier |
| claim_id | string | required | FHIR Claim id; the response echoes it via `ClaimResponse.request` |
| transaction_identifier | dict | required | `{system, value}` fhir Bundle.identifier, e.g. `http://example.org/SUBMITTER_TRANSACTION_IDENTIFIER` / `A12345` |
| payer_trace_number | string | generated | The `PATIENT_EVENT_TRACE_NUMBER`-style identifier returned in `ClaimResponse.identifier` |
| member_id / coverage_id | string | required | Case subject and coverage |
| requestor | dict | required | `{npi, organization_npi, practitioner_role}`; PAS requires the querying organization and a patient, plus ordering/rendering NPIs |
| ordering_provider_npi | string | required | Ordering practitioner |
| rendering_provider_npi | string | nullable | Performing practitioner, when proposed |
| review_type | string | default `pre_service` | `pre_service`, `admission`, `concurrent`, `retrospective`, `referral`, `pharmacy` (278 review-type categories AR/HS/SC) |
| claim_type | string | enum | `professional`, `institutional` |
| urgency | string | default `standard` | `standard` or `expedited`; urgency is a *clinical* judgment (urgent-care standard) not a checkbox |
| place_of_service | string | required | CMS place-of-service code |
| requested_service_period | dict | required | `{start, end}` → PAS `itemRequestedServiceDate` extension |
| admission_date / discharge_date | string | nullable | Inpatient admission review |
| diagnosis_codes | list[string] | ≥1 | ICD-10-CM |
| service_lines | list[service_line] | ≥1 | The `Claim.item` set |
| supporting_info | list[dict] | default `[]` | `{sequence, category, reference}` — resources must be referenced from `Claim.supportingInfo.valueReference` (§spec-18/§spec-20); non-FHIR attachments via `DocumentReference` (§spec-21) |
| received_at | string | required | Clock anchor: the clock "begins at the time a claim is filed … without regard to whether all the information necessary … accompanies the filing" (29 CFR 2560.503-1(f)(4)) |
| submission_channel | string | enum | `pas_submit`, `portal`, `fax`, `mail`, `phone` |
| extension_used | boolean | default false | Whether the one permitted extension was taken |
| extension_notice_sent_at | string | nullable | Must precede expiry of the initial period |
| info_request | dict | nullable | `{requested_at, needed_items, respond_by, tolled_from, tolled_to}` — pend/additional-information request |
| decision_due_at | string | derived | From `plan_type` + `urgency` + `review_type` (see §5.1) |
| clock_basis | string | derived | Citation, e.g. `29 CFR 2560.503-1(f)(2)(iii)(A)` |
| status | string | derived | `received`, `validated`, `pended`, `under_review`, `certified`, `certified_partial`, `not_certified`, `cancelled`, `withdrawn`, `superseded` |
| assigned_reviewer_id | string | nullable | Nurse or medical director |
| review_level | string | derived | `auto_adjudication`, `nurse_level_1`, `medical_director_level_2` |
| authorization_id | string | nullable | Set when any line is certified |
| notice_ids | list[string] | derived | Notices issued on the case |
| pended_requires_subscription | boolean | derived | True while any line is A4 and the requestor has no active subscription |

### 3.6 `service_line` (FHIR `Claim.item` / `ClaimResponse.item`)
| field | type | constraints / default | description |
|---|---|---|---|
| sequence | integer | ≥1, unique within the request | Item tracing identifier (§spec-34); echoed on the response item |
| product_or_service | string | required | HCPCS/CPT code; the value set includes a `not-applicable` code for non-service inquiries, which intermediaries must read as "no product or service code" (§spec-43) |
| modifiers | list[string] | default `[]` | Procedure modifiers |
| quantity | number | >0 | Requested units |
| unit_price | money | default null | `{value, currency}` → `itemAuthorizedDetail.unitPrice` |
| service_date | string / dict | required | Date or period |
| place_of_service | string | required | Per line |
| revenue_code | string | nullable | Institutional claims |
| diagnosis_sequence | list[integer] | ≥1 | Pointers into `diagnosis_codes` |
| authorization_state | string | derived | `certified`, `certified_modified`, `not_certified`, `pended` — from the adjudication review action |
| review_action_code | string | derived | X12 code list 306 value (`A1`, `A2`, `A3`, `A4`, `A6`, …) |
| review_action_number | string | derived | Certification number (`AUTH0001`) or pend reference (`PEND0001`) returned in the adjudication extension `number` |
| adjudication_category | string | derived | FHIR `adjudication` code, e.g. `submitted` |
| authorized_detail | dict | nullable | What was actually authorized when it differs from what was requested (`itemAuthorizedDetail`) |
| authorization_issue_date | string | derived | `itemPreAuthIssueDate` |
| authorization_period | dict | derived | `itemPreAuthPeriod` `{start, end}` |
| difference_reason | string | nullable | Why the authorized quantity/provider/place differs |

### 3.7 `clinical_review`
| field | type | constraints / default | description |
|---|---|---|---|
| review_id | string | generated | Review record |
| request_id | string | required | Case under review |
| review_level | string | enum | `auto_adjudication`, `nurse_level_1`, `medical_director_level_2` |
| reviewer_id / reviewer_credentials | string | required | RN, MD, DO, PharmD; a physician reviewer is required for an adverse determination based on medical judgment (29 CFR 2560.503-1(h)(3)(iii)) |
| criteria_applied | list[dict] | ≥1 | `{policy_id, version, elements_met, elements_failed}` |
| determinations | list[dict] | ≥1 | `{sequence, review_action_code, denial_reason_code, rationale}` |
| peer_to_peer_offered | boolean | default false | Offered before a non-certification on medical-necessity grounds |
| peer_to_peer | dict | nullable | `{scheduled_for, clinician_id, outcome: upheld|reversed|modified}` |
| information_reviewed | list[string] | default `[]` | Records, labs, imaging, QuestionnaireResponse references actually considered |
| medical_director_attestation | string | nullable | Required when the reviewer is a physician issuing a denial |
| reviewed_at | string | required | When the review was completed |
| elapsed_hours | number | derived | From `received_at` (or from the info-request response) |
| within_timeframe | boolean | derived | `elapsed_hours` ≤ the applicable clock |

### 3.8 `authorization` (the certification)
| field | type | constraints / default | description |
|---|---|---|---|
| authorization_id | string | generated | Desk record |
| authorization_number | string | required | `preAuthRef`/adjudication `number`, e.g. `AUTH0001` (PAS approved example) |
| request_id / member_id / plan_id | string | required | Linkage |
| issue_date | string | required | `itemPreAuthIssueDate` |
| validity_period | dict | required | `itemPreAuthPeriod` `{start, end}` |
| authorized_lines | list[dict] | ≥1 | `{sequence, product_or_service, quantity, place_of_service, provider_npi, authorized_provider_type}` — provider type from X12 98 (e.g. `P3`) |
| conditions | list[string] | default `[]` | `site_of_care`, `quantity_limit`, `step_therapy_completed`, `second_opinion`, `admission_notification_required` |
| status | string | derived | `active`, `expired`, `voided`, `superseded` |
| superseded_by | string | nullable | Replacement authorization number |
| created_by_review_id | string | required | Provenance |
| citations | list[string] | derived | Governing basis |

### 3.9 `decision_notice`
Purpose: the notice of benefit determination and its **statutorily required content**, which is what the compliance sweep audits.

| field | type | constraints / default | description |
|---|---|---|---|
| notice_id | string | generated | Notice record |
| request_id / authorization_number | string | required / nullable | Case and (if any) certification |
| notice_type | string | enum | `approval`, `partial_denial`, `adverse_determination`, `pended_info_request`, `extension_notice`, `concurrent_reduction` |
| channel | string | enum | `electronic`, `portal`, `fax`, `mail`, `oral_followed_by_written` |
| issued_at / delivered_at | string | required / nullable | Delivery facts |
| delivery_status | string | derived | `queued`, `delivered`, `failed`, `retrying` |
| content | dict | required | Booleans for `specific_reason`, `plan_provision_reference`, `additional_material_description`, `review_procedures_and_time_limits`, `criterion_reliance_statement`, `scientific_clinical_judgment_explanation`, `expedited_review_description`, `external_review_statement` |
| content_missing | list[string] | derived | Required elements absent — the audit finding |
| appeal_rights | dict | required for adverse notices | `{internal_appeal_days, external_review_days:120, expedited_appeal_available:bool, external_review_process}` |
| response_bundle | dict | required | The PAS response `Bundle` projection (see §7) |
| within_timeframe | boolean | derived | Notice issued inside the applicable clock |
| citations | list[string] | derived | e.g. `29 CFR 2560.503-1(g)(1)`, `45 CFR 147.136(b)(2)` |

### 3.10 `appeal`
| field | type | constraints / default | description |
|---|---|---|---|
| appeal_id | string | generated | Appeal record |
| request_id / notice_id | string | required | The adverse determination being appealed |
| level | string | enum | `level_1_internal`, `level_2_internal`, `external_review` |
| filing_party | string | enum | `member`, `provider`, `authorized_representative` |
| type | string | enum | `standard`, `expedited` |
| received_at | string | required | Appeal clock anchor (29 CFR 2560.503-1(i)(4)) |
| filing_window_days | integer | derived | 180 for group health (h)(3)(i); 60 otherwise (h)(2)(i) |
| filing_timely | boolean | derived | Whether filed inside the window |
| decision_due_at | string | derived | Per §5.2 |
| reviewer_id | string | required | Must not be the original decision-maker or a subordinate (h)(3)(ii) |
| consulting_clinician_id | string | nullable | Required when the appeal turns on medical judgment (h)(3)(iii) |
| new_information_considered | boolean | default false | Review must consider information not considered initially (h)(2)(iv) |
| resolution | string | enum | `overturn`, `uphold`, `partial_overturn`, `withdrawn`, `pending` |
| decision_at | string | nullable | When resolved |
| within_timeframe | boolean | derived | Decision inside the appeal clock |
| external_review | dict | nullable | `{iro_organization, request_window_end, determination_due_at, expedited, outcome}` |
| citations | list[string] | derived | e.g. `29 CFR 2560.503-1(i)(2)(ii)` |

### 3.11 `subscription` (PAS `Subscription` + notification ledger)
Purpose: the only way a *pended* result reaches the requestor — "Implementers **SHALL** support subscriptions to provide the final response" (§spec-51). Servers support `create`/`update`/`delete` and the `rest-hook` channel only (§spec-55/§spec-56); the filter criterion is `org-identifier = [sending system identifier]` (§spec-58) and only that sending system may create it (§spec-59).

| field | type | constraints / default | description |
|---|---|---|---|
| subscription_id | string | generated | Subscription record |
| org_identifier | string | required | The requestor's ISA06-equivalent sending-system identifier |
| channel_type | string | fixed `rest-hook` | Only supported channel |
| endpoint | string | required | Callback URL |
| topic | string | fixed | The single PAS subscription topic |
| filter_criteria | string | required | `org-identifier=<id>` (comma-separated for multiple) |
| status | string | derived | `requested`, `active`, `error`, `off` |
| notifications | list[dict] | derived | `{notification_id, request_id, event, sent_at, http_status, attempts, delivered_at}` |

### 3.12 `deadline` (derived, never written)
| field | type | description |
|---|---|---|
| deadline_id | string | Row id |
| kind | string | `initial_decision`, `extension_notice`, `info_request_notice`, `adverse_notice_delivery`, `written_after_oral_notice`, `concurrent_reduction_notice`, `appeal_decision`, `external_review_request_window`, `external_review_decision`, `notification_delivery` |
| subject_type / subject_id | string | `authorization_request`, `appeal`, `subscription` |
| due_at | string | Computed timestamp |
| status | string | `upcoming`, `due_soon`, `met`, `missed`, `at_risk` |
| basis | string | Citation, e.g. `29 CFR 2560.503-1(f)(2)(i)` |
| days_late / hours_late | number | Derived |
| exposure | string | Consequence, e.g. `deemed_exhaustion`, `expedited_approval`, `compliance_violation` |

## 4. Tools (28)

### Discovery and verification
1. **`get_plan_profile`** — *use case:* establish which clock set, products and endpoints govern before touching a request. Params: none. Behavior: read-only; returns `plan_profile` including `plan_products` with each product's `plan_type`/`state`/`external_review_process`, the medical-policy set version, the medical-director roster and the extension policy. Returns the profile object. Errors: none for the signed-in plan.
2. **`get_reference_data`** — *use case:* resolve every enum before submitting or deciding. Params: `table` (string, default `null` = all), `filter` (string, default `null`). Behavior: read-only; returns the requested shipped table (§6). Errors: `unknown_table`. *(Excluded source operations: raw `CapabilityStatement`/`metadata` discovery and PDex endpoint-registry lookup — configuration, not desk work.)*
3. **`search_members`** — *use case:* find the `member_id` that the PAS inquiry and every request must carry; PAS permits subsequent queries only on a member/subscriber match plus ordering or rendering NPI (§spec-53). Params: `member_id` (string), `name` (string), `birth_date` (string), `plan_id` (string), `limit` (int, default 25). Behavior: read-only; returns member summaries with plan/coverage and `network_status`. Errors: `invalid_search` (no identifier given).
4. **`get_member`** — *use case:* verify coverage, benefit state, COB and special handling before adjudication. Params: `member_id` (required). Behavior: read-only; returns the full member with `coverage`, `benefit_state` and `other_coverage`. Errors: `member_not_found`.
5. **`search_providers`** — *use case:* verify a requestor/ordering/rendering NPI, its network status, delegated-UM status and its existing subscription before accepting or pended-delivering a case. Params: `npi`, `name`, `taxonomy`, `network_status`, `limit` (default 25). Behavior: read-only; returns provider records with any active subscription summary. Errors: `invalid_npi` (not 10 digits), `provider_not_found`.
6. **`search_medical_policy`** — *use case:* discover which criterion governs a requested service code **before** submitting a request in ingest mode, and which criterion to apply when deciding. Params: `service_code`, `plan_type`, `criteria_type`, `effective_on` (date), `limit` (default 20). Behavior: read-only; returns matching policies with `criteria_elements`, `auto_certifiable` and the version effective on `effective_on`. Errors: `unknown_service_code`.

### Intake
7. **`submit_prior_authorization`** — *use case:* the PAS `Claim/$submit` intake: validate the request bundle, derive the clock, auto-certify when every mandatory criterion element is met, otherwise queue for review. Params: `member_id`, `coverage_id`, `requestor_npi`, `ordering_provider_npi`, `rendering_provider_npi`, `claim_type` (default `professional`), `review_type` (default `pre_service`), `urgency` (default `standard`), `place_of_service`, `requested_service_period`, `admission_date`, `discharge_date`, `diagnosis_codes`, `service_lines`, `supporting_info` (default `[]`), `transaction_identifier`, `submission_channel` (default `pas_submit`), `received_at` (default now). Behavior: rejects non-JSON/duplicate-`sequence`/duplicate-resource bundles per the IG's bundle rules (§spec-11–§spec-17, §spec-22); requires the member/NPI match of §spec-53 for third-party submissions; computes `decision_due_at`; returns either an **approved response bundle** (`outcome=complete`, each item adjudicated `A1` with a `number`) or a **pended bundle** (`A4` with an `administrationReferenceNumber`), and sets `pended_requires_subscription` when no active subscription exists. Returns the request summary plus the response bundle. Errors (4XX, single `OperationOutcome` per §spec-35): `member_not_found`, `coverage_inactive`, `duplicate_bundle_resources`, `duplicate_item_sequence`, `unsupported_content_type`, `pa_not_required_for_service`. Business errors are returned **inside** the ClaimResponse (`error`/`processNote`), not as an OperationOutcome (§spec-35).
8. **`list_authorization_requests`** — *use case:* work the queue by clock risk. Params: `status`, `plan_type`, `urgency`, `review_type`, `assigned_reviewer_id`, `due_before`, `received_from`, `limit` (default 25). Returns summaries with `decision_due_at`, `hours_remaining`, `pended_requires_subscription`. Read-only. Errors: `invalid_filter`.
9. **`get_authorization_request`** — *use case:* full case state before deciding or answering a provider inquiry. Params: `request_id` (required), `include_bundle` (bool, default true). Returns the request, its lines with adjudication state, `clinical_reviews`, notices, authorization, appeal links, `deadline` rows and the notification delivery log. Errors: `request_not_found`.
10. **`update_authorization_request`** — *use case:* the PAS-sanctioned "cancellation or modification of the prior authorization" during the pend window, and line changes before a final decision. Params: `request_id`, `action` (`cancel`|`modify`), `service_lines` (default null), `urgency` (default null), `reason` (default null). Behavior: cancel moves the case to `cancelled` and voids any certification; modify supersedes the prior version and re-derives the clock, keeping `sequence` continuity. Errors: `request_already_final`, `not_pending_or_under_review`, `sequence_tampering`.
11. **`request_additional_information`** — *use case:* pend the case and ask for specific missing information; **the information request is itself a clocked obligation** (24 hours when urgent, 5 days on an improperly filed pre-service claim) and tolls the decision clock. Params: `request_id`, `needed_items` (list), `clinician_review_required` (bool, default false), `respond_by` (date, default derived), `sent_at` (default now). Behavior: records `info_request`, sets `status=pended`, returns the info-request block with `tolled_from`, the temporary response bundle with `A4` and `administrationReferenceNumber`, and the notify/appeal-loop consequences. Errors: `already_pended`, `extension_already_used`, `request_final`.
12. **`record_supplemental_information`** — *use case:* resume the clock when the requested information arrives (29 CFR 2560.503-1(f)(4): the period is tolled until the claimant responds). Params: `request_id`, `reference` (the `QuestionnaireResponse`/`DocumentReference`/record id), `received_at` (default now), `source` (`provider`|`member`|`plan`). Behavior: closes the tolling interval, recomputes `decision_due_at` (urgent: decision within 48 hours of receipt), returns the recomputed clock and the case state. Errors: `no_open_information_request`.

### Adjudication
13. **`run_criteria_check`** — *use case:* apply the governing medical policy line-by-line and decide whether the case can be certified without clinician review. Params: `request_id`, `policy_id` (default null = auto-select by service code/plan type/date). Returns per-line `{sequence, policy_id, version, elements_met, elements_failed, auto_certifiable}` and a recommendation; read-only, changes nothing. Errors: `policy_not_applicable`, `request_not_open`.
14. **`assign_clinical_reviewer`** — *use case:* route the case to a nurse or medical director of the right specialty and level. Params: `request_id`, `review_level` (`nurse_level_1`|`medical_director_level_2`), `reviewer_id` (default null = least-loaded qualified), `note` (default null). Behavior: sets `assigned_reviewer_id` and `review_level`; refuses a non-physician for a `medical_director_level_2` case and a reviewer who already decided the same case at a lower level (independence, 29 CFR 2560.503-1(h)(3)(ii)). Errors: `reviewer_credentials_insufficient`, `reviewer_conflict`, `request_final`.
15. **`record_clinical_review`** — *use case:* the actual utilization determination; produces per-line review action codes, creates the authorization or the not-certified outcome, and sets the clock result. Params: `request_id`, `determinations` (list of `{sequence, review_action_code, denial_reason_code, rationale}`), `criteria_applied`, `information_reviewed`, `peer_to_peer_offered` (bool, default false), `attestation` (default null), `reviewed_at` (default now). Behavior: maps every requested line into `ClaimResponse.item.adjudication.extension(reviewAction).code` (`A1`, `A2`, `A3`, `A4`, `A6` for a modified authorization, with extra authorized items returned as `addItem` per §spec-36/§spec-37); a line certified as modified **must** return the requested detail on the item and the authorized detail in `addItem`; a denial requires a reason (carried in `processNote`) and a specific denial reason per CMS-0057-F; issues the authorization number on the first certification; returns the updated response bundle and elapsed/within-timeframe. Errors: `request_final`, `missing_denial_reason`, `physician_reviewer_required`, `sequence_not_found`.
16. **`record_peer_to_peer`** — *use case:* the clinician-to-clinician discussion that often resolves a proposed non-certification; a reversal here avoids an adverse determination and its notice, and must be recorded before the notice issues. Params: `request_id`, `sequence` (default null = all lines), `clinician_id`, `scheduled_for`, `outcome` (`upheld`|`reversed`|`modified`), `notes`. Behavior: writes the peer-to-peer block; on `reversed`/`modified` flips the affected lines to a certified action and creates/extends the authorization. Errors: `no_pending_non_certification`, `peer_to_peer_not_offered`, `request_final`.
17. **`issue_decision_notice`** — *use case:* produce and deliver the benefit-determination notice with all required content and the PAS response bundle, and record the delivery facts. Params: `request_id`, `notice_type` (default derived), `channel` (default `electronic`), `oral_notification_at` (default null), `content` (dict override, default built from the case). Behavior: an urgent adverse determination may be given orally **but the written notice must follow within 3 days** (29 CFR 2560.503-1(g)(2)); a notice missing any required element is still issued but returns `content_missing` and is flagged by `check_compliance`; a `concurrent_reduction` notice must be delivered early enough for an appeal before the benefit is reduced (f)(2)(ii)(A). Returns the notice, its `response_bundle` and delivery status. Errors: `determination_missing`, `no_adverse_determination_for_approval_notice`.
18. **`query_authorizations`** — *use case:* the PAS `Claim/$inquire` query-by-example that returns the **current** result for the submitted identifiers, including authorizations replaced since the identifier was issued. Params: `member_id` (required), `ordering_provider_npi` (required), `rendering_provider_npi` (default null), `request_id` (default null), `service_code` (default `not-applicable`), `date_range` (default null). Behavior: requires the member-plus-NPI match of §spec-53; returns zero or more inquiry response bundles, one `ClaimResponse` per matching request, each with the current adjudication state; may suppress sensitive-care cases and must then return an `OperationOutcome` warning with an alternative contact (§spec-49/§spec-50). Errors: `member_provider_match_required`, `invalid_identifier`.
19. **`void_authorization`** — *use case:* withdraw a certification issued in error or superseded by a retrospective review, so downstream claims stop citing it. Params: `authorization_id`, `reason`, `superseded_by` (default null), `effective_at` (default now). Returns the authorization with `status=voided`/`superseded`. Errors: `authorization_not_found`, `already_voided`.

### Notification path (pended results)
20. **`create_subscription`** — *use case:* register the requestor's sending system so a pended result can be delivered; without it a pended case can never be finalized for the provider. Params: `org_identifier` (required), `endpoint` (required), `filter_criteria` (default `org-identifier=<org_identifier>`), `status` (default `requested`). Behavior: enforces the single-topic, `rest-hook`-only rules (§spec-54/§spec-56) and that only the sending system may create its own subscription (§spec-59). Returns the subscription. Errors: `org_identifier_mismatch`, `unsupported_channel_type`.
21. **`deliver_authorization_notification`** — *use case:* push the final or intermediate result to a subscribed endpoint and record the receipt; the desk's proof that a pended case was closed for the requestor. Params: `request_id`, `subscription_id` (default null = all matching), `event` (`pended`|`final`|`modified`|`cancelled`), `retry_failed` (bool, default false). Behavior: idempotent per `(request_id, event, subscription)`; records `http_status`/`attempts`; a failed delivery leaves the notification in `retrying`. Returns the delivery records. Errors: `subscription_not_active`, `subscription_not_owner`, `notification_already_delivered`.

### Appeals and external review
22. **`file_appeal`** — *use case:* open an internal appeal against an adverse determination and set its clock. Params: `request_id`, `notice_id`, `level` (default `level_1_internal`), `filing_party`, `type` (default `standard`), `submitted_documents` (default `[]`), `received_at` (default now). Behavior: computes the filing window (180 days for group health, 29 CFR 2560.503-1(h)(3)(i); 60 days otherwise), marks `filing_timely`, derives `decision_due_at` (§5.2) and refuses a reviewer who made the original determination. An urgent appeal may be filed orally or in writing (h)(3)(vi)(A). Returns the appeal. Errors: `no_adverse_determination`, `appeal_window_expired`, `appeals_exhausted`, `duplicate_appeal`.
23. **`get_appeal`** — *use case:* read one appeal with its reviewer independence, consulting clinician, clock and external-review linkage. Params: `appeal_id`. Errors: `appeal_not_found`.
24. **`record_appeal_decision`** — *use case:* resolve an internal appeal and, on an upheld denial, state the external-review route. Params: `appeal_id`, `resolution` (`overturn`|`uphold`|`partial_overturn`), `rationale`, `reviewer_id`, `consulting_clinician_id` (default null), `new_information_considered` (bool, default false), `decided_at` (default now). Behavior: enforces the independence rule (the reviewer is not the original decision-maker nor a subordinate, (h)(3)(ii)), requires a consulting clinician when the appeal turns on medical judgment (h)(3)(iii)), recomputes `within_timeframe`, reverses the authorization/administrative state on an overturn, and on an uphold sets the external-review request window. Returns the appeal plus the updated request state. Errors: `appeal_not_open`, `reviewer_conflict`, `consultation_required`.
25. **`refer_to_external_review`** — *use case:* move an upheld denial to independent external review after internal remedies are exhausted, setting the request window and decision clock. Params: `appeal_id`, `process` (default from `plan_profile`, `state`|`federal`), `iro_organization` (default assigned), `expedited` (bool, default false), `requested_at` (default now). Behavior: the consumer must have at least **four months** after receipt of the adverse determination or final internal adverse determination to request external review (45 CFR 147.136(d)); sets `determination_due_at` at 45 days, or 72 hours when expedited. Returns the external-review block. Errors: `internal_appeals_not_exhausted`, `external_review_window_expired`, `no_upheld_denial`.
26. **`record_external_review_determination`** — *use case:* bind the IRO's binding decision back onto the case and the authorization ledger. Params: `appeal_id`, `outcome` (`overturn`|`uphold`|`partial_overturn`), `determination_at`, `iro_determination_id`, `rationale` (default null). Behavior: on an overturn creates the authorization that must have issued and returns the compliance consequence of the reversed denial. Returns the appeal, the new authorization if any, and deadlines. Errors: `external_review_not_pending`, `determination_after_deadline` (recorded, still accepted).

### Derived inventory
27. **`list_deadlines`** — *use case:* the dated obligation inventory across the desk. Params: `kind`, `due_from`, `due_to`, `status`, `subject_id`, `plan_type`, `limit` (default 25). Behavior: recomputes every deadline on demand from requests, info requests, notices, appeals and subscriptions; read-only; never refuses. Returns `{as_of, deadlines:[…]}`.
28. **`check_compliance`** — *use case:* the rule sweep that ties every entity together and states what a missed clock costs. Params: `as_of_date` (default today), `plan_type` (default null), `include_ok` (bool, default true). Behavior: recomputes clocks and cross-checks (a) decision inside the plan-type/urgency clock, (b) extension notice sent before expiry and at most one extension per claim, (c) information request sent within 24 hours (urgent) or 5 days (improperly filed pre-service claim), (d) every adverse determination has a notice whose required content is complete, (e) appeals decided inside their clock by an independent reviewer with consultation where required, (f) external-review windows and statements present on upheld denials, (g) pended cases have an active subscription and a delivered final notification, (h) no expired/voided authorization is still being cited, (i) urgent cases not decided on a standard clock. Returns violations with code, subject, message, citations, remedy and exposure, plus the checks that passed and deadline totals. Read-only; never refuses.

*Representative source operations deliberately excluded as redundant or peripheral:* CRD (`Coverage Requirements Discovery`) and DTR (`Documentation Templates and Rules`) — separate Da Vinci IGs, not this desk's contract; the PDex Patient Access, Provider Access and Payer-to-Payer APIs; X12 275 attachment transport mechanics (BDS01 `B64`/CAT02 `HL` encoding, §spec-28); raw FHIR CRUD on `Patient`, `Coverage`, `Practitioner`; `CapabilityStatement` advertisement; subscription `update`/`delete` split into more tools; and thin per-line getters (the response bundle already carries them).

## 5. State & Rules

### 5.1 Decision clocks by plan type (the derived `decision_due_at`)
| plan_type | request class | timeframe | citation |
|---|---|---|---|
| `erisa_group_health` | expedited/urgent | 72 hours | 29 CFR 2560.503-1(f)(2)(i) |
| `erisa_group_health` | urgent, insufficient information | notify within 24 hours; claimant gets ≥48 hours; decide within 48 hours of receipt or of the end of the period | 29 CFR 2560.503-1(f)(2)(i) |
| `erisa_group_health` | pre-service, standard | 15 days, one 15-day extension; ≥45 days to supply missing information | 29 CFR 2560.503-1(f)(2)(iii)(A) |
| `erisa_group_health` | post-service | 30 days, one 15-day extension; ≥45 days to supply | 29 CFR 2560.503-1(f)(2)(iii)(B) |
| `erisa_group_health` | concurrent care | reduction/termination before the end of the approved course **is** an adverse determination, noticed early enough to appeal before reduction | 29 CFR 2560.503-1(f)(2)(ii)(A) |
| `erisa_group_health` | urgent request to extend a course of treatment | 24 hours, if requested ≥24 hours before expiry | 29 CFR 2560.503-1(f)(2)(ii)(B) |
| `erisa_group_health` | improperly filed pre-service claim | 5 days (24 hours if urgent) | 29 CFR 2560.503-1(c)(1)(i) |
| `medicare_advantage` | standard organization determination | 7 calendar days from receipt, extendable up to 14 calendar days | 42 CFR 422.568 |
| `medicare_advantage` | expedited | 72 hours | 42 CFR 422.572 |
| `medicaid_mco` | standard | 14 calendar days, shortened to 7 under CMS-0057-F | 42 CFR 438.210(d); CMS-0057-F |
| `medicaid_mco` | expedited | 72 hours | 42 CFR 438.210(d)(2) |
| `qhp_ffe` / any impacted payer | all | 72 hours expedited; 7 calendar days standard | CMS-0057-F fact sheet |
| any impacted payer | denial | **a specific reason for the denial is required** regardless of submission method | CMS-0057-F fact sheet |

Tolling: the decision period runs from filing regardless of completeness, and is **tolled** from the date the extension/information notice is sent until the claimant responds — 29 CFR 2560.503-1(f)(4).

### 5.2 Appeal clocks
- Filing window: **180 days** for group health ((h)(3)(i)); 60 days otherwise ((h)(2)(i)).
- Decision: urgent **72 hours** ((i)(2)(i)); pre-service **30 days** with one appeal / **15 days** with two ((i)(2)(ii)); post-service **60 days** with one appeal / **30 days** with two ((i)(2)(iii)(A)).
- Independence: the reviewer is neither the original decision-maker nor a subordinate ((h)(3)(ii)); a medical-judgment appeal requires consultation with a clinician of appropriate training and experience, who was not consulted on the original determination ((h)(3)(iii)/(v)).
- External review: at least **4 months** to request after the adverse or final internal adverse determination; standard decision 45 days; expedited 72 hours (45 CFR 147.136(d)).
- Failure to follow the procedures → the claimant is deemed to have exhausted administrative remedies ((l)(1)).

### 5.3 Request lifecycle
`received → validated → (auto-certified | under_review) → (certified | certified_partial | not_certified)`, with `pended` reachable from `validated`/`under_review` via `request_additional_information` (returning `A4` plus an `administrationReferenceNumber`) and resolvable only through a subscription notification or a later inquiry. `cancelled`/`withdrawn` are terminal for the case; `superseded` applies to a request replaced by `update_authorization_request`. **Cross-entity rules the implementation must enforce:**
- A line is adjudicated exactly once per response; the response echoes the request's `sequence` and must carry every submitted item's current result (§spec-46).
- When what is authorized differs from what was requested, the requested detail stays on `ClaimResponse.item` with action `A6` and the authorized detail is returned in `addItem` linked by `itemSequence` (§spec-36/§spec-37).
- A certification number is created at most once per certified line and is returned in the adjudication extension `number`; an outright denial must carry a reason in `processNote` and a specific reason under CMS-0057-F.
- A pended item cannot be resolved without an active subscription for the requestor's sending system.
- Voiding/superseding an authorization does not retroactively delete the notice or appeal record.
- Notices are immutable once delivered; corrections are new notices.
- The clock a case is judged against is fixed at receipt by `plan_type` + clinical urgency; re-classifying urgency after the fact is itself an audit finding.

### 5.4 Temporal rules the engine must apply
1. Directories of the medical policy are versioned by effective date; the version in force at receipt governs.
2. Extension: at most one per claim, notice strictly before the initial period expires, with the date the decision is expected.
3. Information request: 24-hour send deadline when urgent; ≥48 hours (urgent) / ≥45 days (non-urgent) response period; clock tolls on send and resumes on response.
4. Oral adverse notice on an urgent case requires the written notice within 3 days.
5. Concurrent-care reduction requires notice early enough to appeal before the reduction.
6. Deadlines are computed against the desk's `as_of_date`, not wall-clock drift, and are evaluated in hours for expedited/urgent obligations and in calendar days otherwise.
7. A missed decision clock raises `deemed_exhaustion` exposure on ERISA group-health cases and `expedited_approval` exposure where the plan's own expedited rule applies.

## 6. Reference Data (tables shipped by `get_reference_data`)

**`plan_type`** (with the clock set each implies — see §5.1 for citations): `erisa_group_health`, `medicare_advantage`, `medicaid_mco`, `qhp_ffe`, `medicare_part_d` (drug, 72-hour/24-hour drug rules distinguished), `federal_employees` (FEHB), `tricare`, `state_high_risk_pool`, `individual_market_off_exchange`, `self_funded_erisa`, `fully_insured_group_commercial`, `dual_snp`, `chip`, `dental_standalone`, `vision_standalone`, `expat_plan`, `stop_loss_reinsured`, `workers_comp_group`, `short_term_limited_duration`, `long_term_care`.

**`urgency` / `urgency_basis`**: `standard`; `expedited` — where delay "could seriously jeopardize the life or health of the enrollee or the enrollee's ability to attain, maintain, or regain maximum function" (42 CFR 438.210(d)(2)) and the urgent-care standard of 29 CFR 2560.503-1(m)(1); `emergency_dental`; `emergent_maternity`; `acute_inpatient_extension`; `terminal_illness`; `disability_accommodation`; `court_ordered_treatment`; `child_welfare_mandated`; `experimental_trial_time_sensitive`; `hospice_election`; `active_dialysis_schedule`; `oncology_cycle_deadline`; `transplant_window`; `military_deployment_related`; `school_start_deadline`; `medication_run_out`; `post_surgical_complication`.

**`review_action_code`** (PAS `reviewAction` extension, bound to X12 external code list 306 `https://codesystem.x12.org/005010/306`): `A1` Certified in total (approved); `A2` Certified as modified (partial); `A3` Not certified (denied); `A4` Pended (requires more time/information); `A5` Cancelled by payer; `A6` Modified — requested line carries `A6` with the authorized detail in `addItem` (PAS IG §spec-36/§spec-37); `B1` (informational second-level value set member), `A7`, `A8`, `A9`, `B2`, `B3`, `B4`, `C1`, `C2`, `C3`, `D1`, `D2`, `D3`, `E1`, `E2`, `F1` — each returned with `system`, `code`, `display` exactly as the extension requires (`A1` and `A4` are the values shown verbatim in the PAS approved and pended examples).

**`adjudication_category`** (FHIR `http://terminology.hl7.org/CodeSystem/adjudication`, used as `ClaimResponse.item.adjudication.category`): `submitted`, `copay`, `eligible`, `deductible`, `benefit`, `paid`, `coinsurance`, `noncovered`, `tax`, `priorperiod`, `adjustment`, `denied`, `network`, `allowed`, `out_of_network`, `authorized`, `processed`, `withheld`, `other`.

**`request_category`** (mapped to the X12 278 review-type codes the PAS bundle populates — `AR` admission review, `HS` health services review, `SC` specialty care referral): `pre_service`, `admission`, `concurrent`, `retrospective`, `referral`, `pharmacy_non_drug`, `dme`, `home_health`, `skilled_nursing`, `inpatient_rehab`, `long_term_acute`, `outpatient_surgery`, `advanced_imaging`, `behavioral_health_aba`, `transplant_evaluation`, `genetic_testing`, `bariatric_surgery`, `sleep_study`, `pain_management`, `infusion_therapy`.

**`denial_reason_code`** (plan-configured; must be populated on every denial — CMS-0057-F "specific reason", and must satisfy 29 CFR 2560.503-1(g)(1)(i)/(v)): `not_medically_necessary_per_policy`, `criteria_elements_not_met`, `service_not_a_covered_benefit`, `exclusion_experimental_investigational`, `site_of_care_change_required`, `quantity_limit_exceeded`, `step_therapy_not_completed`, `information_insufficient_after_request`, `provider_out_of_network_non_emergent`, `provider_not_credentialed_for_service`, `benefit_exhausted`, `duplicate_request`, `not_prior_authorizable_service`, `missing_referral`, `noncompliant_with_plan_medical_policy_version`, `age_gender_limitation`, `requested_not_in_benefit_package_year`, `requestor_not_ordering_or_rendering_provider`, `authorization_not_required`, `timely_filing_window_missed`.

**`place_of_service`** (CMS place-of-service codes): `01` pharmacy, `02` telehealth other than home, `04` homeless shelter, `09` prison, `10` telehealth in patient home, `11` office, `12` home, `13` assisted living, `14` group home, `20` urgent care facility, `21` inpatient hospital, `22` outpatient hospital, `23` emergency room, `24` ambulatory surgical center, `31` skilled nursing facility, `32` nursing facility, `34` hospice, `41` ambulance (land), `51` inpatient psychiatric facility, `62` inpatient rehabilitation facility, `81` independent laboratory, `99` other.

**`diagnosis_code`** (ICD-10-CM subset used in PA requests): `M54.16` radiculopathy lumbar, `M17.11` unilateral primary osteoarthritis right knee, `G47.33` obstructive sleep apnea, `I50.32` chronic diastolic heart failure, `K21.9` GERD without esophagitis, `E11.9` type 2 diabetes without complications, `F32.1` major depressive disorder single episode moderate, `F84.0` autistic disorder, `N18.4` CKD stage 4, `J44.1` COPD with acute exacerbation, `S83.511A` sprain of ACL right knee initial encounter, `C50.911` malignant neoplasm right female breast, `M79.671` pain in right foot, `G43.909` migraine unspecified not intractable, `R07.9` chest pain unspecified, `Z96.641` presence of right artificial knee joint, `I25.10` ASHD of native coronary artery, `K57.30` diverticulosis of large intestine, `M48.06` spinal stenosis lumbar, `E66.01` morbid obesity due to excess calories.

**`service_code`** (HCPCS Level II selections plus imaging/procedure codes shown for illustration; PAS carries them as `productOrService`, code system `https://codesystem.x12.org/005010/1365` where the value set applies — the PAS example uses `1365` code `3` = "Consultation"): `J1745` infliximab 10 mg, `J2350` ocrelizumab 10 mg, `J0881` darbepoetin alfa 1 mcg, `J9299` nivolumab 1 mg, `E0470` respiratory assist device bi-level, `E0601` CPAP device, `K0823` power wheelchair group 2 standard, `L1832` knee orthosis adjustable joint, `A4253` blood glucose test strips, `A4232` insulin syringe, `J3490` unclassified drugs, `99213` established patient office visit (illustrative), `70553` MRI brain with and without contrast (illustrative), `72148` MRI lumbar spine without contrast (illustrative), `72158` MRI lumbar spine with and without contrast (illustrative), `73721` MRI lower extremity joint (illustrative), `97110` therapeutic exercises (illustrative), `45378` colonoscopy diagnostic (illustrative), `29881` knee arthroscopy with meniscectomy (illustrative), `43239` upper GI endoscopy with biopsy (illustrative).

**`provider_type_code`** (X12 external code list 98, used for `Organization.type` and the `authorizedProviderType` extension): `PR` payer; `X3` organization (lab/supplier category used in the PAS requestor example); `P3` physician/primary care (value used as `authorizedProviderType` in the PAS approved example); plus `1P`, `2P`, `3P`, `FA`, `FP`, `GR`, `NE`, `NM`, `PE`, `PT`, `QA`, `QN`, `QR`, `QT`, `S1`, `S2`, `S3`.

**`appeal_level` / `appeal_resolution`**: levels `level_1_internal`, `level_2_internal`, `external_review` (state process), `external_review` (federal/HHS-administered process); resolutions `overturn`, `uphold`, `partial_overturn`, `withdrawn`, `pending`, `deemed_approved_on_expiration`.

**`notice_content_element`** (the audit checklist for decision notices): `specific_reason`, `plan_provision_reference`, `additional_material_description`, `review_procedures_and_time_limits`, `civil_action_statement`, `criterion_reliance_statement`, `scientific_clinical_judgment_explanation`, `expedited_review_description`, `external_review_statement`, `documents_available_statement`, `contact_and_office_information`, `peer_to_peer_offer`, `state_department_of_insurance_contact`, `culturally_linguistically_appropriate_notice`, `voluntary_adr_statement` (29 CFR 2560.503-1(g)(1)(i)–(vi), (j)(5); 45 CFR 147.136(b)(2)).

**`delivery_status`**: `queued`, `sending`, `delivered`, `failed`, `retrying`, `suppressed`, `undeliverable`, `returned_mail`, `expired_unclaimed`, `portal_viewed`.

## 7. Response Examples

### 7.1 `submit_prior_authorization` — approved (PAS response bundle, `A1`)
Field names, `system` URIs and nesting are reproduced from the PAS approved example (`Bundle/ReferralAuthorizationResponseBundleExample`).
```json
{
  "resourceType": "Bundle",
  "id": "PA-2026-000471-Response",
  "meta": { "profile": ["http://hl7.org/fhir/us/davinci-pas/StructureDefinition/profile-pas-response-bundle"] },
  "language": "en",
  "identifier": { "system": "http://example.org/SUBMITTER_TRANSACTION_IDENTIFIER", "value": "A12345" },
  "type": "collection",
  "timestamp": "2026-04-02T11:02:00+05:00",
  "entry": [
    {
      "fullUrl": "http://example.org/fhir/ClaimResponse/PractitionerRequestorResponseExample",
      "resource": {
        "resourceType": "ClaimResponse",
        "id": "PractitionerRequestorResponseExample",
        "meta": { "profile": ["http://hl7.org/fhir/us/davinci-pas/StructureDefinition/profile-claimresponse"] },
        "identifier": [ {
          "system": "http://example.org/PATIENT_EVENT_TRACE_NUMBER",
          "value": "111099",
          "assigner": { "identifier": { "system": "http://example.org/USER_ASSIGNED", "value": "9012345678" } }
        } ],
        "status": "active",
        "type": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/claim-type", "code": "professional" } ] },
        "use": "preauthorization",
        "patient": { "reference": "Patient/SubscriberExample" },
        "created": "2026-04-02T11:02:00+05:00",
        "insurer": { "reference": "Organization/InsurerExample" },
        "requestor": { "reference": "PractitionerRole/ReferralPractitionerRoleExample" },
        "request": { "reference": "Claim/ReferralAuthorizationExample" },
        "outcome": "complete",
        "item": [ {
          "extension": [
            { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemRequestedServiceDate",
              "valuePeriod": { "start": "2026-04-02", "end": "2026-05-02" } },
            { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemPreAuthIssueDate",
              "valueDate": "2026-04-02" },
            { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemPreAuthPeriod",
              "valuePeriod": { "start": "2026-04-02", "end": "2026-05-02" } },
            { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemAuthorizedProvider",
              "extension": [
                { "url": "provider", "valueReference": { "reference": "Practitioner/ReferralPractitionerExample" } },
                { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-authorizedProviderType",
                  "valueCodeableConcept": { "coding": [ { "system": "https://codesystem.x12.org/005010/98", "code": "P3" } ] } }
              ] },
            { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemAuthorizedDetail",
              "extension": [
                { "url": "productOrServiceCode", "valueCodeableConcept": { "coding": [ { "system": "https://codesystem.x12.org/005010/1365", "code": "3", "display": "Consultation" } ] } },
                { "url": "unitPrice", "valueMoney": { "value": 100, "currency": "USD" } },
                { "url": "quantity", "valueQuantity": { "value": 1 } }
              ] }
          ],
          "itemSequence": 1,
          "adjudication": [ {
            "extension": [ {
              "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewAction",
              "extension": [
                { "url": "number", "valueString": "AUTH0001" },
                { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewActionCode",
                  "valueCodeableConcept": { "coding": [ { "system": "https://codesystem.x12.org/005010/306", "code": "A1", "display": "Certified in total" } ] } }
              ]
            } ],
            "category": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/adjudication", "code": "submitted" } ] }
          } ]
        } ]
      }
    },
    { "fullUrl": "http://example.org/fhir/Organization/UMOExample", "resource": { "resourceType": "Organization", "id": "UMOExample", "name": "DR. JOE SMITH CORPORATION" } },
    { "fullUrl": "http://example.org/fhir/Patient/SubscriberExample", "resource": { "resourceType": "Patient", "id": "SubscriberExample", "name": [ { "family": "SMITH", "given": [ "JOE" ] } ], "gender": "male" } }
  ],
  "desk": {
    "request_id": "PA-2026-000471",
    "status": "certified",
    "decision_due_at": "2026-04-09T11:01:00Z",
    "clock_basis": "CMS-0057-F (7 calendar days standard)",
    "decided_at": "2026-04-02T11:02:00Z",
    "authorization_number": "AUTH0001",
    "elapsed_hours": 0.02,
    "within_timeframe": true
  }
}
```

### 7.2 `submit_prior_authorization` / `request_additional_information` — pended (`A4`)
Reproduced from `Bundle/ReferralPendingAuthorizationResponseBundleExample` (note the `administrationReferenceNumber` `PEND0001` and the absence of `itemPreAuthPeriod`).
```json
{
  "resourceType": "Bundle",
  "id": "PA-2026-000472-Response",
  "type": "collection",
  "identifier": { "system": "http://example.org/SUBMITTER_TRANSACTION_IDENTIFIER", "value": "A12346" },
  "timestamp": "2026-04-02T11:04:00+05:00",
  "entry": [ {
    "fullUrl": "http://example.org/fhir/ClaimResponse/PractitionerRequestorPendingResponseExample",
    "resource": {
      "resourceType": "ClaimResponse",
      "id": "PractitionerRequestorPendingResponseExample",
      "status": "active",
      "type": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/claim-type", "code": "professional" } ] },
      "use": "preauthorization",
      "patient": { "reference": "Patient/SubscriberExample" },
      "created": "2026-04-02T11:04:00+05:00",
      "insurer": { "reference": "Organization/InsurerExample" },
      "requestor": { "reference": "PractitionerRole/ReferralPractitionerRoleExample" },
      "request": { "reference": "Claim/ReferralAuthorizationExample" },
      "outcome": "complete",
      "item": [ {
        "extension": [ {
          "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-administrationReferenceNumber",
          "valueString": "PEND0001"
        } ],
        "itemSequence": 1,
        "adjudication": [ {
          "extension": [ {
            "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewAction",
            "extension": [ {
              "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewActionCode",
              "valueCodeableConcept": { "coding": [ { "system": "https://codesystem.x12.org/005010/306", "code": "A4", "display": "Pending" } ] }
            } ]
          } ],
          "category": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/adjudication", "code": "submitted" } ] }
        } ]
      } ]
    }
  } ],
  "desk": {
    "request_id": "PA-2026-000472",
    "status": "pended",
    "info_request": {
      "requested_at": "2026-04-02T11:04:00+05:00",
      "needed_items": ["Serial echocardiogram report", "Six months of conservative-therapy notes"],
      "respond_by": "2026-05-17",
      "tolled_from": "2026-04-02T11:04:00+05:00",
      "tolled_to": null
    },
    "decision_due_at": "2026-05-19T11:03:00Z",
    "clock_basis": "29 CFR 2560.503-1(f)(2)(iii)(A) + (f)(4) tolling",
    "pended_requires_subscription": true,
    "required_action": "create_subscription for org-identifier=9012345678, then deliver_authorization_notification"
  }
}
```

### 7.3 `submit_prior_authorization` — 4XX refusal (`OperationOutcome`, §spec-35)
```json
{
  "resourceType": "OperationOutcome",
  "issue": [ {
    "severity": "error",
    "code": "structure",
    "details": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/operation-outcome", "code": "MSG_DUPLICATE_ITEM_SEQUENCE" } ] },
    "diagnostics": "Claim.item.sequence 2 is used by more than one item; sequences SHALL be unique within the Claim (PAS IG §spec-22 / §spec-34).",
    "expression": ["Bundle.entry[0].resource.item[1].sequence"]
  } ]
}
```
*HTTP semantics:* 4XX = not recoverable by resubmission and always carries one `OperationOutcome`; 5XX = temporary, retryable, and **no** `OperationOutcome` is returned (§spec-39).

### 7.4 `record_clinical_review` — partial certification (`A6` + `addItem`) and denial reason in `processNote`
```json
{
  "request_id": "PA-2026-000471",
  "status": "certified_partial",
  "authorization_number": "AUTH0001",
  "item": [ {
    "itemSequence": 1,
    "adjudication": [ {
      "extension": [ {
        "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewAction",
        "extension": [
          { "url": "number", "valueString": "AUTH0001" },
          { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewActionCode",
            "valueCodeableConcept": { "coding": [ { "system": "https://codesystem.x12.org/005010/306", "code": "A6", "display": "Modified" } ] } }
        ]
      } ],
      "category": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/adjudication", "code": "submitted" } ] }
    } ]
  } ],
  "addItem": [ {
    "itemSequence": [ 1 ],
    "extension": [ { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemAuthorizedDetail",
      "extension": [
        { "url": "productOrServiceCode", "valueCodeableConcept": { "coding": [ { "system": "https://codesystem.x12.org/005010/1365", "code": "3", "display": "Consultation" } ] } },
        { "url": "quantity", "valueQuantity": { "value": 3 } }
      ] } ],
    "adjudication": [ { "extension": [ { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewAction",
      "extension": [ { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewActionCode",
        "valueCodeableConcept": { "coding": [ { "system": "https://codesystem.x12.org/005010/306", "code": "A1", "display": "Certified in total" } ] } } ] } ],
      "category": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/adjudication", "code": "submitted" } ] } } ]
  } ],
  "processNote": [ {
    "number": 1,
    "type": "display",
    "text": "Line 2 not certified: quantity limit exceeded (MDL-330, version 2026.1). A specific reason for this denial is provided per CMS-0057-F and 29 CFR 2560.503-1(g)(1)(i)."
  } ],
  "review": { "review_level": "medical_director_level_2", "reviewer_id": "MD-2201", "elapsed_hours": 61.4, "within_timeframe": true }
}
```

### 7.5 `issue_decision_notice` — adverse determination notice
```json
{
  "notice_id": "NTC-2026-000318",
  "request_id": "PA-2026-000471",
  "notice_type": "partial_denial",
  "channel": "electronic",
  "issued_at": "2026-04-04T09:12:00Z",
  "delivered_at": "2026-04-04T09:12:04Z",
  "delivery_status": "delivered",
  "content": {
    "specific_reason": true,
    "plan_provision_reference": true,
    "additional_material_description": true,
    "review_procedures_and_time_limits": true,
    "criterion_reliance_statement": true,
    "scientific_clinical_judgment_explanation": true,
    "expedited_review_description": true,
    "external_review_statement": true,
    "civil_action_statement": false
  },
  "content_missing": ["civil_action_statement"],
  "appeal_rights": {
    "internal_appeal_days": 180,
    "external_review_days": 120,
    "expedited_appeal_available": true,
    "external_review_process": "state"
  },
  "citations": ["29 CFR 2560.503-1(g)(1)(i)-(vi)", "29 CFR 2560.503-1(h)(3)(i)", "45 CFR 147.136(d)", "CMS-0057-F"],
  "within_timeframe": true
}
```

### 7.6 `query_authorizations` — PAS inquiry response (current result for a replaced authorization)
```json
{
  "operation": "Claim/$inquire",
  "matched": 2,
  "outcome_warning": null,
  "bundles": [
    {
      "resourceType": "Bundle",
      "type": "collection",
      "id": "InquiryResponse-PA-2026-000471",
      "entry": [ {
        "resource": {
          "resourceType": "ClaimResponse",
          "id": "PractitionerRequestorResponseExample",
          "use": "preauthorization",
          "status": "active",
          "outcome": "complete",
          "request": { "reference": "Claim/ReferralAuthorizationExample" },
          "item": [ {
            "itemSequence": 1,
            "adjudication": [ { "extension": [ { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewAction",
              "extension": [
                { "url": "number", "valueString": "AUTH0007" },
                { "url": "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewActionCode",
                  "valueCodeableConcept": { "coding": [ { "system": "https://codesystem.x12.org/005010/306", "code": "A1", "display": "Certified in total" } ] } }
              ] } ],
              "category": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/adjudication", "code": "submitted" } ] } } ]
          } ]
        }
      } ],
      "desk": { "matched_on": "member_id + ordering_provider_npi", "superseded_identifiers": ["AUTH0001"], "current": true }
    }
  ]
}
```
Suppression case (PAS §spec-49/§spec-50): the response adds
```json
{ "resourceType": "OperationOutcome", "issue": [ { "severity": "warning", "code": "suppressed",
  "diagnostics": "One or more open prior authorizations for sensitive care were withheld because the querying provider is neither the ordering nor the rendering provider. Call 1-800-555-0142 with the case identifier for further information." } ] }
```

### 7.7 `file_appeal` / `record_appeal_decision`
```json
{
  "appeal_id": "APL-2026-000092",
  "request_id": "PA-2026-000471",
  "notice_id": "NTC-2026-000318",
  "level": "level_1_internal",
  "filing_party": "member",
  "type": "expedited",
  "received_at": "2026-04-05T08:00:00Z",
  "filing_window_days": 180,
  "filing_timely": true,
  "decision_due_at": "2026-04-08T08:00:00Z",
  "clock_basis": "29 CFR 2560.503-1(i)(2)(i) (urgent care 72 hours)",
  "reviewer_id": "MD-3310",
  "consulting_clinician_id": "MD-1188",
  "reviewer_independent": true,
  "new_information_considered": true,
  "resolution": "overturn",
  "decision_at": "2026-04-06T14:20:00Z",
  "within_timeframe": true,
  "external_review": null,
  "resulting_authorization": { "authorization_number": "AUTH0012", "validity_period": { "start": "2026-04-06", "end": "2026-07-06" } },
  "citations": ["29 CFR 2560.503-1(h)(3)(ii)", "29 CFR 2560.503-1(h)(3)(iii)", "29 CFR 2560.503-1(i)(2)(i)"]
}
```

### 7.8 `list_deadlines`
```json
{
  "as_of_date": "2026-04-05",
  "deadlines": [
    { "deadline_id": "DL-2026-004471", "kind": "initial_decision", "subject_type": "authorization_request", "subject_id": "PA-2026-000472",
      "due_at": "2026-05-19T11:03:00Z", "status": "at_risk", "basis": "29 CFR 2560.503-1(f)(2)(iii)(A)", "days_late": 0, "exposure": "compliance_violation" },
    { "deadline_id": "DL-2026-004472", "kind": "info_request_notice", "subject_type": "authorization_request", "subject_id": "PA-2026-000472",
      "due_at": "2026-04-02T12:00:00Z", "status": "met", "basis": "29 CFR 2560.503-1(c)(1)(i)/f(2)(i)", "days_late": 0, "exposure": "none" },
    { "deadline_id": "DL-2026-004480", "kind": "appeal_decision", "subject_type": "appeal", "subject_id": "APL-2026-000092",
      "due_at": "2026-04-08T08:00:00Z", "status": "met", "basis": "29 CFR 2560.503-1(i)(2)(i)", "hours_late": 0, "exposure": "none" },
    { "deadline_id": "DL-2026-004491", "kind": "external_review_request_window", "subject_type": "appeal", "subject_id": "APL-2026-000087",
      "due_at": "2026-08-02", "status": "upcoming", "basis": "45 CFR 147.136(d)", "days_late": 0, "exposure": "external_review_right_lost" },
    { "deadline_id": "DL-2026-004502", "kind": "notification_delivery", "subject_type": "subscription", "subject_id": "SUB-0007",
      "due_at": "2026-04-04T10:00:00Z", "status": "missed", "basis": "PAS IG §spec-51/§spec-54", "days_late": 1, "exposure": "pended_result_undelivered" }
  ]
}
```

### 7.9 `check_compliance`
```json
{
  "as_of_date": "2026-04-05",
  "violations": [
    { "code": "NOTICE_CONTENT_INCOMPLETE", "subject_id": "NTC-2026-000318",
      "message": "Adverse determination notice omits the statement of the claimant's right to bring a civil action.",
      "citations": ["29 CFR 2560.503-1(g)(1)(iv)"], "remedy": "issue_decision_notice (corrected notice)", "exposure": "deemed_exhaustion" },
    { "code": "PENDED_WITHOUT_SUBSCRIPTION", "subject_id": "PA-2026-000472",
      "message": "Item is pended (A4) and the requestor's sending system has no active PAS subscription, so the final result cannot be delivered.",
      "citations": ["PAS IG §spec-51", "PAS IG §spec-58"], "remedy": "create_subscription", "exposure": "pended_result_undelivered" },
    { "code": "URGENT_DECIDED_ON_STANDARD_CLOCK", "subject_id": "PA-2026-000455",
      "message": "Case was recorded expedited but the decision clock applied was the 15-day pre-service clock.",
      "citations": ["29 CFR 2560.503-1(f)(2)(i)"], "remedy": "list_deadlines / re-decide within 72 hours", "exposure": "compliance_violation" }
  ],
  "ok": ["extension_notice_timeliness", "appeal_reviewer_independence", "authorization_validity_cited", "external_review_statements"],
  "totals": { "open_deadlines": 41, "at_risk": 6, "missed": 1, "exposures": { "deemed_exhaustion": 1, "pended_result_undelivered": 1 } }
}
```

### 7.10 `get_reference_data` (excerpt — the registry that makes §5 auditable)
```json
{
  "table": "decision_clock",
  "rows": [
    { "plan_type": "erisa_group_health", "request_class": "expedited", "timeframe": "72 hours", "basis": "29 CFR 2560.503-1(f)(2)(i)" },
    { "plan_type": "erisa_group_health", "request_class": "pre_service_standard", "timeframe": "15 days + one 15-day extension", "basis": "29 CFR 2560.503-1(f)(2)(iii)(A)" },
    { "plan_type": "erisa_group_health", "request_class": "post_service", "timeframe": "30 days + one 15-day extension", "basis": "29 CFR 2560.503-1(f)(2)(iii)(B)" },
    { "plan_type": "medicare_advantage", "request_class": "standard", "timeframe": "7 calendar days (extendable 14)", "basis": "42 CFR 422.568" },
    { "plan_type": "medicare_advantage", "request_class": "expedited", "timeframe": "72 hours", "basis": "42 CFR 422.572" },
    { "plan_type": "medicaid_mco", "request_class": "standard", "timeframe": "14 calendar days (7 under CMS-0057-F)", "basis": "42 CFR 438.210(d); CMS-0057-F" },
    { "plan_type": "medicaid_mco", "request_class": "expedited", "timeframe": "72 hours", "basis": "42 CFR 438.210(d)(2)" },
    { "plan_type": "qhp_ffe", "request_class": "standard", "timeframe": "7 calendar days", "basis": "CMS-0057-F" }
  ],
  "tables_available": ["plan_type","urgency","review_action_code","adjudication_category","request_category","denial_reason_code","place_of_service","diagnosis_code","service_code","provider_type_code","appeal_level","appeal_resolution","notice_content_element","delivery_status","decision_clock","appeal_clock"]
}
```

### 7.11 `get_authorization_request` (excerpt — case state with its clock and delivery log)
```json
{
  "request_id": "PA-2026-000472",
  "claim_id": "ReferralAuthorizationExample",
  "transaction_identifier": { "system": "http://example.org/SUBMITTER_TRANSACTION_IDENTIFIER", "value": "A12346" },
  "member_id": "12345678901",
  "coverage": { "coverage_id": "COV-88213", "plan_id": "MDC-PPO-2026", "plan_type": "erisa_group_health", "network_status": "in_network" },
  "requestor": { "npi": "1234567893", "ordering_provider_npi": "1234567893", "rendering_provider_npi": "1234567893", "organization_npi": "8189991234" },
  "review_type": "pre_service",
  "claim_type": "professional",
  "urgency": "standard",
  "received_at": "2026-04-02T11:04:00+05:00",
  "status": "pended",
  "clock": { "decision_due_at": "2026-05-19T11:03:00Z", "basis": "29 CFR 2560.503-1(f)(2)(iii)(A)", "tolled": true, "extension_used": false, "info_request": { "needed_items": ["Serial echocardiogram report"], "respond_by": "2026-05-17" } },
  "service_lines": [
    { "sequence": 1, "product_or_service": "72148", "quantity": 1, "place_of_service": "22", "diagnosis_sequence": [1],
      "authorization_state": "pended", "review_action_code": "A4", "review_action_number": "PEND0001" }
  ],
  "clinical_reviews": [ { "review_id": "REV-2026-001204", "review_level": "nurse_level_1", "reviewer_id": "RN-4412", "criteria_applied": [ { "policy_id": "MDL-118", "version": "2026.1" } ], "reviewed_at": "2026-04-02T14:40:00Z", "within_timeframe": true } ],
  "authorization_id": null,
  "notices": [ { "notice_id": "NTC-2026-000319", "notice_type": "pended_info_request", "channel": "electronic", "delivery_status": "delivered" } ],
  "subscription_required": true,
  "deliveries": [ { "notification_id": "NTF-2026-0031", "event": "pended", "sent_at": "2026-04-02T11:05:00Z", "http_status": 202, "attempts": 1, "delivered_at": "2026-04-02T11:05:01Z" } ],
  "citations": ["HL7 Da Vinci PAS IG v2.2.1", "29 CFR 2560.503-1(f)(2)(iii)(A)"]
}
```

### 7.12 `get_plan_profile` (excerpt)
```json
{
  "payer_id": "MDCAP",
  "payer_name": "Maryland Capital Insurance Company",
  "naic_company_code": "47012",
  "pas_base_url": "https://api.mdcap.example/fhir/R4",
  "isa06_sender_identifier": "9012345678",
  "plan_products": [
    { "plan_id": "MDC-PPO-2026", "product_name": "Capital Choice PPO", "plan_type": "erisa_group_health", "state": "MD", "external_review_process": "state" },
    { "plan_id": "MDC-MA-2026-HMO", "product_name": "Capital Advantage HMO", "plan_type": "medicare_advantage", "state": "MD", "external_review_process": "federal" },
    { "plan_id": "MDC-MCO-2026", "product_name": "Capital Community MCO", "plan_type": "medicaid_mco", "state": "MD", "external_review_process": "state" }
  ],
  "medical_policy_set_version": "2026.1",
  "medical_director_roster": [ { "reviewer_id": "MD-2201", "credentials": "MD", "specialty": "cardiology", "npi": "1477889900" } ],
  "extension_policy": { "max_extensions": 1, "notice_required_before_expiry": true },
  "notification_channels": ["rest-hook", "portal", "fax", "mail"],
  "as_of_date": "2026-04-05"
}
```

**Source citations used throughout:** HL7 Da Vinci Prior Authorization Support (PAS) FHIR IG v2.2.1 — *Technical Specification* (Claim `$submit`, response bundle, `ClaimResponse.item.adjudication.extension(reviewAction)`, pended/subscription rules §spec-51–§spec-59, inquiry operation, error handling §spec-35–§spec-41, bundle rules §spec-11–§spec-34, §spec-43), the IG's `Bundle/ReferralAuthorizationResponseBundleExample`, `Bundle/ReferralPendingAuthorizationResponseBundleExample` and `extension-reviewAction` definitions (X12 external code list 306); ASC X12N/005010X217 (278 Health Care Services Review) as the mapping target for PAS; 29 CFR 2560.503-1 (claims procedure: (c)(1)(i), (f)(2), (f)(4), (g)(1)–(g)(2), (h)(2)–(h)(3), (i)(2), (i)(4), (j), (l)); 42 CFR 422.568 and 422.572; 42 CFR 438.210(d); 45 CFR 147.136 (internal claims/appeals and the four-month external-review request window); CMS-0057-F fact sheet (72 hours expedited / 7 calendar days standard, specific reason for every denial).