# SHRM Certification Application Portal — Research Report

## 1. Direction
Reproduce the SHRM certification application portal for the **SHRM-CP exam** as a single-candidate, member-side environment: Ralph Sorrentino finalizes a saved SHRM exam-application draft (IUP education, Stonycreek Manufacturing HR work history), pays the $350 early-bird member invoice, submits, and follows the SHRM credentialing ladder's decisions (review, random audit, Authorization to Test) as messages in his portal inbox. This fills the gap of a **professional HR-credentialing application** whose upstream/downstream systems (membership account, exam-store invoice, eligibility audit, ATT) differ entirely from the state-electrician pipeline already covered (DLSE application + Pearson VUE scheduling).

## 2. Overview
SHRM-CP is the Society for Human Resource Management's operational-level HR credential. Candidates apply **only during an open application period that coincides with their chosen testing window** ([How to Get SHRM Certified, shrm.org](https://www.shrm.org/credentials/certification/how-to-get-shrm-certified-process)); applications are placed through the SHRM Store ("Click 'Add To Cart' under your desired Exam Level (CP or SCP)"), where the candidate "complete[s] the application form with your eligibility, job, and demographic information" and pays by credit card at the time of application ([support.shrm.org](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam), [Exam Options and Fees, shrm.org](https://www.shrm.org/credentials/certification/exam-options-fees)). SHRM then verifies eligibility; because "SHRM will randomly audit a percentage of applications during each testing window," an audited candidate is notified by e-mail and has **10 business days** to upload supporting documentation (verify years of HR experience and degree obtained) to the **Certification Portal**; failure to comply or falsification causes denial and forfeiture of all fees ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)). Upon verification or successful audit completion, the candidate receives an **Authorization to Test (ATT) letter via e-mail within 10 business days**, containing an **Eligibility ID** used to schedule at Prometric ([Certification FAQs](https://www.shrm.org/credentials/certification/certification-faqs), [Prometric SHRM](https://www.prometric.com/exams/shrm/)). Core resources: the SHRM member/certification profile, the exam application (carrying eligibility, job, and demographic information), supporting documents, the exam invoice, and the portal message thread through which the ladder's decisions arrive. **Scheduling with Prometric is out of scope** (it is the counterpart of the existing California Pearson VUE environment, but for a different credentialing body and vendor).

Sources are the real SHRM product; there is no public REST/OpenAPI surface for the certification portal (portal.shrm.org is an ASP.NET portal with mySHRM SSO and the SHRM Store). The environment therefore reproduces the *functional surface* of the portal/store faithfully, in the same way the DLSE environment reproduces a state application portal ([portal.shrm.org](https://portal.shrm.org/)).

---

## 3. Entities

### 3.1 `member_profile`
SHRM member + certification account. Real rules: login uses the mySHRM SSO e-mail; the certification record's address and contact e-mail are maintained separately from membership; "In order to receive member pricing, a candidate must be a SHRM Member® at the time of application" ([Certification FAQs](https://www.shrm.org/credentials/certification/certification-faqs)). Profile name must equal the name on the unexpired government-issued ID and "must be represented in Latin characters" ([How do I apply](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam)).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| profile_id | string | fixed `PROF-4021` | Certification portal key. |
| my_shrm_email | string | required | SSO login e-mail shared with mySHRM membership ([FAQ](https://www.shrm.org/credentials/certification/certification-faqs)). |
| membership_number | string | 8 digits, e.g. `00427891` | SHRM membership number used to confirm member pricing. |
| member_type | string | `PROFESSIONAL_MEMBER` | SHRM membership type. |
| member_since | string (ISO date) | 2019-11-12 | Membership start. |
| membership_status | string | `ACTIVE` | Only ACTIVE at time of application earns the member rate ([FAQ](https://www.shrm.org/credentials/certification/certification-faqs)). |
| membership_expires_at | string | 2026-12-31 | Membership renewal date. |
| first_name / last_name | string | required | Name **exactly as it appears on the ID**; also printed on the application and ATT. |
| date_of_birth | string | required | Identity check. |
| certification_email | string | required | Where SHRM certification correspondence is sent; may differ from membership e-mail ([FAQ](https://www.shrm.org/credentials/certification/certification-faqs)). |
| phone_day | string | required | Daytime phone. |
| mailing_address | dict | required | Certification-record address (street, city, state, zip, country). |

Lifecycle: pre-existing, immutable. Read via `get_dashboard`; snapshot-copied into every application by the DRAFT seed.

### 3.2 `exam_application`
The central case. Reproduces the store application the candidate "complete[s] ... with your eligibility, job, and demographic information" ([How do I apply](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam)) plus the saved-draft and review state.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| application_id | string | e.g. `APP-2026-0441` | Application/order key. |
| exam_level | string | `SHRM-CP` | Exam selected by "Add To Cart" under the desired Exam Level ([How do I apply](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam)). |
| testing_window | dict | code `W1-2026` | `{code, name, testing_start, testing_end, application_period: EARLY_BIRD, application_deadline}`. Chosen testing date must coincide with the application window ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)). |
| applicant_snapshot | dict | seeded from profile | Name as ID, DOB, certification email, phone, mailing address as filed. |
| eligibility | dict | seeded | `{highest_degree: "Bachelor's degree", years_of_hr_experience: 4, student_applicant: false}` — the "eligibility" section of the form. |
| education | list of education_entry | seeded with IUP | Education history in the form (see 3.3). |
| work_history | list of work_experience_entry | seeded with Stonycreek | Job information in the form (see 3.4). |
| demographics | dict | optional | Optional research demographics collected on the form; not required to submit. |
| documents | list of document | see 3.5 | Uploaded attachments. |
| invoice_id | string | e.g. `INV-2026-0441` | Linked $350 early-bird invoice. |
| status | string | `DRAFT` | `DRAFT, SUBMITTED, UNDER_REVIEW, AUDIT, APPROVED, DENIED`. |
| submitted_at | string (ISO datetime) | null | Submission instant; must be ≤ application_deadline. |
| audit_notified_at | string | null | When the audit e-mail/portal message was posted. |
| audit_due_at | string | null | 10 business days after audit_notified_at ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)). |
| decision_at | string | null | Time of the ladder's most recent decision. |
| eligibility_id | string | null | "Eligibility ID ... listed at the top of the ATT letter" ([2026 SHRM Certification Handbook](https://www.shrm.org/content/dam/en/shrm/credentials/shrm-certification/2026_shrm_certification-handbook.pdf)). |
| attestation | dict | null until submit | `{code_of_ethics_accepted, policies_agreed}` affirmation signed at submission ([How to Register walkthrough](https://prepsaret.com/shrm/how-to-register-for-shrm) — affirmation of SHRM Code of Ethics and certification policies). |
| denial_reasons | list | null | Reasons if DENIED (e.g. `AUDIT_NONCOMPLIANCE`). |

Lifecycle: seeded as an existing DRAFT (saved during the early bird period); progresses through `SUBMITTED → UNDER_REVIEW → AUDIT → APPROVED` (or `DENIED`) via `submit_application`, `track_review_status`, and `respond_to_message`.

### 3.3 `education_entry` (embedded list on `exam_application.education`)
Degree history Ralph claims. The form's eligibility/job data is what SHRM verifies with "supporting documentation to verify their years of HR experience and degree obtained (if applicable)" ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)).

| Field | Type | Description |
|---|---|---|
| institution_name | string | `Indiana University of Pennsylvania` (real BS-HRM program, Eberly College of Business, [iup.edu](https://www.iup.edu/academics/find-your-degree/programs/mgmt/ug/human-resource-management-bs.html)). |
| institution_location | string | `Indiana, PA, USA` |
| degree_type | string | `Bachelor of Science` |
| major | string | `Human Resource Management` |
| graduation_date | string (ISO date) | `2018-05-12` |
| official_transcript_available | boolean | True; transcript is the audit evidence for the degree. |

### 3.4 `work_experience_entry` (embedded list on `exam_application.work_history`)
Job information Ralph claims. Audit documentation must "verify years of experience and the specific HR role(s) included on your application" and "must verify 1,000 hours in a calendar year in an HR role" ([support.shrm.org audit article](https://support.shrm.org/s/article/What-do-I-need-to-provide-if-my-exam-application-is-selected-for-audit)).

| Field | Type | Description |
|---|---|---|
| employer_name | string | `Stonycreek Manufacturing Co.` |
| job_title | string | `HR Generalist` |
| employment_from | string (ISO date) | `2021-06-14` |
| employment_to | string (ISO date) | null (current) |
| employment_type | string | `FULL_TIME` |
| hr_duties_percentage | integer | `90` — share of duties that are HR/HR-related. |
| duties_description | string | HR responsibilities narrative (staffing, benefits, employee relations, HRIS, compliance) aligned to SHRM functional areas. |
| hours_per_calendar_year | integer | derived `≈2080` (full time); supports the ≥1,000 hr/yr audit standard. |

### 3.5 `document`
Uploaded audit/supporting files stored on the certification record. SHRM's audit article lists accepted experience evidence and states "Upload the supporting documentation to the Certification Portal" ([support.shrm.org audit article](https://support.shrm.org/s/article/What-do-I-need-to-provide-if-my-exam-application-is-selected-for-audit)).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| document_id | string | e.g. `DOC-3301` | Document key. |
| doc_type | string | enum | `OFFICIAL_TRANSCRIPT`, `EMPLOYER_VERIFICATION_LETTER`, `RESUME`. |
| file_name | string | required | e.g. `iup_official_transcript.pdf`. |
| uploaded_at | string (ISO datetime) | required | Upload time. |
| status | string | `UPLOADED` | `UPLOADED` then `SUBMITTED` once included in the application/audit response. |
| review_status | string | `PENDING` | Ladder outcome after the audit response: `PENDING, ACCEPTED, REJECTED` with `review_note`. |

### 3.6 `fee_invoice`
The exam invoice. Authoritative pricing: **SHRM-CP & SHRM-SCP Early Bird — Member $350**, and "Early Bird exam rates include a $50 nonrefundable application fee"; the 2026 handbook states "All exam rates include a nonrefundable, nontransferable $50 application fee" ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees), [2026 Handbook](https://www.shrm.org/content/dam/en/shrm/credentials/shrm-certification/2026_shrm_certification-handbook.pdf)); so $350 = $300 exam + $50 application fee. Individuals must pay by credit card "at the time of application" via the SHRM Store ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)).

| Field | Type | Description |
|---|---|---|
| invoice_id | string | e.g. `INV-2026-0441` |
| application_id | string | Owning application. |
| line_items | list | `EXAM_FEE_SHRMCP_EARLY_BIRD_MEMBER $300.00`; `APPLICATION_FEE $50.00` (included in exam rate). |
| amount_due | float | `350.00` |
| status | string | `UNPAID` / `PAID` |
| paid_at | string (ISO datetime) | Payment time. |
| receipt_number | string | Receipt issued when payment submitted (payment receipt e-mailed, [FAQ](https://www.shrm.org/credentials/certification/certification-faqs)). |

### 3.7 `portal_message`
Rendering of the e-mail correspondence from SHRM credentialing (sender `shrmcertification@shrm.org` / `certification@shrm.org`, phone 800.283.SHRM option 3, [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)) inside the portal, the same pattern the DLSE environment uses for ECU letters. All fees are nonrefundable ([FAQ](https://www.shrm.org/credentials/certification/certification-faqs)).

| Field | Type | Description |
|---|---|---|
| message_id | string | e.g. `MSG-5011` |
| from_name / from_address | string | `SHRM Certification` / `shrmcertification@shrm.org` |
| message_type | string | `APPLICATION_ACKNOWLEDGED`, `STATUS_UPDATE`, `AUDIT_NOTIFICATION`, `ATT_LETTER`, `APPLICATION_DENIED` |
| subject | string | Header, e.g. "Your Application Has Been Selected for Audit". |
| body | string | Letter text modeled on SHRM's published audit/ATT language. |
| posted_at | string (ISO datetime) | When the message arrived. |
| read | boolean | False until opened by `get_message`. |
| requires_response | boolean | True for `AUDIT_NOTIFICATION`. |
| status | string | `OPEN`, `RESPONDED`, or `CLOSED`. |
| related_application_id | string | Application the message concerns. |

---

## 4. Tools

Excluded as redundant/peripheral (real SHRM operations outside this phase): name-change request (legal-doc name change workflow, [FAQ](https://www.shrm.org/credentials/certification/certification-faqs)), exam-level change (CP↔SCP, fee difference), testing-window transfer/refund ($150 transfer fee), accommodations request form, Prometric scheduling itself, receipt lookups, and membership account tools.

### 4.1 `get_dashboard`
- **Use case**: View the member footprint, active application summary, invoice state, and unread message count (portal home page).
- **Parameters**: none.
- **Behavior**: No mutation. Returns profile, active application rollup (id, exam_level, testing_window, status, invoice amount_due/status), and `unread_messages`.
- **Errors**: none (single-candidate). 

### 4.2 `get_exam_application`
- **Use case**: Read the full saved application — eligibility, education, work history, demographics, documents, invoice, status, audit clock, eligibility_id.
- **Parameters**: `application_id` (string, default = active application).
- **Behavior**: Returns the application object. Unknown id → `APPLICATION_NOT_FOUND`.
- **Errors**: `APPLICATION_NOT_FOUND`.

### 4.3 `update_application_details`
- **Use case**: Finalize/correct the DRAFT's eligibility, job, demographic, education, and work-history content before submission.
- **Parameters**: `application_id` (default active); `certification_email`, `phone_day`, `mailing_address`, `eligibility` (dict), `education` (list of education_entry), `work_history` (list of work_experience_entry), `demographics` (optional dict).
- **Behavior**: Edits only a `DRAFT`. Applied fields replace the section. Returns the updated application. Refusals: `APPLICATION_LOCKED` (not DRAFT), `INVALID_EDUCATION` (institution/degree missing), `INVALID_WORK_HISTORY` (employer/title/dates missing or dates invalid), `ELIGIBILITY_MISMATCH` (eligibility claims inconsistent with the education/work lists).
- **Errors**: as above; no partial writes.

### 4.4 `upload_document`
- **Use case**: Attach proof before submission or in response to the audit.
- **Parameters**: `application_id` (default active), `doc_type` (enum), `file_name` (string).
- **Behavior**: Stores the document `UPLOADED`. Allowed while DRAFT (pre-submission) and AUDIT (audit response). Refusals: `INVALID_DOC_TYPE`, `APPLICATION_LOCKED` (SUBMITTED/UNDER_REVIEW/APPROVED/DENIED — the portal only accepts audit uploads while an audit is open).
- **Errors**: as above.

### 4.5 `remove_document`
- **Use case**: Drop an attachment that has not yet been submitted.
- **Parameters**: `document_id`.
- **Behavior**: Deletes a document with status `UPLOADED`. Refusals: `DOCUMENT_NOT_FOUND`, `DOCUMENT_SUBMITTED`.
- **Errors**: as above.

### 4.6 `pay_invoice`
- **Use case**: Pay the $350 early-bird member invoice ("a credit card payment is required at the time of application", [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)).
- **Parameters**: `invoice_id`, `card_last4` (string, simulated), `card_expiry` (string, MM/YY, simulated).
- **Behavior**: Validates membership is ACTIVE (member pricing rule, [FAQ](https://www.shrm.org/credentials/certification/certification-faqs)); marks `PAID` with `paid_at`, `receipt_number`; simulated decline changes nothing. Refusals: `INVOICE_NOT_FOUND`, `INVOICE_ALREADY_PAID`, `PAYMENT_DECLINED`, `MEMBER_PRICE_INELIGIBLE` (non-ACTIVE membership ⇒ nonmember $450, not modeled further).
- **Errors**: as above.

### 4.7 `submit_application`
- **Use case**: Submit the complete application + payment to SHRM for review.
- **Parameters**: `application_id`, `code_of_ethics_accepted` (boolean, required true).
- **Behavior**: Requires DRAFT, invoice `PAID`, snapshot complete, eligibility/work/education populated, name fields present, and the affirmation accepted. On success: status `SUBMITTED`, `submitted_at`, documents → `SUBMITTED`, posts `APPLICATION_ACKNOWLEDGED` (order/payment receipt). Refusals: `FEES_UNPAID`, `APPLICATION_NOT_DRAFT`, `APPLICATION_INCOMPLETE`, `APPLICATION_WINDOW_CLOSED` (after `application_deadline` at 11:59 PM ET, [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)), `CODE_OF_ETHICS_REQUIRED`.
- **Errors**: as above.

### 4.8 `list_messages`
- **Use case**: Find the ladder's correspondence, especially `AUDIT_NOTIFICATION` requiring a response.
- **Parameters**: `message_type` (optional filter), `unread_only` (boolean, default false).
- **Behavior**: Returns message summaries (id, type, subject, posted_at, requires_response, read). No mutation.

### 4.9 `get_message`
- **Use case**: Open a message in full (marks read) — e.g., read the audit letter to learn exactly which documents to upload.
- **Parameters**: `message_id`.
- **Behavior**: Marks the message `read = true`. Returns full body. Refusals: `MESSAGE_NOT_FOUND`.

### 4.10 `respond_to_message`
- **Use case**: Answer the audit notification with uploaded supporting documents (audit is resolved on the Certification Portal, [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)).
- **Parameters**: `message_id` (the OPEN `AUDIT_NOTIFICATION`), `document_ids` (list), `response_note` (optional).
- **Behavior**: Validates the documents substantiate the claims: `OFFICIAL_TRANSCRIPT` must show the degree and graduation date (unofficial copies/screenshots rejected — modeled on SHRM audit practice, [SHRM Cert Guide walkthrough](https://shrmcertguide.com/articles/how-to-apply-shrm-exam)); `EMPLOYER_VERIFICATION_LETTER` must be on company letterhead from a supervisor/HR/business owner verifying dates, HR role, and ≥1,000 hr/yr in an HR role ([support.shrm.org audit article](https://support.shrm.org/s/article/What-do-I-need-to-provide-if-my-exam-application-is-selected-for-audit)); `RESUME` must list years of experience and HR responsibilities ([FAQ](https://www.shrm.org/credentials/certification/certification-faqs)). On valid documents: message → `RESPONDED`, documents → `SUBMITTED`, application → `UNDER_REVIEW` and a `STATUS_UPDATE` posts. If a required document is missing or invalid, the response is still accepted (message RESPONDED) but the application remains in `AUDIT`, the invalid document is marked `REJECTED` with a `review_note`, and a new `STATUS_UPDATE` explains what is still missing. Refusals: `MESSAGE_NOT_RESPONDABLE`, `NO_DOCUMENTS`, `AUDIT_DEADLINE_PASSED` (after `audit_due_at` ⇒ DENIED path).
- **Errors**: as above.

### 4.11 `track_review_status`
- **Use case**: Advance the simulated SHRM review clock and surface the ladder's decisions (application status, latest message, remaining audit days).
- **Parameters**: `application_id` (default active).
- **Behavior**: Deterministic ladder script that mirrors the official cadence: "Upon verification and/or successfully completing an audit, you will receive an ATT letter via e-mail within 10 business days" ([How do I apply](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam)). When the review interval elapses while `SUBMITTED`, the application is selected for the random audit: status → `AUDIT`, posts `AUDIT_NOTIFICATION`, sets `audit_due_at` = +10 business days. When invoked after a successful `respond_to_message` under review, it issues the ATT: status → `APPROVED`, sets `eligibility_id`, `decision_at`, posts the `ATT_LETTER` (with eligibility window = testing window). If the audit deadline passed with no (or an invalid) response, the application is `DENIED` (`AUDIT_NONCOMPLIANCE`), all fees are forfeited, and an `APPLICATION_DENIED` message posts ("denial of the application and/or revocation of the authorization to test" and forfeiture of all fees, [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)). No-op before submission (`APPLICATION_NOT_SUBMITTED`).
- **Errors**: `APPLICATION_NOT_FOUND`, `APPLICATION_NOT_SUBMITTED`.

### 4.12 `list_testing_windows`
- **Use case**: Reference tool that grounds the product choice and early-bird price: 2026 testing windows, their early-bird/standard application periods, deadlines (11:59 PM ET), and fee schedule.
- **Parameters**: `year` (default 2026).
- **Behavior**: Returns the two official 2026 windows with periods and the member/nonmember early-bird/standard fee table ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)). No mutation.

---

## 5. State & Rules

**Application status machine**
`DRAFT` → `SUBMITTED` (only if invoice PAID, application complete, affirmation accepted) → `UNDER_REVIEW` (eligibility verification) → `AUDIT` (random audit selected; the ladder posts `AUDIT_NOTIFICATION`) → `APPROVED` (ATT issued) | terminal `DENIED`.

**Cross-entity rules**
- **Member pricing**: The $350 early-bird member rate applies only if Ralph is an ACTIVE SHRM Member® **at the time of application** ([FAQ](https://www.shrm.org/credentials/certification/certification-faqs)). The invoice is priced when the draft was saved (early bird), but `pay_invoice` re-checks membership status.
- **Name-as-on-ID**: Profile/application name must match the unexpired government-issued ID in Latin characters; it is copied into the applicant snapshot and immutable once submitted ([How do I apply](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam), [Certification Application Form](https://www.shrm.org/shop/certification/certification-application-form)).
- **Window coupling**: "When applying for the exam, you must apply during the application period that coincides with your testing window" ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)); submission after the early-bird deadline at 11:59 PM ET is refused (`APPLICATION_WINDOW_CLOSED`).
- **Document lifecycle**: `UPLOADED` → `SUBMITTED` on submission or audit response; once `SUBMITTED` they cannot be removed; audit responses are accepted only while the application is in `AUDIT`.
- **Locking**: After `SUBMITTED`, `update_application_details` is refused; the only mutation channel is audit document upload + `respond_to_message`.

**Temporal rules**
- Audit response clock: **10 business days** from the audit notification ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)); elapsed clock ⇒ `AUDIT_NONCOMPLIANCE` denial and fee forfeiture, and the reapplication will itself be subject to audit ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)).
- ATT issuance: within **10 business days** after verification/audit success ([How do I apply](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam)); the ATT letter is also accessible in the portal under the submitted application ([FAQ](https://www.shrm.org/credentials/certification/certification-faqs)).
- Eligibility window for testing = the chosen testing window (May 1 – Jul 15, 2026); scheduling at Prometric is out of scope.
- Fees are nonrefundable; the $50 application fee is nonrefundable/nontransferable ([FAQ](https://www.shrm.org/credentials/certification/certification-faqs), [2026 Handbook](https://www.shrm.org/content/dam/en/shrm/credentials/shrm-certification/2026_shrm_certification-handbook.pdf)).

**Environment seed (single candidate, no login tool, mirroring the DLSE design)**
- `member_profile` for Ralph Sorrentino (ACTIVE Professional Member, membership_number `00427891`).
- `exam_application` **APP-2026-0441**, `DRAFT`, testing window W1-2026 early bird, education = IUP BS-HRM (grad 2018-05-12), work_history = Stonycreek Manufacturing HR Generalist (2021-06-14 → present), demographics optional, `fee_invoice` INV-2026-0441 UNPAID $350.00, empty messages.
- Portal "now" = **2026-04-07 ET**, i.e. inside the First Test Window 2026 early-bird period (Jan 5 – Apr 30, 2026) ([Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees)); the expected path ends with an ATT letter valid through 2026-07-15.

---

## 6. Reference Data

**A. SHRM-CP/SCP fee schedule (2026)** — from [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees) and [2026 Handbook](https://www.shrm.org/content/dam/en/shrm/credentials/shrm-certification/2026_shrm_certification-handbook.pdf). Rows: `SHRM-CP & SHRM-SCP · Member · Early Bird $350`, `Member · Standard $399`, `Nonmember · Early Bird $450`, `Nonmember · Standard $499`, `Military · Member Early Bird $320`, `Military · Member Standard $369`, `Military · Nonmember Early Bird $420`, `Military · Nonmember Standard $469`, `Student · Member Early Bird $150`, `Student · Member Standard $199`, `Student · Nonmember Early Bird $250`, `Student · Nonmember Standard $299`. (12 rows; environment only exercises Member Early Bird $350.)

**B. 2026 testing/application calendar** — from [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees). Entries: W1-2026 testing 2026-05-01→2026-07-15, early bird 2026-01-05→2026-04-30, standard 2026-05-01→2026-05-29; W2-2026 testing 2026-12-01→2027-02-15, early bird 2026-06-03→2026-08-31, standard 2026-09-01→2026-12-24; all deadlines 11:59 PM ET.

**C. Accepted audit documentation** — from [support.shrm.org audit article](https://support.shrm.org/s/article/What-do-I-need-to-provide-if-my-exam-application-is-selected-for-audit), [FAQ](https://www.shrm.org/credentials/certification/certification-faqs), and [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees) ("verify ... years of HR experience and degree obtained"). Rows (doc_type → what it must establish): `OFFICIAL_TRANSCRIPT` → degree and graduation date, official (school-issued); `EMPLOYER_VERIFICATION_LETTER` → letter on company letterhead from supervisor/HR/business owner, dates, HR role, ≥1,000 hr/yr in HR role; `RESUME` → years of experience + responsibilities in HR role(s). SHRM does not contact employers or institutions on the candidate's behalf.

**D. HR knowledge domains / 14 functional areas (SHRM BASK)** — from [SHRM BASK](https://www.shrm.org/credentials/certification/exam-preparation/bask): People domain (Talent Acquisition; Employee Engagement & Retention; Learning & Development; Total Rewards), Organization domain (Structure of the HR Function; Organizational Effectiveness & Development; Workforce Management; Employee & Labor Relations; Technology & Data), Workplace domain (HR in the Global Context; Corporate Social Responsibility; U.S. Employment Law & Regulations; Diversity & Inclusion; Risk Management). Reference vocabulary for the `duties_description` field.

---

## 7. Response Examples

Verbatim-shaped output contracts (modeled on the authenticated portal responses above; all timestamps ET).

**`get_dashboard` success**
```json
{
  "member_profile": {
    "profile_id": "PROF-4021",
    "first_name": "Ralph",
    "last_name": "Sorrentino",
    "my_shrm_email": "ralph.sorrentino@example.com",
    "membership_number": "00427891",
    "member_type": "PROFESSIONAL_MEMBER",
    "membership_status": "ACTIVE",
    "membership_expires_at": "2026-12-31"
  },
  "application_summary": {
    "application_id": "APP-2026-0441",
    "exam_level": "SHRM-CP",
    "testing_window": {
      "code": "W1-2026",
      "name": "First Test Window 2026 (May 1 - July 15)",
      "application_period": "EARLY_BIRD",
      "application_deadline": "2026-04-30T23:59:00-04:00"
    },
    "status": "DRAFT",
    "invoice": {"amount_due": 350.0, "status": "UNPAID"}
  },
  "unread_messages": 0
}
```

**`get_exam_application` success (DRAFT, seeded)**
```json
{
  "application": {
    "application_id": "APP-2026-0441",
    "exam_level": "SHRM-CP",
    "status": "DRAFT",
    "applicant_snapshot": {
      "name_as_id": {"first_name": "Ralph", "middle_initial": null, "last_name": "Sorrentino"},
      "date_of_birth": "1995-08-23",
      "certification_email": "ralph.sorrentino@example.com",
      "phone_day": "555-0142",
      "mailing_address": {"street": "240 River Road", "city": "Johnstown", "state": "PA", "zip": "15904", "country": "United States"}
    },
    "eligibility": {"highest_degree": "Bachelor's degree", "years_of_hr_experience": 4, "student_applicant": false},
    "education": [
      {
        "institution_name": "Indiana University of Pennsylvania",
        "institution_location": "Indiana, PA, USA",
        "degree_type": "Bachelor of Science",
        "major": "Human Resource Management",
        "graduation_date": "2018-05-12",
        "official_transcript_available": true
      }
    ],
    "work_history": [
      {
        "employer_name": "Stonycreek Manufacturing Co.",
        "job_title": "HR Generalist",
        "employment_from": "2021-06-14",
        "employment_to": null,
        "employment_type": "FULL_TIME",
        "hr_duties_percentage": 90,
        "duties_description": "Recruiting and onboarding; benefits administration; employee relations; HRIS administration; compliance support across U.S. employment law areas.",
        "hours_per_calendar_year": 2080
      }
    ],
    "documents": [],
    "invoice": {"invoice_id": "INV-2026-0441", "line_items": [
        {"code": "EXAM_FEE_SHRMCP_EARLY_BIRD_MEMBER", "amount": 300.0},
        {"code": "APPLICATION_FEE", "amount": 50.0}
      ], "amount_due": 350.0, "status": "UNPAID"},
    "eligibility_id": null,
    "submitted_at": null,
    "audit_due_at": null
  }
}
```

**`pay_invoice` success** (fee/application-fee composition per [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees), [2026 Handbook](https://www.shrm.org/content/dam/en/shrm/credentials/shrm-certification/2026_shrm_certification-handbook.pdf))
```json
{
  "invoice": {
    "invoice_id": "INV-2026-0441",
    "application_id": "APP-2026-0441",
    "amount_due": 350.0,
    "status": "PAID",
    "paid_at": "2026-04-09T11:22:00-04:00",
    "receipt_number": "RCPT-2026-88423"
  }
}
```

**`submit_application` success** (posts the acknowledgement; the store application is complete only with payment, [How do I apply](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam))
```json
{
  "application": {
    "application_id": "APP-2026-0441",
    "status": "SUBMITTED",
    "submitted_at": "2026-04-09T11:35:00-04:00",
    "attestation": {"code_of_ethics_accepted": true, "policies_agreed": true},
    "invoice": {"status": "PAID"}
  },
  "message": {
    "message_id": "MSG-4988",
    "message_type": "APPLICATION_ACKNOWLEDGED",
    "subject": "SHRM Certification Application Received",
    "posted_at": "2026-04-09T11:35:00-04:00",
    "requires_response": false,
    "read": false
  }
}
```

**`track_review_status` success → audit selected** (audit language modeled on [Exam Options and Fees](https://www.shrm.org/credentials/certification/exam-options-fees))
```json
{
  "application_id": "APP-2026-0441",
  "status": "AUDIT",
  "audit_due_at": "2026-04-23",
  "latest_message": {
    "message_id": "MSG-5011",
    "message_type": "AUDIT_NOTIFICATION",
    "subject": "Your SHRM-CP Exam Application Has Been Selected for Audit",
    "posted_at": "2026-04-10T09:00:00-04:00",
    "requires_response": true,
    "body": "SHRM randomly audits a percentage of applications during each testing window. Your application (APP-2026-0441) has been selected for audit. You must respond within 10 business days and provide supporting documentation to verify your years of HR experience and the degree obtained on your application. SHRM does not contact employers or educational institutions on your behalf. Upload the requested documentation to the Certification Portal. Failure to comply with the audit, or falsification or misrepresentation of requested information, will result in denial of the application and forfeiture of all fees."
  }
}
```

**`respond_to_message` success → under review after valid documents**
```json
{
  "message": {"message_id": "MSG-5011", "status": "RESPONDED"},
  "documents": [
    {"document_id": "DOC-3301", "doc_type": "OFFICIAL_TRANSCRIPT", "review_status": "ACCEPTED"},
    {"document_id": "DOC-3302", "doc_type": "EMPLOYER_VERIFICATION_LETTER", "review_status": "ACCEPTED"},
    {"document_id": "DOC-3303", "doc_type": "RESUME", "review_status": "ACCEPTED"}
  ],
  "application": {"application_id": "APP-2026-0441", "status": "UNDER_REVIEW"},
  "new_message": {
    "message_id": "MSG-5044",
    "message_type": "STATUS_UPDATE",
    "subject": "Audit Documentation Received and Under Review"
  }
}
```

**`track_review_status` success → APPROVED / ATT letter** (Eligibility ID per [FAQ](https://www.shrm.org/credentials/certification/certification-faqs) and [2026 Handbook](https://www.shrm.org/content/dam/en/shrm/credentials/shrm-certification/2026_shrm_certification-handbook.pdf); ATT within 10 business days per [How do I apply](https://support.shrm.org/s/article/How-do-I-apply-for-the-SHRM-Certification-exam))
```json
{
  "application_id": "APP-2026-0441",
  "status": "APPROVED",
  "eligibility_id": "SHRM-2026-0441-77",
  "decision_at": "2026-04-21T10:00:00-04:00",
  "eligibility_window": {"testing_start": "2026-05-01", "testing_end": "2026-07-15"},
  "latest_message": {
    "message_id": "MSG-5090",
    "message_type": "ATT_LETTER",
    "subject": "Authorization to Test - SHRM-CP",
    "posted_at": "2026-04-21T10:00:00-04:00",
    "requires_response": false,
    "body": "Your SHRM-CP certification application has been approved. You are authorized to test during the May 1 - July 15, 2026 testing window. Your Eligibility ID is SHRM-2026-0441-77 and is listed at the top of this letter. You will need your Eligibility ID when you contact Prometric to schedule your exam appointment at prometric.com/shrm or 888.736.0134. The first and last name on the government-issued ID you present on test day must match the name on this application."
  }
}
```