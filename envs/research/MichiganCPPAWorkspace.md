# Career-Development Workspace: NAPIA Certified Professional Public Adjuster (CPPA) — Michigan Track

## 1. Direction
This is the **first environment**, so the direction is set by user guidance: a career-development workspace for the **Certified Professional Adjuster** designation — officially the **Certified Professional Public Adjuster (CPPA™)**, the designation awarded by the **National Association of Public Insurance Adjusters (NAPIA)** and administered by **The Institutes** (cited: https://www.napia.com/public-adjuster-certification-program; https://web.theinstitutes.org/designations/senior-professional-public-adjuster). The workspace covers **enrollment** in the designation program, **prerequisite checklists** that verify **Michigan public-adjuster license standing** (via NIPR/DIFS), **exam scheduling** (both the Michigan PSI state exam and The Institutes' quarterly virtual exams), and **study-material tracking**, with a **month-end enrollment cutoff** governing which quarterly exam window a candidate is assigned to. It fills the gap of a licensing-to-designation career progression workspace (no environment currently exists).

## 2. Overview
The workspace models a two-layer credentialing journey for a Michigan public adjuster:
1. **State licensing layer (prerequisite)** — The candidate must hold an active Michigan **"Adjuster for the Insured" (public adjuster)** license, issued by the **Michigan Department of Insurance and Financial Services (DIFS)**. Application is filed through **NIPR** (Electronic Resident Licensing, $15 license fee + $5 transaction fee, valid 180 days); the candidate must pass the **Michigan Public Adjuster examination** scheduled through **PSI** (100 questions / 2 hours / 71% passing), then licenses renew annually (expire **March 31**, renewal window **February 1 – March 31**, $5 fee, **no CE requirement for adjusters**). License standing is verified through the **NIPR Producer Database (PDB)** lookup keyed by the candidate's **National Producer Number (NPN)** and uses DIFS license status codes (AC, AR, IN, RV, SC, SE, TE, VS).
2. **Designation layer (the goal)** — The **CPPA** designation requires the four-course NAPIA/The Institutes program: **AIC 304** (Successfully Evaluating Property Claims), **AINS 101** (Increasing Your Insurance IQ), **SPPA 300** (Navigating Claims as a Public Adjuster), and the free **Ethical Decision Making in Risk and Insurance** course. Completing the **SPPA 300 exam** earns the CPPA certificate. Exams are virtual, offered in **four quarterly testing windows** (Q1 Jan 15–Mar 15, Q2 Apr 15–Jun 15, Q3 Jul 15–Sep 15, Q4 Oct 15–Dec 15), each exam **50 questions / 65 minutes / 70% to pass**. Study materials per course: online course, printable study outline, mobile app, practice quizzes, flashcards, and a one-time simulated exam. The workspace enforces a **month-end enrollment cutoff**: enrollment must be completed by the last day of the month **before** the target window opens, mirroring The Institutes' real rule that purchasing "before the exam window opens" is required to save up to $80 and access the exam from day one (cited: https://web.theinstitutes.org/exam-information).

Core resources and their relationships: `candidate` → `michigan_license` (verified by `license_verification` snapshots) → `program_enrollment` → `course` × `exam_window` (via `institutes_exam`) and `study_material`/`study_activity` → `checklist_item` completion → designation awarded.

## 3. Entities

### candidate
The person pursuing the designation.
| field | type | constraints | default | description |
|---|---|---|---|---|
| candidate_id | string | required, immutable | — | Internal ID |
| full_name | string | required | — | Legal name (used on NIPR/PSI/The Institutes records) |
| date_of_birth | date | required; must be ≥ 18 years old (Michigan license requirement) | — | Cited: DIFS adjuster page — applicants must be 18+ (via NIPR page) |
| npn | string | optional; 6-digit | null | National Producer Number — unique identifier issued by NIPR, used for PDB license lookup (cited: https://nipr.com/licensing-center/look-up-a-national-producer-number) |
| michigan_system_id | string | optional; 7-digit | null | Michigan System ID used for renewal via DIFS Licensing Express (cited: https://www.michigan.gov/difs/industry/licensing-ins/adjuster/licensed/renewal-information-for-adjusters) |
| email | string | required, valid email | — | Contact |

### michigan_license
The state public-adjuster license (the designation prerequisite).
| field | type | constraints | default | description |
|---|---|---|---|---|
| license_id | string | required | — | Internal ID |
| license_number | string | optional | null | State license number shown in DIFS/NIPR records |
| license_type | enum | `adjuster_for_the_insured` | — | "Adjuster for the Insured" (public adjuster) — represents the insured (cited: https://www.michigan.gov/difs/industry/licensing-ins/adjuster) |
| line_of_authority | string | fixed | `Fire and other hazards` | Public adjuster license carries Fire and other hazards only; may not adjust workers' compensation losses (cited: https://www.licensedanywhere.com/insurance-adjusters/michigan/) |
| status | enum | AC, AR, IN, RV, SC, SE, TE, VS | `IN` | DIFS license status code (cited: https://www.michigan.gov/difs/industry/licensing-ins/adjuster/licensed/license-status-definitions) |
| status_effective_date | date | required | — | Date the status took effect |
| effective_date | date | required | — | License effective date |
| expiration_date | date | required | Mar 31 of current cycle | Michigan adjuster licenses expire annually on March 31 (cited: https://nipr.com/licensing-center/state-requirements/michigan-resident-renewal-individual) |
| application_expires_at | datetime | nullable | null | 180 days after NIPR ERL application entry; exam must be passed within 180 days or a new application + fee is required (cited: https://www.michigan.gov/difs/industry/licensing-ins/adjuster/general-info/how-to-become-licensed-as-an-adjuster-for-the-insured) |
| renewal_window_open | date | derived | Feb 1 | Annual renewal window open date (cited: renewal-info page) |
| renewal_window_close | date | derived | Mar 31 | Annual renewal window close date |

### license_verification
A snapshot of a NIPR PDB-style lookup ("Verify existing licenses", cited: https://nipr.com/licensing/verify-existing-licenses; DIFS "Locate a License").
| field | type | constraints | default | description |
|---|---|---|---|---|
| verification_id | string | required | — | Internal ID |
| candidate_id | string | FK | — | Owner |
| npn | string | required | — | Key queried |
| verified_at | datetime | required | now | When lookup ran |
| records | array[license_record] | required | [] | License records returned (state, license_type, status, expiration) |
| verified_status | enum | `active` / `not_active` / `not_found` | — | Derived: `active` if any record has status AC and license_type adjuster_for_the_insured |

license_record shape: `{ state: "MI", license_type: "Adjuster for the Insured", status: "AC", effective_date, expiration_date }`.

### program_enrollment
Enrollment in the NAPIA/The Institutes CPPA program.
| field | type | constraints | default | description |
|---|---|---|---|---|
| enrollment_id | string | required | — | Internal ID |
| candidate_id | string | FK | — | Owner |
| target_designation | enum | `CPPA` | `CPPA` | Certificate in Professional Public Adjusting — NAPIA designation administered by The Institutes (cited: NAPIA certification page) |
| status | enum | `draft`, `enrolled`, `active`, `completed`, `expired` | `draft` | Lifecycle status |
| enrolled_at | datetime | required on enroll | — | Timestamp enrollment finalized |
| target_window | exam_window_id | FK | null | Assigned quarterly exam window (see month-end cutoff rule) |
| enrollment_cutoff | date | required on enroll | last day of month preceding target window open | Workspace policy derived from The Institutes' "purchase before the exam window opens" rule |
| courses_required | int | fixed | 4 | 3 core courses + ethics (cited: SPPA page "Total Requirements: 4") |
| credits_expire_on | date | computed | exam completion + 10 years (for credits earned ≥ Jul 1, 2026) | Course credits expire 10 years from exam completion; the designation itself never expires (cited: https://web.theinstitutes.org/exam-information) |

### course
A designation course.
| field | type | constraints | default | description |
|---|---|---|---|---|
| course_code | enum | `AIC_304`, `AINS_101`, `SPPA_300`, `ETHICS` | — | Course identifiers (cited: SPPA page) |
| title | string | required | — | e.g., "Navigating Claims as a Public Adjuster" |
| materials_price_usd | number | required | see Reference Data | Materials: $389 for SPPA 300 (cited: SPPA page "Buy Materials $389") |
| exam_fee_standard_usd | number | required | see Reference Data | Standard exam fee $319–$399 (cited: SPPA page) |
| exam_fee_early_usd | number | required | standard − $80 | Early purchase before window opens saves up to $80 (cited: https://web.theinstitutes.org/exam-information) |
| typical_weeks | string | required | `4-6` | Average course duration (cited: SPPA page) |
| required_for | enum[] | required | CPPA → all four | Which designation the course credits toward |
| assignments | array[assignment] | required | see Reference Data | SPPA 300: 7 assignments with minutes (cited: SPPA 300 course page) |

### exam_window
A The Institutes quarterly testing window.
| field | type | constraints | default | description |
|---|---|---|---|---|
| window_id | string | required | — | e.g., `2026_Q1` |
| quarter | enum | Q1–Q4 | — | |
| opens | date | required | see Reference Data | Q1 Jan 15, Q2 Apr 15, Q3 Jul 15, Q4 Oct 15 |
| closes | date | required | see Reference Data | Q1 Mar 15, Q2 Jun 15, Q3 Sep 15, Q4 Dec 15 |
| closes_at | datetime | required | closes 23:59 ET | Exams must be completed by 11:59 p.m. ET on final day; windows closing on a weekend extend to next business day (cited: https://web.theinstitutes.org/exam-information) |
| open | bool | derived | — | Whether now ∈ [opens, closes_at] |

### state_exam
The Michigan public adjuster exam scheduled via PSI.
| field | type | constraints | default | description |
|---|---|---|---|---|
| exam_id | string | required | — | Internal ID |
| candidate_id | string | FK | — | Owner |
| exam_name | string | fixed | `Adjuster for the Insured (Public Adjuster)` | DIFS exam line for public adjusters (cited: https://www.michigan.gov/difs/industry/licensing-ins/examinations) |
| total_questions | int | fixed | 100 | Michigan adjuster exams: 100 questions (cited: https://www.adbanker.com/licensing-requirements/insurance/michigan/insurance-adjuster/) |
| time_limit_minutes | int | fixed | 120 | 2 hours (cited: adbanker table; https://www.scribd.com/document/849475580/) |
| passing_score_pct | int | fixed | 71 | Public Adjuster exam cut score published at 71% (cited: https://www.testivity.com/insurance/michigan/adjuster/licensing-guide/) |
| fee_usd | number | fixed | 41 | PSI exam fee (cited: https://www.xcelsolutions.com/michigan/insurance-license/requirements) |
| scheduled_at | datetime | required | — | Reservation via https://test-takers.psiexams.com/midifs or 855-579-4639 |
| confirmation_number | string | required | — | PSI confirmation number issued at registration (cited: https://www.michiganschoolofinsurance.com/pages/examination-process) |
| result | enum | `pass` / `fail` / `no_show` / null | null | Score report marks "pass or fail" immediately (cited: adbanker) |
| score_pct | number | nullable | null | Raw result |
| taken_at | datetime | nullable | null | |

### institutes_exam
A registered The Institutes virtual exam for a course in a window.
| field | type | constraints | default | description |
|---|---|---|---|---|
| registration_id | string | required | — | Internal ID |
| enrollment_id | string | FK | — | Owner enrollment |
| course_code | enum | required | — | Course examined |
| window_id | string | FK | required | Registered window |
| purchased_at | datetime | required | — | Purchase timestamp (early vs standard fee computed from this vs window opens) |
| fee_usd | number | required | — | Standard $319–$399; early $80 off; retake same window $80 off |
| status | enum | `registered`, `transferred`, `passed`, `failed`, `expired` | `registered` | Lifecycle |
| attempt_number | int | default 1 | — | Attempts in 12-month period (max 4) |
| score_pct | number | nullable | null | 70% or above passes (cited: exam-information) |
| completed_at | datetime | nullable | null | Immediate pass/non-pass notification; student record updates within 48 hours (cited: exam-information) |

### study_material
A tracked study asset per course.
| field | type | constraints | default | description |
|---|---|---|---|---|
| material_id | string | required | — | Internal ID |
| course_code | enum | required | — | Owner course |
| material_type | enum | `online_course`, `printable_study_outline`, `practice_quiz`, `mobile_app`, `flashcards`, `simulated_exam` | — | Materials included with course purchase (cited: https://web.theinstitutes.org/course/sppa/navigating-claims-public-adjuster) |
| status | enum | `not_started`, `in_progress`, `completed` | `not_started` | |
| notes | text | optional | — | User notes on printable outline |

### study_activity
A logged study event (assignment, quiz, simulated exam).
| field | type | constraints | default | description |
|---|---|---|---|---|
| activity_id | string | required | — | Internal ID |
| course_code | enum | required | — | |
| activity_type | enum | `assignment`, `practice_quiz`, `simulated_exam`, `flashcard_session` | — | |
| assignment_number | int | nullable | — | SPPA 300 assignments 1–7 (cited: SPPA 300 course page) |
| score_pct | number | nullable | — | Quiz/simulated exam score |
| completed_at | datetime | required | now | |

### checklist_item
A prerequisite-checklist row.
| field | type | constraints | default | description |
|---|---|---|---|---|
| item_id | string | required | — | e.g., `license_active`, `state_exam_passed`, `course_AIC_304`, `course_ETHICS`, `enrollment_complete` |
| category | enum | `license`, `education`, `exam`, `enrollment` | — | |
| label | string | required | — | Human-readable requirement |
| required | bool | fixed true | true | |
| status | enum | `not_satisfied`, `satisfied`, `waived` | `not_satisfied` | |
| satisfied_at | datetime | nullable | null | |

## 4. Tools
All source operations trace to real NIPR/DIFS/PSI/The Institutes operations; the environment exposes a curated surface (15 tools) covering the four core use cases plus necessary recovery paths. Excluded as peripheral/redundant: NIPR address/name change forms, DIFS contract revisions, refunds, catastrophe (emergency) licensing, document requests (certification letters, duplicate licenses), and The Institutes' discount tiers for students/military (50% off) — noted only in Reference Data.

### Enrollment & program
1. **create_candidate** — Core: onboarding. Creates a `candidate` (validates age ≥ 18 per Michigan license requirement). Params: full_name, date_of_birth, email, npn (optional), michigan_system_id (optional). Returns: candidate object. Errors: under 18.
2. **enroll_program** — Core: enrollment. Creates a `program_enrollment` for target_designation=CPPA. Determines target window: the next window whose **open date is at least one full month after enrollment** (i.e., enrollment must complete by the **end of the month before** the window opens — month-end cutoff, mirroring The Institutes' "purchase before the exam window opens" for the $80 discount and day-one access). If today > cutoff for the next window, assigns the following window and notes the missed cutoff. Params: candidate_id, target_window (optional override). Returns: enrollment with assigned window, cutoff date, early-purchase fee savings. Errors: candidate not eligible (no candidate record); target window already open (must pick a future window).
3. **purchase_course_materials** — Core: study-material tracking/enrollment. Purchases materials for a course ($389 for SPPA 300; reference table for others) and materializes the six `study_material` rows. Params: enrollment_id, course_code. Returns: materials manifest. Errors: enrollment not active; course already purchased.

### License standing (prerequisite verification)
4. **verify_license_standing** — Core: prerequisite checklist. Performs a NIPR PDB-style lookup by NPN (cited: https://nipr.com/licensing/verify-existing-licenses; https://nipr.com/licensing-center/look-up-a-national-producer-number). Returns a `license_verification` with the license records and derived verified_status. Params: candidate_id. Errors: candidate has no NPN; record not found (verified_status = not_found).
5. **update_license** — Core: prerequisite checklist. Records/updates the candidate's Michigan license attributes (license_number, status, effective/expiration dates, 7-digit system ID). Params: candidate_id, license_number, status, effective_date, expiration_date, application_expires_at (optional), michigan_system_id (optional). Returns: michigan_license. Errors: invalid status code.
6. **apply_for_license** — Core: enrollment path for unlicensed candidates. Simulates the NIPR ERL application: sets application_expires_at = now + 180 days, records the $15 license fee + $5 NIPR transaction fee (resident; cited: how-to-become-licensed page). Params: candidate_id, application_date (default now). Returns: application record. Errors: license already active; an active application exists.
7. **renew_license** — Core: keeping prerequisite valid; recovery path. Simulates DIFS Licensing Express annual renewal: only valid Feb 1–Mar 31; applies $5 fee; advances expiration to next Mar 31; status → AC. Params: candidate_id. Errors: outside renewal window; status not renewable (e.g., RV — revoked requires administrative process).

### Exam scheduling (state layer)
8. **schedule_state_exam** — Core: exam scheduling. Books a PSI reservation (online https://test-takers.psiexams.com/midifs or phone 855-579-4639), charges the $41 fee, returns a `state_exam` with a generated PSI-style confirmation number. Params: candidate_id, scheduled_at, test_center (optional string, default "Virtual/PSI site"). Errors: no license application or application expired (>180 days); conflict with existing exam.
9. **record_state_exam_result** — Core: verifying effect. Records pass/fail and score from the immediate score report (cited: adbanker exam procedures). On pass: unlocks license application/AC status path and satisfies `state_exam_passed` checklist item. On fail: candidate may schedule again (new reservation + fee). Params: state_exam_id, result, score_pct. Errors: exam not scheduled; result already recorded.
10. **confirm_license_active** — Core: prerequisite verification. Transition helper: after a passed state exam and successful application, sets michigan_license.status = AC, satisfies `license_active` checklist item, and writes a `license_verification` snapshot with verified_status = active. Params: candidate_id, license_number, effective_date, expiration_date (default next Mar 31). Errors: state exam not passed; application expired.

### Exam scheduling (designation layer)
11. **register_institutes_exam** — Core: exam scheduling. Registers a course exam in a window. Early fee (standard − $80) applies if purchased before the window opens; otherwise standard fee ($399 default; reference table). Enforces: max 4 unique exams per window (retakes excluded) and max 4 attempts per course in 12 months (cited: exam-information; https://web.theinstitutes.org/after-exam-day). Params: enrollment_id, course_code, window_id, purchase_now (bool default true). Returns: institutes_exam. Errors: window closed; attempt cap exceeded; course materials not purchased (recommended but not required in real process — the workspace warns, does not block).
12. **transfer_institutes_exam** — Core: recovery path. Transfers a registered exam to the next window; non-refundable $95 fee; request must be made by 6 p.m. on the last business day of the testing window (cited: exam-information). Params: registration_id. Returns: updated registration with new window. Errors: window already closed (deadline passed); exam already taken.
13. **record_institutes_exam_result** — Core: verifying effect. Records score; pass = ≥ 70%. On pass: course credit earned, student record updates within 48 hours; if course is SPPA_300, marks CPPA designation as achieved (cited: "By completing the SPPA 300 exam, you will earn the CPPA" — SPPA page). On fail: unlock retake — retake once in the same window at $80 off standard, max 2 attempts per window / 4 per 12 months; if the exam window closes before completion, the exam is removed and must be re-registered and paid for (cited: exam-information). Params: registration_id, score_pct, completed_at (default now). Errors: registration not in registered/transferred status; score outside 0–100.

### Study-material tracking
14. **record_study_progress** — Core: study-material tracking. Logs a `study_activity` (assignment completion, practice-quiz score, simulated-exam score, flashcard session) and advances `study_material` status. Practice quizzes can be taken as many times as wanted; the simulated exam is timed and may be taken **only once** (cited: SPPA 300 course page). Params: enrollment_id, course_code, activity_type, assignment_number (nullable), score_pct (nullable). Returns: activity + updated material statuses. Errors: simulated exam already taken for that course.
15. **get_progress_dashboard** — Core: overview. Returns the candidate's full status: license standing + latest verification, enrollment + target window + cutoff, checklist with satisfied/not-satisfied items, upcoming/registered state and Institutes exams, and per-course study progress. Params: candidate_id. Returns: dashboard object.

## 5. State & Rules

### Michigan license lifecycle (DIFS/NIPR)
- Status codes and meanings (cited: https://www.michigan.gov/difs/industry/licensing-ins/adjuster/licensed/license-status-definitions):
  - **AC (Active)** — in good standing. **AR (Application Required)** — new application + fee required to reinstate; up to 12 months from loss of qualification, else becomes Inactive. **IN (Inactive)** — no longer eligible; must reapply and reexamine. **RV (Revoked)** — disciplinary; no longer fit/proper. **SC (Suspended for Compliance)** — disciplinary for a specific length of time. **SE (Suspended for Education)** — 90-day education suspension (applies to producers/solicitors, not adjusters); may service existing business only. **TE (Terminated for Education)** — after 90 days without credits. **VS (Voluntary Surrender)** — e.g., retirement.
- **Prerequisite rule**: `license_active` is satisfied only when a verification snapshot shows status **AC** for license_type `adjuster_for_the_insured` with no expiration date passed. Any other status → prerequisite not satisfied; the checklist explains the meaning (e.g., AR = reapply within 12 months).
- **Annual renewal**: licenses expire **March 31**; renewal portal open **February 1 – March 31**; fee **$5**; **no CE requirement for Michigan adjusters** (cited: https://nipr.com/licensing-center/state-requirements/michigan-resident-renewal-individual; https://adjusterpro.com/michigan-adjuster-continuing-education/). Licenses not renewed by March 31 are cancelled (cited: Eberl/DIFS renewal notices). The workspace surfaces a renewal alert within the Feb 1–Mar 31 window and blocks `renew_license` outside it.
- **180-day application validity**: the ERL application is valid 180 days from entry; if the exam is not passed within that period, the applicant must submit a new application and fee and reschedule the exam (cited: how-to-become-licensed-as-an-adjuster-for-the-insured). The workspace hard-fails `schedule_state_exam` once application_expires_at passes.

### Designation program (The Institutes)
- **Program composition**: CPPA requires 4 courses — AIC 304, AINS 101, SPPA 300, and the free Ethics course ("Ethical Decision Making in Risk and Insurance", required for all designations). SPPA = the same 4 courses. **Completing the SPPA 300 exam awards the CPPA certificate** (cited: SPPA designation page and SPPA 300 course page).
- **Quarterly exam windows** (all times ET; weekend closures extend to next business day):
  - Q1: Jan 15 – Mar 15; Q2: Apr 15 – Jun 15; Q3: Jul 15 – Sep 15; Q4: Oct 15 – Dec 15 (cited: https://web.theinstitutes.org/exam-information).
  - Exam format: **50 questions / 65 minutes / 70% minimum passing score**; pass/non-pass notified immediately; student record updates within 48 hours.
  - Purchase **before the window opens** saves up to **$80** and grants access from the first day of the window.
  - If the exam is not completed by the 11:59 p.m. ET deadline, it is **removed from the account**; the candidate must register and pay again.
  - **Retakes**: retake once in the same testing window ($80 off standard if retaken in the same window); max **2 attempts per window** and max **4 attempts per 12 months** per exam; max **4 unique exams purchased per window** (retakes excluded).
  - **Transfers**: to the next window for a **non-refundable $95 fee**, requested by **6 p.m. on the last business day of the testing window**.
  - **Credit expiration**: credits earned on/after Jul 1, 2026 expire **10 years from exam completion**; the designation itself never expires.
- **Month-end enrollment cutoff** (workspace rule, grounded in the early-purchase rule): to be assigned to window W, `program_enrollment.enrolled_at` must be on or before the **last calendar day of the month preceding W.opens** (e.g., Q1 Jan 15 → enroll by Dec 31). Enrollment after that cutoff is assigned to the next window and the candidate loses the early-purchase fee for W. This operationalizes the real "purchase before the exam window opens to save $80" requirement and gives the workspace a concrete temporal constraint.

### Cross-entity rules
- A candidate cannot register an Institutes exam for a course before purchasing materials (warn-only; real process allows separate purchase).
- `confirm_license_active` requires `state_exam.result = pass`; otherwise the license cannot become AC.
- The dashboard blocks "designation complete" until all four course exams pass (SPPA 300 last), all checklist `license`/`exam`/`enrollment` items satisfied, and the license status is AC at the time of the final result.

## 6. Reference Data

### Courses (cited: https://web.theinstitutes.org/designations/senior-professional-public-adjuster; SPPA 300 course page)
| code | title | materials | standard exam | early exam | required for |
|---|---|---|---|---|---|
| AIC_304 | Successfully Evaluating Property Claims | $389 | $399 | $319 | SPPA/CPPA |
| AINS_101 | Increasing Your Insurance IQ | $389 | $399 | $319 | SPPA/CPPA |
| SPPA_300 | Navigating Claims as a Public Adjuster | $389 | $399 | $319 | SPPA/CPPA (exam = CPPA) |
| ETHICS | Ethical Decision Making in Risk and Insurance | $0 (free) | $0 | $0 | SPPA/CPPA |

### SPPA 300 assignments (cited: SPPA 300 course page)
| # | title | minutes |
|---|---|---|
| 1 | The Evolving Role of the Claims Professional | 30 |
| 2 | Assessing, Investigating, and Documenting Claims | 35 |
| 3 | Making Final Claims Determinations | 20 |
| 4 | Settling, Negotiating, and Litigating Claims | 30 |
| 5 | Leveraging Claims Data | 25 |
| 6 | Confronting Insurance Fraud | 15 |
| 7 | Making Ethical Claims Decisions | 30 |

### Exam windows (cited: exam-information)
| window | opens | closes (11:59 p.m. ET) |
|---|---|---|
| Q1 | Jan 15 | Mar 15 |
| Q2 | Apr 15 | Jun 15 |
| Q3 | Jul 15 | Sep 15 |
| Q4 | Oct 15 | Dec 15 |

### Michigan license status codes (cited: DIFS License Status Definitions)
| code | meaning | prerequisite? |
|---|---|---|
| AC | Active — good standing | ✅ yes |
| AR | Application Required (reapply within 12 months) | no |
| IN | Inactive — reapply + reexamine | no |
| RV | Revoked (disciplinary) | no |
| SC | Suspended for Compliance (disciplinary, timed) | no |
| SE | Suspended for Education (90 days; producer/solicitor) | no |
| TE | Terminated for Education | no |
| VS | Voluntary Surrender (e.g., retirement) | no |

### Michigan state exam (cited: DIFS Examinations page; adbanker; testivity)
| exam | code | questions | time | pass |
|---|---|---|---|---|
| Adjuster for the Insured (Public Adjuster) | PSI MI line | 100 | 2 hrs | 71% |
| Independent Adjuster (no WC authority) | 16-71 | 100 | 2 hrs | 70% |
| Independent Adjuster (with WC authority) | 16-72 | 100 | 2 hrs | 68% |

### Study material types (cited: SPPA 300 course page)
`online_course`, `printable_study_outline`, `mobile_app`, `practice_quiz`, `flashcards`, `simulated_exam` (timed, once).

### Prerequisite checklist template
`license_active` (license), `state_exam_passed` (exam), `enrollment_complete` (enrollment), `course_AIC_304` (education), `course_AINS_101` (education), `course_ETHICS` (education), `course_SPPA_300` (education).

## 7. Response Examples

### enroll_program (with cutoff applied)
```json
{
  "enrollment_id": "ENR-2026-001",
  "candidate_id": "C-1042",
  "target_designation": "CPPA",
  "status": "enrolled",
  "enrolled_at": "2025-12-20T09:14:00Z",
  "target_window": { "window_id": "2026_Q1", "quarter": "Q1", "opens": "2026-01-15", "closes": "2026-03-15", "closes_at": "2026-03-15T23:59:00-04:00" },
  "enrollment_cutoff": "2025-12-31",
  "early_purchase_eligible": true,
  "courses_required": 4,
  "credits_expire_on": null
}
```
(Window dates and early-purchase rule cited: https://web.theinstitutes.org/exam-information.)

### verify_license_standing (NIPR PDB-style)
```json
{
  "verification_id": "VER-88",
  "candidate_id": "C-1042",
  "npn": "1234567",
  "verified_at": "2025-12-20T09:16:00Z",
  "verified_status": "active",
  "records": [
    { "state": "MI", "license_type": "Adjuster for the Insured", "status": "AC", "effective_date": "2024-04-01", "expiration_date": "2026-03-31" }
  ]
}
```
(Lookup operation cited: https://nipr.com/licensing/verify-existing-licenses; status codes cited: DIFS License Status Definitions; annual Mar 31 expiration cited: NIPR Michigan resident renewal page.)

### schedule_state_exam (PSI reservation)
```json
{
  "exam_id": "SE-301",
  "candidate_id": "C-1042",
  "exam_name": "Adjuster for the Insured (Public Adjuster)",
  "total_questions": 100,
  "time_limit_minutes": 120,
  "passing_score_pct": 71,
  "fee_usd": 41,
  "scheduled_at": "2026-01-10T10:00:00-05:00",
  "confirmation_number": "MI-492013",
  "result": null
}
```
(Scheduling channels and confirmation cited: https://www.michigan.gov/difs/industry/licensing-ins/examinations — "online at https://test-takers.psiexams.com/midifs" / phone 855-579-4639; fee $41 cited: xcelsolutions; 100q/2hr/71% cited: adbanker/testivity.)

### register_institutes_exam (early purchase)
```json
{
  "registration_id": "REG-7712",
  "enrollment_id": "ENR-2026-001",
  "course_code": "SPPA_300",
  "window_id": "2026_Q1",
  "purchased_at": "2026-01-05T12:00:00Z",
  "purchased_before_window": false,
  "fee_usd": 399,
  "status": "registered",
  "attempt_number": 1,
  "attempts_in_12_months": 1
}
```
"purchased_before_window": true would yield `"fee_usd": 319` and window access from day one (cited: "Purchase before the exam window opens to save up to $80 per exam" — exam-information).

### record_institutes_exam_result (pass)
```json
{
  "registration_id": "REG-7712",
  "course_code": "SPPA_300",
  "score_pct": 86,
  "passed": true,
  "completed_at": "2026-02-10T14:02:00Z",
  "course_credit_earned": true,
  "cppa_designation_earned": true,
  "student_record_update": "within 48 hours",
  "retake_available": false
}
```
(Pass threshold 70%, immediate notification, 48-hour record update cited: exam-information; CPPA earned by completing SPPA 300 exam cited: SPPA page.)

### record_institutes_exam_result (fail + retake path)
```json
{
  "registration_id": "REG-7712",
  "course_code": "SPPA_300",
  "score_pct": 64,
  "passed": false,
  "completed_at": "2026-02-10T14:02:00Z",
  "retake_available": true,
  "retake_same_window_fee_usd": 319,
  "attempts_remaining_this_window": 1,
  "attempts_remaining_12_months": 3
}
```
(Retake once per window, $80 off same window, max 2/window, max 4/12 months cited: exam-information and https://web.theinstitutes.org/after-exam-day.)

### get_progress_dashboard
```json
{
  "candidate_id": "C-1042",
  "license": { "npn": "1234567", "license_number": "MI-PA-99821", "status": "AC", "expiration_date": "2026-03-31", "renewal_window": { "opens": "2026-02-01", "closes": "2026-03-31" } },
  "enrollment": { "enrollment_id": "ENR-2026-001", "target_designation": "CPPA", "status": "enrolled", "target_window": "2026_Q1", "cutoff": "2025-12-31" },
  "checklist": [
    { "item_id": "license_active", "category": "license", "status": "satisfied", "satisfied_at": "2025-12-20T09:16:00Z" },
    { "item_id": "state_exam_passed", "category": "exam", "status": "satisfied", "satisfied_at": "2025-11-02T15:30:00Z" },
    { "item_id": "course_AIC_304", "category": "education", "status": "satisfied" },
    { "item_id": "course_AINS_101", "category": "education", "status": "satisfied" },
    { "item_id": "course_ETHICS", "category": "education", "status": "not_satisfied" },
    { "item_id": "course_SPPA_300", "category": "education", "status": "in_progress" }
  ],
  "exams": [
    { "type": "institutes", "course_code": "SPPA_300", "window_id": "2026_Q1", "status": "registered", "score_pct": null }
  ],
  "study_progress": {
    "SPPA_300": { "materials_purchased": true, "assignments_completed": "5/7", "practice_quiz_avg": 82, "simulated_exam": { "status": "not_taken", "attempts_used": 0 } }
  }
}
```
(Renewal window Feb 1–Mar 31 cited: https://www.michigan.gov/difs/industry/licensing-ins/adjuster/licensed/renewal-information-for-adjusters; simulated exam once cited: SPPA 300 course page.)