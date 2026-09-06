# DLSE–ECU Electrician Certification Online Portal (Certified General Electrician Exam Application Case)

## 1. Direction
A faithful reproduction of the California **Division of Labor Standards Enforcement (DLSE) Electrician Certification Unit (ECU)** online application system (the real "ECU Electrician Certification and Exam Online Application System", https://www.dir.ca.gov/dlse/ecu/electricalTrade.html), focused on the single candidate work-stream the user described: an **Electrician Trainee (ET)** named Mario applying for the **Certified General Electrician** exam through the on-the-job-experience pathway, with a maintained OJT hour log, supervisor verifications, an RSI transcript, online fee payment, ECU-issued deficiency/hold letters, and review-status tracking. It fills the gap of a **state occupational-licensing / certification application portal with an evidentiary record (work-hour log + supervisor verification) and administrative correspondence loop** — there are no existing environments, so this is the first.

## 2. Overview
California law requires persons performing electrician work for a C-10 electrical contractor to be certified (Labor Code §108(c), §108.2). To become a **Certified General Electrician** an applicant must (a) present proof of experience — 8,000 hours of NEC-covered work for a C-10 contractor spread across ≥2 defined work areas with per-area caps — or an approved apprenticeship certificate (CCR §291.1), and (b) pass the certification examination (CCR §291.3, 100 questions, 4h30m, 70% pass). A person who lacks the experience registers as an **Electrician Trainee** (ET), must be enrolled in a state **approved school** doing **related and supplemental instruction (RSI)**, and may work only under the **direct, on-site supervision of a Certified Electrician responsible for no more than one trainee** (CCR §296.3(a)); an ET who has completed the approved curriculum may sit the exam but is not certified until experience is proven (CCR §291.2(g)).

The environment is an ECU **case portal** in which the candidate (Mario) already has a footprint (identity, ET registration, OJT hour log with supervisor-attested entries at the C-10 employers *Reyes Electric* and *Central Valley Solar and Electric*, and an RSI transcript). Core resources are the **case file** (applicant profile + ET registration + messages), the **exam application**, the **OJT hour log** (entries each verified by a Certified Electrician supervisor credential), **documents/attachments** (SSA-7050 earnings report, employment verification letters, RSI transcript), **fee invoice(s)**, and **posted messages** from ECU (acknowledgments, hold notices, deficiency requests, eligibility approval). The simulation's message/status mechanics model the real paper/online artifacts ("you will be sent a letter explaining what is missing" — https://www.dir.ca.gov/dlse/ecu/ElectricianApplicationInstructions.html; "posted messages from the ECU" is the portal rendering of those ECU letters). Examination *scheduling* happens after ECU eligibility with CPS HR Consulting/Pearson VUE and is **out of scope** — it only appears as the final eligibility notice and a stub reference message.

## 3. Entities
All fields are grounded in the cited official sources. This is the data layer of a **single-actor case simulation** (one candidate), so identifiers are internal.

### applicant — the candidate's identity record (pre-existing footprint)
Purpose: identity exactly as it must appear on the ECU application, which must match the driver's license (CCR §291.2(c)(2)-(6); https://www.dir.ca.gov/dlse/ecu/ElectricianApplicationInstructions.html item 1).
| field | type | constraints / default | description |
|---|---|---|---|
| applicant_id | string | fixed "M-1001" | portal key |
| first_name / middle_name / last_name | string | required | name exactly as on driver's license |
| other_names_used | string[] | optional | other names used to work as an electrician within 5 years before application (CCR §291.2(c)(2)) |
| date_of_birth | date | required | CCR §291.2(c)(3) |
| driver_license_number | string | required | CA DL/ID number — used for ID at test site and status search (CCR §291.2(c)(3); https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm) |
| mailing_address | object {street,city,state,zip} | required | where DLSE and test vendor mail (instructions item 2) |
| phone_day | string | required | CCR §291.2(c)(5) |
| phone_evening | string | optional | CCR §291.2(c)(5) |
| email | string | portal-only | contact for ECU online messages |
| spanish_exam_requested | boolean | default false | "Request for Spanish language examination if applicable" CCR §291.2(c)(6) |

### electrician_trainee_registration — Mario's ET card (pre-existing footprint)
Purpose: legal basis to work while accumulating hours; must remain active/renewed annually until certified (https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm; CCR §291.2(g)).
| field | type | constraints / default | description |
|---|---|---|---|
| et_registration_id | string | e.g. "ET-2024-88412" | trainee card/registration number |
| status | enum | ACTIVE \| INACTIVE | active required to be legal to work under a C-10 contractor; withdraw/cancel → inactive (FAQ) |
| registered_on | date | 2022 | initial registration date |
| renewal_due | date | annual | trainee cards renewed every year (FAQ) |
| school_code | string | FK approved_school | proof of enrollment in state-approved school required at registration (https://www.dir.ca.gov/DLSE/ECU/ElectricalTrainee.htm) |
| curriculum_status | enum | ENROLLED \| COMPLETED_APPROVED_CURRICULUM | completion of approved curriculum for the classification makes an ET eligible to test (CCR §291.2(g)) |

### approved_school — reference lookup (reference data; see Reference Data)
Purpose: enrollments/RSI transcripts must be from an ECU-approved provider (https://www.dir.ca.gov/DLSE/ECU/ListOfApprovedSchools.html).
Fields: school_code (e.g., "137"), school_name, note (e.g., "(Inactive until further notice)").

### employer — C-10 contractor the trainee worked for (pre-existing footprint)
Purpose: OJT hours only count when "work for a C-10 electrical contractor installing, constructing or maintaining electrical systems covered by the National Electrical Code" (CCR §291.1(a)(2); Cornell).
| field | type | constraints / default | description |
|---|---|---|---|
| employer_id | string | "EMP-REYES", "EMP-CVS" | internal key |
| legal_name | string | "Reyes Electric, Inc." / "Central Valley Solar and Electric, Inc." | fixture C-10 employers |
| cslb_license_number | string | format like C-10 license number | employer's CSLB C-10 license |
| address | string | fixture | employer location |
| employer_letter_of_verification | boolean | true | employment verification letter on file/available to attach |

### certified_electrician — registry record of a supervisor credential (lookup/verification target)
Purpose: every OJT hour a trainee counts must be worked under the direct on-site supervision of a Certified Electrician (CCR §296.3(a)). The supervisor's credential and classification are checked by ECU. Fields mirror a real ECU certification status/verification statement (https://www.dir.ca.gov/dlse/ecu/ElectCert/ElectCertSearch.asp).
| field | type | constraints / default | description |
|---|---|---|---|
| cert_id | string | e.g., "CGE-55891" | certification number printed on card |
| full_name | string | required | certified electrician name |
| classification | enum | GENERAL_ELECTRICIAN \| RESIDENTIAL_ELECTRICIAN \| FIRE_LIFE_SAFETY_TECH \| VOICE_DATA_VIDEO_TECH \| NONRESIDENTIAL_LIGHTING_TECH | five classifications (CCR §291.0; FAQ) |
| status | enum | ACTIVE \| EXPIRED \| REVOKED | supervisor must hold valid cert during supervised period |
| expiration_date | date | required | cards expire 3 years from effective date (FAQ) |

### ojt_log_entry — one row of Mario's hour log
Purpose: maintainable per-day/per-period record of on-the-job training; entries are "verified" by the supervising certified electrician and feed the application's experience totals. (No single official "daily log" form exists; the official artifacts are the application's experience breakdown table, the SSA-7050 earnings history, and employer verification letters (https://www.dakotaprep.com/post/how-to-apply-for-california-electrical-certification-exam). The log is the candidate-maintained evidentiary record submitted as part of the experience proof.)
| field | type | constraints / default | description |
|---|---|---|---|
| entry_id | string | auto | log row key |
| work_date | date | required | date(s) hours performed |
| employer_id | FK employer | required | must be a C-10 employer (CCR §291.1(a)(2)) |
| site_description | string | optional | project/site; work must be on NEC-covered systems |
| work_area | enum | one of the nine §291.1(a)(2) areas (Reference Data A) | determines counting/cap |
| hours | integer | >0 | hours claimed (daily practical cap enforced at 24? no, enforce positive integer; totals capped per §291.1) |
| supervisor_cert_id | FK certified_electrician | required | certified electrician who directly supervised the trainee for those hours (CCR §296.3(a)) |
| verified_on | date | null until verified | date the supervisor attested |
| verification_status | enum | PENDING \| VERIFIED \| REJECTED | PENDING on creation/after edit; VERIFIED after supervisor attestation; REJECTED if ECU finds the credential/classification mismatch |
| ecn_rejection_reason | string | null | reason when REJECTED (drives hold/deficiency) |

### exam_application — the Certification and Examination application
Purpose: the central object. Mirrors the "Application for Electrician Examination and Certification" and online application (https://www.dir.ca.gov/DLSE/ECU/ECUCertforms.htm; https://cadir.prod.simpligov.com/prod/portal/ShowWorkFlow/AnonymousEmbed/401ee646-7bef-4bab-bea7-48fbf7e75572).
| field | type | constraints / default | description |
|---|---|---|---|
| application_id | string | auto "APP-2026-xxxxx" | application key |
| classification_requested | enum | GENERAL_ELECTRICIAN (this case) | CCR §291.2(c)(1) |
| basis_of_qualification | enum | ON_THE_JOB_EXPERIENCE \| APPRENTICESHIP_CERTIFICATE \| OTHER_STATE_LICENSE | selected proof pathway (CCR §291.1(a); instructions items 4–6); this case: ON_THE_JOB_EXPERIENCE |
| applicant_snapshot | object | copied from applicant at submit | name/DOB/DL/address/phones (CCR §291.2(c)) |
| experience_totals | map(work_area → int) | validated caps | derived from VERIFIED log entries; must total ≥8000 and cover ≥2 areas (CCR §291.1(a)(2)) |
| documents | FK document[] | required for review | SSA-7050 + employer verification letters required for OJT pathway (FAQ; instructions item 4) |
| invoice_id | FK fee_invoice | created with app | $75 application + $100 exam = $175 (https://www.dir.ca.gov/DLSE/ECU/ElectricalTrade_Fees.html; FAQ) |
| status | enum | state machine in §5 | DRAFT → SUBMITTED → UNDER_REVIEW → HOLD/DEFICIENT → ELIGIBLE |
| hold_reasons | string[] | null | ECU deficiency codes |
| submitted_at / decision_at | datetime | null | timestamps |
| expires_at | date | eligibility + 1 year | exam must be taken within one year of eligibility notice (CCR §291.2(e); https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm) |

### document — attachment on the case/application
Purpose: official required proof files (FAQ; instructions).
| field | type | constraints / default | description |
|---|---|---|---|
| document_id | string | auto | key |
| doc_type | enum | SSA_7050 \| EMPLOYMENT_VERIFICATION_LETTER \| RSI_TRANSCRIPT \| APPROVED_CURRICULUM_CERTIFICATE \| OTHER | SSA-7050 = "employment history report from the Social Security Administration … non-certified detailed earnings"; verify-letter used where SSA can't confirm hours |
| file_name | string | required | uploaded file name |
| uploaded_at | datetime | auto | timestamp |
| status | enum | UPLOADED \| SUBMITTED \| REJECTED | lifecycle |

### fee_invoice — the payment object
Purpose: online payment of non-refundable application/exam fees (FAQ: "$175 ($100 exam fee and $75 administration fee — NOT REFUNDABLE)"; online payment available; https://www.dir.ca.gov/DLSE/ECU/ElectricalTrade_Fees.html).
| field | type | constraints / default | description |
|---|---|---|---|
| invoice_id | string | auto "INV-2026-xxxxx" | key |
| application_id | FK | required | linked application |
| line_items | array | [{code: APPLICATION_FEE, amount: 75.00}, {code: EXAM_FEE, amount: 100.00}] | $75.00 application; $100.00 examination (fee page) |
| amount_due | decimal | 175.00 | total for one exam |
| status | enum | UNPAID \| PAID | must be PAID before/at submission ("No application … accepted … unless accompanied by all required fees", CCR §291.2(a)) |
| paid_at | datetime | null | timestamp |
| confirmation_number | string | on payment | payment confirmation |

### case_message — posted ECU correspondence in the case file
Purpose: portal rendering of ECU letters/notices: acknowledgment, "letter explaining what is missing", eligibility notice, hold notice (instructions item 10; FAQ; CCR §291.2(e)).
| field | type | constraints / default | description |
|---|---|---|---|
| message_id | string | auto | key |
| message_type | enum | APPLICATION_ACKNOWLEDGED \| DEFICIENCY_REQUEST \| HOLD_NOTICE \| ELIGIBILITY_NOTICE \| STATUS_UPDATE | posted by ECU |
| subject | string | required | header |
| body | string | required | text modeled on official letter language |
| posted_at | datetime | auto | post time (the "arrivals" in the case file) |
| read | boolean | default false | read flag |
| requires_response | boolean | true for DEFICIENCY_REQUEST/HOLD_NOTICE | whether the candidate must act |
| status | enum | OPEN \| RESPONDED \| CLOSED | correspondence lifecycle |
| related_application_id | FK | nullable | application the message refers to |

## 4. Tools
Each tool is grounded in the real ECU application system and supporting tools; none invents an endpoint that lacks a public counterpart (online application, online payment, deficiency letter, certification status search, approved-schools list). 20 tools total (≤30). Sources noted inline.

**Discover / verify (find valid inputs & identifiers):**
1. `get_case_file` — returns the aggregated case: applicant, ET registration, active application (if any), OJT log summary, unread messages, and current ECU-published lists context (public status/verification statements and trainee lists exist — https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm). Params: none. Returns: case_overview JSON.
2. `list_messages` — messages posted to the case file. Params: `message_type?` filter, `unread_only?` default false. Returns message summaries (id, type, subject, posted_at, status). Errors: none.
3. `get_message` — full text + attachments + `requires_response`/`status`. Params: `message_id` (required). Errors: `MESSAGE_NOT_FOUND`.
4. `get_exam_application` — current application incl. status, hold_reasons, per-area experience totals, payment status. Params: `application_id?` (defaults to active). Errors: `NO_APPLICATION`.
5. `list_ojt_entries` — hour-log rows with filters. Params: `employer_id?`, `work_area?`, `verification_status?`. Returns entries with totals rollup. Errors: none.
6. `get_ojt_entry` — single entry incl. supervisor credential + rejection reason. Params: `entry_id`. Errors: `ENTRY_NOT_FOUND`.
7. `lookup_certified_electrician` — validates a supervisor credential exactly as ECU's certification status search does; discovers valid `supervisor_cert_id` inputs. Params: `cert_id` (required), e.g., "CGE-55891". Returns verification statement: name, classification, status ACTIVE/EXPIRED/REVOKED, expiration. Errors: `CERT_NOT_FOUND`, `CERT_EXPIRED`.
8. `list_approved_schools` — reference list for RSI/enrollment (school code + name). Params: none. Errors: none.

**Build & maintain the OJT hour log (advance core state):**
9. `add_ojt_entry` — create a log row. Params: `work_date`, `employer_id`, `work_area` (must be one of §291.1(a)(2) areas), `hours`, `site_description?`, `supervisor_cert_id`, `verified_on?` optional. Behavior: entry created PENDING; if `verified_on` given, marks VERIFIED after supervisor validity check. Errors: `EMPLOYER_NOT_C10`, `INVALID_WORK_AREA`, `INVALID_HOURS`, `SUPERVISOR_INVALID`, `ENTRY_AFTER_APPLICATION_LOCKED` (when app in UNDER_REVIEW/ELIGIBLE the log is locked except through a deficiency response).
10. `verify_ojt_entry` — supervisor attestation of a PENDING entry. Params: `entry_id`, `supervisor_cert_id`, `verified_on`. Behavior: sets VERIFIED if credential valid/appropriate for the work_area (see §5 R2). Errors: `ENTRY_NOT_FOUND`, `ENTRY_ALREADY_VERIFIED`, `SUPERVISOR_INVALID`, `SUPERVISOR_CLASSIFICATION_MISMATCH`.
11. `update_ojt_entry` — amend hours, work_area, employer, supervisor, site (the correction path for the Reyes entries). Params: `entry_id`, plus any editable field. Behavior: sets entry back to PENDING and, if the entry fed a submitted application, marks the application `HOLD` reason `SUPERVISOR_CREDENTIAL_MISMATCH` stays until resubmitted; mirrors the real "log corrected then resubmit" deficiency loop. Errors: same as add + `APPLICATION_IN_ELIGIBLE_STATE`.
12. `remove_ojt_entry` — delete a PENDING/REJECTED row (cannot silently delete VERIFIED rows already submitted without a deficiency path). Params: `entry_id`. Errors: `ENTRY_LOCKED`.

**Build the application & documents (advance core state):**
13. `start_exam_application` — open the Certified General Electrician exam application. Params: `classification_requested` (default GENERAL_ELECTRICIAN), `basis_of_qualification` (default ON_THE_JOB_EXPERIENCE), `spanish_exam` default false. Behavior: creates DRAFT application + UNPAID $175 invoice ($75 + $100). Errors: `APPLICATION_ALREADY_OPEN`, `ET_REGISTRATION_INACTIVE`.
14. `update_application_details` — fill/edit the §291.2(c) fields (other_names_used, phone_day, phone_evening, mailing_address, spanish_exam) before submit. Params: `application_id`, field updates. Errors: `APPLICATION_LOCKED`.
15. `upload_document` — attach proof files. Params: `application_id`, `doc_type` (SSA_7050, EMPLOYMENT_VERIFICATION_LETTER, RSI_TRANSCRIPT, APPROVED_CURRICULUM_CERTIFICATE), `file_name`. Errors: `APPLICATION_LOCKED`, `INVALID_DOC_TYPE`.
16. `remove_document` — drop an unsubmitted attachment. Params: `document_id`. Errors: `DOCUMENT_SUBMITTED`.

**Pay, submit, respond, track (advance core state / recovery):**
17. `pay_invoice` — online payment (real online payment exists; https://www.dir.ca.gov/dlse/Dlse_Online_Payment.html; FAQ: "Payment can be made online if submitting an online application"). Params: `invoice_id`, `card_last4`, `card_expiry` (simulated; no real card storage). Behavior: marks PAID, posts `confirmation_number`. Errors: `INVOICE_NOT_FOUND`, `INVOICE_ALREADY_PAID`, `PAYMENT_DECLINED` (recovery: retry).
18. `submit_application` — submit for ECU review. Params: `application_id`. Preconditions (errors if unmet): fees PAID (`FEES_UNPAID`), ≥8000 total hours (`INSUFFICIENT_HOURS`), ≥2 work areas (`INSUFFICIENT_CATEGORY_SPREAD`), no area over cap (`AREA_CAP_EXCEEDED`), SSA-7050 uploaded (`SSA_REPORT_MISSING`), supervisor VERIFIED entries only (`UNVERIFIED_ENTRIES`), applicant_snapshot complete. Behavior: status → SUBMITTED; posts `APPLICATION_ACKNOWLEDGED` message; starts 30-day review window (CCR §291.2(e)).
19. `respond_to_message` — the recovery path for holds/deficiency requests: respond with corrected evidence and/or corrected log. Params: `message_id`, `response_note?`, `document_ids?` (re-uploaded verification letters/RSI transcript/SSA), `reconfirm_entries?` boolean (re-attach corrected OJT entries). Behavior: marks message RESPONDED; if it was a HOLD/DEFICIENCY: recomputes validation; status returns to UNDER_REVIEW (or posts next DEFICIENCY_REQUEST if still failing). Errors: `MESSAGE_NOT_RESPONDABLE`, `MISSING_REQUIRED_DOCUMENT`, `VALIDATION_STILL_FAILING`.
20. `track_review_status` — lightweight status check; returns application status + latest message + days remaining in the 30-day ECU window and expected processing context (FAQ: contact ECU if no response in 4–6 weeks). Params: `application_id?`. Errors: `NO_APPLICATION`.

**Excluded source operations (peripheral for this phase):** renewal of certification, lapsed/expired renewal, retest application (60-day rule only after a failed exam), lost/stolen replacement card & address-change form, ET new registration and ET renewal applications, and all Pearson VUE/CPS HR exam scheduling actions (the eligibility notice is the phase endpoint; scheduling instructions are delivered as a stub reference message from CPS HR Consulting — https://www.dir.ca.gov/dlse/ecu/ECUCertforms.htm).

## 5. State & Rules
### Application lifecycle (state machine)
`DRAFT` → (pay + submit) → `SUBMITTED` → `UNDER_REVIEW` → (`HOLD`/`DEFICIENT` ⇄ `UNDER_REVIEW` via `respond_to_message`) → `ELIGIBLE`. Terminal for this phase: `ELIGIBLE`.
- `DRAFT`: editable; only complete DRAFT may submit; invoice created but need not be paid until submit (real rule: fees accompany the application — CCR §291.2(a); the portal enforces at submit).
- `SUBMITTED`: ECU posts APPLICATION_ACKNOWLEDGED.
- `UNDER_REVIEW`: ECU must inform the applicant in writing within **30 days of receipt** whether eligible or deficient (CCR §291.2(e)). Portal context: expect letter within 4–6 weeks before calling ECU (FAQ).
- `HOLD`/`DEFICIENT`: posted DEFICIENCY_REQUEST/HOLD_NOTICE "explaining what is missing" (instructions item 10). Candidate corrects and responds; fees are **not refunded** (FAQ) — the curative path is resubmission, not refund.
- `ELIGIBLE`: ELIGIBILITY_NOTICE posted; examination must be taken **within one year** of the eligibility notice, else a new application and fees are required (CCR §291.2(e); https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm). ECU forwards eligibility to CPS HR Consulting, who emails scheduling instructions within 1–2 business days (stub message).

### Experience rules enforced by the environment
- **R1 (hours & spread)**: General Electrician = 8,000 hours of work for a **C-10 electrical contractor** installing/constructing/maintaining NEC-covered systems, in **≥2** of the listed areas with **per-area caps** (CCR §291.1(a)(2); Cornell table, Reference Data A). Claims outside caps auto-rejected.
- **R2 (supervision & credential)**: Every countable hour must be worked under the **direct, on-site supervision of a Certified Electrician responsible for no more than one trainee** (registered apprentices not counted in the ratio); employing the trainee is the employer's attestation of supervision (CCR §296.3(a)). For a General Electrician claim the supervising credential must be a valid **Certified General Electrician** covering the claimed §291.1 work (derived from classification scopes, CCR §290.1/§291.1). This is the *Reyes Electric problem*: Mario's Reyes entries are commercial/industrial wiring hours verified by a supervisor holding only a **Residential Electrician** credential → ECU `REJECTED` with reason `SUPERVISOR_CLASSIFICATION_MISMATCH`, which produces the application HOLD. Fix = re-verify those entries under a certified general electrician (or correct the area/count), then respond to the hold.
- **R3 (ET registration)**: While uncertified and accumulating hours, Mario must hold an ACTIVE ET registration renewed annually with school-enrollment proof (FAQ; CCR §291.2(g)); an INACTIVE registration blocks `start_exam_application`.
- **R4 (fees)**: exact non-refundable $175 = $75 application + $100 examination fee for one exam; multiple exams priced $275/$375 (https://www.dir.ca.gov/DLSE/ECU/ElectricalTrade_Fees.html; instructions item 7). No application accepted without fees (CCR §291.2(a)). No-show forfeits exam fee; retest $100 after 60 days (context, out of phase).
- **R5 (identity)**: application name must match the driver's license; DL number and DOB required (instructions items 1, 3).
- **R6 (RSI)**: Mario's RSI transcript/approved-curriculum completion supports the ET pathway — an ET who completes the Approved Curriculum for the classification may test, but is **not certified until passing the exam and proving §291.1 experience** (CCR §291.2(g)); 720 hours of related and supplemental instruction is the curriculum scale cited by ECU for the trainee path (https://www.dir.ca.gov/dlse/ecu/2a.html) but is not a separate bar for the OJT pathway (https://www.dakotaprep.com/post/how-to-apply-for-california-electrical-certification-exam).

### Temporal rules
- 30-day ECU determination window from receipt (CCR §291.2(e)).
- 4–6 week correspondence expectation before calling (510) 286-3900 (FAQ).
- 1-year eligibility validity; exam scheduling instructions 1–2 business days after eligibility notice (test info page).
- Card mailed within ~2 weeks after passing (out of phase context).

## 6. Reference Data
### A. General Electrician experience work areas & caps (CCR §291.1(a)(2); https://www.law.cornell.edu/regulations/california/8-CCR-291.1) — required ≥2 areas
| work_area (enum) | cap (hours) |
|---|---|
| stock_room_and_material_handling | 300 |
| residential_wiring | 3000 |
| commercial_wiring | 6000 |
| industrial_wiring | 6000 |
| voice_data_video_installation | 1500 |
| underground_conduit_installation | 750 |
| troubleshooting_and_maintenance | 1500 |
| finish_work_and_fixtures | 600 |
| fire_life_safety_nurse_call | 600 |

### B. Certification classifications & exam (https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm; FAQ)
| classification | questions | time | pass |
|---|---|---|---|
| General Electrician | 100 | 4 h 30 min | 70% |
| Residential Electrician | 80 | 3 h 30 min | 70% |
| Fire/Life Safety Technician | 50 | 2 h 15 min | 70% |
| Voice Data Video Technician | 50 | 2 h 15 min | 70% |
| Non-residential Lighting Technician | 50 | 2 h 15 min | 70% |

### C. Fee schedule (https://www.dir.ca.gov/DLSE/ECU/ElectricalTrade_Fees.html)
| item | fee |
|---|---|
| Initial application for certification | $75.00 |
| Taking/retaking the examination | $100.00 |
| Renewal of certification | $100.00 |
| Renewal for lapsed/expired card | $200.00 |
| Electrician Trainee Registrant registration | $25.00 |
| Lost/stolen/replacement card | $30.00 |

### D. ECU-approved schools (excerpts; https://www.dir.ca.gov/DLSE/ECU/ListOfApprovedSchools.html)
| code | school |
|---|---|
| 105 | American River College |
| 106 | Los Angeles Trade Technical College |
| 108 | Western Electrical Contractors Association (WECA) |
| 112 | San Joaquin Delta College |
| 115 | Fresno City College |
| 123 | Diablo Valley College |
| 131 | Santa Rosa Junior College (Inactive until further notice) |
| 137 | Independent Training & Apprenticeship Program (I-TAP) |
| 144 | Institute for Business Technology |
| 151 | California Electrical Training Inc. |
| 154 | Associated Builders & Contractors Northern California Chapter (ABC NorCal) |
| 172 | Laney College |
| 179 | San Mateo County Electrical JATC |
| 181 | Los Angeles County Electrical JATC |

### E. Supervising Certified Electrician registry (fixture for supervisor verification; format mirrors ECU certification statement)
| cert_id | name | classification | status | expiration |
|---|---|---|---|---|
| CGE-55891 | D. R. Kowalski | GENERAL_ELECTRICIAN | ACTIVE | 2027-05-14 |
| CGE-41207 | L. M. Ortega | GENERAL_ELECTRICIAN | ACTIVE | 2026-11-30 |
| CRE-73450 | T. J. Nguyen | RESIDENTIAL_ELECTRICIAN | ACTIVE | 2026-08-22 |
| CGE-30118 | P. A. Whitfield | GENERAL_ELECTRICIAN | EXPIRED | 2023-03-01 |
| CFL-22904 | S. K. Rao | FIRE_LIFE_SAFETY_TECH | ACTIVE | 2027-01-19 |

### F. Fixture employers (C-10)
| employer_id | name | CSLB # |
|---|---|---|
| EMP-REYES | Reyes Electric, Inc. | C-10 #1003847 |
| EMP-CVS | Central Valley Solar and Electric, Inc. | C-10 #1025190 |

### G. Case messages (types + realistic ECU letter text drawn from official language)
APPLICATION_ACKNOWLEDGED, DEFICIENCY_REQUEST ("Your application for examination and certification could not be accepted because …"), HOLD_NOTICE ("Your application is on hold pending …"), ELIGIBILITY_NOTICE ("You are approved to take the … examination … valid for one year …"), STATUS_UPDATE.

## 7. Response Examples
### Verbatim official text (embedded in messages/reference answers)
- **Fees**: "The fee for initially applying for certification is $75.00. The fee for taking or retaking the examination is $100.00." and FAQ "The fee is $175 ($100 exam fee and $75 administration fee - NOT REFUNDABLE)." — https://www.dir.ca.gov/DLSE/ECU/ElectricalTrade_Fees.html; https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm
- **Experience rule**: "General Electrician: 8000 hours of work for a C-10 electrical contractor installing, constructing or maintaining electrical systems covered by the National Electrical Code. The 8000 hours must consist of work in two or more of the following areas, and the maximum number of hours in a particular area that may be counted toward the 8000 hour total are as follows: Stock room and Material handling - 300 hours; Residential Wiring - 3000 hours; Commercial Wiring - 6000 hours; …" — CCR §291.1(a)(2), https://www.law.cornell.edu/regulations/california/8-CCR-291.1
- **30-day review**: "Within 30 days of the receipt of an application, the DAS shall inform the applicant in writing whether the applicant is eligible to take the certification examination, or whether the application is deficient or the applicant has not submitted sufficient proof of experience to take the certification examination." — CCR §291.2(e), https://www.dir.ca.gov/t8/291_2.html
- **Supervision**: "An employer who employs an Electrician Trainee … must ensure that the trainee is under the direct, on-site supervision of a Certified Electrician who is responsible for supervising no more than one trainee…" — CCR §296.3(a), https://www.dir.ca.gov/t8/296_3.html
- **ET eligibility**: "An Electrician Trainee is eligible to test for certification upon completing the Approved Curriculum for the classification for which certification is sought… The Electrician Trainee shall not be certified until he or she passes the examination and submits proof of experience for the classification for which certification is sought as required under Section 291.1." — CCR §291.2(g), https://www.dir.ca.gov/t8/291_2.html

### Portal JSON contracts (shape reference; fields trace to cited sources)
`get_case_file` →
```json
{
  "applicant": {"applicant_id":"M-1001","first_name":"Mario","last_name":"Alvarado",
    "driver_license_number":"F3348216","et_registration_id":"ET-2024-88412",
    "et_status":"ACTIVE","school_code":"137","curriculum_status":"ENROLLED"},
  "application": {"application_id":"APP-2026-01724","status":"HOLD",
    "hold_reasons":["SUPERVISOR_CREDENTIAL_MISMATCH"],
    "experience_totals":{"commercial_wiring":6340,"residential_wiring":1150,"troubleshooting_and_maintenance":740},
    "invoice":{"amount_due":175.00,"status":"PAID"}},
  "ojt_log_summary":{"entries":167,"verified":166,"rejected":1},
  "unread_messages":2
}
```
`ojt_log_entry` →
```json
{"entry_id":"LOG-0112","work_date":"2025-08-14","employer_id":"EMP-REYES",
 "employer_name":"Reyes Electric, Inc.","work_area":"commercial_wiring","hours":8,
 "supervisor_cert_id":"CRE-73450","supervisor_name":"T. J. Nguyen",
 "supervisor_classification":"RESIDENTIAL_ELECTRICIAN",
 "verification_status":"REJECTED",
 "ecn_rejection_reason":"SUPERVISOR_CLASSIFICATION_MISMATCH"}
```
`HOLD_NOTICE` message body (modeled on deficiency-letter language, instructions item 10 + §291.1):
```json
{"message_id":"MSG-2291","message_type":"HOLD_NOTICE","posted_at":"2026-03-02T09:14:00-08:00",
 "subject":"Application on Hold — Insufficient Proof of Experience (Supervisor Certification)",
 "requires_response":true,
 "body":"Your application for Electrician Examination and Certification (APP-2026-01724) is on hold. "
        "On-the-job experience hours may only be credited for work performed under the direct, on-site "
        "supervision of a Certified Electrician holding the classification appropriate to the work claimed. "
        "The following hour-log entries were verified by a supervisor who does not hold a Certified General "
        "Electrician credential and therefore cannot be counted toward the General Electrician requirement of "
        "8,000 hours in two or more of the areas listed in CCR Title 8, § 291.1(a)(2): LOG-0112 (Reyes Electric, "
        "Inc., 2025-08-14, commercial wiring, verified by CRE-73450). Correct the entries with a supervisor "
        "verification from an active Certified General Electrician or remove the hours, then respond to this "
        "notice to resubmit your application."}
```
`ELIGIBILITY_NOTICE` (phase endpoint; wording follows CCR §291.2(e) + test-info scheduling):
```json
{"message_type":"ELIGIBILITY_NOTICE","posted_at":"2026-03-24T11:02:00-08:00",
 "subject":"Approved to Take the General Electrician Certification Examination",
 "body":"Your application for the General Electrician certification examination has been approved. You must "
        "take the examination within one year from the date of this notice; if you do not, you must submit a "
        "new application and pay the required application and testing fees again. Communication from CPS HR "
        "Consulting with instructions on how to schedule your examination through Pearson VUE will follow "
        "within 1-2 business days. The examination is 100 questions, 4 hours 30 minutes; a score of 70% is "
        "required to pass."}
```

All response shapes and rules above cite the ECU forms and examination instructions (https://www.dir.ca.gov/dlse/ecu/ElectricianApplicationInstructions.html), ECU fees (…/ElectricalTrade_Fees.html), ECU FAQs (…/ecu_faq.htm), ECU test-taking info (…/ecu_testinfo.htm), CCR Title 8 §§290.1, 291.1, 291.2, 296.3 (dir.ca.gov/t8 and law.cornell.edu), and the approved-schools list (…/ListOfApprovedSchools.html). The case-file/message/JSON mechanics are the portal overlay for real ECU letters, online application, and online payment processes.
