# PASC Application Workspace — Research Report & Specification

## 1. Direction
A **Preliminary Administrative Services Credential (PASC) application workspace** that lets an applicant assemble, track, and submit their Fall 2026 application package to the CSUN or Cal State LA PASC program: official transcripts, recommendation letters, personal statement/letter-of-intent drafts, experience verification, and CalAPA exam registration — with deadline-driven readiness checks. This is the first environment in the catalogue; it covers the **administrative/credential-application** domain, which is not represented by any existing environment.

## 2. Overview
The workspace models a single applicant's Fall 2026 application to either the **CSUN PASC program** (deadline **July 1, 2026**; hybrid 24-unit, 8-course, 3-semester program) or the **Cal State LA PASC program** (Educational Administration MA deadline **April 15, 2026** domestic; 54-quarter-unit credential program) (Sources: [CSUN ELPS PASC program page](https://www.csun.edu/eisner-education/educational-leadership-policy-studies/programs/credential-programs/preliminary-admin-services); [Cal State LA M.A. page](https://www.calstatela.edu/coe/aase/ma-educational-administration-preliminary-administrative-service-credential); [Cal State LA Fall 2026 graduate deadlines](https://www.calstatela.edu/admissions/fall-2026-admission-deadlines-graduates)).

The core resources and their relationships:
- **Application** is the aggregate root; it references exactly one **Program** (reference data) and owns all supporting records.
- **Transcripts** document every institution attended; foreign transcripts additionally require a CTC-approved evaluation (Sources: [CSUN Credential Office](https://www.csun.edu/eisner-education/credential-office/advising-resources/how-apply); [Cal State Apply Graduate Guide](https://www.calstate.edu/apply/graduate/Documents/cal-state-apply-graduate-application-guide.pdf)).
- **RecommendationLetters** (three per the user guidance; Cal State LA requires three positive letters incl. one from a practicing school administrator; CSUN requires two forms incl. one from an administrator/supervisor) are requested by email and tracked through completion (Sources: [Cal State LA Credentials Program Admission](https://www.calstatela.edu/academic/ccoe/aase/credentials-program-admission); [CSUN ELPS PASC page](https://www.csun.edu/eisner-education/educational-leadership-policy-studies/programs/credential-programs/preliminary-admin-services)).
- **PersonalStatement** with versioned **PersonalStatementDraft**s (CSUN's Letter of Intent form; Cal State LA's Statement of Purpose submitted via Cal State Apply) (Sources: CSUN ELPS PASC page; [Cal State Apply Graduate Guide](https://www.calstate.edu/apply/graduate/Documents/cal-state-apply-graduate-application-guide.pdf)).
- **CalAPARegistration** records per-cycle registration/submission/score for the three CalAPA leadership cycles (fees $125/$150/$150; passing cuts 15/14/14) (Source: [CalAPA official test page](https://www.ctcexams.nesinc.com/TestView.aspx?f=HTML_FRAG%2FCalAPA_TestPage.html); [CalAPA passing standards](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html)).
- **ExperienceVerification** evidences the minimum-years teaching/service requirement, signed by district HR.
- **Task** items surface deadlines (application, recommendations, CalAPA submissions) in a to-do list.
- **get_readiness_dashboard** aggregates all of the above into a "ready to submit?" view with days-to-deadline.

All credential requirements trace to the **California Commission on Teacher Credentialing (CTC)** leaflet CL-574c (Education Code 44270, 44270.5; Title 5 CCR 80054) (Source: [CTC CL-574c](https://www.ctc.ca.gov/credentials/leaflets/cl-574c)).

## 3. Entities

### 3.1 `Program` (reference data; read-only lookup)
Purpose: per-campus admission configuration used to validate and compute deadlines/fees.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `program_id` | string | enum `csun_pasc`, `csula_pasc` | — | Campus program key |
| `campus` | string | — | — | "California State University, Northridge" / "California State University, Los Angeles" |
| `program_name` | string | — | — | "Preliminary Administrative Services Credential Program" |
| `application_opens` | date | — | 2025-10-01 | Cal State Apply opens Oct 1, 2025 for Fall 2026 (Source: [Cal State Apply guide](https://www.calstate.edu/apply/graduate/Documents/cal-state-apply-graduate-application-guide.pdf)); CSUN filing period Oct 2025 (Source: CSUN ELPS page) |
| `application_deadline_fall_2026` | date | — | CSUN: 2026-07-01; Cal State LA: 2026-04-15 | CSUN "DEADLINE TO APPLY: JULY 1, 2026" (Source: CSUN ELPS page); Cal State LA "Deadline April 15, 2026" (Source: [Cal State LA M.A. page](https://www.calstatela.edu/coe/aase/ma-educational-administration-preliminary-administrative-service-credential)); Cal State LA graduate deadline table confirms Educational Administration (MA): Apr 15, 2026 (Source: [Cal State LA deadlines](https://www.calstatela.edu/admissions/fall-2026-admission-deadlines-graduates)) |
| `application_fee` | money | CSUN 50.00 (+$1.38 service fee); Cal State LA 70.00 | — | CSUN Credential Office nonrefundable $50 fee + service fee (Source: [CSUN Credential Office PASC page](https://www.csun.edu/eisner-education/credential-office/programs/services-credentials/preliminary-administrative)); Cal State Apply $70/campus fee (Source: Cal State Apply guide) |
| `recommendation_count` | int | >0 | 3 | 3 positive recommendation letters at Cal State LA (Source: [Cal State LA credentials page](https://www.calstatela.edu/academic/ccoe/aase/credentials-program-admission)); 2 recommendation forms at CSUN (Source: CSUN ELPS page). **Workspace default = 3 per user guidance.** |
| `min_gpa` | float | 0–4.0 | CSUN 2.8; Cal State LA 2.75 | CSUN "minimum 2.8 GPA in university course work" (Source: CSUN ELPS page); Cal State LA "2.75 grade point average in the last 60 semester units" (Source: Cal State LA M.A. page) |
| `min_experience_years` | int | >0 | CSUN 4; Cal State LA 4 | CSUN "minimum of four years full-time K-12 teaching or service experience under a credential" (Source: CSUN ELPS page); Cal State LA "Four years of successful teaching experience" (Source: Cal State LA M.A. page) |
| `statement_type` | string | enum `letter_of_intent`, `statement_of_purpose` | — | CSUN: "One Letter of Intent form (provided)" (Source: CSUN ELPS page); Cal State LA: Statement of Purpose/Personal Statement uploaded in Cal State Apply Program Materials (Source: Cal State Apply guide) |

### 3.2 `Application`
Purpose: aggregate root representing the applicant's Fall 2026 application to one program.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `application_id` | string (uuid) | PK | — | |
| `program_id` | string | FK → Program | — | |
| `term` | string | enum `Fall 2026` | "Fall 2026" | |
| `applicant_first_name` / `applicant_last_name` | string | required | — | Use legal name; preferred name optional (Source: Cal State Apply guide) |
| `applicant_email` | string | email | — | "Official communication is sent via email" (Source: Cal State Apply guide) |
| `status` | string | enum `draft`, `submitted`, `under_review`, `admitted`, `denied`, `withdrawn` | `draft` | Admission decisions arrive via campus email, not the application (Source: Cal State Apply guide) |
| `application_fee` | money | = Program.application_fee | — | |
| `fee_paid` | boolean | — | false | Paid at submission; CSUN $50 + $1.38 service fee (Source: CSUN Credential Office page); Cal State Apply $70 (Source: Cal State Apply guide) |
| `submitted_at` | datetime | — | null | |
| `decision` | string | enum `admitted`, `denied` | null | |
| `decision_at` | datetime | — | null | |
| `holds_clear_ca_credential` | boolean | — | false | Required: "valid clear California teaching or services credential" (Source: CSUN ELPS page) |
| `has_english_learner_authorization` | boolean | — | false | CSUN requirement (Source: CSUN Credential Office PASC page) |
| `gpa_last_60_units` | float | 0–4.0 | null | Used in readiness checks (CSUN 2.8 / Cal State LA 2.75) |
| `writing_proficiency_met` | boolean | — | false | Cal State LA requires WPE or UNIV 400 or equivalent (Source: [Cal State LA credentials page](https://www.calstatela.edu/academic/ccoe/aase/credentials-program-admission)) |
| `created_at` / `updated_at` | datetime | — | now | |

### 3.3 `Transcript`
Purpose: one record per institution attended; must be official; foreign transcripts need a CTC-approved evaluation (Source: [CSUN Credential Office how-to-apply](https://www.csun.edu/eisner-education/credential-office/advising-resources/how-apply); [CSUN Catalog Credential Office](https://catalog.csun.edu/credential-office)).
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `transcript_id` | string (uuid) | PK | — | |
| `application_id` | string | FK → Application | — | |
| `institution_name` | string | required | — | |
| `city` / `state` | string | — | — | |
| `degree` | string | — | e.g., "Bachelor of Arts" | |
| `major` | string | — | — | |
| `degree_conferred` | date | — | null | |
| `gpa` | float | 0–4.0 | null | |
| `is_foreign` | boolean | — | false | Foreign transcripts require detailed evaluation from a CTC-approved agency (Source: CSUN Catalog Credential Office; Cal State Apply guide: WES/ECE evaluation) |
| `status` | string | enum `not_submitted`, `requested`, `received`, `verified` | `not_submitted` | |
| `evaluation_agency` | string | nullable (required if `is_foreign`) | null | e.g., WES, ECE (Source: Cal State Apply guide) |
| `evaluation_status` | string | enum `not_required`, `pending`, `received` | `not_required` | |
| `official_received_at` | datetime | — | null | |
| `verified_at` | datetime | — | null | |
| `notes` | text | — | — | |

### 3.4 `RecommendationLetter`
Purpose: per-recommender request; tracked from entry through letter completion (statuses verbatim from Cal State Apply: Requested / Accepted / Completed) (Source: Cal State Apply guide).
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `recommendation_id` | string (uuid) | PK | — | |
| `application_id` | string | FK → Application | — | |
| `recommender_name` | string | required | — | |
| `recommender_email` | string | email, required | — | "the recommender will receive a separate, secure email" (Source: Cal State Apply guide) |
| `recommender_title` | string | — | — | e.g., "Principal", "Assistant Superintendent" |
| `is_practicing_administrator` | boolean | required | false | At least one must be from a practicing school administrator (Source: Cal State LA credentials page); CSUN: at least one from administrator/supervisor (Source: CSUN ELPS page) |
| `relationship` | string | required; cannot be family/friend | — | "Recommendation from family members and friends are not acceptable" (Source: [CSUN Credential Office how-to-apply](https://www.csun.edu/eisner-education/credential-office/advising-resources/how-apply)) |
| `status` | string | enum `pending`, `requested`, `accepted`, `completed` | `pending` | Cal State Apply statuses Requested/Accepted/Completed (Source: Cal State Apply guide) |
| `requested_at` | datetime | — | null | |
| `accepted_at` | datetime | — | null | |
| `completed_at` | datetime | — | null | |
| `recommendation_deadline` | date | — | Program deadline | |
| `letter_file_url` | string | nullable | null | Uploaded letter |
| `notes` | text | — | — | |

### 3.5 `PersonalStatement`
Purpose: the essay requirement — CSUN's provided Letter of Intent form; Cal State LA's Statement of Purpose (Source: CSUN ELPS page; Cal State Apply guide).
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `personal_statement_id` | string (uuid) | PK | — | |
| `application_id` | string | FK → Application | — | |
| `statement_type` | string | enum `letter_of_intent`, `statement_of_purpose` | Program.statement_type | |
| `prompt` | text | — | see Reference Data | Provided form prompt / program prompt |
| `status` | string | enum `drafting`, `in_review`, `submitted` | `drafting` | |
| `current_draft_id` | string | FK → PersonalStatementDraft | null | Only the current draft is editable |
| `submitted_at` | datetime | — | null | |
| `formatting_notes` | text | — | "1–2 pages, single-spaced, 12-point font; .doc/.docx/.pdf/.rtf/.txt/.jpg/.jpeg/.png; ≤15MB; no passcode" | Cal State Apply upload rules (Source: Cal State Apply guide; UC statement guidance for 1–2 page formatting) |

### 3.6 `PersonalStatementDraft`
Purpose: versioned edits of the essay.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `draft_id` | string (uuid) | PK | — | |
| `personal_statement_id` | string | FK → PersonalStatement | — | |
| `version` | int | >=1, unique per statement | auto | |
| `content` | text | required | — | |
| `word_count` | int | computed | — | |
| `is_current` | boolean | exactly one true per statement | — | |
| `submitted` | boolean | — | false | True if this version was the one locked at submission |
| `created_at` / `updated_at` | datetime | — | now | |

### 3.7 `CalAPARegistration`
Purpose: one registration per CalAPA leadership cycle; models the official registration→submission→score flow (Source: [CalAPA test page](https://www.ctcexams.nesinc.com/TestView.aspx?f=HTML_FRAG%2FCalAPA_TestPage.html); [Registration Guide](https://www.ctcexams.nesinc.com/Content/Docs/RegistrationGuideCalAPA.pdf)).
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `registration_id` | string (uuid) | PK | — | |
| `application_id` | string | FK → Application | — | |
| `cycle` | int | enum 1, 2, 3 | — | One cycle per registration (Source: Registration Guide) |
| `cycle_name` | string | derived | — | C1: "Analyzing Data to Inform School Improvement and Promote Equity"; C2: "Facilitating Communities of Practice"; C3: "Supporting Teacher Growth" (Source: [About CalAPA](https://www.ctcexams.nesinc.com/PageView.aspx?f=GEN_AboutCalAPA.html)) |
| `status` | string | enum `not_registered`, `registered`, `submitted`, `passed`, `not_passed`, `condition_codes` | `not_registered` | |
| `registration_date` | datetime | — | null | |
| `confirmation_code` | string | — | null | |
| `fee` | money | C1 125.00, C2 150.00, C3 150.00 | — | "Fees: Cycle 1: $125, Cycle 2: $150, Cycle 3: $150" (Source: CalAPA test page) |
| `fee_paid` | boolean | — | false | |
| `materials_version` | string | enum `V08`, `V09` | `V09` | "Candidates who plan to submit during the 2026–2027 program year should use … Version 09 … All submissions after July 2, 2026, will be assessed according to the Version 09 rubrics" (Source: CalAPA test page) |
| `submission_deadline` | date | required | — | From official submission/reporting dates table (Source: [Results dates](https://www.ctcexams.nesinc.com/PageView.aspx?f=CACBT_ResultsDates_Print_PA.html)) |
| `reporting_date` | date | required | — | "Scores are available at 10 p.m. Pacific time on the results reporting dates" (Source: CalAPA test page) |
| `rubrics` | int | C1 8, C2 7, C3 7 | — | (Source: [Coded Correspondence 19-05](https://docs.ctc.ca.gov/Document/Download/31130); [Passing standards](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html)) |
| `passing_cut_score` | int | C1 15, C2 14, C3 14 | — | Updated standards effective July 7, 2023 (Source: [Passing standards](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html)) |
| `score` | int | 0–28 | null | |
| `score_received_at` | datetime | — | null | |
| `retake_of` | string | FK → CalAPARegistration, nullable | null | Retake requires re-registration + fee (Source: Retake Policy, [Passing standards page](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html)) |
| `submitted_at` | datetime | — | null | |

### 3.8 `ExperienceVerification`
Purpose: documents the minimum full-time K-12 teaching/service requirement, signed by district HR (Sources: CSUN ELPS page; CTC CL-574c).
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `verification_id` | string (uuid) | PK | — | |
| `application_id` | string | FK → Application | — | |
| `employer_name` | string | required | — | School district or employing agency |
| `employer_contact` | string | — | — | |
| `years_full_time` | float | >0 | — | CSUN min 4 years (Source: CSUN ELPS page); CTC issuance requires 5 years (Source: CL-574c) |
| `form_type` | string | enum `ctc_verification_form`, `district_letterhead_form` | `ctc_verification_form` | "(1) CTC Verification of Experience Form signed by district human resources (HR) personnel OR verified by (2) local school district form with school district letterhead and signed by district HR personnel" (Source: CSUN ELPS page) |
| `status` | string | enum `pending`, `submitted`, `verified` | `pending` | |
| `signed_by` | string | — | e.g., "Director of Human Resources" | Verification must be signed by HR/director of personnel (Source: CL-574c) |
| `submitted_at` / `verified_at` | datetime | — | null | |

### 3.9 `Task`
Purpose: deadline reminders driving the workspace.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `task_id` | string (uuid) | PK | — | |
| `application_id` | string | FK → Application | — | |
| `title` | string | required | — | e.g., "Submit CalAPA Cycle 2 by deadline" |
| `description` | text | — | — | |
| `category` | string | enum `application`, `transcripts`, `recommendations`, `statement`, `calapa`, `experience` | — | |
| `due_date` | date | required | — | |
| `status` | string | enum `open`, `in_progress`, `completed` | `open` | |
| `completed_at` | datetime | — | null | |

## 4. Tools

### Application tools
1. **`create_application(program_id, applicant_first_name, applicant_last_name, applicant_email, term="Fall 2026")`** → `Application`. Behavior: validates program exists, creates the application in `draft`, seeds the required RecommendationLetter slots (count = Program.recommendation_count), seeds default Tasks (application deadline, statement deadline, recommendation deadline). Errors: `PROGRAM_NOT_FOUND`.
2. **`update_application(application_id, fields)`** → `Application`. Behavior: updates editable fields (gpa_last_60_units, holds_clear_ca_credential, has_english_learner_authorization, writing_proficiency_met, contact info). Errors: `APPLICATION_ALREADY_SUBMITTED` (after submission, "your application cannot be changed, with minor exceptions" — Source: Cal State Apply guide), `NOT_FOUND`.
3. **`submit_application(application_id)`** → `Application`. Behavior: sets `status=submitted`, `submitted_at=now`. Requires: `fee_paid=true`; current date ≤ Program.application_deadline_fall_2026. After submission, recommendation requests may be dispatched (CSUN rule). Errors: `APPLICATION_DEADLINE_PASSED`, `APPLICATION_FEE_REQUIRED`, `APPLICATION_ALREADY_SUBMITTED`, `REQUIRED_DOCUMENTS_MISSING` (missing any required transcript, fewer than required recommendation slots filled with `completed`, statement not submitted).
4. **`pay_application_fee(application_id)`** → `Application` (fee_paid=true). Errors: `APPLICATION_ALREADY_SUBMITTED`.
5. **`get_application(application_id)`** → `Application` with all child records. Errors: `NOT_FOUND`.

### Transcript tools
6. **`add_transcript(application_id, institution_name, city, state, degree, major, degree_conferred, gpa, is_foreign, evaluation_agency)`** → `Transcript`. Behavior: creates `not_submitted` transcript; if `is_foreign` and no `evaluation_agency`, sets `evaluation_status=pending` and adds task "Obtain CTC-approved evaluation". Errors: `NOT_FOUND`.
7. **`update_transcript(transcript_id, fields)`** → `Transcript`. Errors: `TRANSCRIPT_ALREADY_VERIFIED`.
8. **`mark_transcript_received(transcript_id, official_received_at)`** → `Transcript` (status=received). Errors: `TRANSCRIPT_ALREADY_RECEIVED`.
9. **`mark_transcript_verified(transcript_id)`** → `Transcript` (status=verified, verified_at=now). Behavior: requires status=received; if `is_foreign`, requires `evaluation_status=received`. Errors: `TRANSCRIPT_NOT_RECEIVED`, `FOREIGN_TRANSCRIPT_EVALUATION_REQUIRED`.

### Recommendation tools
10. **`update_recommender(recommendation_id, recommender_name, recommender_email, recommender_title, is_practicing_administrator, relationship)`** → `RecommendationLetter`. Errors: `RECOMMENDATION_ALREADY_COMPLETED` ("Once the recommendation status changes to 'Completed,' the recommendation can no longer be edited" — Source: Cal State Apply guide), `RECOMMENDER_IS_FAMILY` (relationship must not be family/friend — Source: CSUN how-to-apply).
11. **`send_recommendation_request(recommendation_id)`** → `RecommendationLetter` (status=requested, requested_at=now; simulates emailing the recommender a secure request). Behavior: CSUN rule — "Your recommendations requests will not be sent until you submit your credential application and pay the application fee" (Source: CSUN Credential Office PASC page). Errors: `RECOMMENDATION_REQUEST_REQUIRES_SUBMISSION` (if application not submitted or fee unpaid for CSUN), `RECOMMENDATION_ALREADY_REQUESTED`.
12. **`update_recommendation_status(recommendation_id, status)`** → `RecommendationLetter`. Behavior: accepts `accepted` (recommender opened/started) then `completed`. Errors: `INVALID_STATUS_TRANSITION` (cannot skip accepted; cannot go back from completed).
13. **`record_recommendation(recommendation_id, letter_file_url)`** → `RecommendationLetter` (status=completed, completed_at=now). Errors: `RECOMMENDATION_ALREADY_COMPLETED`.

### Statement tools
14. **`create_personal_statement_draft(personal_statement_id, content)`** → `PersonalStatementDraft`. Behavior: creates next version, sets `is_current` on it, demotes prior current. Errors: `PERSONAL_STATEMENT_ALREADY_SUBMITTED`, `NOT_FOUND`.
15. **`update_personal_statement_draft(draft_id, content)`** → `PersonalStatementDraft` (recomputes word_count). Errors: `DRAFT_NOT_CURRENT` (only current draft editable), `PERSONAL_STATEMENT_ALREADY_SUBMITTED`.
16. **`submit_personal_statement(personal_statement_id)`** → `PersonalStatement` (status=submitted; current draft marked submitted; content locked). Errors: `PERSONAL_STATEMENT_ALREADY_SUBMITTED`, `NO_DRAFT` (no current draft exists).

### CalAPA tools
17. **`register_calapa_cycle(application_id, cycle, submission_deadline, reporting_date)`** → `CalAPARegistration`. Behavior: picks fee from cycle table, sets status=registered, sets `materials_version` per program year (V09 for 2026–27), sets `submission_deadline`/`reporting_date` from the official dates table (Source: [Results dates](https://www.ctcexams.nesinc.com/PageView.aspx?f=CACBT_ResultsDates_Print_PA.html)). One cycle per registration (Source: Registration Guide). Errors: `CYCLE_ALREADY_REGISTERED` (an active registration exists for the cycle), `CYCLE_DEADLINE_PASSED`, `NOT_FOUND`.
18. **`mark_calapa_submitted(registration_id)`** → `CalAPARegistration` (status=submitted, submitted_at=now). Errors: `NOT_REGISTERED`, `CYCLE_DEADLINE_PASSED`.
19. **`record_calapa_score(registration_id, score)`** → `CalAPARegistration`. Behavior: sets score, score_received_at=now; status = `passed` if score ≥ passing_cut_score (C1 15 / C2 14 / C3 14) else `not_passed` (Source: [Passing standards](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html)); supports `condition_codes` status for unscorable submissions (Source: [Submission Requirements & Condition Codes](https://www.ctcexams.nesinc.com/TestView.aspx?f=CACBT_SubmissionRequirementsConditionCodes_CalAPA.html)). Errors: `SCORE_ALREADY_RECORDED`, `NOT_SUBMITTED`.
20. **`schedule_calapa_retake(registration_id, new_submission_deadline, new_reporting_date)`** → new `CalAPARegistration`. Behavior: creates a new registration with `retake_of` = original; fee due again; candidate must already have received the prior score ("Candidates must wait to receive scores from the earlier submission before registering to retake a cycle" — Source: Retake Policy). Errors: `RETAKE_BEFORE_SCORE_RECEIVED`, `SCORE_ALREADY_PASSED` (no retake allowed on a passed cycle).

### Experience tools
21. **`add_experience_verification(application_id, employer_name, employer_contact, years_full_time, form_type)`** → `ExperienceVerification`. Errors: `NOT_FOUND`.
22. **`verify_experience(verification_id, signed_by)`** → `ExperienceVerification` (status=verified). Errors: `EXPERIENCE_NOT_SUBMITTED`, `EXPERIENCE_YEARS_BELOW_MINIMUM` (readiness warning for CSUN 4 yrs / CTC 5 yrs).

### Workspace tools
23. **`add_task(application_id, title, description, category, due_date)`** → `Task`.
24. **`complete_task(task_id)`** → `Task` (status=completed).
25. **`get_readiness_dashboard(application_id)`** → readiness object (see Response Examples). Behavior: computes per-section completeness, days-to-deadline, and a `ready_to_submit` boolean using the same rules as `submit_application`. Errors: `NOT_FOUND`.

## 5. State & Rules

### 5.1 Application lifecycle
`draft → submitted → under_review → admitted | denied`, with `withdrawn` allowed from any pre-decision state. Submission requires `fee_paid=true` and `now ≤ Program.application_deadline_fall_2026` (CSUN **July 1, 2026**; Cal State LA **April 15, 2026** domestic). After submission the application is immutable except for minor exceptions (Source: Cal State Apply guide). Admission decisions are delivered by campus email, not by the application (Source: Cal State Apply guide).

### 5.2 Recommendation letter rules
- Count per program: Cal State LA = 3 positive letters incl. one from a practicing school administrator (Source: [Cal State LA credentials page](https://www.calstatela.edu/academic/ccoe/aase/credentials-program-admission)); CSUN = 2 forms, at least one from your administrator/supervisor (Source: CSUN ELPS page). Workspace default = 3.
- Recommenders cannot be family members or friends (Source: CSUN how-to-apply).
- CSUN: requests are dispatched only after the application is submitted and the fee is paid (Source: CSUN Credential Office PASC page).
- Status flow `pending → requested → accepted → completed`; once `completed`, the letter cannot be edited or deleted (Source: Cal State Apply guide).

### 5.3 CalAPA cycle state machine
`not_registered → registered → submitted → passed | not_passed | condition_codes`; `not_passed`/`condition_codes → registered(retake)`.
- One cycle per registration (Source: Registration Guide).
- Retakes: must wait for prior scores; re-register and pay the fee; the new submission is scored in its entirety without reference to prior materials (Source: Retake Policy).
- Passing standards (effective July 7, 2023): C1 = 15 of 8 rubrics; C2 = 14 of 7 rubrics; C3 = 14 of 7 rubrics (Source: [Passing standards](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html)).
- Scores publish at **10:00 p.m. Pacific time** on the reporting date (Source: CalAPA test page).
- Program year 2026–27 uses **Version 09** materials/rubrics; submissions after **July 2, 2026** are scored under V09 (Source: CalAPA test page).
- Each cycle follows the four inquiry steps: investigate, plan, act, reflect; evidence includes video recordings and written narratives (Source: [About CalAPA](https://www.ctcexams.nesinc.com/PageView.aspx?f=GEN_AboutCalAPA.html)).

### 5.4 Transcript rules
- Official transcripts required from **all** schools and institutions attended (Source: CSUN Catalog Credential Office).
- Foreign transcripts require a detailed evaluation from a CTC-approved agency (Source: CSUN Catalog Credential Office); Cal State Apply supports WES/ECE evaluations (Source: Cal State Apply guide).
- Verification requires `received` (and `evaluation_status=received` for foreign transcripts).

### 5.5 Statement rules
- Only the current draft is editable; submitting locks the statement and the current draft.
- Cal State Apply document upload constraints: `.doc/.docx/.pdf/.rtf/.txt/.jpg/.jpeg/.png`, ≤ 15 MB, not passcode-protected (Source: Cal State Apply guide).
- CSUN's Letter of Intent uses the department-provided form (Source: CSUN ELPS page). Cal State LA additionally requires writing proficiency (WPE / UNIV 400 / equivalent) for admission (Source: [Cal State LA credentials page](https://www.calstatela.edu/academic/ccoe/aase/credentials-program-admission)).

### 5.6 Temporal rules (Fall 2026)
- Cal State Apply opens **October 1, 2025** for Fall 2026 (Source: Cal State Apply guide).
- CSUN application filing period: **October 2025 through July 1, 2026**; hard deadline **July 1, 2026** (Source: CSUN ELPS page). CSUN Credential Office applications for Fall 2026 available **February 24, 2026** (Source: [CSUN how-to-apply](https://www.csun.edu/eisner-education/credential-office/advising-resources/how-apply)).
- Cal State LA Educational Administration (MA): domestic deadline **April 15, 2026**; international **February 15, 2026** (Source: [Cal State LA Fall 2026 deadlines](https://www.calstatela.edu/admissions/fall-2026-admission-deadlines-graduates)).
- Documents must reach the campus within 2–3 weeks of applying (Source: Cal State LA deadlines page).
- CalAPA 2026–27 program year submission/reporting dates (Source: [Results dates](https://www.ctcexams.nesinc.com/PageView.aspx?f=CACBT_ResultsDates_Print_PA.html)) — see Reference Data 6.3.
- CSUN Zoom info sessions for Fall 2026 applicants: Nov 18 2025, Jan 27 2026, Feb 24 2026, Mar 26 2026, Apr 28 2026, May 28 2026, Jun 11 2026 (Source: CSUN ELPS page).

### 5.7 Credential-eligibility rules (context for readiness, from CTC)
- Preliminary credential requires: prerequisite credential; Commission-approved program incl. the APA (CalAPA) **or** CPACE exam; **five years** full-time experience; employment verification on **CL-777** (Source: [CL-574c](https://www.ctc.ca.gov/credentials/leaflets/cl-574c)).
- Full-time service = minimum 4 hours/day for at least ¾ of the school year; substitute/part-time does not apply (Source: CL-574c).
- Candidates without an administrative job offer may receive a **Certificate of Eligibility** (no expiration) (Source: CL-574c).

## 6. Reference Data

### 6.1 `programs`
| program_id | campus | deadline_fall_2026 | fee | recommendation_count | min_gpa | min_experience_years | statement_type |
|---|---|---|---|---|---|---|---|
| csun_pasc | California State University, Northridge | 2026-07-01 | 50.00 (+1.38) | 2 | 2.8 | 4 | letter_of_intent |
| csula_pasc | California State University, Los Angeles | 2026-04-15 | 70.00 | 3 | 2.75 | 4 | statement_of_purpose |

### 6.2 `calapa_cycles`
| cycle | name | rubrics | cut_score | fee |
|---|---|---|---|---|
| 1 | Analyzing Data to Inform School Improvement and Promote Equity | 8 | 15 | 125.00 |
| 2 | Facilitating Communities of Practice | 7 | 14 | 150.00 |
| 3 | Supporting Teacher Growth | 7 | 14 | 150.00 |

(Sources: [CalAPA test page](https://www.ctcexams.nesinc.com/TestView.aspx?f=HTML_FRAG%2FCalAPA_TestPage.html); [Passing standards](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html); [About CalAPA](https://www.ctcexams.nesinc.com/PageView.aspx?f=GEN_AboutCalAPA.html))

### 6.3 `calapa_2026_27_dates` — verbatim from official results-dates table (Source: [Results dates](https://www.ctcexams.nesinc.com/PageView.aspx?f=CACBT_ResultsDates_Print_PA.html))
| To receive your CalAPA results report on | Submit your cycle by 11:59 p.m. Pacific Time on |
|---|---|
| September 17, 2026 | August 27, 2026 |
| October 01, 2026 | September 10, 2026 |
| October 29, 2026 | October 08, 2026 |
| December 10, 2026 | November 19, 2026 |
| December 23, 2026 | December 03, 2026 |
| February 04, 2027 | January 14, 2027 |
| March 11, 2027 | February 18, 2027 |
| April 01, 2027 | March 11, 2027 |
| April 29, 2027 | April 08, 2027 |
| June 03, 2027 | May 13, 2027 |
| July 01, 2027 | June 10, 2027 |
| July 22, 2027 | July 01, 2027 |

Plus 2025–26 remaining: submit by **July 2, 2026** → report **July 23, 2026** (this is also the V08→V09 cutover date).

### 6.4 `prerequisite_credentials` (Source: CL-574c)
| code | label |
|---|---|
| TEACHING | Clear or life California teaching credential requiring bachelor's + professional preparation incl. student teaching |
| DESIGNATED_SUBJECTS | Clear or life Designated Subjects Teaching Credential + bachelor's degree |
| PPS | Clear/life Pupil Personnel Services Credential |
| TEACHER_LIBRARIAN | Clear/life Teacher Librarian Services Credential |
| SLP | Clear/life Speech-Language Pathology Services Credential |
| CLINICAL_REHAB | Clear/life Clinical or Rehabilitative Services Credential |
| SCHOOL_NURSE | Clear/life School Nurse Services Credential |
| OT_PT | California OT (Board of Occupational Therapy) or PT (Physical Therapy Board) license |

### 6.5 `ctc_approved_evaluation_agencies` — example entries; the definitive list is issued by the CTC (Source: CSUN Catalog Credential Office; Cal State Apply guide cites WES/ECE)
| agency | notes |
|---|---|
| WES — World Education Services | Connectable to Cal State Apply |
| ECE — Educational Credential Evaluators | Connectable to Cal State Apply |
| SpanTran | |
| IERF — International Education Research Foundation | |
| Foundation for International Services | |

### 6.6 `recommender_role_types`
Practicing School Administrator, Site Principal, Assistant Principal, Superintendent, Assistant Superintendent, Director of Human Resources, Faculty Member.

### 6.7 `csun_info_sessions` (Source: CSUN ELPS page)
| session | date | time |
|---|---|---|
| 1 | 2025-11-18 | 5:00 p.m. PT |
| 2 | 2026-01-27 | 5:00 p.m. PT |
| 3 | 2026-02-24 | 5:00 p.m. PT |
| 4 | 2026-03-26 | 5:00 p.m. PT |
| 5 | 2026-04-28 | 5:00 p.m. PT |
| 6 | 2026-05-28 | 5:00 p.m. PT |
| 7 | 2026-06-11 | 5:00 p.m. PT |

## 7. Response Examples

### 7.1 `create_application` response
```json
{
  "application_id": "a1f9c2e4-7b3d-4f6a-9c1e-2d5b8a0f4e77",
  "program_id": "csun_pasc",
  "term": "Fall 2026",
  "status": "draft",
  "applicant_first_name": "Marisol",
  "applicant_last_name": "Garcia",
  "applicant_email": "marisol.garcia@example.edu",
  "application_fee": 50.0,
  "fee_paid": false,
  "application_deadline": "2026-07-01",
  "recommendation_slots": [
    {"recommendation_id": "r1", "status": "pending", "is_practicing_administrator": false},
    {"recommendation_id": "r2", "status": "pending", "is_practicing_administrator": false}
  ],
  "tasks": [
    {"task_id": "t1", "title": "Submit credential program application", "due_date": "2026-07-01", "status": "open"},
    {"task_id": "t2", "title": "Submit Letter of Intent", "due_date": "2026-07-01", "status": "open"}
  ],
  "created_at": "2026-01-15T18:30:00Z"
}
```
(Shapes follow CSUN PASC admission requirements — Source: CSUN ELPS page; CSUN Credential Office page for fee.)

### 7.2 `get_readiness_dashboard` response
```json
{
  "application_id": "a1f9c2e4-7b3d-4f6a-9c1e-2d5b8a0f4e77",
  "program_id": "csun_pasc",
  "application_deadline": "2026-07-01",
  "days_to_deadline": 167,
  "ready_to_submit": false,
  "sections": {
    "application":     {"complete": false, "detail": "Application fee not paid ($50.00 + $1.38 service fee)"},
    "transcripts":     {"complete": false, "complete_count": 1, "total": 2,
                        "detail": "CSUN received; UCLA pending; foreign transcript (ITESM) awaiting CTC-approved evaluation"},
    "recommendations": {"complete": false, "completed_count": 1, "required": 2,
                        "detail": "Principal letter completed; assistant superintendent request not yet sent (submit + pay fee first)"},
    "statement":       {"complete": false, "current_version": 3, "word_count": 842,
                        "detail": "Letter of Intent in draft; submit before July 1, 2026"},
    "experience":      {"complete": true, "detail": "4.0 years verified by district HR on CTC Verification of Experience Form"},
    "calapa":          {"complete": false, "detail": "Cycle 3 registered (submission deadline 2026-08-27); Cycles 1–2 not registered"}
  },
  "warnings": ["GPA 2.7 is below the 2.8 program minimum", "Hold valid clear credential: yes; English Learner Authorization: no"]
}
```
(Readiness criteria: CSUN requirements from CSUN ELPS page; CalAPA dates from official results table.)

### 7.3 `register_calapa_cycle` response (Cycle 2, 2026–27 program year)
```json
{
  "registration_id": "c5d8e1f2-9a3b-4c7d-8e2f-6a1b9c3d5e77",
  "application_id": "a1f9c2e4-7b3d-4f6a-9c1e-2d5b8a0f4e77",
  "cycle": 2,
  "cycle_name": "Facilitating Communities of Practice",
  "status": "registered",
  "fee": 150.00,
  "fee_paid": false,
  "materials_version": "V09",
  "rubrics": 7,
  "passing_cut_score": 14,
  "submission_deadline": "2026-11-19",
  "reporting_date": "2026-12-10",
  "confirmation_code": "CALAPA-2-88412",
  "registration_date": "2026-10-02T14:00:00Z"
}
```
(Fee/passing/cycle fields — Source: CalAPA test page + passing standards; dates from official results table.)

### 7.4 `record_calapa_score` response
```json
{
  "registration_id": "c5d8e1f2-9a3b-4c7d-8e2f-6a1b9c3d5e77",
  "cycle": 2,
  "status": "passed",
  "score": 18,
  "passing_cut_score": 14,
  "rubrics": 7,
  "score_received_at": "2026-12-10T22:00:00-08:00",
  "result_note": "Scores are available at 10 p.m. Pacific time on the results reporting dates"
}
```
(Cut scores and result-time rule — Source: [Passing standards](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html) and CalAPA test page.)

### 7.5 Error examples
```json
{"error": {"code": "APPLICATION_DEADLINE_PASSED",
           "message": "The Fall 2026 application deadline for csun_pasc was July 1, 2026 and has passed."}}
{"error": {"code": "RECOMMENDATION_REQUEST_REQUIRES_SUBMISSION",
           "message": "Recommendation requests are sent only after the credential application is submitted and the application fee is paid."}}
{"error": {"code": "RETAKE_BEFORE_SCORE_RECEIVED",
           "message": "Candidates must wait to receive scores from the earlier submission before registering to retake a cycle."}}
{"error": {"code": "FOREIGN_TRANSCRIPT_EVALUATION_REQUIRED",
           "message": "Foreign transcripts must have a detailed evaluation from a CTC-approved agency (e.g., WES, ECE) before verification."}}
```
(Error semantics — Sources: CSUN Credential Office PASC page; CalAPA Retake Policy; CSUN Catalog Credential Office.)

### 7.6 Verbatim source excerpts used for reference-data fidelity
- **CalAPA fees** (Source: [CalAPA test page](https://www.ctcexams.nesinc.com/TestView.aspx?f=HTML_FRAG%2FCalAPA_TestPage.html)): "Fees — Cycle 1: $125, Cycle 2: $150, Cycle 3: $150."
- **Passing standards** (Source: [Passing standards](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/GENRB_Passing_CalAPA.html)): "Cycle 1 (8 rubrics): A final cut score of 15 points; Cycle 2 (7 rubrics): A final cut score of 14 points; Cycle 3 (7 rubrics): A final cut score of 14 points … effective July 7, 2023."
- **Recommendation statuses** (Source: Cal State Apply Graduate Application Guide): "Once the recommendation status changes to 'Completed,' the recommendation can no longer be edited. Recommendations in a status of 'Requested' or 'Accepted' can be deleted or edited."
- **Cal State LA letters** (Source: [Cal State LA credentials page](https://www.calstatela.edu/academic/ccoe/aase/credentials-program-admission)): "Three (3) positive recommendation letters, including one from a practicing school administrator."
- **CSUN letters/experience** (Source: CSUN ELPS page): "Two Recommendation Forms (provided) with at least one from your administrator/supervisor"; "A minimum of four years full-time K-12 teaching or service experience under a credential as verified by the (1) CTC Verification of Experience Form signed by district human resources (HR) personnel OR verified by (2) local school district form with school district letterhead and signed by district HR personnel."