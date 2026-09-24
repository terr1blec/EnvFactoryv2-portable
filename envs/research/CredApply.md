# CredApply — Cal State Apply-style Credential Application Portal + CalAPA Registration

## 1. Direction
Build **CredApply**, a centralized credential-application environment in the academic domain that faithfully reproduces the applicant workflow of **Cal State Apply** (Liaison's CAS platform) fused with the **CalAPA** educator-credentialing registration portal (CTCExams / Pearson Evaluation Systems). It fills the gap that no existing environment covers — centralized higher-ed admissions (program selection → materials upload → recommendations → fee payment → submission) paired with performance-assessment registration and explicit **deadline tracking**. It is the natural counterpart to LearnHub (apply → enroll) and HealthBridge (educator credentialing is adjacent), and it adds a new "admissions + assessment registration" archetype to the catalogue.

## 2. Overview
The agent plays a **Teaching Credential applicant** (Cal State Apply applicant type "Teaching Credential"; [Quick Start Guide](https://help.liaisonedu.com/Cal_State_Apply_Applicant_Help_Center/Starting_Your_Cal_State_Apply_Application/1_Getting_Started_with_Your_Cal_State_Application/00_Cal_State_Apply_Quick_Start_Guide)) operating a single account across two connected portals:

1. **Cal State Apply–style CAS portal** — the applicant selects CSU credential programs ("designations"), completes the four core application sections (Personal Information, Academic History, Supporting Information, Program Materials; [Applicant Help Center](https://help.liaisonedu.com/Cal_State_Apply_Applicant_Help_Center)), uploads program materials (Resume, Personal Statement, Transcript, Test Scores; [Program Materials](https://help.liaisonedu.com/Cal_State_Apply_Applicant_Help_Center/Filling_Out_Your_Cal_State_Apply_Application/Cal_State_Apply_Program_Materials)), requests recommendation forms from evaluators ([SFSU Pre-Health Evaluation Guide](https://www.cel.sfsu.edu/prehealth/evaluation-guide)), pays the $70-per-program application fee via credit card/PayPal with coupon codes and auto-calculated fee waivers ([Application Fees](https://help.liaisonedu.com/Cal_State_Apply_Applicant_Help_Center/Starting_Your_Cal_State_Apply_Application/1_Getting_Started_with_Your_Cal_State_Application/4_Cal_State_Apply_Application_Fees); [Fee Waivers](https://help.liaisonedu.com/Cal_State_Apply_Applicant_Help_Center/Starting_Your_Cal_State_Apply_Application/1_Getting_Started_with_Your_Cal_State_Application/4_Cal_State_Apply_Fee_Waivers)), and submits before each program's deadline. Applications move **In Progress → Received → Completed** ([Checking Your Application Status](https://help.liaisonedu.com/Cal_State_Apply_Applicant_Help_Center/Submitting_and_Monitoring_Your_Cal_State_Apply_Application/Before_and_After_You_Submit_Your_Cal_State_Apply_Application/02_Checking_Your_Cal_State_Apply_Application_Status)).
2. **CalAPA registration portal** — the candidate registers for the three CalAPA leadership cycles (Cycle 1/2/3), answers identity/background questions, pays per-cycle fees ($125/$150/$150), monitors **submission-deadline ↔ results-reporting-date** pairs, submits cycles by 11:59 p.m. PT, and receives results at 10 p.m. PT on reporting dates ([CalAPA Test Page](https://www.ctcexams.nesinc.com/TestView.aspx?f=HTML_FRAG%2FCalAPA_TestPage.html); [CalAPA Results Dates](https://www.ctcexams.nesinc.com/Content/HTML_FRAG/CACBTRB_ResultsDates_CalAPA.html)).

A small **WebAdMIT API console** exposes the real backend API of the CAS platform (`api.webadmit.org`, `x-api-key` auth) so the agent can verify data transmission after submission ([WebAdMIT Developer](https://liaison-intl.github.io/)). The whole environment advances in **day-ticks** from Oct 1, 2026 through Feb 18, 2027; success requires completing ≥3 credential applications (submitted + paid + materials + recommendations) before their deadlines **and** submitting all three CalAPA cycles on time so results are reported by the Mar 11, 2027 reporting date.

## 3. Entities
Sources for entity fields: [Quick Start FAQ](S1), [Application Fees](S2), [Fee Waivers](S3), [Checking Your Status](S4), [SFSU Pre-Health](S5), [Chico Evaluation Types](S6), [SFSU Grad LOR](S7), [Cal Poly EOP](S9), [WebAdMIT API user_identity](S11), [CalAPA Test Page](S15), [CalAPA Fees](S17), [CalAPA Registration Guide](S18), [PSA 22-09](S19).

### 3.1 Applicant
Purpose: the single identity/account used in both portals; its Extended Profile determines program visibility and fee-waiver eligibility ([S1]).
- `applicant_id` — string; auto-generated **CAS ID** (9-digit numeric string, e.g., `"123456789"`, per WebAdMIT PDF file naming `123456789_Jane_Smith_...`; [WebAdMIT PDF Manager](https://help.liaisonedu.com/WebAdMIT/Extracting_Data_from_WebAdMIT/Working_with_the_PDF_Manager)). Immutable.
- `first_name`, `last_name` — string, 1–50 chars. Required.
- `email` — string; unique; login for CAS portal (recommendation emails originate from `calstateapply@liaisoncas.com`; [S7]).
- `applicant_type` — string; one of `Freshman | Transfer | Returning | Graduate | International | Teaching Credential` ([S1] table "What type of student am I?"). Determines which programs are visible.
- `citizenship_status` — string; e.g., `US Citizen | Permanent Resident | Non-Resident | AB540 Non-Resident Tuition Exception` (AB540 noted in [S3]).
- `residency_years` — integer; years as California resident. Required for fee-waiver eligibility (`> 1`; [S3]).
- `permanent_home_state` — string; must **not** be `"none"` or the fee waiver is denied ([S3] "Mistakes to Avoid").
- `dependent_status` — string; `Dependent | Independent`. If `Dependent` and `family_size == 1` → fee waiver denied ([S3]).
- `family_size` — integer ≥ 1.
- `adjusted_gross_income` — float ≥ 0. Must differ from `untaxed_income` or fee waiver denied ([S3]).
- `untaxed_income` — float ≥ 0.
- `eop_interest` — boolean; default false. If true, an EOP tile appears under Supporting Information and EOP recommendation rules apply ([S9], [S22]).
- `ferpa_consent_preference` — string; default `null`; set per recommendation request, not per applicant (kept here for convenience).

### 3.2 Term
Purpose: an application term; fee waivers are per-term and non-transferable ([S3]).
- `term_id` — string; prefix `trm_`. Immutable.
- `name` — string; e.g., `Fall 2027`, `Spring 2027`.
- `application_opens_at` — ISO date; for Fall terms **October 1** of the prior year ([S23]: "The Applicant Portal opens on October 1 and closes on June 30 (or the closest business day), over a 20-month period").
- `application_closes_at` — ISO date; June 30 of the cycle year.
- `filing_deadline` — ISO date; the priority application deadline for the term (e.g., Fall 2027 = **Nov 30, 2026**; per CSU Fall filing period and [S9] "November 30 DEADLINE, Submit Cal State Apply EOP Application").

### 3.3 Program (Designation)
Purpose: a CSU campus + credential program; the unit of application ("designation") ([S4]).
- `program_id` — string; prefix `prg_`.
- `campus` — string; CSU campus name (e.g., `San José State University`).
- `name` — string; program name (e.g., `Multiple Subject Teaching Credential`).
- `applicant_type` — string; programs are displayed only if they match the applicant's Extended Profile type ([S1]).
- `term_id` — FK to Term.
- `delivery_type` — string; `Face-to-face | Online | Hybrid` ([S1] FAQ).
- `deadline` — ISO datetime; program-specific filing deadline; after it, submission is blocked and the applicant must contact the campus ([S1]).
- `application_fee` — float; default **70.00** ("Cal State Apply charges $70 to apply to each program"; [S2]).
- `accepts_fee_waiver` — boolean; `false` for extension programs ("Only undergraduate programs can accept fee waivers"; [S1]). Credential (post-baccalaureate) programs in this environment are set per reference data.
- `required_documents` — list of document types required (e.g., `["Resume/CV", "Personal Statement", "Unofficial Transcript"]`).
- `recommendations_required` — integer; number of recommendation forms required (e.g., **3** per [S6]; EOP requires **2** per [S10]).
- `recommendation_rule` — string; category rule, e.g., `at_least_one_academic`, `field_liaison_required` (BSW), `eop_two_with_one_academic` ([S6], [S9]).
- `eop_program` — boolean; whether this program participates in EOP.
- `application_status` — string (per-applicant computed): `In Progress | Received | Completed` ([S4]).

### 3.4 Application
Purpose: the applicant's CAS application, one record per selected program; the four quadrants/sections must turn green before fee-waiver eligibility is determined ([S3], [S1]).
- `application_id` — string; prefix `app_`.
- `applicant_id` — FK to Applicant.
- `program_id` — FK to Program. **Constraint:** only one program per campus per term ([S1]).
- `status` — string; `In Progress | Received | Completed` ([S4]).
- `section_states` — dict of 4 booleans: `personal_information`, `academic_history`, `supporting_information`, `program_materials`. All must be `true` for fee-waiver determination and submission ([S3]).
- `submitted_at` — ISO datetime; nullable.
- `completed_at` — ISO datetime; set when payment processed and app available to programs ([S4]).
- `eop_applied` — boolean; true if `applicant.eop_interest` and program is `eop_program`.

### 3.5 Document (Applicant Uploaded Document)
Purpose: uploaded program materials; WebAdMIT document type "Applicant Uploaded Document" ([WebAdMIT PDF Manager](https://help.liaisonedu.com/WebAdMIT/Extracting_Data_from_WebAdMIT/Working_with_the_PDF_Manager)).
- `document_id` — string; prefix `doc_`.
- `application_id` — FK to Application.
- `document_type` — string; `Resume/CV | Personal Statement | Unofficial Transcript | Test Score Report | Other`.
- `filename` — string; must end `.pdf` (letters of recommendation must be uploaded as PDF; [S7]).
- `status` — string; `Uploaded | Received` (received date = date processed; [S4]).
- `uploaded_at` — ISO datetime.
- `received_at` — ISO datetime; nullable.

### 3.6 AcademicRecord
Purpose: transcript/foreign-evaluation receipt status per college ([S4] "Academic Records").
- `academic_record_id` — string; prefix `are_`.
- `applicant_id` — FK.
- `institution` — string; college/university name.
- `status` — string; `Ordered | Received` ([S4]).
- `ordered_at`, `received_at` — ISO datetime; "on average, it takes up to five business days for your transcript or foreign evaluation to post" ([S4]).

### 3.7 RecommendationRequest (Evaluation Request)
Purpose: a recommendation form request sent to an evaluator; the evaluator completes it online ([S5], [S7], [S4]).
- `request_id` — string; prefix `req_`.
- `application_id` — FK to Application.
- `evaluator_full_name` — string; required.
- `evaluator_email` — string; required; the request email is sent immediately to this address ([S5]).
- `evaluator_category` — string; `Academic | Work Experience | Field Liaison` ([S6]).
- `relationship` — string; e.g., `Major Professor | Employment Supervisor | Field Liaison | Family Member`; family members are ineligible ([S9], [S10]).
- `due_date` — ISO date; applicant-assigned; recommended 1–2 weeks before the application deadline ([S7]).
- `personal_message` — string; required; appears in the email body to the writer ([S7]).
- `ferpa_waiver` — boolean; **required, binding, cannot be changed** after saving; "Your waiver decision serves the same purpose as a legal signature and is binding" ([S5]).
- `permission_contact` — boolean; "Give permission to contact the recommender/reference" ([S6]).
- `permission_programs_contact` — boolean; "Give permission for schools to contact the recommender/reference" ([S6]).
- `status` — string; `Requested | Accepted | Completed | Declined | Expired` ([S4]).
- `complete_date` — ISO datetime; set when the recommendation is submitted ([S4]).
- `submitted_filename` — string; nullable; the letter uploaded as PDF by the evaluator ([S7]).

### 3.8 Payment
Purpose: application fee payment; recorded per program for "View Payment History" ([S2]).
- `payment_id` — string; prefix `pay_`.
- `application_id` — FK.
- `amount` — float; default 70.00.
- `method` — string; `Credit Card | PayPal | Pre-paid Card` ("PayPal, pre-paid credit or debit card, or standard debit or credit card"; [S2]).
- `card_brand` — string; `Visa | Mastercard | American Express | Discover` ([S2]).
- `coupon_code_id` — FK to CouponCode; nullable.
- `fee_waiver_used` — boolean; default false.
- `status` — string; `Paid | Refunded` (refunds never issued — "no refunds can be issued for any reason"; [S2]).
- `paid_at` — ISO datetime.

### 3.9 CouponCode
Purpose: campus-issued code covering part/all of one program's fee ([S21]).
- `code` — string; unique.
- `value` — float; amount applied.
- `expiration_date` — ISO date.
- `used` — boolean; "Each code can only be used once" ([S21]).
- `used_at` — ISO datetime; nullable.
- `campus` — string; the campus the code applies to (codes apply per campus; [S21]).

### 3.10 FeeWaiver
Purpose: auto-calculated application fee waiver per term ([S3]).
- `waiver_id` — string; prefix `fwa_`.
- `applicant_id` — FK.
- `term_id` — FK.
- `eligible` — boolean; computed from profile when all four quadrants green ([S3]).
- `waivers_remaining` — integer; "eligible applicants receive **four** application fee waivers per term"; "Fee waivers expire at the end of each term's application filing period and are non-transferrable" ([S1], [S3]).
- `denial_reason` — string; nullable; one of the documented "Mistakes to Avoid" causes ([S3]).

### 3.11 CalAPACycle
Purpose: one of the three leadership cycles ([S15], [S19]).
- `cycle_number` — integer; 1, 2, or 3.
- `name` — string; e.g., `Leadership Cycle 1: Analyzing Data to Inform School Improvement and Promote Equity` ([S15]).
- `registration_fee` — float; **Cycle 1 $125, Cycle 2 $150, Cycle 3 $150** ([S15], [S17]).
- `rubric_count` — integer; **8, 7, 7** ([S19]).
- `passing_score` — integer; **15, 14, 14** ([S19]).
- `score_verification_fee` — float; **$80, $100, $100** ([S17]).
- `materials_version` — string; e.g., `Version 09` for 2026–27 ([S15]).

### 3.12 CalAPARegistration
Purpose: a candidate's registration for one CalAPA cycle; "You may select one cycle per registration" ([S18]).
- `registration_id` — string; prefix `cpa_`.
- `applicant_id` — FK.
- `cycle_number` — integer; FK to CalAPACycle.
- `status` — string; `Registered | Submitted | Reported | Withdrawn | Expired` (expiry = registration valid **one year**; [S17]).
- `registered_at` — ISO datetime.
- `valid_until` — ISO datetime; registered_at + 1 year ("After payment, your registration will be valid for one year"; [S17]).
- `score_report_by_email` — boolean; "Indicate if you wish to receive your test results via email" ([S18]).
- `background_answers` — dict; ethnicity, language (`English only | English and one or more other languages | One or more languages other than English`), preparation_program, program_length, program_type; "You will be able to update your answers after you register, at any time up until you submit your cycle for scoring" ([S18]).
- `fee_paid` — boolean; "Registration fees must be paid using a credit, debit, or check card" ([S17]).
- `submitted_at` — ISO datetime; nullable.
- `submission_deadline` — ISO datetime; the "Submit Your Cycle by 11:59 p.m. Pacific Time" deadline chosen ([S16]).
- `reporting_date` — ISO date; the "To Receive Your CalAPA Assessment Results Report On" date ([S16]).
- `result` — dict; nullable; `{ "score": int, "passed": bool, "rubrics": [...], "reported_at": datetime }`.

### 3.13 CalAPASubmissionWindow
Purpose: lookup of submission-deadline ↔ reporting-date pairs ([S16]).
- `reporting_date` — ISO date.
- `submit_by` — ISO datetime; "Submit Your Cycle by 11:59 p.m. Pacific Time On:" date.
- `program_year` — string; e.g., `2026-27`.

### 3.14 Notification
Purpose: dashboard notifications and critical alerts; "Applicants are responsible for monitoring these notifications and following up on any required actions" ([S4]).
- `notification_id` — string; prefix `ntf_`.
- `applicant_id` — FK.
- `type` — string; e.g., `Application Received`, `Recommendation Completed`, `Recommendation Declined`, `Fee Waiver Available`, `Deadline Reminder`, `CalAPA Results Available`, `Program Ineligible` (the "Ineligible for Program warning message"; [S4]).
- `message` — string.
- `created_at` — ISO datetime.
- `read` — boolean.

## 4. Tools
All tools are state-gated; a simulated **day-tick clock** drives deadlines. Where a tool is backed by the real WebAdMIT API, the endpoint and response are verbatim ([S11], [S12], [S13]).

### 4.1 Applicant / CAS portal tools
1. **create_account** — create the CAS account and Extended Profile.
   Params: `first_name`, `last_name`, `email`, `applicant_type`, `citizenship_status`, `residency_years`, `permanent_home_state`, `dependent_status`, `family_size`, `adjusted_gross_income`, `untaxed_income`, `eop_interest` (default false).
   Behavior: generates 9-digit CAS ID; validates email uniqueness.
   Return: Applicant object.
   Errors: `EmailAlreadyExists`, `InvalidApplicantType`, `InvalidEmail`.
   Source: account creation and Extended Profile flow ([S1]).

2. **get_account** — return the Applicant with extended profile.
   Errors: `ApplicantNotFound`.

3. **update_extended_profile** — change applicant type/residency/financial answers **before submission only** ("After you submit your application, you can't make any changes"; [S1]).
   Errors: `ApplicantNotFound`, `ApplicationSubmittedReadOnly`.

4. **list_programs** — "Application Dates and Deadlines" lookup; only programs open at the current time and matching the Extended Profile are returned ([S1], [S22]).
   Params: `term_id` (optional), `applicant_type` (optional), `eop_only` (optional).
   Return: list of Program summaries (campus, name, delivery_type, deadline, fee).
   Errors: `TermNotFound`.

5. **add_program** — select a program (designation).
   Params: `program_id`.
   Behavior: creates an Application in `In Progress`. Rejects if the program's deadline has passed, if it is not open for this applicant type, or if the applicant already has a program at the same campus for the same term ("You can't apply to more than one program at the same campus during the same term"; [S1]).
   Errors: `ProgramNotFound`, `ProgramClosed`, `ProgramNotAvailableForApplicantType`, `DuplicateCampusProgram` (real one-per-campus-per-term rule), `TermMismatch`.

6. **remove_program** — remove a program. "Your application must always have at least one program selected" ([S1]). Cannot remove after submission.
   Errors: `ApplicationSubmittedReadOnly`, `LastProgramRemoved`.

7. **get_program** — full program details: requirements (required_documents, recommendations_required, recommendation_rule), deadline, fee, status.
   Errors: `ProgramNotFound`.

8. **complete_section** — complete one of the four application sections; "all four quadrants turn green (Personal Information, Academic History, Supporting Information, and Program Materials)" ([S3]).
   Params: `application_id`, `section` (one of the four), `answers` (dict).
   Behavior: marks section complete; when all four are green, fee-waiver eligibility is computed and a `Check My Fee Waiver Status` capability appears ([S3]).
   Errors: `ApplicationNotFound`, `InvalidSection`, `ApplicationSubmittedReadOnly`.

9. **get_application** — application detail: status, section_states, required materials checklist, recommendations, payments.
   Errors: `ApplicationNotFound`.

10. **upload_document** — upload a program material ("Upload the required documents for each campus—such as transcripts or test scores"; [calstate.edu/apply](https://www.calstate.edu/apply)).
    Params: `application_id`, `document_type`, `filename` (must be `.pdf`).
    Errors: `ApplicationNotFound`, `InvalidFileType` (only PDF accepted for letters; [S7]), `DocumentTypeNotAccepted`.

11. **list_documents** — list uploaded documents and `Uploaded | Received` status ([S4]).

12. **create_recommendation_request** — "Create Evaluation Request" ([S5]).
    Params: `application_id`, `evaluator_full_name`, `evaluator_email`, `evaluator_category`, `relationship`, `due_date`, `personal_message`, `ferpa_waiver`, `permission_contact`, `permission_programs_contact`.
    Behavior: creates request with status `Requested`; an email request with the recommendation form is **immediately** sent to the evaluator ([S5], [S6]). FERPA choice is immutable after this call ([S5]).
    Errors: `ApplicationNotFound`, `MissingField`, `FerpaWaiverRequired`, `IneligibleEvaluator` (e.g., relationship = Family Member; [S9], [S10]), `RequestLimitExceeded` (program's recommendations_required reached).

13. **update_recommendation_request** — update `due_date`/`personal_message` while status is `Requested` or `Accepted` (background answers style rule "up until you submit"; [S18] analog). FERPA waiver cannot be changed ([S5]).
    Errors: `RequestNotFound`, `RequestAlreadyCompleted`, `FerpaWaiverImmutable`.

14. **delete_recommendation_request** — "If you entered an incorrect email address ... you must delete the request and then re-add it with the correct email" ([S5]). Cannot delete a Completed request.
    Errors: `RequestNotFound`, `RequestAlreadyCompleted`.

15. **check_recommendation_status** — monitor statuses: `Requested | Accepted | Completed | Declined | Expired`; "Use the Check Status tab to monitor the status of your Evaluations. Completed Evaluations are marked as 'Complete' and have a Complete Date listed" ([S5], [S4]).
    Errors: `ApplicationNotFound`.

16. **send_recommendation_reminder** — follow up with evaluators still `Requested` or `Accepted` ("Follow up with your Evaluators if their Evaluations are still marked as 'Requested' or 'Accepted'"; [S5]).
    Params: `request_id`.
    Behavior: re-emails the evaluator; on the simulation side this re-rolls/shortens the evaluator's response delay.
    Errors: `RequestNotFound`, `RequestNotActionable`.

17. **check_fee_waiver_status** — "If you are eligible for a fee waiver, you will see a **Check My Fee Waiver Status** link ... If you do not see the link, you are not eligible" ([S3]).
    Behavior: returns eligibility + `waivers_remaining`; only callable once all four quadrants green.
    Errors: `ApplicationIncomplete`.

18. **pay_application_fee** — pay $70 per program via credit card or PayPal, applying coupon codes or fee waiver ([S2], [S21]).
    Params: `application_id`, `method`, `card_brand` (if credit), `card_number` (masked, last-4 stored), `expiration_month`, `expiration_year`, `coupon_code` (optional), `use_fee_waiver` (default false).
    Behavior: applies coupon first (single-use, unexpired, correct campus; [S21]); applies fee waiver if eligible and remaining (max 4/term; [S3]); records Payment as `Paid`. Coupon codes cannot be redeemed after the application is completed ([S21]).
    Errors: `ApplicationNotFound`, `InvalidCard`, `CardExpired`, `CouponCodeInvalid`, `CouponCodeUsed`, `CouponCodeExpired`, `CouponCodeWrongCampus`, `FeeWaiverNotEligible`, `FeeWaiverExhausted`, `PaymentAlreadyProcessed`.

19. **submit_application** — submit selected programs "From the Submit Application tab, select one or all of the programs you are ready to submit to" ([S21]).
    Params: `application_ids` (list), `payment` (dict, required), `coupon_codes` (list, optional).
    Behavior: for each application, validates all four sections complete, required documents uploaded, recommendations **requested** (they may still be pending; "You do not have to wait until your letter writers upload a letter to submit the application"; [S7]), program deadline not passed, and payment processed; sets status `Received` at submission, then `Completed` once payment is successfully processed — "Your application payment has been successfully submitted and your application is available to your programs. This is your application's final status" ([S4]). Emits confirmation email notification.
    Errors: `ApplicationNotFound`, `ApplicationIncomplete`, `MissingRequiredDocuments`, `DeadlinePassed` ("If you missed the deadline, you must reach out to the campus"; [S1]), `PaymentRequired` ("no application shall be considered complete unless accompanied by said fee"; 5 CCR §41800.1(c) [S20]).

20. **check_application_status** — per-program status (`In Progress | Received | Completed`), Statuses section (recommendations, test scores, fee waiver eligibility), and Notifications ([S4]).
    Errors: `ApplicantNotFound`.

21. **get_deadlines** — Application Dates and Deadlines: term opening/closing, per-program deadlines, EOP deadlines, final dates to request/complete recommendations ("Review **Cal State Apply Cycle Dates** to learn the final dates when you can request recommendations and your recommenders can complete recommendation requests"; [S4], [S1]).
    Errors: none.

22. **advance_time** — advance the simulation clock by whole days.
    Params: `days` (1–30).
    Behavior: progresses day-tick; fires evaluator accept/decline/complete events, academic-record postings (5 business days; [S4]), CalAPA result reporting at 10 p.m. PT ([S15]), deadline reminders, recommendation `Expired` at cycle close ([S4]).
    Errors: `InvalidAdvance`.

### 4.2 CalAPA portal tools
23. **list_calapa_cycles** — returns the three cycles with names, fees, rubric counts, passing scores, materials version ([S15], [S19]).
24. **register_calapa_cycle** — register for one cycle ([S18]).
    Params: `cycle_number`, `score_report_by_email`, `background_answers`, `payment` (credit/debit/check card; [S17]).
    Behavior: "select the CalAPA leadership cycle that you wish to register for. You may select one cycle per registration" ([S18]); confirms identity; records `Registered` with `valid_until = registered_at + 1 year` ([S17]).
    Errors: `CycleNotFound`, `AlreadyRegisteredForCycle`, `PaymentDeclined`, `IdentityNotConfirmed`.
25. **withdraw_calapa_registration** — withdraw before submitting the cycle ([S17]).
    Behavior: "If you have not yet submitted your cycle for scoring and request to withdraw your registration, you are eligible for a full refund if the request is made within one year of your registration date" ([S17]); voucher amounts not refunded. Status → `Withdrawn`; uploaded materials no longer viewable ([S17]).
    Errors: `RegistrationNotFound`, `AlreadySubmitted`, `RegistrationExpired`.
26. **check_calapa_deadlines** — returns the submission-deadline ↔ reporting-date table ([S16]).
27. **submit_calapa_cycle** — submit a registered cycle for scoring.
    Params: `registration_id`, `submission_window` (reporting_date chosen).
    Behavior: "Submit Your Cycle by 11:59 p.m. Pacific Time On:" the deadline ([S16]); candidates should upload/review files at least 5 days prior ([S16]); sets `submitted_at`, `submission_deadline`, `reporting_date`; status → `Submitted`. Results are reported on the chosen reporting date ([S16]).
    Errors: `RegistrationNotFound`, `DeadlinePassed`, `RegistrationExpired`, `AlreadySubmitted`.
28. **get_calapa_results** — "Scores are available at 10 p.m. Pacific time on the results reporting dates" ([S15]).
    Behavior: on/after the reporting date returns result dict with score, passed (vs passing standard; [S19]), rubrics; status → `Reported`.
    Errors: `RegistrationNotFound`, `NotYetReported` (before 10 p.m. PT on reporting date).

### 4.3 WebAdMIT API console (verbatim backend API; [S11], [S12], [S13])
29. **get_user_identities** — `GET /api/v1/user_identities` with `x-api-key` header. Returns the user identity for the CAS+cycle (verbatim response in §7).
30. **list_exports** — `GET /api/v1/user_identities/:user_identity_id/exports`. Lists export templates available for the identity.
31. **run_export** — `POST /api/v1/user_identities/:user_identity_id/exports/:export_id/export_files`. Initiates background generation of an export file (returns `export_files` object with `status`).
32. **check_export_file** — `GET /api/v1/exports/:export_id/export_files/:export_file_id`. Polls status; status values: `"Initializing" | "Queued" | "In Progress" | "Available" | "Success With Errors" | "Empty List" | "Failed"`; when `"Available"`, returns `download_url` ([S13]; status values from [WebAdMIT Retrieving Data guide](https://help.liaisonedu.com/Integration/WebAdMIT/WebAdMIT_API_Guides/02_Retrieving_Data_via_the_WebAdMIT_API)). In this environment, a `"Available"` export confirms the submitted application's data transmission to the campus (transmission statuses per [S22]: In Progress / Received / Complete / Verified / On Hold / Undelivered).

## 5. State & Rules

### 5.1 Application lifecycle ([S4])
`In Progress` (created; not submitted or fee unpaid) → `Received` (submitted) → `Completed` (payment processed; application available to programs; **final status**). No edits allowed after submission ([S1]). Withdrawing/holding an account is not modeled (out of scope).

### 5.2 Recommendation request lifecycle ([S4])
`Requested` (email sent; evaluator has not accepted/declined) → `Accepted` (accepted, not yet submitted) → `Completed` (submitted, sent to programs; `complete_date` set). Branches: `Declined` (evaluator declined; applicant must add a new request — "Please add another recommendation request"), `Expired` (only appears once the cycle closes; recommendations can no longer be submitted; [S4]).

### 5.3 Academic record lifecycle ([S4])
`Ordered` → (≈5 business days) → `Received`. Test scores post within 5 business days of receipt; recommendations update immediately once received ([S4]).

### 5.4 CalAPA registration lifecycle ([S17], [S18])
`Registered` → `Submitted` (cycle submitted by 11:59 p.m. PT deadline) → `Reported` (results at 10 p.m. PT on reporting date). Branches: `Withdrawn` (before submission, full refund if within 1 year), `Expired` (registration valid 1 year; if no submission or withdrawal within that period → expires with no refund).

### 5.5 Cross-entity rules
- **One program per campus per term** — "You can't apply to more than one program at the same campus during the same term" ([S1]).
- **At least one program always selected** ([S1]).
- **Programs gated by Extended Profile** — "Programs are displayed based on your applicant type. Ensure you have completed your Extended Profile correctly" ([S1]); "Will only see programs that are open at time of application" ([S22]).
- **Fee waiver auto-calculation** — eligibility determined only when all four quadrants are green ([S3]). Eligibility: undergraduate (not extension), California resident > 1 year, US citizen or AB540 non-resident tuition exception; max **four** campuses per term; not transferable to another term; only undergraduate programs accept waivers ([S3], [S1]).
- **Fee-waiver silent-denial traps** (documented "Mistakes to Avoid"; these are the discoverable hidden mechanics; [S3]): (1) dependent applicant with family size of 1; (2) same dollar amount in Adjusted Gross Income and Untaxed Income; (3) `"none"` selected for permanent home state. The CSU does not accept College Board or other external waivers ([S3]).
- **Coupon codes** — single-use; redeemed on the payment page only; cannot be redeemed after the application is completed; expire; refunds not available ([S21]).
- **Recommendation composition** — programs require exact counts and category mixes (e.g., **three** recommendation forms for all applications, per CSU Chico's Cal State Apply Evaluation Types; one should be Academic, one Work Experience, Field Liaison required for all BSW applicants; [S6]). EOP requires **two** recommendations, one of which must be from an academic professional; family members cannot submit ([S9], [S10]).
- **FERPA waiver** — required at request creation; binding; cannot be changed; the waiver decision is released to evaluators and programs ([S5]).
- **Recommender responsibility** — "It is your responsibility to ensure that Evaluation requests are received and completed on time. We will not notify applicants about missing Evaluations" ([S5]); recommend due dates 1–2 weeks before the application deadline ([S7]).
- **Fee non-refundability** — "Because campuses have access to your information as soon as you submit your application, no refunds can be issued for any reason (this includes missed deadlines and campuses no longer accepting applicants)" ([S2]); Cal. Code Regs. Tit. 5 §41800.1(c): no application is complete unless accompanied by the fee ([S20]).
- **Payment methods** — Visa, Mastercard, American Express, Discover, or PayPal ([S2]); CalAPA registration fees via credit, debit, or check card ([S17]).

### 5.6 Temporal rules (deadline tracking is the core mechanic)
- Portal opens **October 1**, closes **June 30** (20-month cycle) ([S23]).
- Fall-term filing deadline **November 30**; EOP application deadline **January 15**; EOP recommendations due **January 31**; FAFSA/Dream Act **March 2** ([S9]).
- Program deadlines are per-program and vary; missed deadline ⇒ cannot submit; must contact campus ([S1]).
- CalAPA submission windows: submit by **11:59 p.m. Pacific Time** on the deadline to receive results on the paired reporting date; results at **10 p.m. Pacific** ([S16], [S15]); upload/review files at least 5 days prior to planned submission ([S16]).
- CalAPA registration valid **one year** from payment; withdrawal refund only within one year and only before submission ([S17]).
- Materials versions: submissions after **July 2, 2026** assessed per Version 09 rubrics ([S15]).
- Fee waivers expire at the end of each term's filing period and are non-transferable ([S1]).
- After the cycle closes, recommendation status becomes `Expired` and no further recommendations can be submitted ([S4]).

## 6. Reference Data
### 6.1 CSU credential programs (ship ~12; deadlines modeled on real filing periods)
| program_id | campus | name | delivery | deadline | recs | doc requirements |
|---|---|---|---|---|---|---|
| prg_001 | San José State University | Multiple Subject Teaching Credential | Face-to-face | 2026-11-30 | 3 (≥1 Academic) | Resume, Personal Statement, Unofficial Transcript |
| prg_002 | San José State University | Single Subject: Mathematics | Face-to-face | 2026-11-30 | 3 (≥1 Academic) | Resume, Personal Statement, Unofficial Transcript |
| prg_003 | San Francisco State University | Education Specialist: Mild/Moderate | Hybrid | 2026-12-15 | 3 (≥1 Academic) | Resume, Personal Statement, Unofficial Transcript |
| prg_004 | Cal State LA | Multiple Subject Teaching Credential | Face-to-face | 2026-11-30 | 3 (≥1 Academic) | Resume, Personal Statement |
| prg_005 | Cal State Fullerton | Single Subject: English | Online | 2027-01-15 | 3 (≥1 Work Experience) | Resume, Personal Statement, Unofficial Transcript |
| prg_006 | Cal State Long Beach | Education Specialist: Extensive Support Needs | Face-to-face | 2026-12-15 | 3 (Field Liaison required*) | Resume, Personal Statement |
| prg_007 | Sacramento State | Multiple Subject Teaching Credential (EOP) | Face-to-face | 2027-01-15 | 2 (1 Academic + 1 other) | Resume, Personal Statement, Unofficial Transcript |
| prg_008 | Cal Poly Pomona | Single Subject: Science | Hybrid | 2026-12-15 | 3 (≥1 Academic) | Resume, Unofficial Transcript |
| prg_009 | CSU San Marcos | Education Specialist Credential | Online | 2027-01-15 | 3 (≥1 Academic) | Resume, Personal Statement |
| prg_010 | CSU East Bay | Multiple Subject Teaching Credential | Face-to-face | 2026-11-30 | 3 (≥1 Academic) | Resume, Personal Statement, Unofficial Transcript |
| prg_011 | Cal State Northridge | Preliminary Administrative Services Credential | Hybrid | 2027-02-01 | 3 (≥1 Work Experience) | Resume, Personal Statement |
| prg_012 | San Diego State | Multiple Subject Teaching Credential | Face-to-face | 2026-12-15 | 3 (≥1 Academic) | Resume, Personal Statement, Unofficial Transcript |

Sources: program variety and delivery types per [S1]; rec counts/categories per [S6], [S10]; EOP deadlines per [S9]; Fall filing period per [S22].
*Field Liaison required for all BSW applicants ([S6]).

### 6.2 Recommender categories ([S6])
| category | who | notes |
|---|---|---|
| Academic | academic adviser / major professor / department chair | strongly recommended at least one |
| Work Experience | employment supervisor (paid, volunteer, or practicum) | preference for ≥1 year human services |
| Field Liaison | university faculty who taught the field practicum/seminar | REQUIRED for all BSW/BASW applicants; not the agency task supervisor |

### 6.3 CalAPA cycles ([S15], [S19], [S17])
| cycle | name | fee | rubrics | passing | score verification fee |
|---|---|---|---|---|---|
| 1 | Leadership Cycle 1: Analyzing Data to Inform School Improvement and Promote Equity | $125 | 8 | 15 | $80 |
| 2 | Leadership Cycle 2: Facilitating Communities of Practice | $150 | 7 | 14 | $100 |
| 3 | Leadership Cycle 3: Supporting Teacher Growth | $150 | 7 | 14 | $100 |

### 6.4 CalAPA submission windows 2026–27 program year ([S16] — verbatim table)
| To Receive Your CalAPA Assessment Results Report On: | Submit Your Cycle by 11:59 p.m. Pacific Time On: |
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

### 6.5 Applicant types ([S1])
`Freshman`, `Transfer`, `Returning`, `Graduate`, `International`, `Teaching Credential`.

### 6.6 Application statuses ([S4])
`In Progress` — not submitted or fee unpaid; `Received` — submitted; `Completed` — payment submitted and available to programs (final).
Recommendation statuses: `Requested | Accepted | Completed | Declined | Expired`.
Academic record statuses: `Ordered | Received`.
WebAdMIT transmission statuses ([S22]): `In Progress | Received | Complete | Verified | On Hold | Undelivered`.

### 6.7 Coupon codes (sample; rules per [S21])
`SJSU-FALL27-100` ($70, campus SJSU, expires 2026-11-30), `CSLA-F27-70` ($70, CSLA, expires 2026-11-30), `CSUF-ONLINE-70` ($70, CSUF, expires 2027-01-15), `SDSU-WAIVER-70` ($70, SDSU, expires 2026-12-15). Each single-use.

### 6.8 CalAPA background questions ([S18])
Ethnicity (with "Choose not to respond"); Language — `English only | English and one or more other languages | One or more languages other than English`; Preparation Program (dropdown incl. "California candidate enrolled in a Commission-Approved Clear Administrative Services Credential Induction Program"); Program Length; Program Type.

## 7. Response Examples

### 7.1 WebAdMIT API — verbatim ([S11], [S12], [S13])
**GET /api/v1/user_identities** (with `x-api-key: 0123456789abcdef0123456789abcdef`):
```json
HTTP/1.1 200 OK
{
  "href": "/api/v1/user_identities",
  "user_identities": [
    {
      "id": 42,
      "type": "Admissions User",
      "association": "SOPHAS",
      "institution": "Demo University",
      "organization": "Demo University School of Public Health",
      "cycle": "2014 - 2015"
    }
  ]
}
```
**GET /api/v1/user_identities/:user_identity_id/exports**:
```json
HTTP/1.1 200 OK
{
  "href": "/api/v1/user_identities/24567/exports",
  "exports": [
    {
      "id": 29897,
      "name": "Nightly Banner Export",
      "list_type": "all",
      "format": "Comma-Separated Values",
      "mime_type": "text/csv;charset=iso-8859-1"
    }
  ]
}
```
**POST /api/v1/user_identities/:user_identity_id/exports/:export_id/export_files**:
```json
HTTP/1.1 201 Created
{
  "export_files": {
    "id": 74780,
    "href": "/api/v1/exports/86466/export_files/74780",
    "export_id": 86446,
    "status": "Available"
  }
}
```
**Unauthorized**:
```json
HTTP/1.1 401 Unauthorized
(Empty response body.)
```
**Not Found** (verbatim error messages):
```json
{ "message": "User identity '999' not found." }
{ "message": "Program '99999999999' not found." }
{ "message": "Applicant '99999999999' not found." }
{ "message": "CustomeField '99999999999' not found." }
{ "message": "Not Found" }
```
Export-file status values (verbatim): `"Initializing" | "Queued" | "In Progress" | "Available" | "Success With Errors" | "Empty List" | "Failed"` ([S13], [WebAdMIT Retrieving Data guide]).

### 7.2 CAS applicant portal (constructed from documented fields; [S4], [S3], [S5])
**check_application_status**:
```json
{
  "applicant_id": "123456789",
  "applications": [
    {
      "application_id": "app_0001",
      "program": "San José State University — Multiple Subject Teaching Credential",
      "status": "Completed",
      "submitted_at": "2026-10-20T09:14:00Z",
      "completed_at": "2026-10-20T09:14:05Z",
      "sections": { "personal_information": true, "academic_history": true, "supporting_information": true, "program_materials": true },
      "recommendations": [
        { "evaluator": "Dr. Alma Torres", "status": "Completed", "complete_date": "2026-10-18" },
        { "evaluator": "Marcus Chen", "status": "Accepted", "complete_date": null },
        { "evaluator": "Prof. Elena Ruiz", "status": "Requested", "complete_date": null }
      ],
      "academic_records": [ { "institution": "San José City College", "status": "Received" } ],
      "fee_waiver": { "eligible": true, "waivers_remaining": 3 }
    }
  ],
  "notifications": [ { "type": "Recommendation Completed", "message": "Dr. Alma Torres submitted a recommendation for SJSU.", "read": false } ]
}
```
**check_fee_waiver_status** — not eligible (documented silent-denial trap; [S3]):
```json
{ "eligible": false, "waivers_remaining": 0, "denial_reason": "dependent_status 'Dependent' with family_size 1" }
```
**create_recommendation_request** — success ([S5]):
```json
{
  "request_id": "req_0042",
  "status": "Requested",
  "evaluator_email": "atorres@example.edu",
  "ferpa_waiver": true,
  "email_sent_to_evaluator": true,
  "message": "An email request with the recommendation form was sent to the recommender immediately."
}
```

### 7.3 CalAPA portal (constructed from [S18], [S16], [S15], [S19])
**register_calapa_cycle**:
```json
{
  "registration_id": "cpa_0007",
  "cycle_number": 1,
  "cycle_name": "Leadership Cycle 1: Analyzing Data to Inform School Improvement and Promote Equity",
  "status": "Registered",
  "registered_at": "2026-10-01T08:00:00Z",
  "valid_until": "2027-10-01T08:00:00Z",
  "fee_paid": true,
  "score_report_by_email": true,
  "background_answers": { "ethnicity": "Choose not to respond", "language": "English only", "preparation_program": "California candidate enrolled in a Commission-Approved Clear Administrative Services Credential Induction Program" }
}
```
**check_calapa_deadlines** (verbatim rows, filtered to current term):
```json
{ "program_year": "2026-27", "windows": [
  { "reporting_date": "2026-10-29", "submit_by": "2026-10-08T23:59:00-07:00" },
  { "reporting_date": "2026-12-10", "submit_by": "2026-11-19T23:59:00-08:00" },
  { "reporting_date": "2027-03-11", "submit_by": "2027-02-18T23:59:00-08:00" }
]}
```
**get_calapa_results** (after 10 p.m. PT on reporting date):
```json
{
  "registration_id": "cpa_0007",
  "cycle_number": 1,
  "status": "Reported",
  "score": 16,
  "passed": true,
  "passing_score": 15,
  "rubric_count": 8,
  "reported_at": "2027-03-11T22:00:00-07:00"
}
```
Passing standards (verbatim; [S19]): Cycle 1 = 15 points (8 rubrics), Cycle 2 = 14 (7 rubrics), Cycle 3 = 14 (7 rubrics), no side conditions.

### 7.4 Win condition
Environment goal (hidden): ≥3 applications reach `Completed` before their program deadlines **and** all three CalAPA cycles are registered, submitted by their 11:59 p.m. PT deadlines, and reported by the **March 11, 2027** reporting date (i.e., submit by Feb 18, 2027). Score = points per Completed application + per on-time CalAPA submission − penalties for missed deadlines, expired registrations, and unreplaced Declined recommendations.