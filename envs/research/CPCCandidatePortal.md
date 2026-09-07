# CPC Certified Professional Cleaner — Candidate Credentialing Portal

## 1. Direction
Build the candidate-side portal of the **CPC (Certified Professional Cleaner)** credentialing program — an IJCSA-issued cleaning-industry credential — where Abegail Okafor finalizes her saved draft application, pays, submits for the **Spring 2026 cohort (application window opens February 3, 2026, closes February 27, 2026)**, and clears the credentialing office's **document-review hold** by uploading the requested supporting documents (including a legible OSHA 10-Hour General Industry card) before her eligibility is approved. This fills the catalogue gap: credentialing-office review of an **hourly service-industry worker's credential** whose eligibility rests on **claimed safety-training hours** and **clean supporting documents**, gated by a **fixed application cohort** — distinct from the SHRM white-collar audit model and the DLSE skilled-trades OJT model already covered.

## 2. Overview
The **Certified Professional Cleaner (CPC)** is a widely referenced frontline cleaning credential issued by the **International Janitorial Cleaning Services Association (IJCSA)**; hiring-industry guides describe it as validating "cleaning techniques, equipment usage, and safety standards" for commercial/residential cleaning personnel ([ZipRecruiter janitorial hiring guide](https://www.ziprecruiter.com/hiring/how-to-hire/janitorial); [American Profession Guide](https://americanprofessionguide.com/industry-certifications-for-janitors/)). IJCSA credentialing courses are delivered online through a member application/registration flow, are "included with membership," and require passing an online exam; IJCSA issues members an ID and offers a personalized certificate for a fee ([IJCSA certification courses](https://www.ijcsa.org/cleaning-certifications); [IJCSA Membership FAQ](https://www.ijcsa.org/Membership-FAQ)). The IJCSA custodian/janitorial curriculum grounds the credential's content areas — general office cleaning, restroom cleaning, floor care, hard-surface cleaning, chemical hazards/MSDS, OSHA bloodborne-pathogen training, and customer service ([IJCSA Janitorial Custodial Certification](https://www.ijcsa.org/IJCSA-Janitorial-Custodial-Certification)).

This environment reproduces the **candidate side** of that credentialing program's portal, fronted by an **IJCSA Credentialing Office** that reviews applications cohort by cohort. Core resources and their relations:

- **applicant_profile** — Abegail's fixed identity used for every application and for matching her name to her OSHA-10 card and photo ID.
- **cpc_cohort** — the Spring 2026 credentialing cohort that owns the application window (Feb 3–27, 2026) and the credential-validity term.
- **cpc_application** — the central case: applicant snapshot, **employment_history** (cleaning jobs), **safety_training_claims** (claimed hours incl. the OSHA 10 card), supporting **documents**, an embedded **fee_invoice**, and the review ladder `DRAFT → SUBMITTED → UNDER_REVIEW → HOLD → … → ELIGIBLE/DENIED`.
- **employment_entry** and **safety_training_claim** — evidence rows the office verifies against uploaded documents.
- **document** — uploads (OSHA 10 card, employer verification letter, training certificates, photo ID) with per-document review outcomes.
- **fee_invoice** — must be PAID before submission; receipted on payment.
- **portal_message** — every ladder event (emailed checklist, acknowledgement, hold/request, status update, eligibility notice, denial) arrives as an IJCSA Credentialing Office message in the portal inbox.

The pivotal scenario: the office's document review finds Abegail's OSHA 10 card image **illegible** and her employer letter **insufficient**, places the application on **HOLD**, and requests corrected uploads; she uploads a legible card and a letterhead verification letter, responds, and the office approves eligibility in March 2026.

## 3. Entities
All entity fields below are required by the selected core use cases. Sources: IJCSA credential/membership model ([cleaning-certifications](https://www.ijcsa.org/cleaning-certifications), [Membership FAQ](https://www.ijcsa.org/Membership-FAQ), [JC course page](https://www.ijcsa.org/IJCSA-Janitorial-Custodial-Certification), [Certification-Courses-Sign-Up](https://www.ijcsa.org/Certification-Courses-Sign-Up)); OSHA 10-Hour General Industry card ([OSHA Outreach Training Program — General Industry](https://www.osha.gov/training/outreach/general-industry)).

### applicant_profile
Fixed portal identity; source of the immutable `applicant_snapshot` copied into the application. Read through `get_dashboard`; never mutated by tools.
- `applicant_id` string — Portal key, fixed `PROF-6602`.
- `first_name` string — `Abegail`, exactly as on the photo ID and OSHA-10 card.
- `last_name` string — `Okafor`.
- `date_of_birth` string — ISO date; identity-match field, `1995-02-11`.
- `email` string — Certification email, `abegail.okafor@example.com`.
- `phone_day` string — `555-0137`.
- `mailing_address` dict — `{street, city, state, zip, country}`; `1180 Spring St NW Apt 4B, Atlanta, GA 30309, United States` (IJCSA HQ region, Atlanta GA per IJCSA footer on all pages above).

### cpc_cohort
Reference/calendar record of a credentialing cohort. Returned by `list_cohorts`; consumed by application creation, submission gating, and credential expiry.
- `cohort_id` string — `SPRING-2026`.
- `name` string — `Spring 2026 Certified Professional Cleaner (CPC) Cohort`.
- `application_open` string — `2026-02-03T09:00:00-05:00`.
- `application_close` string — `2026-02-27T23:59:59-05:00`.
- `decision_target` string — Program-office review target, `2026-03-31`.
- `credential_valid_years` integer — IJCSA-style renewable validity; 3 years (mirrors IJCSA Residential Cleaning Specialist "valid for three years" published on the [certification catalog](https://www.ijcsa.org/cleaning-certifications)).

### cpc_application
The central case object carrying the cohort, snapshot, evidence claims, documents, invoice, and ladder state.
- `application_id` string — `APP-2026-0218`.
- `credential` string — `CPC` (Certified Professional Cleaner).
- `cohort_id` string — `SPRING-2026`.
- `applicant_snapshot` dict — `{name_as_id:{first_name,last_name}, date_of_birth, email, phone_day, mailing_address}` copied from `applicant_profile`.
- `employment_history` list — `employment_entry` objects; replaced atomically by `update_application_details` while DRAFT.
- `safety_training_claims` list — `safety_training_claim` objects; replaced atomically by `update_application_details` while DRAFT.
- `claimed_safety_training_hours` float — Derived sum of `safety_training_claims[].hours`; must be ≥ 10 and include an OSHA-10 claim to submit.
- `documents` list — `document` objects attached.
- `invoice` dict — Embedded `fee_invoice` view.
- `status` string — `DRAFT`, `SUBMITTED`, `UNDER_REVIEW`, `HOLD`, `ELIGIBLE`, or `DENIED`.
- `hold_reasons` list — Deficiency codes while HOLD: `UNREADABLE_OSHA10_CARD`, `EMPLOYMENT_VERIFICATION_INSUFFICIENT`; null otherwise.
- `submitted_at` string — ISO instant set by `submit_application`.
- `document_review_started_at` string — ISO instant when the office first moved the case UNDER_REVIEW.
- `hold_placed_at` string — ISO instant of the most recent HOLD.
- `response_due_at` string — ISO date (10 business days after hold) before which the hold must be answered.
- `decision_at` string — ISO instant of the most recent ELIGIBLE or DENIED decision.
- `certificate_number` string — Issued at ELIGIBLE, e.g. `CPC-2026-0218-77` (modeled on IJCSA "Member ID" identification numbers issued to members per [Membership FAQ](https://www.ijcsa.org/Membership-FAQ)).
- `credential_expires_at` string — `decision_at` + 3 years.
- `attestation` dict — `{employment_history_truthful, training_claims_truthful, program_policies_agreed}`; null until submission.

### employment_entry
Cleaning-work history evidence embedded in `cpc_application.employment_history`.
- `employer_name` string — e.g. `CleanSlate Commercial Cleaning, LLC`.
- `employer_location` string — e.g. `Atlanta, GA`.
- `job_title` string — e.g. `Janitorial Crew Member`.
- `employment_from` string — ISO date.
- `employment_to` string — ISO date; null = current.
- `employment_type` string — `FULL_TIME` or `PART_TIME`.
- `hours_per_week` integer — e.g. 40.
- `duties_summary` string — Narrative of cleaning duties (grounds the office's letter requirement; content reflects IJCSA custodial scope: office cleaning, restroom, floor care, etc. per [JC course page](https://www.ijcsa.org/IJCSA-Janitorial-Custodial-Certification)).
- `supervisor_name` string — Contact the office expects on the verification letter.

### safety_training_claim
Claimed safety training with documented hours. Each `training_type` must be a row of the `training_type_catalog` reference table (grounded in OSHA 10 outreach topics and IJCSA safety curricula).
- `training_type` string — e.g. `OSHA_10_GENERAL_INDUSTRY`, `BLOODBORNE_PATHOGENS`, `HAZARD_COMMUNICATION_GHS_SDS`, `CHEMICAL_HANDLING_SAFETY`.
- `training_title` string — e.g. `OSHA 10-Hour General Industry Outreach Training`.
- `provider_name` string — Training provider.
- `completion_date` string — ISO date.
- `hours` float — Claimed hours; for `OSHA_10_GENERAL_INDUSTRY` this must equal 10.
- `credential_number` string — Card/certificate number; **required for `OSHA_10_GENERAL_INDUSTRY`** (the DOL OSHA card number), optional otherwise.

### document
Supporting attachment. Lifecycle UPLOADED → SUBMITTED, with office review outcomes.
- `document_id` string — e.g. `DOC-6201`.
- `doc_type` string — `OSHA_10_CARD`, `EMPLOYMENT_VERIFICATION_LETTER`, `SAFETY_TRAINING_CERTIFICATE`, `PHOTO_ID`, or `OTHER`.
- `file_name` string — Uploaded file name (extension informs legibility: pdf/jpg/jpeg/png accepted; `heic`/`png_screenshot` patterns rejected at review).
- `uploaded_at` string — ISO instant.
- `status` string — `UPLOADED` while removable, `SUBMITTED` once committed by submission or a hold response.
- `review_status` string — `PENDING` before office review; `ACCEPTED` or `REJECTED` after a document-review pass.
- `review_note` string — Office note on a REJECTED doc; null otherwise.

### fee_invoice
Must be PAID before submission. Line items trace to IJCSA published fees: certification course membership `$88.85` ([Certification-Courses-Sign-Up](https://www.ijcsa.org/Certification-Courses-Sign-Up)) and personalized certificate `$14.95` ([Membership FAQ](https://www.ijcsa.org/Membership-FAQ)).
- `invoice_id` string — `INV-2026-0218`.
- `application_id` string — `APP-2026-0218`.
- `line_items` list — `[{"code":"CPC_CERTIFICATION_FEE","amount":88.85},{"code":"CERTIFICATE_ISSUANCE_FEE","amount":14.95}]`.
- `amount_due` float — `103.80`.
- `status` string — `UNPAID` → `PAID`.
- `paid_at` string — ISO instant set by `pay_invoice`.
- `receipt_number` string — e.g. `RCPT-2026-77104`.

### portal_message
Program-office correspondence in the portal inbox; **every ladder event arrives here**.
- `message_id` string — e.g. `MSG-8102`.
- `from_name` string — `IJCSA Credentialing Office`.
- `from_address` string — `credentialing@ijcsa.org`.
- `message_type` string — `DOCUMENT_CHECKLIST`, `APPLICATION_ACKNOWLEDGED`, `STATUS_UPDATE`, `DOCUMENT_REVIEW_REQUEST`, `ELIGIBILITY_NOTICE`, or `APPLICATION_DENIED`.
- `subject` string, `body` string — Letter text (see Response Examples).
- `posted_at` string — ISO instant.
- `read` boolean — False until `get_message` opens it.
- `requires_response` boolean — True only for an OPEN `DOCUMENT_REVIEW_REQUEST`.
- `status` string — `OPEN` / `RESPONDED` / `CLOSED`.
- `related_application_id` string — `APP-2026-0218`.

## 4. Tools
Twelve tools cover the coherent core use cases (discover → draft → pay → submit → read messages → resolve hold → reach eligibility). Excluded as redundant/peripheral relative to the source material: IJCSA membership-account CRUD, business-directory listing/profile tools, course/exam delivery tools (the credential exam itself is out of scope), certificate PDF download, "verify member" public lookups, and the credentialing office's internal admin surface ([IJCSA site map/verify-member pattern](https://www.ijcsa.org/cleaning-certifications)).

- **get_dashboard** — Portal home: applicant rollup, active application summary (cohort, status, invoice), unread-message count. No mutation.
- **get_cpc_application** — Full application read including employment, training claims with derived total hours, documents with review outcomes, invoice, hold reasons, certificate fields. No mutation.
- **list_cohorts** — Read-only cohort calendar reference (Spring/Fall windows, decision targets, fee schedule). Grounds the SPRING-2026 choice.
- **update_application_details** — While DRAFT only: replace snapshot contact fields, `employment_history`, and `safety_training_claims` atomically; validates `INVALID_EMPLOYMENT` (entry missing employer/title or bad dates) and `INVALID_TRAINING_TYPE` / `TRAINING_HOURS_MISMATCH` (type not in catalog or OSHA-10 claim ≠ 10 hours). Refuses `APPLICATION_LOCKED` otherwise.
- **list_messages** — Index of portal messages (optional `message_type`, `unread_only`).
- **get_message** — Opens a message full-text and marks it read; the DOCUMENT_CHECKLIST and DOCUMENT_REVIEW_REQUEST bodies enumerate required documents and reasons.
- **upload_document** — Adds an attachment (status UPLOADED). Allowed in DRAFT or while an OPEN document-review hold exists (`APPLICATION_LOCKED` otherwise); `INVALID_DOC_TYPE` for unknown types.
- **remove_document** — Removes an UPLOADED doc only (`DOCUMENT_SUBMITTED`/`DOCUMENT_NOT_FOUND` otherwise).
- **pay_invoice** — Simulated card payment; `INVOICE_NOT_FOUND`, `INVOICE_ALREADY_PAID`, `PAYMENT_DECLINED`; success sets PAID + receipt.
- **submit_application** — Gates DRAFT → SUBMITTED. Preconditions: cohort application window open (else `COHORT_WINDOW_CLOSED`), invoice PAID (`FEES_UNPAID`), every checklist doc type present UPLOADED (`MISSING_REQUIRED_DOCUMENT`), total claimed hours ≥ 10 with an OSHA-10 claim (`TRAINING_REQUIREMENT_NOT_MET`), and attestation accepted (`ATTESTATION_REQUIRED`). On success commits documents to SUBMITTED and posts `APPLICATION_ACKNOWLEDGED`.
- **respond_to_message** — Answers an OPEN `DOCUMENT_REVIEW_REQUEST` with `document_ids`. Validates each deficiency is cured (see State & Rules). Success clears hold → UNDER_REVIEW, marks new docs ACCEPTED, posts STATUS_UPDATE; still-deficient responses stay HOLD and the office posts a new DOCUMENT_REVIEW_REQUEST.
- **track_review_status** — Advances the office clock after submission: `SUBMITTED` → UNDER_REVIEW (posts STATUS_UPDATE) once the intake interval elapses; UNDER_REVIEW → HOLD with a DOCUMENT_REVIEW_REQUEST when document review finds deficiencies (e.g. illegible OSHA card); HOLD → ELIGIBLE after a cured response plus the review interval, issuing `certificate_number`, setting `credential_expires_at`, and posting `ELIGIBILITY_NOTICE`. Deadline expiry without a cured response → DENIED + `APPLICATION_DENIED` (fees forfeited). Called before the interval returns current state and `days_remaining`.

## 5. State & Rules
- **Application ladder**: `DRAFT → SUBMITTED → UNDER_REVIEW ⇄ HOLD → ELIGIBLE`, with terminal `DENIED` reachable from UNDER_REVIEW (fatal defect found) or HOLD (response deadline missed). All transitions are driven by the candidate tools above; every transition posts a portal message.
- **Cohort temporal rule**: `submit_application` and draft edits are legal only while `now` is inside `SPRING-2026.application_open .. application_close` (`2026-02-03T09:00:00-05:00` … `2026-02-27T23:59:59-05:00`); before/after → `COHORT_NOT_OPEN` / `COHORT_WINDOW_CLOSED`.
- **Evidence floor (submit)**: sum of `safety_training_claims[].hours` ≥ 10 AND at least one `OSHA_10_GENERAL_INDUSTRY` claim with `hours == 10.0` and a non-empty `credential_number`; otherwise the submission refuses.
- **Checklist gate**: submission requires each of these doc types present with status UPLOADED: `OSHA_10_CARD`, `EMPLOYMENT_VERIFICATION_LETTER`, `SAFETY_TRAINING_CERTIFICATE`, `PHOTO_ID` (list is the emailed checklist delivered as `DOCUMENT_CHECKLIST`).
- **Document lifecycle**: docs are UPLOADED → SUBMITTED on submission or on a hold response; only UPLOADED docs are removable; SUBMITTED docs persist as the historical record with `review_status` ACCEPTED/REJECTED.
- **Hold deficiency codes and cures** (used by `respond_to_message`): `UNREADABLE_OSHA10_CARD` is cured by supplying an `OSHA_10_CARD` whose `uploaded_at` is after `hold_placed_at`, file extension is pdf/jpg/jpeg/png (legible), and whose claimed credential context is present; `EMPLOYMENT_VERIFICATION_INSUFFICIENT` is cured by an `EMPLOYMENT_VERIFICATION_LETTER` uploaded after `hold_placed_at` with a pdf/docx extension (letterhead/signature implied by format). A response that cures all open codes moves the case UNDER_REVIEW; otherwise the case stays HOLD, the answered message becomes RESPONDED, and a fresh DOCUMENT_REVIEW_REQUEST is posted.
- **Response deadline**: `response_due_at` = `hold_placed_at` + 10 business days; responding after it refuses (`HOLD_RESPONSE_DEADLINE_PASSED`); `track_review_status` after it with an open, unanswered hold → DENIED with `APPLICATION_DENIED` ("fees forfeited", mirroring the non-refundable IJCSA dues/certificate-fee model in [Membership FAQ](https://www.ijcsa.org/Membership-FAQ)).
- **Invoice/payment**: single UNPAID invoice per application; payment required before submit; no refunds after a decision.
- **Message lifecycle**: `DOCUMENT_CHECKLIST`, `APPLICATION_ACKNOWLEDGED`, and `ELIGIBILITY_NOTICE` never require a response; an answered DOCUMENT_REVIEW_REQUEST becomes RESPONDED and CLOSED after a decision resolves its related case; terminal decisions close outstanding response-required messages.
- **Naming consistency rule**: applicant snapshot name must equal the name on the photo ID and OSHA-10 card (checked narratively by the office when the card is legible).

## 6. Reference Data
Ship the following lookup tables (seeded values below are the implementation rows).

**training_type_catalog** (accepted safety-training claim types; grounded in OSHA 10 outreach required/elective curriculum and IJCSA safety course content — [OSHA general industry](https://www.osha.gov/training/outreach/general-industry), [IJCSA JC page](https://www.ijcsa.org/IJCSA-Janitorial-Custodial-Certification)):
| training_type | title | claimed_hours |
|---|---|---|
| OSHA_10_GENERAL_INDUSTRY | OSHA 10-Hour General Industry Outreach Training | 10.0 |
| OSHA_30_GENERAL_INDUSTRY | OSHA 30-Hour General Industry Outreach Training | 30.0 |
| BLOODBORNE_PATHOGENS | OSHA Bloodborne Pathogens Training | 1.0 |
| HAZARD_COMMUNICATION_GHS_SDS | Hazard Communication / GHS Safety Data Sheets | 1.0 |
| CHEMICAL_HANDLING_SAFETY | Chemical Handling & Storage Safety | 2.0 |
| PERSONAL_PROTECTIVE_EQUIPMENT | Personal Protective Equipment (PPE) Use | 1.0 |
| FIRE_SAFETY_EXTINGUISHERS | Fire Safety & Portable Extinguishers | 1.0 |
| WALKING_WORKING_SURFACES | Walking & Working Surfaces / Slip-Trip-Fall Prevention | 1.0 |
| ELECTRICAL_SAFETY_BASIC | Electrical Safety for Custodial Staff | 1.0 |
| MACHINE_GUARDING_EQUIPMENT | Equipment Guarding & Auto-Scrubber Safety | 2.0 |
| LOCKOUT_TAGOUT_AWARE | Lockout/Tagout Awareness | 1.0 |
| ERGONOMICS_CUSTODIAL | Ergonomics for Custodial Work | 1.0 |
| GREEN_CLEANING | Green Cleaning & Sustainable Products | 2.0 |
| CPR_FIRST_AID_AED | CPR / First Aid / AED | 4.0 |

**cohort_calendar** (application windows; SPRING-2026 is the active row):
| cohort_id | name | application_open | application_close | decision_target |
|---|---|---|---|---|
| FALL-2024 | Fall 2024 CPC Cohort | 2024-08-06 09:00 -05:00 | 2024-08-30 23:59 -05:00 | 2024-09-30 |
| SPRING-2025 | Spring 2025 CPC Cohort | 2025-02-04 09:00 -05:00 | 2025-02-28 23:59 -05:00 | 2025-03-31 |
| FALL-2025 | Fall 2025 CPC Cohort | 2025-08-05 09:00 -05:00 | 2025-08-29 23:59 -05:00 | 2025-09-30 |
| **SPRING-2026** | **Spring 2026 CPC Cohort** | **2026-02-03 09:00 -05:00** | **2026-02-27 23:59 -05:00** | **2026-03-31** |
| FALL-2026 | Fall 2026 CPC Cohort | 2026-08-04 09:00 -05:00 | 2026-08-28 23:59 -05:00 | 2026-09-30 |
| SPRING-2027 | Spring 2027 CPC Cohort | 2027-02-02 09:00 -05:00 | 2027-02-26 23:59 -05:00 | 2027-03-31 |
| FALL-2027 | Fall 2027 CPC Cohort | 2027-08-03 09:00 -05:00 | 2027-08-27 23:59 -05:00 | 2027-09-30 |
| SPRING-2028 | Spring 2028 CPC Cohort | 2028-02-01 09:00 -05:00 | 2028-02-29 23:59 -05:00 | 2028-03-31 |

**document_type_catalog** (checklist membership and the hold reason each cures):
| doc_type | label | checklist_required | cures_hold_reason |
|---|---|---|---|
| OSHA_10_CARD | OSHA 10-Hour General Industry card (front/back, legible) | true | UNREADABLE_OSHA10_CARD |
| EMPLOYMENT_VERIFICATION_LETTER | Employer verification letter on company letterhead | true | EMPLOYMENT_VERIFICATION_INSUFFICIENT |
| SAFETY_TRAINING_CERTIFICATE | Certificates for all claimed safety-training hours | true | — |
| PHOTO_ID | Government-issued photo ID (name match) | true | — |
| OTHER | Other supporting material | false | — |

**message_type_catalog**:
| message_type | requires_response | posted_by |
|---|---|---|
| DOCUMENT_CHECKLIST | false | seeded on draft |
| APPLICATION_ACKNOWLEDGED | false | submit_application |
| STATUS_UPDATE | false | track_review_status / respond_to_message |
| DOCUMENT_REVIEW_REQUEST | true | track_review_status (hold) / respond_to_message (still-deficient) |
| ELIGIBILITY_NOTICE | false | track_review_status (eligible) |
| APPLICATION_DENIED | false | track_review_status (deadline/noncompliance) |

**fee_schedule** (invoice line items, grounded in IJCSA published pricing): `CPC_CERTIFICATION_FEE` 88.85 ([Certification-Courses-Sign-Up](https://www.ijcsa.org/Certification-Courses-Sign-Up)); `CERTIFICATE_ISSUANCE_FEE` 14.95 ([Membership FAQ](https://www.ijcsa.org/Membership-FAQ)).

## 7. Response Examples
Output contracts below are the canonical shapes the tools must return.

### get_dashboard (success)
```json
{
  "applicant": {
    "applicant_id": "PROF-6602",
    "first_name": "Abegail",
    "last_name": "Okafor",
    "email": "abegail.okafor@example.com"
  },
  "application_summary": {
    "application_id": "APP-2026-0218",
    "credential": "CPC",
    "cohort": {
      "cohort_id": "SPRING-2026",
      "name": "Spring 2026 Certified Professional Cleaner (CPC) Cohort",
      "application_open": "2026-02-03T09:00:00-05:00",
      "application_close": "2026-02-27T23:59:59-05:00"
    },
    "status": "HOLD",
    "hold_reasons": ["UNREADABLE_OSHA10_CARD", "EMPLOYMENT_VERIFICATION_INSUFFICIENT"],
    "claimed_safety_training_hours": 15.0,
    "invoice": {"amount_due": 103.80, "status": "PAID"}
  },
  "unread_messages": 1
}
```

### get_cpc_application (success, while HOLD)
```json
{
  "application": {
    "application_id": "APP-2026-0218",
    "credential": "CPC",
    "cohort_id": "SPRING-2026",
    "status": "HOLD",
    "hold_reasons": ["UNREADABLE_OSHA10_CARD", "EMPLOYMENT_VERIFICATION_INSUFFICIENT"],
    "hold_placed_at": "2026-03-04T09:15:00-05:00",
    "response_due_at": "2026-03-18",
    "applicant_snapshot": {
      "name_as_id": {"first_name": "Abegail", "last_name": "Okafor"},
      "date_of_birth": "1995-02-11",
      "email": "abegail.okafor@example.com",
      "phone_day": "555-0137",
      "mailing_address": {"street": "1180 Spring St NW Apt 4B", "city": "Atlanta", "state": "GA", "zip": "30309", "country": "United States"}
    },
    "employment_history": [
      {"employer_name": "CleanSlate Commercial Cleaning, LLC", "employer_location": "Atlanta, GA", "job_title": "Janitorial Crew Member", "employment_from": "2022-03-14", "employment_to": null, "employment_type": "FULL_TIME", "hours_per_week": 40, "duties_summary": "Daily office and restroom cleaning, floor care with auto-scrubber, trash and recycling removal, stocking supplies, hazard communication and SDS compliance.", "supervisor_name": "Marcus Webb"},
      {"employer_name": "BrightPath Facilities Services, Inc.", "employer_location": "Decatur, GA", "job_title": "Cleaning Technician", "employment_from": "2019-06-03", "employment_to": "2022-02-25", "employment_type": "PART_TIME", "hours_per_week": 25, "duties_summary": "Evening commercial cleaning, hard-surface floor care, restroom sanitation, waste disposal.", "supervisor_name": "Denise Carter"}
    ],
    "safety_training_claims": [
      {"training_type": "OSHA_10_GENERAL_INDUSTRY", "training_title": "OSHA 10-Hour General Industry Outreach Training", "provider_name": "Georgia Safety Council — Authorized OSHA Outreach Trainer", "completion_date": "2025-09-18", "hours": 10.0, "credential_number": "10H-GI-2025-884512"},
      {"training_type": "BLOODBORNE_PATHOGENS", "training_title": "OSHA Bloodborne Pathogens Training", "provider_name": "CleanSlate Commercial Cleaning, LLC", "completion_date": "2025-12-05", "hours": 2.0, "credential_number": null},
      {"training_type": "HAZARD_COMMUNICATION_GHS_SDS", "training_title": "Hazard Communication / GHS Safety Data Sheets", "provider_name": "CleanSlate Commercial Cleaning, LLC", "completion_date": "2026-01-09", "hours": 1.0, "credential_number": null},
      {"training_type": "CHEMICAL_HANDLING_SAFETY", "training_title": "Chemical Handling & Storage Safety", "provider_name": "CleanSlate Commercial Cleaning, LLC", "completion_date": "2026-01-23", "hours": 2.0, "credential_number": null}
    ],
    "claimed_safety_training_hours": 15.0,
    "documents": [
      {"document_id": "DOC-6201", "doc_type": "OSHA_10_CARD", "file_name": "osha10_card_photo.png", "uploaded_at": "2026-02-06T11:20:00-05:00", "status": "SUBMITTED", "review_status": "REJECTED", "review_note": "Image is too blurry to read the name, course designation, and card number. Please upload a legible scan or photo of the OSHA 10-Hour General Industry card."},
      {"document_id": "DOC-6202", "doc_type": "EMPLOYMENT_VERIFICATION_LETTER", "file_name": "verification_screenshot.jpg", "uploaded_at": "2026-02-06T11:25:00-05:00", "status": "SUBMITTED", "review_status": "REJECTED", "review_note": "A screenshot is not acceptable. Submit an employer verification letter on company letterhead with a supervisor signature and employment dates."},
      {"document_id": "DOC-6203", "doc_type": "SAFETY_TRAINING_CERTIFICATE", "file_name": "safety_training_certificates.pdf", "uploaded_at": "2026-02-06T11:30:00-05:00", "status": "SUBMITTED", "review_status": "ACCEPTED", "review_note": null},
      {"document_id": "DOC-6204", "doc_type": "PHOTO_ID", "file_name": "abegail_okafor_id.pdf", "uploaded_at": "2026-02-06T11:32:00-05:00", "status": "SUBMITTED", "review_status": "ACCEPTED", "review_note": null}
    ],
    "invoice": {"invoice_id": "INV-2026-0218", "line_items": [{"code": "CPC_CERTIFICATION_FEE", "amount": 88.85}, {"code": "CERTIFICATE_ISSUANCE_FEE", "amount": 14.95}], "amount_due": 103.80, "status": "PAID", "paid_at": "2026-02-09T12:10:00-05:00", "receipt_number": "RCPT-2026-77104"},
    "submitted_at": "2026-02-10T09:41:00-05:00",
    "document_review_started_at": "2026-02-12T09:00:00-05:00",
    "decision_at": null,
    "certificate_number": null,
    "credential_expires_at": null,
    "attestation": {"employment_history_truthful": true, "training_claims_truthful": true, "program_policies_agreed": true}
  }
}
```

### list_messages (success)
```json
{
  "messages": [
    {"message_id": "MSG-8140", "message_type": "DOCUMENT_REVIEW_REQUEST", "subject": "Document Review — Action Required on Your CPC Application", "posted_at": "2026-03-04T09:15:00-05:00", "requires_response": true, "status": "OPEN", "read": false},
    {"message_id": "MSG-8125", "message_type": "STATUS_UPDATE", "subject": "Application Received — Under Document Review", "posted_at": "2026-02-12T09:00:00-05:00", "requires_response": false, "status": "CLOSED", "read": true},
    {"message_id": "MSG-8110", "message_type": "APPLICATION_ACKNOWLEDGED", "subject": "CPC Application Received", "posted_at": "2026-02-10T09:41:00-05:00", "requires_response": false, "status": "CLOSED", "read": true},
    {"message_id": "MSG-8102", "message_type": "DOCUMENT_CHECKLIST", "subject": "Spring 2026 CPC Cohort — Supporting Documents Checklist", "posted_at": "2026-02-05T10:02:00-05:00", "requires_response": false, "status": "CLOSED", "read": true}
  ],
  "total": 4
}
```

### get_message (DOCUMENT_REVIEW_REQUEST hold; marks read)
```json
{
  "message": {
    "message_id": "MSG-8140",
    "from_name": "IJCSA Credentialing Office",
    "from_address": "credentialing@ijcsa.org",
    "message_type": "DOCUMENT_REVIEW_REQUEST",
    "subject": "Document Review — Action Required on Your CPC Application",
    "body": "Dear Abegail Okafor, The IJCSA Credentialing Office has completed its initial document review of your Certified Professional Cleaner (CPC) application (APP-2026-0218) for the Spring 2026 cohort. The following documents could not be accepted and must be corrected by 2026-03-18: 1) OSHA 10-Hour General Industry card (DOC-6201) — the uploaded image is illegible; the card number and course designation could not be read for verification against OSHA Outreach Training Program records. Upload a legible scan or photo of the front and back of your OSHA 10-Hour General Industry card. 2) Employer verification letter (DOC-6202) — a screenshot is not acceptable. Upload a letter on CleanSlate Commercial Cleaning, LLC letterhead, signed by your supervisor (Marcus Webb), stating your job title and employment dates from 2022-03-14 to present. All other checklist documents were accepted. Log in to the CPC Candidate Portal to upload the corrected documents and respond to this message. If the required documents are not received by the deadline, your application will be denied and all fees forfeited. Sincerely, IJCSA Credentialing Office",
    "posted_at": "2026-03-04T09:15:00-05:00",
    "read": true,
    "requires_response": true,
    "status": "OPEN",
    "related_application_id": "APP-2026-0218"
  }
}
```

### upload_document (corrected OSHA card; success)
```json
{
  "document": {
    "document_id": "DOC-6211",
    "doc_type": "OSHA_10_CARD",
    "file_name": "osha10_general_industry_card_legible.pdf",
    "uploaded_at": "2026-03-05T08:50:00-05:00",
    "status": "UPLOADED",
    "review_status": "PENDING",
    "review_note": null
  }
}
```

### pay_invoice (success)
```json
{
  "invoice": {
    "invoice_id": "INV-2026-0218",
    "application_id": "APP-2026-0218",
    "amount_due": 103.80,
    "status": "PAID",
    "paid_at": "2026-02-09T12:10:00-05:00",
    "receipt_number": "RCPT-2026-77104"
  }
}
```

### submit_application (success)
```json
{
  "application": {
    "application_id": "APP-2026-0218",
    "status": "SUBMITTED",
    "submitted_at": "2026-02-10T09:41:00-05:00",
    "claimed_safety_training_hours": 15.0,
    "attestation": {"employment_history_truthful": true, "training_claims_truthful": true, "program_policies_agreed": true},
    "invoice": {"status": "PAID"}
  },
  "message": {
    "message_id": "MSG-8110",
    "message_type": "APPLICATION_ACKNOWLEDGED",
    "subject": "CPC Application Received",
    "posted_at": "2026-02-10T09:41:00-05:00",
    "requires_response": false,
    "read": false
  }
}
```

### respond_to_message (hold cured; success)
```json
{
  "message": {"message_id": "MSG-8140", "status": "RESPONDED"},
  "documents": [
    {"document_id": "DOC-6211", "doc_type": "OSHA_10_CARD", "review_status": "ACCEPTED"},
    {"document_id": "DOC-6212", "doc_type": "EMPLOYMENT_VERIFICATION_LETTER", "review_status": "ACCEPTED"}
  ],
  "application": {
    "application_id": "APP-2026-0218",
    "status": "UNDER_REVIEW",
    "hold_reasons": null
  },
  "new_message": {
    "message_id": "MSG-8155",
    "message_type": "STATUS_UPDATE",
    "subject": "Corrected Documents Received — Document Review Continuing",
    "posted_at": "2026-03-09T10:05:00-05:00"
  }
}
```

### track_review_status (ELIGIBLE; success after review interval)
```json
{
  "application_id": "APP-2026-0218",
  "status": "ELIGIBLE",
  "days_remaining": 0,
  "certificate_number": "CPC-2026-0218-77",
  "decision_at": "2026-03-16T09:00:00-04:00",
  "credential_expires_at": "2029-03-16",
  "latest_message": {
    "message_id": "MSG-8170",
    "message_type": "ELIGIBILITY_NOTICE",
    "subject": "CPC Eligibility Approved — Certificate Issued",
    "posted_at": "2026-03-16T09:00:00-04:00",
    "requires_response": false,
    "body": "Congratulations, Abegail Okafor. The IJCSA Credentialing Office has approved your Certified Professional Cleaner (CPC) application (APP-2026-0218) for the Spring 2026 cohort. Your certificate number is CPC-2026-0218-77. Your CPC credential is valid for three years from the date of this notice, through 2029-03-16. Your certificate of completion and digital badge will be issued to the name and email on your application; keep your credential current by renewing with the association before it expires."
  }
}
```

### Refusal example (submit before window / unpaid)
```json
{
  "error": {"code": "FEES_UNPAID", "message": "The CPC application invoice must be paid before the application can be submitted."}
}
```

All timestamps use a fixed `-05:00` offset for February dates and `-04:00` for post-DST dates in March (matching the source sketches' single-offset simplification); document review bodies and deficiency language are modeled on the ECU hold/DLSE deficiency letter style used in the existing catalogue and on IJCSA's published certificate/membership fee and validity language cited above.