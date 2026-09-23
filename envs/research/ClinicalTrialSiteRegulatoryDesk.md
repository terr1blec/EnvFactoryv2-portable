## 1. Direction

**ClinicalTrialSiteRegulatoryDesk** — a site-level clinical-trial regulatory ledger and registry-compliance desk (health domain, currently entirely unrepresented in the catalogue; the catalogue's only "document review" workflows are academic peer review and journal production).

The gap it fills: no existing environment is driven by **statutory clocks over a live research protocol**. Existing systems own decisions (peer-review verdicts, approval decisions, IRB-like outcomes) but none own *regulatory deadlines that start the moment a human event occurs* (first subject consent → 21-day registration clock; SAE awareness → expedited reporting; primary completion date → 1-year results clock; annual record verification). It is the "counterpart" to `HistoricalTheologyManuscriptDesk`'s dated revision windows, transplanted into a domain where the windows are fixed by federal regulation.

## 2. Overview

The desk is the **site's** (investigator's) system of record for the human-subject-protection and registration obligations attached to the protocols it runs. It owns: the study record and its ClinicalTrials.gov projection; protocol amendments and their implementation gate; IRB submissions and determinations; informed-consent versions and subject-level re-consent state; the subject enrollment ledger; the safety-event ledger with expedited-reporting classification; and registry submissions. It **does not own**: the sponsor's IND (the site notifies the sponsor, which files the IND safety report with FDA under 21 CFR 312.32(c)); the IRB's own meeting/agenda system (the desk records determinations it receives); the EDC/clinical database (enrollment counts are recorded, not derived); FDA's ESG gateway; or drug supply.

Core relations: a `study` has many `protocol_amendment`s, `irb_submission`s, `consent_version`s, `subject`s, `safety_event`s and `registry_submission`s. An amendment is implemented only after its linked IRB submission is approved (21 CFR 312.30(b)(2)); a consent version becomes usable only when its IRB submission is approved; the first enrolled subject's consent date starts the 21-day registration clock (42 CFR 11.24(a), 11.22(a)(3)); a serious safety event starts the site→sponsor "immediately" notification obligation (21 CFR 312.64(b)) and, when the sponsor's inbound IND safety report arrives, an IRB-forwarding obligation (21 CFR 56.108(b)).

## 3. Entities

Dates are ISO 8601 (`YYYY-MM-DD`), matching ClinicalTrials.gov API v2's `{"date": "2024-03-15", "type": "ACTUAL"}` date-struct convention ([ClinicalTrials.gov API v2 structure](https://clinicaltrials.gov/api/v2/studies), [v2 reference](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/clinicaltrials-database/references/api_reference.md)).

### 3.1 `study`
Purpose: the site's protocol record; mirrors ClinicalTrials.gov `protocolSection` identification/status/design modules ([42 CFR 11.28(a)(2)](https://www.ecfr.gov/current/title-42/chapter-I/subchapter-A/part-11/subpart-B)) and carries the site's clocks.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `study_id` | string | PK, pattern `^STD-\d{4}-\d{3}$` | — | Site record id |
| `protocol_number` | string | required | — | "Unique Protocol Identification Number" (11.28(a)(2)(iv)(A)) |
| `nct_id` | string\|null | `^NCT\d{8}$` | null | Registry id, set when registration is released |
| `brief_title` | string | required, ≤300 | — | 11.28(a)(2)(i)(A) |
| `official_title` | string | required | — | 11.28(a)(2)(i)(B) |
| `brief_summary` | string | required, CommonMark | — | 11.28(a)(2)(i)(C) |
| `study_type` | enum | `INTERVENTIONAL`,`OBSERVATIONAL`,`EXPANDED_ACCESS` | `INTERVENTIONAL` | 11.10(b) |
| `phase` | enum | `EARLY_PHASE1`,`PHASE1`,`PHASE2`,`PHASE3`,`PHASE4`,`NA` | `NA` | 11.28(a)(2)(i)(F); v2 `filter.phase` values |
| `primary_purpose` | enum | `TREATMENT`,`PREVENTION`,`DIAGNOSTIC`,`SUPPORTIVE_CARE`,`SCREENING`,`HEALTH_SERVICES_RESEARCH`,`BASIC_SCIENCE`,`DEVICE_FEASIBILITY`,`OTHER` | `TREATMENT` | 11.28(a)(2)(i)(D) |
| `conditions` | string[] | ≥1 | — | 11.28(a)(2)(i)(I) |
| `interventions` | object[] | `{name, other_names[], type, description}` | — | 11.28(a)(2)(i)(J)–(M), `type` from intervention-type table |
| `studies_fda_regulated_drug` | bool | — | false | 11.28(a)(2)(i)(O) |
| `studies_fda_regulated_device` | bool | — | false | 11.28(a)(2)(i)(N) |
| `ind_number` | string\|null | `^(IND \d{6}, (CDER\|CBER))$` | null | 11.28(a)(2)(iv)(C) |
| `lead_sponsor_name` | string | required | — | 11.28(a)(2)(iii)(A) |
| `responsible_party` | enum | `SPONSOR`,`PRINCIPAL_INVESTIGATOR`,`SPONSOR_INVESTIGATOR` | `SPONSOR` | 11.28(a)(2)(iii)(B) |
| `site_status` | enum | `NOT_ACTIVATED`,`ACTIVE`,`ENROLLMENT_PAUSED`,`SUSPENDED`,`CLOSED` | `NOT_ACTIVATED` | Site lifecycle (IRB suspension per 21 CFR 56.113) |
| `overall_recruitment_status` | enum | 9 registry values | `NOT_YET_RECRUITING` | Mirrors v2 `statusModule.overallStatus` |
| `is_applicable_clinical_trial` | bool | computed | — | Determined from 42 CFR 11.22(b) (interventional + non-phase-1 drug / device + US site or IND/IDE) |
| `irb_approval_expiration_date` | date\|null | — | null | Continuing review must occur not less than once per year (21 CFR 56.109(f)) |
| `first_enrollment_date` | date\|null | set once | null | 11.22(a)(3): trial is initiated when the first human subject is enrolled |
| `registration_due_date` | date\|null | computed | null | `first_enrollment_date + 21 calendar days` (42 CFR 11.24(a)) |
| `registration_released_date` | date\|null | — | null | Posting not later than 30 calendar days after submission (11.35(a)) |
| `primary_completion_date` | date\|null | — | null | 11.10(b) |
| `completion_date` | date\|null | — | null | 11.10(b) |
| `results_due_date` | date\|null | computed | null | `primary_completion_date + 1 year` (11.44(a)), adjusted by certification/extension |
| `enrollment_actual` | integer | ≥0 | 0 | 11.28(a)(2)(i)(V) |
| `last_verification_date` | date\|null | — | null | "Record Verification Date" (11.28(a)(2)(iv)(E)) |
| `next_verification_due_date` | date\|null | computed | null | `last_verification_date + 12 months` (42 CFR 11.64(a)(1)(A), (e)) |

### 3.2 `protocol_amendment`
Purpose: a change in the protocol requiring FDA/IRB handling before implementation (21 CFR 312.30(b), (d), (e)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `amendment_id` | string | PK `^AMD-\d{4}-\d{3}$` | — | — |
| `study_id` | string | FK required | — | — |
| `amendment_number` | integer | unique per study, sequential | auto | "reference (date and number) to the submission" (312.30(d)(1)(ii)) |
| `amendment_type` | enum | `CHANGE_IN_PROTOCOL`,`NEW_PROTOCOL`,`NEW_INVESTIGATOR` | `CHANGE_IN_PROTOCOL` | 312.30(d) header text |
| `description` | string | required | — | Brief description of the change (312.30(d)(1)(ii)) |
| `change_categories` | enum[] | `DOSAGE_OR_EXPOSURE_INCREASE`,`SUBJECT_NUMBER_INCREASE`,`DESIGN_CHANGE`,`NEW_MONITORING_TEST`,`DROPPED_SAFETY_TEST`,`ELIGIBILITY_CHANGE`,`CONSENT_REVISION`,`ADMINISTRATIVE` | `[]` | 312.30(b)(1)(i)–(iii) |
| `significantly_affects_safety` | bool | — | false | 312.30(b)(1) trigger |
| `increases_risk_to_subjects` | bool | — | false | Drives mandatory re-consent |
| `submitted_to_fda_date` | date\|null | — | null | 312.30(b)(2)(i)(a) |
| `new_investigator_name` | string\|null | required if `NEW_INVESTIGATOR` | null | 312.30(c) |
| `new_investigator_added_date` | date\|null | — | null | 312.30(c) |
| `fda_notification_due_date` | date\|null | computed | null | `new_investigator_added_date + 30 calendar days` (312.30(c)) |
| `irb_submission_id` | string\|null | FK | null | Ties to §3.3 |
| `irb_approval_date` | date\|null | — | null | 312.30(b)(2)(i)(b) |
| `status` | enum | `DRAFT`,`SUBMITTED`,`IRB_PENDING`,`APPROVED`,`DEFERRED`,`DISAPPROVED`,`IMPLEMENTED`,`IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION`,`WITHDRAWN` | `DRAFT` | Amendment lifecycle |
| `implementation_date` | date\|null | ≥ `irb_approval_date` unless emergency | null | 312.30(e) |
| `emergency_exception` | bool | — | false | 312.30(b)(2)(ii) — change to eliminate an apparent immediate hazard |
| `irb_notification_date` | date\|null | ≤ `implementation_date + 5 working days` when emergency | null | 21 CFR 56.104(c) |

### 3.3 `irb_submission`
Purpose: one submission to the reviewing IRB and its determination (21 CFR 56.108, 56.109, 56.110, 56.113).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `submission_id` | string | PK `^IRB-\d{4}-\d{4}$` | — | — |
| `study_id` | string | FK required | — | — |
| `amendment_id`, `consent_version_id`, `safety_event_id` | string\|null | FKs | null | Source linkage |
| `submission_type` | enum | `INITIAL_REVIEW`,`AMENDMENT`,`CONTINUING_REVIEW`,`CONSENT_REVISION`,`REPORTABLE_NEW_INFORMATION`,`UNANTICIPATED_PROBLEM`,`PROTOCOL_DEVIATION`,`NONCOMPLIANCE`,`SAFETY_REPORT_FORWARD`,`STUDY_CLOSURE` | — | Categories assigned by the desk |
| `review_type` | enum | `CONVENED`,`EXPEDITED`,`EXEMPT` | `CONVENED` | 56.108(c) vs 56.110 |
| `submitted_date` | date | required | — | — |
| `determination` | enum | `PENDING`,`APPROVED`,`APPROVED_WITH_MODIFICATIONS`,`DEFERRED`,`DISAPPROVED`,`SUSPENDED`,`TERMINATED` | `PENDING` | 56.109(a), 56.113 |
| `determination_date` | date\|null | — | null | — |
| `required_modifications` | string[] | — | `[]` | 56.109(e) |
| `approval_expiration_date` | date\|null | ≤ `determination_date + 12 months` | null | 56.109(f) |
| `next_continuing_review_due_date` | date\|null | computed | null | `approval_expiration_date` |
| `reported_to_fda_date` / `reported_to_institutional_officials_date` | date\|null | required for `UNANTICIPATED_PROBLEM`, `NONCOMPLIANCE`, `SUSPENDED`, `TERMINATED` | null | 56.108(b), 56.113 |

### 3.4 `consent_version`
Purpose: an IRB-approved informed-consent document version (21 CFR 50.25, 50.27; 56.109(b)–(d)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `consent_version_id` | string | PK `^ICF-\d+\.\d+$` | — | — |
| `study_id` | string | FK required | — | — |
| `version` | string | required | — | e.g. `3.0` |
| `version_date` | date | required | — | — |
| `irb_approval_date` | date\|null | — | null | Not usable until set |
| `effective_date` | date\|null | ≥ `irb_approval_date` | null | Start of permitted use |
| `superseded` | bool | — | false | Set when a newer version is effective |
| `includes_registry_statement` | bool | must be true when study `is_applicable_clinical_trial` | false | 21 CFR 50.25(c) mandated statement |
| `amendment_id` | string\|null | FK | null | Amendment that forced the revision |
| `requires_reconsent` | bool | — | false | True when the linked amendment `increases_risk_to_subjects` (FDA informed-consent guidance: revised form documents willingness to continue) |
| `reconsent_due_date` | date\|null | computed | null | `effective_date + site_profile.reconsent_window_days` |
| `state` | enum | `DRAFT`,`SUBMITTED`,`APPROVED`,`ACTIVE`,`SUPERSEDED`,`WITHDRAWN` | `DRAFT` | Lifecycle |

### 3.5 `subject`
Purpose: the site's enrollment and consent ledger; drives the 21-day registration clock and re-consent obligations.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `subject_id` | string | PK `^STD-\d{4}-\d{3}-\d{4}$` | — | Site screening number |
| `study_id` | string | FK required | — | — |
| `status` | enum | `SCREENING`,`SCREEN_FAILURE`,`ENROLLED`,`ON_TREATMENT`,`COMPLETED`,`WITHDRAWN`,`LOST_TO_FOLLOW_UP` | `SCREENING` | — |
| `consented_version_id` | string | FK required at creation | — | Version signed at first consent |
| `consented_date` | date | required, ≤ today | — | Date the subject signs the ICF (enrollment date per the Final Rule) |
| `current_consent_version_id` | string | FK | = `consented_version_id` | Version currently in force |
| `reconsent_date` | date\|null | — | null | Date of most recent re-consent |
| `reconsent_required` | bool | computed | false | true when a `requires_reconsent` version is ACTIVE and `current_consent_version_id` is older |
| `reconsent_due_date` | date\|null | computed | null | Copied from the active version's due date |
| `enrollment_date` | date\|null | set when `status` → `ENROLLED` | null | The study's `first_enrollment_date` = min(enrollment_date) |
| `arm` | string\|null | — | null | Registry arm label |
| `withdrawal_reason` | string\|null | required when `WITHDRAWN` | null | — |
| `status_change_date` | date | required | — | — |

### 3.6 `safety_event`
Purpose: the site's AE/SAE record, its seriousness/expectedness/causality assessment, and the two reporting chains (site→sponsor; sponsor IND report→IRB).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `safety_event_id` | string | PK `^SAE-\d{4}-\d{4}$` | — | — |
| `study_id`, `subject_id` | string | FK required | — | — |
| `event_term` | string | required | — | Verbatim reported term |
| `onset_date` | date | required | — | — |
| `awareness_date` | date | required, ≥ `onset_date` | — | Site's first receipt of the information; starts all clocks |
| `severity` | enum | `MILD`,`MODERATE`,`SEVERE` | `MILD` | — |
| `is_serious` | bool | required | — | 312.32(a) "serious" |
| `seriousness_criteria` | enum[] | `DEATH`,`LIFE_THREATENING`,`INPATIENT_HOSPITALIZATION`,`PROLONGED_HOSPITALIZATION`,`PERSISTENT_OR_SIGNIFICANT_DISABILITY`,`CONGENITAL_ANOMALY`,`IMPORTANT_MEDICAL_EVENT` | `[]` | Verbatim from 312.32(a) |
| `is_expected` | bool | required | — | 312.32(a) "unexpected" inverse (vs. investigator brochure/protocol risk info) |
| `causality` | enum | `NOT_RELATED`,`UNLIKELY_RELATED`,`POSSIBLY_RELATED`,`PROBABLY_RELATED`,`DEFINITELY_RELATED` | `NOT_RELATED` | Investigator assessment required by 312.64(b) |
| `has_reasonable_possibility` | bool | computed | — | true for `POSSIBLY`/`PROBABLY`/`DEFINITELY` (312.32(a) "reasonable possibility") |
| `is_fatal_or_life_threatening` | bool | computed | — | `DEATH` or `LIFE_THREATENING` in criteria |
| `classification` | enum | `SERIOUS_UNEXPECTED_SUSPECTED`,`UNEXPECTED_FATAL_OR_LIFE_THREATENING_SUSPECTED`,`SERIOUS_EXPECTED`,`SERIOUS_UNRELATED`,`NONSERIOUS` | computed | Drives §5 rule table |
| `sponsor_notification_required` | bool | computed = `is_serious` | — | 312.64(b) "immediately report" |
| `sponsor_notification_date` | date\|null | — | null | Recorded by `notify_sponsor_of_safety_event` |
| `sponsor_notification_due_date` | date | computed | — | `awareness_date + site_profile.sae_notification_window_hours` (default 24h; protocol/sponsor requirement) |
| `sponsor_ind_report_received_date` | date\|null | — | null | Inbound IND safety report from sponsor |
| `sponsor_ind_classification` | enum\|null | `7_CALENDAR_DAY`,`15_CALENDAR_DAY`,`NOT_REPORTABLE` | null | 312.32(c)(1)–(2) |
| `sponsor_fda_submission_date` | date\|null | — | null | As reported by the sponsor |
| `irb_forward_due_date` | date\|null | computed | null | `sponsor_ind_report_received_date + site_profile.irb_report_window_working_days` (default 5 working days) |
| `irb_submission_id` | string\|null | FK | null | Created by `forward_safety_report_to_irb` |
| `reports` | object[] | `{report_type: INITIAL\|FOLLOW_UP, date, summary}` | `[]` | 312.32(d)(2) "Followup IND Safety Report" |

### 3.7 `registry_submission`
Purpose: an outbound submission to the ClinicalTrials.gov record (registration/update/results) with its regulated deadline, mirroring PRS submission semantics.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `registry_submission_id` | string | PK `^RS-\d{4}-\d{4}$` | — | — |
| `study_id` | string | FK required | — | — |
| `submission_type` | enum | `REGISTRATION`,`UPDATE`,`RESULTS` | — | 11.24 / 11.64 / 11.44 |
| `change_reason` | enum | `SIGNIFICANT_STATUS_CHANGE`,`PROTOCOL_AMENDMENT_APPROVED`,`ANNUAL_VERIFICATION`,`ENROLLMENT_UPDATE`,`CORRECTION`,`RESULTS_SUBMISSION` | — | 11.64(a) |
| `trigger_date` | date\|null | required for `UPDATE` | null | Date of the change event |
| `fields_changed` | string[] | dotted `protocolSection.*` paths | `[]` | — |
| `deadline_date` | date | computed | — | REGISTRATION → `registration_due_date`; UPDATE → `trigger_date + 30 calendar days`; RESULTS → `results_due_date` |
| `submitted_date` | date | required | — | — |
| `status` | enum | `PENDING_REVIEW`,`PROBLEM`,`RELEASED`,`REJECTED` | `PENDING_REVIEW` | — |
| `released_date` | date\|null | — | null | Posting due within 30 calendar days of submission (11.35(a), 11.52) |
| `posting_due_date` | date | computed | — | `submitted_date + 30 calendar days` |
| `delay_certification` | enum | `NONE`,`NEW_USE`,`INITIAL_APPROVAL` | `NONE` | 11.44(b)/(c) |
| `certification_submitted_date` | date\|null | required if certification ≠ NONE | null | 11.44(b)(1) |
| `extension_request` | object\|null | `{requested_date, reason, estimate_submission_date, decision: PENDING\|GRANTED\|DENIED, new_deadline_date}` | null | 11.44(e) good-cause extension |
| `on_time` | bool | computed | — | `submitted_date ≤ deadline_date` |

## 4. Tools

28 tools, all under §1–§7 use cases. Every tool either discovers an input/identifier, advances state, verifies an effect, or provides a recovery path.

**Site & reference (2)**

1. `get_site_profile` — *discovery/config.* Params: none. Returns the site institution name, OHRP Federalwide Assurance number, IRB of record (name, OHRP/FDA IRB registration number, `review_panels[]`), principal investigator (name, official title, affiliation, `form_1572_on_file`), plus `policy_windows` (`sae_notification_window_hours` 24, `irb_report_window_working_days` 5, `reconsent_window_days` 30, `record_update_window_days` 30, `results_year_months` 12) and `today` (simulated clock, default `2026-03-02`). Errors: none.
2. `get_reference_data` — *discovery.* Params: `table` (string, one of the §6 tables, optional; omit for all). Returns the lookup tables and the `deadline_rules` table. Errors: `UNKNOWN_TABLE`.

**Study discovery (3)**

3. `list_studies` — Params: `site_status`, `overall_recruitment_status`, `query` (title substring), `has_open_deadlines` (bool), `page_size` (default 20, max 100), `page_token`. Returns `{studies[], total_count, next_page_token}` (token pagination as in v2). Errors: `INVALID_FILTER`.
4. `get_study` — Params: `study_id` **or** `nct_id`. Returns the full §3.1 record plus nested `counts` (amendments, open IRB submissions, active consent version, subjects by status, open safety events, pending registry submissions). Errors: `STUDY_NOT_FOUND`, `INVALID_IDENTIFIER`.
5. `list_deadlines` — *the dated inventory.* Params: `study_id` (optional), `horizon_days` (default 30), `include_overdue` (default true), `category` (`REGISTRATION`,`RESULTS`,`RECORD_VERIFICATION`,`IRB_CONTINUING_REVIEW`,`AMENDMENT_IMPLEMENTATION`,`CONSENT_RECONSENT`,`SAFETY_REPORTING`,`REGISTRY_UPDATE`). Returns one row per obligation: `{deadline_id, study_id, category, obligation, regulation, basis_date, due_date, days_remaining, status: OVERDUE|DUE_TODAY|DUE_SOON|SCHEDULED, entity_ref}`. Errors: `STUDY_NOT_FOUND`.

**Amendments & IRB (6)**

6. `create_protocol_amendment` — advances protocol state. Params: `study_id`, `amendment_type`, `description`, `change_categories` (default `[]`), `significantly_affects_safety` (default false), `increases_risk_to_subjects` (default false), `submitted_to_fda_date` (nullable), `new_investigator_name`, `new_investigator_added_date`. Behavior: assigns `amendment_number`; for `NEW_INVESTIGATOR` computes `fda_notification_due_date` = added + 30 calendar days (312.30(c)); sets `status=SUBMITTED` or `DRAFT`. Return: the amendment. Errors: `STUDY_NOT_FOUND`, `STUDY_CLOSED`, `MISSING_INVESTIGATOR_FIELDS`.
7. `list_amendments` — Params: `study_id`, `status`, `pending_implementation_only`. Returns amendments with `irb_submission_id`, `irb_approval_date`, `implementation_blocked` (bool) and `blocking_reason`. Errors: `STUDY_NOT_FOUND`.
8. `create_irb_submission` — Params: `study_id`, `submission_type`, `review_type` (default `CONVENED`), `submitted_date`, plus one of `amendment_id`/`consent_version_id`/`safety_event_id`/`description`. Behavior: enforces that a `DISAPPROVED`/`DEFERRED` outcome is impossible through expedited review (56.110(b): expedited reviewers "may not disapprove"); for `UNANTICIPATED_PROBLEM` and `NONCOMPLIANCE` sets `reported_to_fda_date` obligation; creates the submission in `PENDING`. Return: submission id + next steps. Errors: `STUDY_NOT_FOUND`, `SOURCE_ENTITY_NOT_FOUND`, `DUPLICATE_OPEN_SUBMISSION`, `INVALID_REVIEW_TYPE`.
9. `get_irb_submission` — Params: `submission_id`. Returns the record with linked entity snapshot and `expedited_disapproval_forbidden` (bool). Errors: `SUBMISSION_NOT_FOUND`.
10. `record_irb_determination` — *advance + rule enforcement.* Params: `submission_id`, `determination`, `determination_date`, `required_modifications` (default `[]`), `approval_expiration_date` (nullable), `reported_to_fda_date`, `reported_to_institutional_officials_date`. Behavior: on `APPROVED`/`APPROVED_WITH_MODIFICATIONS` sets `approval_expiration_date` defaulting to determination + 12 months (56.109(f)) and, for `CONTINUING_REVIEW`, updates `study.irb_approval_expiration_date` and `next_verification` of the IRB clock; on `SUSPENDED`/`TERMINATED` sets `study.site_status=SUSPENDED` and blocks new enrollments (56.113); on amendment-linked approval sets `amendment.irb_approval_date` and `status=APPROVED`. Return: updated submission + side effects list. Errors: `SUBMISSION_NOT_FOUND`, `DETERMINATION_ALREADY_RECORDED`, `EXPEDITED_DISAPPROVAL_NOT_ALLOWED`, `MISSING_EXPIRATION_DATE`.
11. `implement_amendment` — *gate.* Params: `amendment_id`, `implementation_date`, `emergency_exception` (default false), `irb_notification_date` (required when emergency). Behavior: allows implementation only when the linked IRB submission is `APPROVED`/`APPROVED_WITH_MODIFICATIONS` (312.30(b)(2)(i)(b)); with `emergency_exception=true` (change to eliminate an apparent immediate hazard, 312.30(b)(2)(ii)) allows immediate implementation but requires `irb_notification_date` within 5 working days of implementation (56.104(c)) — otherwise returns `EMERGENCY_NOTIFICATION_OVERDUE`. Sets `status=IMPLEMENTED` / `IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION` and opens a registry-update obligation (30 calendar days). Errors: `AMENDMENT_NOT_FOUND`, `IRB_APPROVAL_REQUIRED`, `FDA_SUBMISSION_REQUIRED`, `EMERGENCY_NOTIFICATION_OVERDUE`, `ALREADY_IMPLEMENTED`.

**Consent & subjects (6)**

12. `create_consent_version` — Params: `study_id`, `version`, `version_date`, `amendment_id` (nullable), `includes_registry_statement` (default true), `requires_reconsent` (default false), `reconsent_due_date` (nullable). Behavior: validates that an applicable clinical trial's consent document carries the 50.25(c) registry statement (`includes_registry_statement=false` → `REGISTRY_STATEMENT_REQUIRED`); when linked to an amendment with `increases_risk_to_subjects=true` forces `requires_reconsent=true`; creates in `DRAFT`. Errors: `STUDY_NOT_FOUND`, `REGISTRY_STATEMENT_REQUIRED`, `VERSION_ALREADY_EXISTS`, `RECONSENT_REQUIRED_BY_AMENDMENT`.
13. `list_consent_versions` — Params: `study_id`, `state`, `active_only`. Returns versions with `subjects_on_version` counts. Errors: `STUDY_NOT_FOUND`.
14. `list_subjects` — Params: `study_id`, `status`, `reconsent_required_only` (bool), `page_size`, `page_token`. Returns subject rows with `current_consent_version_id`, `reconsent_due_date`, `open_safety_event_count`. Errors: `STUDY_NOT_FOUND`.
15. `get_subject` — Params: `subject_id`. Returns the subject record plus `consent_history[]` and linked safety events. Errors: `SUBJECT_NOT_FOUND`.
16. `record_subject_consent` — *core state advance; starts the 21-day clock.* Params: `study_id`, `subject_id` (omit to allocate), `consented_version_id`, `consented_date`, `status` (`SCREENING`|`ENROLLED`, default `SCREENING`), `enrollment_date` (nullable), `arm`. Behavior: rejects a consent version whose `state` is not `APPROVED`/`ACTIVE` or whose `effective_date` > `consented_date` (`CONSENT_VERSION_NOT_EFFECTIVE`); rejects enrollment when `study.site_status ≠ ACTIVE` (`STUDY_NOT_ACTIVE`), when the IRB approval has lapsed (`IRB_APPROVAL_LAPSED`), or when the study is past its enrollment target; on the first `ENROLLED` subject sets `study.first_enrollment_date` = consented/enrollment date and computes `registration_due_date = +21 calendar days`, returning a `deadline_created` warning if registration is absent. Returns subject + `study_clocks`. Errors: as listed, plus `SUBJECT_ID_CONFLICT`, `CONSENT_BEFORE_IRB_APPROVAL`.
17. `update_subject_status` — Params: `subject_id`, `status`, `status_change_date`, `withdrawal_reason` (required for `WITHDRAWN`). Behavior: valid transitions only (see §5); blocks `ENROLLED`/`ON_TREATMENT` while `study.site_status ∈ {SUSPENDED, ENROLLMENT_PAUSED}`; maintains `study.enrollment_actual`. Errors: `INVALID_STATUS_TRANSITION`, `WITHDRAWAL_REASON_REQUIRED`, `STUDY_ENROLLMENT_BLOCKED`.
18. `record_reconsent` — Params: `subject_id`, `consent_version_id`, `reconsent_date`. Behavior: clears `reconsent_required`, updates `current_consent_version_id`, appends consent history; rejects a re-consent dated before the version's `effective_date`; accepts re-consent recorded after `reconsent_due_date` but returns `RECONSENT_OVERDUE` warning (an unreconsented subject on an outdated version is a reportable finding). Errors: `SUBJECT_NOT_FOUND`, `CONSENT_VERSION_NOT_EFFECTIVE`, `VERSION_NOT_NEWER`.

**Safety (5)**

19. `report_safety_event` — *core state advance + classification.* Params: `study_id`, `subject_id`, `event_term`, `onset_date`, `awareness_date`, `severity`, `is_serious`, `seriousness_criteria`, `is_expected`, `causality`, `report_type` (default `INITIAL`). Behavior: computes `has_reasonable_possibility`, `is_fatal_or_life_threatening`, `classification` per the §6 reportability table (312.32(c)); sets `sponsor_notification_required` and `sponsor_notification_due_date` (awareness + 24h site protocol window); for a `FOLLOW_UP` report appends to `reports[]` and re-runs classification (312.32(d)(2)); re-classification on upgraded information (312.32(d)(3)) opens a 15-calendar-day obligation. Returns the event with `reporting_obligations[]`. Errors: `STUDY_NOT_FOUND`, `SUBJECT_NOT_FOUND`, `ONSET_AFTER_AWARENESS`, `SERIOUSNESS_CRITERIA_REQUIRED`.
20. `list_safety_events` — Params: `study_id`, `subject_id`, `classification`, `reporting_overdue_only`, `page_size`, `page_token`. Returns rows with `sponsor_notification_pending`, `irb_forward_pending`, `days_overdue`. Errors: `STUDY_NOT_FOUND`.
21. `get_safety_event` — Params: `safety_event_id`. Returns the event with the full classification derivation (`rule_applied`, regulation citation), report chain, and linked IRB submission. Errors: `SAFETY_EVENT_NOT_FOUND`.
22. `notify_sponsor_of_safety_event` — Params: `safety_event_id`, `notification_date`, `method` (`PHONE`|`FAX`|`EMAIL`|`PORTAL`), `narrative`. Behavior: records the investigator→sponsor notification required "immediately" by 312.64(b); computes lateness against `sponsor_notification_due_date` and returns warning `SPONSOR_NOTIFICATION_LATE` when exceeded. Errors: `SAFETY_EVENT_NOT_FOUND`, `NOT_ALREADY_REPORTED`, `NOTIFICATION_DATE_BEFORE_AWARENESS`.
23. `record_sponsor_safety_report` — Params: `safety_event_id`, `received_date`, `classification` (`7_CALENDAR_DAY`|`15_CALENDAR_DAY`|`NOT_REPORTABLE`), `sponsor_fda_submission_date`. Behavior: records the inbound IND safety report, validates that `7_CALENDAR_DAY` is only used for unexpected fatal/life-threatening suspected reactions (312.32(c)(2)) and that the sponsor's FDA date is within the window from its own determination date; computes `irb_forward_due_date` = receipt + 5 working days (site policy; regulatory basis 56.108(b) prompt reporting of unanticipated problems — FDA has stated IND safety reports meet the 56.108 definition). Errors: `SAFETY_EVENT_NOT_FOUND`, `INVALID_CLASSIFICATION_FOR_EVENT`, `FDA_SUBMISSION_WINDOW_EXCEEDED`.
24. `forward_safety_report_to_irb` — Params: `safety_event_id`, `submitted_date`, `report_type` (`UNANTICIPATED_PROBLEM`|`SAFETY_REPORT_FORWARD`|`REPORTABLE_NEW_INFORMATION`). Behavior: creates the linked `irb_submission`, records `irb_submission_id`, warns `IRB_FORWARD_LATE` when past `irb_forward_due_date`. Errors: `SPONSOR_REPORT_NOT_RECORDED`, `ALREADY_FORWARDED`.

**Registry & compliance (4)**

25. `create_registry_submission` — Params: `study_id`, `submission_type`, `change_reason`, `submitted_date`, `trigger_date` (required for `UPDATE`), `fields_changed` (default `[]`), `delay_certification` (default `NONE`), `certification_submitted_date`. Behavior: validates that a `REGISTRATION` carries the 11.28(a)(2) mandatory elements (missing ones → `MISSING_REQUIRED_ELEMENTS` with the field list) and that a `RESULTS` submission is not attempted before `primary_completion_date`; computes `deadline_date` and `posting_due_date`; sets `on_time`. Returns the submission + `deadline_status`. Errors: `MISSING_REQUIRED_ELEMENTS`, `REGISTRATION_ALREADY_EXISTS`, `TRIGGER_DATE_REQUIRED`, `RESULTS_NOT_DUE`, `INVALID_CERTIFICATION`.
26. `get_registry_record` — *verification against the public registry projection.* Params: `study_id`. Returns the released record in ClinicalTrials.gov v2 shape (`protocolSection` with the module nesting, `derivedSection`, `resultsSection`, `hasResults`, plus `recordVerificationDate`), reflecting only `RELEASED` submissions, and a `field_sync_warnings[]` list where the site's protocol differs from the last released value (e.g. amendment implemented but not yet submitted). Errors: `STUDY_NOT_FOUND`, `RECORD_NOT_RELEASED`.
27. `verify_registry_record` — Params: `study_id`, `verification_date`, `changed_fields` (default `[]`). Behavior: sets `study.last_verification_date` and `next_verification_due_date = +12 months` (42 CFR 11.64(a)(1)(A), (e)); when `changed_fields` is non-empty it opens an `UPDATE` obligation within 30 calendar days; rejects a verification more than 12 months after the previous one with `VERIFICATION_WINDOW_EXCEEDED` unless `reason` is supplied (then returns a warning). Errors: `STUDY_NOT_FOUND`, `VERIFICATION_BEFORE_LAST`, `VERIFICATION_WINDOW_EXCEEDED`.
28. `request_results_deadline_extension` — *recovery path.* Params: `study_id`, `reason`, `estimate_submission_date`, `requested_date`. Behavior: implements 42 CFR 11.44(e) — request must be submitted before the results deadline (`EXTENSION_REQUEST_LATE`); records `extension_request` on the open `RESULTS` obligation (creating a placeholder `registry_submission` when none exists) in `PENDING`; a later call with `decision` in `{GRANTED, DENIED}` sets `new_deadline_date` (on denial: later of original deadline or +30 calendar days after denial notification, mirroring 11.44(e)(2)(ii)). Errors: `RESULTS_OBLIGATION_NOT_FOUND`, `EXTENSION_REQUEST_LATE`, `EXTENSION_ALREADY_PENDING`.
29. `check_compliance` — *verification gate.* Params: `study_id` (optional; omit for site-wide). Returns `{violations[], warnings[], as_of}` where a violation is one of: subject enrolled after IRB approval expiry (`IRB_APPROVAL_LAPSED_ENROLLMENT`); subject enrolled on a non-approved/not-yet-effective consent version (`UNAPPROVED_CONSENT_USED`); amendment implemented without IRB approval (`AMENDMENT_IMPLEMENTED_WITHOUT_IRB`); registration not submitted by `registration_due_date` (`REGISTRATION_OVERDUE`); results not submitted by `results_due_date` (`RESULTS_OVERDUE`); registry record not verified within 12 months (`VERIFICATION_OVERDUE`); significant change not submitted within 30 days (`RECORD_UPDATE_OVERDUE`); serious safety event not notified to the sponsor (`SAE_NOT_REPORTED_TO_SPONSOR`); inbound IND safety report not forwarded to the IRB (`SAFETY_REPORT_NOT_FORWARDED_TO_IRB`); emergency-use amendment not reported to the IRB within 5 working days (`EMERGENCY_IRB_NOTIFICATION_OVERDUE`); un-reconsented subjects past the window (`RECONSENT_OVERDUE`). Each violation carries `regulation` and `entity_ref`. Errors: `STUDY_NOT_FOUND`.

**Excluded source operations (peripheral/redundant):** the ClinicalTrials.gov v2 read-only family — `/api/v2/studies` search with `query.cond/intr/locn/spons/term`, `filter.ids`, `sort`, `format=csv`, `pageToken` pagination (`pageSize` ≤ 1000), `/api/v2/stats/*`, `/api/v2/version`, the downloadable study-record ZIP, and JSON/CSV export ([v2 reference](https://clinicaltrials.gov/data-api/about-api/api-migration)) — are represented only by `get_registry_record`/`list_studies`; the Public API needs no auth and exposes no write surface, so the desk's write tools model the PRS submission semantics instead. Also excluded: PRS account/organization administration, record release/rejection administration, the expanded-access and pediatric-postmarket-surveillance data-element sets (11.28(b)–(c)), FDA Form 3500A/CIOMS-I document generation, FDA ESG transmission, sponsor EDC data entry, IRB panel-membership and meeting-agenda management, and the §11.60 voluntary-submission regime (out of scope, single responsibility per entity).

## 5. State & Rules

**Study lifecycle.** `site_status`: `NOT_ACTIVATED → ACTIVE → (ENROLLMENT_PAUSED | SUSPENDED) → CLOSED`. Enrollment is permitted only in `ACTIVE` **and** with an unexpired IRB approval. `SUSPENDED`/`TERMINATED` IRB determinations force `site_status=SUSPENDED` (21 CFR 56.113). `overall_recruitment_status` is a separate registry field and must be mirrored to ClinicalTrials.gov within 30 calendar days of a significant status change (42 CFR 11.64(a)(1)(B)).

**Amendment lifecycle.** `DRAFT → SUBMITTED → (IRB_PENDING) → APPROVED|DEFERRED|DISAPPROVED → IMPLEMENTED` (or `IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION`). Gate: a change in protocol "may be made provided … the change has been approved by the IRB" (312.30(b)(2)(i)(b)); the sole exception is a change to eliminate an apparent immediate hazard, implemented immediately with subsequent FDA notification by protocol amendment and IRB notification under 56.104(c) — and 56.104(c) requires emergency use to be "reported to the IRB within 5 working days." A `NEW_INVESTIGATOR` amendment is notification-only and requires FDA notice within 30 days of the investigator's addition (312.30(c)).

**IRB submission lifecycle.** `PENDING → APPROVED | APPROVED_WITH_MODIFICATIONS | DEFERRED | DISAPPROVED | SUSPENDED | TERMINATED`. Expedited review is available for minor changes and minimal-risk research but an expedited reviewer **may not disapprove** (56.110(b)) — the tool must reject that combination. Continuing review is required "not less than once per year" (56.109(f)); `approval_expiration_date` therefore defaults to determination + 12 months and drives `list_deadlines` and `check_compliance`.

**Consent rules.** An IRB must review and approve all research activities and require consent per 50.25 (56.109(a)–(b)); a consent version is usable only after approval and only from its `effective_date`. For applicable clinical trials the consent document must carry the 50.25(c) registry statement. A statement about "significant new findings" is a standard element (50.25(b)(5)); when an amendment increases risk, re-consent of enrolled subjects is required and driven by `consent_version.reconsent_due_date`, with `subject.reconsent_required` computed.

**Subject lifecycle.** `SCREENING → ENROLLED → ON_TREATMENT → COMPLETED`; terminal `SCREEN_FAILURE`, `WITHDRAWN`, `LOST_TO_FOLLOW_UP`. Illegal transitions are rejected (e.g. `SCREEN_FAILURE → ENROLLED`, `WITHDRAWN → ON_TREATMENT`, any move out of `COMPLETED`). First `ENROLLED` subject sets `study.first_enrollment_date` and `registration_due_date = +21 calendar days`; the applicable-clinical-trial test itself is 42 CFR 11.22(b) (interventional, non-phase-1 for drugs, FDA-regulated product, plus a US facility or an IND/IDE number).

**Safety chain.** (1) Site→sponsor: any serious adverse event must be reported "immediately", "whether or not considered drug related", with a causality assessment (312.64(b)); non-serious AEs follow the protocol timetable. (2) Classification: serious + unexpected + reasonable possibility of causal relationship → sponsor's 15-calendar-day IND safety report; unexpected **fatal or life-threatening** suspected reaction → 7 calendar days (312.32(c)(1)–(2)); information reclassified as reportable after investigation → 15 calendar days from the determination (312.32(d)(3)); relevant follow-up must be submitted as a "Followup IND Safety Report" (312.32(d)(2)). (3) Sponsor→site→IRB: an inbound IND safety report is an unanticipated problem and must be reported promptly to the IRB (56.108(b)(1)), enforced as a 5-working-day `irb_forward_due_date` default. A submitted report is never an admission of causality (312.32(e)).

**Registry clocks.** Registration: not later than 21 calendar days after the first human subject is enrolled (42 CFR 11.24(a); 11.22(a)(3)); posting within 30 calendar days of submission (11.35(a)). Updates: at least once every 12 months and within 30 calendar days of a significant change (11.64(a); the `Record Verification Date` must be updated whenever the responsible party reviews the record and not less than every 12 months, "even if no other updated information is submitted at that time", 11.64(e)). Results: 1 year after the primary completion date (11.44(a)), deferrable by certification with a 2-year cap (11.44(b)(2), (c)(2)), extendable for good cause only if requested before the deadline (11.44(e)(1)(i)), and postable within 30 calendar days of submission (11.52).

**Temporal model.** All windows are computed in **calendar days** except the IRB emergency-use and IRB safety-forwarding windows, which are **working days**. The environment ships a simulated `today` (default `2026-03-02`); every deadline row carries `days_remaining` and a status bucket, and every state-advancing tool returns the obligations it created or cleared.

## 6. Reference Data

**`overall_recruitment_status`** (mirrors ClinicalTrials.gov PRS/v2 status enum): `NOT_YET_RECRUITING`, `RECRUITING`, `ENROLLING_BY_INVITATION`, `ACTIVE_NOT_RECRUITING`, `SUSPENDED`, `TERMINATED`, `WITHDRAWN`, `COMPLETED`, `UNKNOWN`. Definitions verbatim from [PRS protocol data element definitions](https://clinicaltrials.gov/policy/protocol-definitions): "**Active, not recruiting:** The study is ongoing, and participants are receiving an intervention or being examined, but potential participants are not currently being recruited or enrolled"; "**Unknown:** … has passed its completion date, and the status has not been last verified within the past 2 years."

**`phase`**: `EARLY_PHASE1`, `PHASE1`, `PHASE2`, `PHASE3`, `PHASE4`, `NA` (v2 `filter.phase` values are "case-sensitive" strings, e.g. `PHASE3`, not "Phase 3").

**`study_type`**: `INTERVENTIONAL`, `OBSERVATIONAL`, `EXPANDED_ACCESS`.
**`primary_purpose`**: `TREATMENT`, `PREVENTION`, `DIAGNOSTIC`, `SUPPORTIVE_CARE`, `SCREENING`, `HEALTH_SERVICES_RESEARCH`, `BASIC_SCIENCE`, `DEVICE_FEASIBILITY`, `OTHER`.
**`intervention_type`** (11.28(a)(2)(i)(M) general types): `DRUG`, `DEVICE`, `BIOLOGICAL`, `COMBINATION_PRODUCT`, `PROCEDURE`, `RADIATION`, `DIAGNOSTIC_TEST`, `BEHAVIORAL`, `GENETIC`, `DIETARY_SUPPLEMENT`, `OTHER`.

**`seriousness_criteria`** (verbatim from 21 CFR 312.32(a)): `DEATH`, `LIFE_THREATENING` ("places the patient or subject at immediate risk of death"), `INPATIENT_HOSPITALIZATION`, `PROLONGED_HOSPITALIZATION`, `PERSISTENT_OR_SIGNIFICANT_DISABILITY`, `CONGENITAL_ANOMALY`, `IMPORTANT_MEDICAL_EVENT` ("may jeopardize the patient or subject and may require medical or surgical intervention to prevent one of the outcomes listed").

**`causality`**: `NOT_RELATED`, `UNLIKELY_RELATED`, `POSSIBLY_RELATED`, `PROBABLY_RELATED`, `DEFINITELY_RELATED` (`POSSIBLY`+ ⇒ "reasonable possibility that the drug caused the adverse event" per 312.32(a)).

**`irb_submission_type`**: `INITIAL_REVIEW`, `AMENDMENT`, `CONTINUING_REVIEW`, `CONSENT_REVISION`, `REPORTABLE_NEW_INFORMATION`, `UNANTICIPATED_PROBLEM`, `PROTOCOL_DEVIATION`, `NONCOMPLIANCE`, `SAFETY_REPORT_FORWARD`, `STUDY_CLOSURE`.
**`review_type`**: `CONVENED` (majority of members present incl. one non-scientific member; approval by majority, 56.108(c)), `EXPEDITED` (minor changes / minimal-risk listed categories; may not disapprove, 56.110), `EXEMPT`.
**`determination`**: `PENDING`, `APPROVED`, `APPROVED_WITH_MODIFICATIONS`, `DEFERRED`, `DISAPPROVED`, `SUSPENDED`, `TERMINATED` (56.109(a), (e), 56.113).

**`amendment_change_category`** (verbatim triggers from 312.30(b)(1)): `DOSAGE_OR_EXPOSURE_INCREASE` ("Any increase in drug dosage or duration of exposure … beyond that in the current protocol, or any significant increase in the number of subjects under study"), `SUBJECT_NUMBER_INCREASE`, `DESIGN_CHANGE` ("addition or dropping of a control group"), `NEW_MONITORING_TEST` ("addition of a new test or procedure … intended to improve monitoring for, or reduce the risk of, a side effect or adverse event"), `DROPPED_SAFETY_TEST`, `ELIGIBILITY_CHANGE`, `CONSENT_REVISION`, `ADMINISTRATIVE`.

**`deadline_rules`** table (shipped by `get_reference_data`):

| obligation | window | basis | regulation |
|---|---|---|---|
| Register applicable clinical trial | 21 calendar days after first human subject enrolled | `first_enrollment_date` | 42 CFR 11.24(a), 11.22(a)(3) |
| Post registration information | ≤ 30 calendar days after submission | `submitted_date` | 42 CFR 11.35(a) |
| Submit results information | 1 year after primary completion date | `primary_completion_date` | 42 CFR 11.44(a) |
| Certified delay limit | 2 years after certification | `certification_submitted_date` | 42 CFR 11.44(b)(2), (c)(2) |
| Post results information | ≤ 30 calendar days after submission | `submitted_date` | 42 CFR 11.52 |
| Report emergency use of a test article to IRB | 5 working days | `use_date` | 21 CFR 56.104(c) |
| Notify sponsor of serious adverse event | immediately | `awareness_date` | 21 CFR 312.64(b) |
| IND safety report (serious + unexpected + suspected) | ≤ 15 calendar days after sponsor determination | determination date | 21 CFR 312.32(c)(1) |
| IND safety report (unexpected fatal/life-threatening suspected reaction) | ≤ 7 calendar days after initial receipt | sponsor receipt date | 21 CFR 312.32(c)(2) |
| IND safety report after reclassification | ≤ 15 calendar days after determination | determination date | 21 CFR 312.32(d)(3) |
| Notify FDA of new investigator | ≤ 30 days after investigator added | `new_investigator_added_date` | 21 CFR 312.30(c) |
| Continuing review | at least once per year | `irb_approval_expiration_date` | 21 CFR 56.109(f) |
| Registry record update after significant change | ≤ 30 calendar days | change date | 42 CFR 11.64(a)(1)(B) |
| Record verification | not less than every 12 months | `last_verification_date` | 42 CFR 11.64(a)(1)(A), (e) |
| Extension request for results | must precede the deadline | `results_due_date` | 42 CFR 11.44(e)(1)(i) |
| Appeal of denied extension/waiver | ≤ 30 calendar days after notification | notification date | 42 CFR 11.44(e)(3)(i), 11.54(b)(1) |

**`subject_status`**: `SCREENING`, `SCREEN_FAILURE`, `ENROLLED`, `ON_TREATMENT`, `COMPLETED`, `WITHDRAWN`, `LOST_TO_FOLLOW_UP`.
**`registry_submission_type`** / **`change_reason`**: as in §3.7; `SIGNIFICANT_STATUS_CHANGE` includes recruitment-status changes, and per ClinicalTrials.gov guidance the status must be set to `COMPLETED` once the study completion date (last participant's last visit) is reached.

## 7. Response Examples

**Study resource** — module nesting mirrors ClinicalTrials.gov API v2 (`protocolSection` → `identificationModule`/`statusModule`/…, plus `derivedSection`, `resultsSection`, `hasResults`), with ISO-8601 date structs:

```json
{
  "study_id": "STD-2026-014",
  "protocolSection": {
    "identificationModule": {
      "nctId": "NCT06123456",
      "orgStudyIdInfo": { "id": "SITE-2026-014" },
      "briefTitle": "A Phase 3 Study of Drug X in Adults With Condition Y",
      "officialTitle": "A Randomized, Double-Blind, Placebo-Controlled Phase 3 Study of Drug X"
    },
    "statusModule": {
      "overallStatus": "RECRUITING",
      "siteStatus": "ACTIVE",
      "startDateStruct": { "date": "2026-01-05", "type": "ACTUAL" },
      "primaryCompletionDateStruct": { "date": "2027-06-30", "type": "ESTIMATED" },
      "lastUpdatePostDateStruct": { "date": "2026-02-20", "type": "ACTUAL" }
    },
    "designModule": {
      "studyType": "INTERVENTIONAL",
      "phases": ["PHASE3"],
      "primaryPurpose": "TREATMENT",
      "enrollmentInfo": { "count": 42, "type": "ACTUAL" }
    },
    "armsInterventionsModule": {
      "interventions": [
        { "type": "DRUG", "name": "Drug X", "otherNames": ["DX-101"], "description": "Oral tablet, 50 mg" }
      ]
    },
    "sponsorCollaboratorsModule": {
      "leadSponsor": { "name": "Example Pharma, Inc." },
      "responsibleParty": { "type": "SPONSOR" }
    }
  },
  "derivedSection": { "miscInfoModule": { "versionHolder": "2026-02-20" } },
  "hasResults": false,
  "siteClocks": {
    "isApplicableClinicalTrial": true,
    "indNumber": "IND 123456, CDER",
    "firstEnrollmentDate": "2026-01-12",
    "registrationDueDate": "2026-02-02",
    "registrationReleasedDate": "2026-01-29",
    "irbApprovalExpirationDate": "2026-11-14",
    "resultsDueDate": "2027-06-30",
    "lastVerificationDate": "2026-02-20",
    "nextVerificationDueDate": "2027-02-20"
  }
}
```

**Dated inventory** (`list_deadlines`) — one row per obligation, already bucketed:

```json
{
  "as_of": "2026-03-02",
  "deadlines": [
    { "deadline_id": "DL-0001", "study_id": "STD-2026-014", "category": "SAFETY_REPORTING",
      "obligation": "Forward sponsor IND safety report to IRB (unanticipated problem)",
      "regulation": "21 CFR 56.108(b)", "basis_date": "2026-02-26", "due_date": "2026-03-05",
      "days_remaining": 3, "status": "DUE_SOON", "entity_ref": "SAE-2026-0031" },
    { "deadline_id": "DL-0002", "study_id": "STD-2026-014", "category": "CONSENT_RECONSENT",
      "obligation": "Re-consent subject to ICF 3.0", "regulation": "21 CFR 50.25(b)(5); 56.108(a)(4)",
      "basis_date": "2026-02-18", "due_date": "2026-03-20", "days_remaining": 18,
      "status": "SCHEDULED", "entity_ref": "STD-2026-014-0007" },
    { "deadline_id": "DL-0003", "study_id": "STD-2026-014", "category": "REGISTRY_UPDATE",
      "obligation": "Submit protocol-record update after IRB-approved amendment AMD-2026-004",
      "regulation": "42 CFR 11.64(a)(1)(B)", "basis_date": "2026-02-14", "due_date": "2026-03-16",
      "days_remaining": 14, "status": "SCHEDULED", "entity_ref": "AMD-2026-004" }
  ],
  "overdue_count": 0,
  "due_soon_count": 1
}
```

**Safety event with classification derivation** (`report_safety_event` / `get_safety_event`):

```json
{
  "safety_event_id": "SAE-2026-0031",
  "study_id": "STD-2026-014",
  "subject_id": "STD-2026-014-0007",
  "event_term": "Hepatic necrosis",
  "onset_date": "2026-02-20",
  "awareness_date": "2026-02-26",
  "severity": "SEVERE",
  "is_serious": true,
  "seriousness_criteria": ["INPATIENT_HOSPITALIZATION", "IMPORTANT_MEDICAL_EVENT"],
  "is_expected": false,
  "causality": "POSSIBLY_RELATED",
  "has_reasonable_possibility": true,
  "is_fatal_or_life_threatening": false,
  "classification": "SERIOUS_UNEXPECTED_SUSPECTED",
  "classification_basis": "21 CFR 312.32(c)(1)(i) — serious and unexpected suspected adverse reaction",
  "reporting_obligations": [
    { "obligation": "Notify sponsor of serious adverse event", "regulation": "21 CFR 312.64(b)",
      "window": "immediately", "due_date": "2026-02-27", "status": "PENDING" },
    { "obligation": "Sponsor IND safety report to FDA (15 calendar days)",
      "regulation": "21 CFR 312.32(c)(1)", "window": "15 calendar days",
      "basis": "sponsor determination date", "status": "SPONSOR_OWNED" }
  ],
  "reports": [
    { "report_type": "INITIAL", "date": "2026-02-26", "summary": "Initial notification" }
  ]
}
```

**IRB determination side effects** (`record_irb_determination` on a continuing review):

```json
{
  "submission_id": "IRB-2026-0088",
  "submission_type": "CONTINUING_REVIEW",
  "review_type": "CONVENED",
  "determination": "APPROVED",
  "determination_date": "2026-11-14",
  "approval_expiration_date": "2027-11-14",
  "required_modifications": [],
  "side_effects": [
    { "entity": "STD-2026-014", "field": "irb_approval_expiration_date",
      "from": "2026-11-14", "to": "2027-11-14",
      "regulation": "21 CFR 56.109(f)" }
  ],
  "deadlines_created": [
    { "category": "IRB_CONTINUING_REVIEW", "due_date": "2027-11-14" }
  ]
}
```

**Error envelope** — modeled on the v2 API's error object (`{"error": {"code": 400, "message": "..."}}`) and extended with the violated regulation:

```json
{
  "error": {
    "code": 409,
    "type": "IRB_APPROVAL_REQUIRED",
    "message": "Amendment AMD-2026-004 cannot be implemented: no IRB determination recorded for IRB-2026-0091.",
    "regulation": "21 CFR 312.30(b)(2)(i)(b)",
    "details": { "amendment_id": "AMD-2026-004", "irb_submission_id": "IRB-2026-0091", "determination": "PENDING" }
  }
}
```

**Compliance check** (`check_compliance`):

```json
{
  "as_of": "2026-03-02",
  "scope": { "study_id": "STD-2026-014" },
  "violations": [
    { "code": "UNAPPROVED_CONSENT_USED",
      "message": "Subject STD-2026-014-0011 consented on ICF 3.0 before its effective date.",
      "regulation": "21 CFR 50.25; 56.109(b)",
      "entity_ref": "STD-2026-014-0011" },
    { "code": "SAFETY_REPORT_NOT_FORWARDED_TO_IRB",
      "message": "Sponsor IND safety report received 2026-02-26 has not been reported to the IRB.",
      "regulation": "21 CFR 56.108(b)",
      "entity_ref": "SAE-2026-0031" }
  ],
  "warnings": [
    { "code": "RECONSENT_OVERDUE",
      "message": "3 enrolled subjects are past the re-consent window for ICF 3.0.",
      "regulation": "21 CFR 56.108(a)(4)" }
  ]
}
```

**Sources cited:** [42 CFR 11 Subpart B](https://www.ecfr.gov/current/title-42/chapter-I/subchapter-A/part-11/subpart-B) (registration elements, 21-day rule), [42 CFR 11 Subpart C](https://www.ecfr.gov/current/title-42/chapter-I/subchapter-A/part-11/subpart-C) (results, 1-year deadline, certifications, extensions, waivers, 30-day posting), [42 CFR 11.64](https://www.ecfr.gov/current/title-42/chapter-I/subchapter-A/part-11/subpart-D/section-11.64) (update/verify: 12 months, record verification date), [21 CFR 312.30](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-D/part-312/subpart-B/section-312.30) (protocol amendments), [21 CFR 312.32](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-D/part-312/subpart-B/section-312.32) (IND safety reporting, 7/15 days, definitions, follow-up), [21 CFR 312.64](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-D/part-312/subpart-D/section-312.64) (investigator safety reports), [21 CFR 56.104](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-A/part-56/subpart-A/section-56.104) (emergency use, 5 working days), [21 CFR 56 Subpart C](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-A/part-56/subpart-C) (IRB functions, review, expedited, suspensions), [21 CFR 50.25](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-A/part-50/subpart-B/section-50.25) (consent elements, registry statement), [ClinicalTrials.gov API v2 / study data structure](https://clinicaltrials.gov/api/v2/studies), [v2 reference (endpoints, enums, error shape)](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/clinicaltrials-database/references/api_reference.md), [PRS protocol data element definitions](https://clinicaltrials.gov/policy/protocol-definitions), [FDA FDAAA 801 / Final Rule summary](https://clinicaltrials.gov/policy/fdaaa-801-final-rule), [FDA IND safety reporting timeframes](https://www.fda.gov/drugs/investigational-new-drug-ind-application/ind-application-reporting-ind-safety-reports).