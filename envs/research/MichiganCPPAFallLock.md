1. **Direction**

A deadline-driven career-development workspace for the **NAPIA Certified Professional Public Adjuster (CPPA)** designation on the Michigan track, built to **lock in a fall (Q4 2026) exam date before July 31, 2026 23:59 ET**. It fills the gap left by `MichiganCPPAWorkspace` (which is an urgency-free, open-ended designation sandbox): here the entire workflow is compressed into an 11-day countdown in which the candidate must verify eligibility (NAPIA membership + Michigan license standing), enroll, register and pay for a course exam in the Fall 2026 administration, and schedule a concrete fall exam date before the deadline.

2. **Overview**

The environment reproduces the public surfaces of the real systems that govern the CPPA path: **NAPIA** (designation program + membership requirement), **The Institutes** (four-course curriculum, quarterly virtual testing windows, exam registration/transfer/retake fees), **NIPR** (Producer Database license-verification lookups and Electronic Resident Licensing application), **PSI** (Michigan "Adjuster for the Insured" exam scheduling), and **Michigan DIFS** (public-adjuster license statuses and renewal). The core resources are: a seeded candidate with an active Michigan public-adjuster license and NAPIA membership; the four-course CPPA catalog; the 2026 exam-administration calendar (Fall 2026 = Oct 15–Dec 15, lock deadline Jul 31); per-course exam registrations with paid fees and a booked exam date; and a terminal `fall_lock` certificate. The scenario clock is **2026-07-20T09:00:00-04:00**; the agent must complete membership + license verification, enrollment, one paid exam registration, and one scheduled fall exam date, then call `lock_fall_exam_date` before the deadline. Recovery paths (license application → PSI exam → activation, and exam transfer to Spring 2027) keep the workspace coherent when a prerequisite fails.

3. **Entities**

All entities below are required by the core use cases. Sources: NAPIA CPPA program (napia.com), The Institutes (theinstitutes.org), NIPR Producer Database (nipr.com), PSI Michigan Candidate Information Bulletin (psiexams.com), Michigan DIFS (michigan.gov/difs); scenario-program policies are marked **[policy]**.

- **candidate** (direct, seeded) — the professional pursuing CPPA; owner of all records. Fields: `candidate_id` (string, immutable), `full_name` (string), `email` (string, valid email), `npn` (string, NIPR National Producer Number used as the license-lookup key), `napia_member_id` (string, NAPIA membership number), `date_of_birth` (string ISO, ≥18). Seeded, never created by tools (mirrors ProSchedulerDC's seeded Fernando pattern).

- **napia_membership** (direct, seeded) — real eligibility gate: the CPPA designation is only open to NAPIA members (NAPIA CPPA program). Fields: `member_id` (string), `full_name` (string), `status` (string: active | lapsed | expired), `member_since` (date), `expires_on` (date). Only `active` satisfies the `napia_member` checklist item.

- **michigan_license** (direct, seeded active) — the Michigan DIFS public-adjuster license ("Adjuster for the Insured"). Fields: `license_number` (string, e.g. MI-PA-11234), `license_type` (fixed `adjuster_for_the_insured`), `line_of_authority` (fixed `Fire and Other Hazards`), `status` (DIFS code: AC, AR, IN, RV, SC, SE, TE, VS), `status_effective_date` (ISO), `effective_date` (ISO), `expiration_date` (ISO; annual Mar 31), `renewal_window_open` (derived Feb 1), `renewal_window_close` (derived Mar 31), `application_expires_at` (ISO, null after issuance; when set, exactly 180 days after the NIPR application date).

- **license_verification** (direct, snapshot) — a NIPR PDB-style record set produced by `verify_michigan_license_standing` and `confirm_license_active`. Fields: `verification_id`, `candidate_id`, `npn`, `verified_at`, `records` (list of {state, license_type, line_of_authority, status, effective_date, expiration_date}), `verified_status` (active | not_active | not_found).

- **state_exam** (direct, recovery path) — the Michigan PSI exam reservation. Fields: `exam_id`, `candidate_id`, `exam_name` (fixed `Adjuster for the Insured (Public Adjuster)`), `total_questions` (fixed 100), `time_limit_minutes` (fixed 120), `passing_score_pct` (fixed 71), `fee_usd` (fixed 41), `test_center` (default `Virtual/PSI site`), `scheduled_at` (ISO future), `confirmation_number` (PSI-style), `result` (pass|fail|no_show, null), `score_pct` (float, null), `taken_at` (ISO, null).

- **program_enrollment** (direct) — enrollment in the NAPIA CPPA program for the Fall 2026 administration; also carries the lock state. Fields: `enrollment_id`, `candidate_id`, `target_designation` (fixed CPPA), `target_administration` (fixed `2026_Q4`), `status` (enrolled | active | completed), `enrolled_at` (ISO), `lock_deadline` (fixed `2026-07-31T23:59:59-04:00`) **[policy]**, `courses_required` (fixed 4), `fall_exam_locked` (bool, default false), `locked_exam_date` (ISO, null), `locked_at` (ISO, null), `credits_expire_on` (ISO, null until completion).

- **prerequisite_checklist_item** (indirect) — the checklist rows whose statuses summarize progress. Fields: `item_id` (napia_member, michigan_license_active, state_exam_passed, enrollment_complete, course_AINS_101, course_SPPA_300, course_AIC_304, course_ETHICS, fall_exam_locked), `category` (eligibility | license | enrollment | education | commitment), `label` (string), `required` (fixed true), `status` (not_satisfied | satisfied | in_progress | waived), `satisfied_at` (ISO, null).

- **course** (reference) — the four CPPA courses from the The Institutes catalog (as established in the adjacent CPPA reference data). Fields: `course_code` (AINS_101, SPPA_300, AIC_304, ETHICS), `title`, `materials_price_usd` (389 paid, 0 ETHICS), `exam_fee_standard_usd` (399 paid, 0 ETHICS), `exam_fee_early_usd` (319 paid, 0 ETHICS), `typical_weeks`, `assignments` (list of {assignment_number, title, minutes}; SPPA_300 has 7, others empty).

- **exam_administration** (reference) — The Institutes quarterly testing windows. Fields: `administration_id` (2026_Q1…2026_Q4), `season` (Winter|Spring|Summer|Fall), `opens` (ISO), `closes` (ISO), `closes_at` (ISO at 23:59 ET; weekend closure extends to next business day), `lock_deadline` (ISO, only for Fall 2026: `2026-07-31T23:59:59-04:00`) **[policy]**, `open` (derived bool).

- **exam_registration** (direct) — a registered, paid course exam in an administration. Fields: `registration_id`, `enrollment_id`, `course_code`, `administration_id`, `fee_usd` (319 early / 399 standard / 0 ETHICS), `paid_at` (ISO), `confirmation_number` (The Institutes-style), `status` (registered | scheduled | passed | failed | transferred | expired), `exam_date` (ISO, null until scheduled), `exam_slot_id` (string, null), `score_pct` (float, null), `completed_at` (ISO, null), `attempt_number` (int), `attempts_in_12_months` (int).

- **exam_slot** (indirect) — virtual proctored exam start times inside the Fall 2026 administration. Fields: `slot_id`, `administration_id`, `course_code`, `date` (ISO within Oct 15–Dec 15), `start_time_et` (10:00 | 13:00 | 16:00 weekdays; 10:00 select Saturdays), `seats_total` (int), `seats_available` (int), `status` (open | taken).

- **study_material** (indirect) — per-course trackable materials created by purchase. Fields: `material_id`, `course_code`, `material_type` (online_course | printable_study_outline | practice_quiz | mobile_app | flashcards | simulated_exam), `status` (not_started | in_progress | completed), `notes` (string, null).

- **study_activity** (indirect) — logged study events feeding material status. Fields: `activity_id`, `course_code`, `activity_type` (assignment | practice_quiz | simulated_exam | flashcard_session), `assignment_number` (int, 1–7, SPPA_300 only), `score_pct` (float, null), `completed_at` (ISO).

- **fall_lock** (direct) — the terminal commitment certificate. Fields: `lock_id`, `candidate_id`, `locked` (bool), `locked_at` (ISO), `deadline` (fixed `2026-07-31T23:59:59-04:00`), `exam_date` (ISO), `course_code` (string), `confirmation_number` (string), `prerequisites_met` (list of checklist item_ids satisfied at lock time).

4. **Tools**

23 tools (≤30). Every tool either discovers a valid input/identifier, advances core state, verifies an effect, or provides recovery. Excluded as redundant/peripheral vs. the source systems: the full NIPR PDB 50-state lookup matrix and PDB report-buying flow; The Institutes' course-catalog admin, refunds, and grade-report APIs; PSI's full appointment reschedule/cancel suite (only the reservation + result path is needed); NAPIA's member directory search and dues-payment API; DIFS Licensing Express renewal (recorded once as reference, no renewal tool needed in an 11-day window).

- **get_program_requirements** — Discovery. Returns the NAPIA CPPA designation requirements, the Michigan licensing path, the 2026 administration calendar with the Fall 2026 lock deadline and early-fee cutoff, course/exam fees, and passing standards. Params: none. Returns `requirements` object (see Response Examples). No errors.

- **get_candidate_profile** — Discovery of valid inputs. Returns the seeded candidate identity (`candidate_id`, `full_name`, `email`, `npn`, `napia_member_id`) plus current membership/license summary flags. Params: none. Errors: none.

- **verify_napia_membership** — Verify eligibility input. Validates membership by `member_id` (defaults to the candidate's). If active and unexpired, sets `napia_member` satisfied at now; otherwise not_satisfied. Returns the membership record. Errors: MEMBER_NOT_FOUND, MEMBERSHIP_LAPSED.

- **verify_michigan_license_standing** — Verify license input. Runs a NIPR PDB-style lookup by `npn` (defaults to candidate's). `verified_status` = active if any MI `adjuster_for_the_insured` record has status AC and expiration_date after verified_at; not_active if records exist but none qualify; not_found otherwise. Satisfies/unsatisfies `michigan_license_active`. Returns the verification snapshot. Errors: NPN_MISSING.

- **get_prerequisite_checklist** — Verify. Returns all checklist rows with status and satisfied_at. Params: none. Read-only.

- **enroll_cppa_program** — Advance. Enrolls in the CPPA program for `2026_Q4`. Requires NAPIA membership active. Creates `program_enrollment` (status enrolled, lock_deadline set) and satisfies `enrollment_complete`. Returns the enrollment. Errors: NAPIA_MEMBERSHIP_REQUIRED, ALREADY_ENROLLED.

- **get_enrollment** — Verify. Returns the enrollment object including lock fields. Errors: ENROLLMENT_NOT_FOUND.

- **list_course_catalog** — Discovery of `course_code` inputs. Returns the four courses with fees and assignment counts. Read-only.

- **purchase_course_materials** — Advance. Charges `materials_price_usd`, creates six `study_material` rows (all not_started), sets enrollment status active, marks `course_<code>` in_progress. Errors: ENROLLMENT_REQUIRED, COURSE_ALREADY_PURCHASED.

- **log_study_activity** — Advance. Logs assignment/practice_quiz/simulated_exam/flashcard_session; advances material statuses (SPPA_300: all 7 assignments complete the online_course; simulated_exam is single-use). Errors: SIMULATED_EXAM_ALREADY_TAKEN, INVALID_ASSIGNMENT, MATERIALS_NOT_PURCHASED.

- **get_study_progress** — Verify. Per-course progress (materials purchased, assignments x/7, practice-quiz average, simulated-exam status). Read-only.

- **apply_for_michigan_license** — Recovery. Simulates the NIPR Electronic Resident Licensing application: sets `application_expires_at` = now + 180 days, status IN, fees $15 license + $5 NIPR. Refuses if an active application or an AC license exists. Errors: ACTIVE_APPLICATION_EXISTS, ALREADY_LICENSED.

- **schedule_state_exam** — Recovery. Books a PSI reservation (fixed 100 questions / 120 min / 71% / $41) at `scheduled_at` (future); requires a valid application (`application_expires_at` in future) and no outstanding exam. Returns PSI-style confirmation. Errors: APPLICATION_EXPIRED, EXAM_ALREADY_SCHEDULED, PAST_APPOINTMENT.

- **record_state_exam_result** — Recovery. Records pass/fail/no_show; pass requires score ≥71 and satisfies `state_exam_passed`. Errors: EXAM_RESULT_ALREADY_RECORDED, SCORE_INCONSISTENT.

- **confirm_license_active** — Recovery. With a passed state exam and valid application, sets the license AC with `license_number`/`effective_date`/`expiration_date`, clears `application_expires_at`, satisfies `michigan_license_active`, writes an active verification snapshot. Errors: STATE_EXAM_NOT_PASSED, APPLICATION_EXPIRED.

- **register_fall_exam** — Advance (core). Registers one course exam in `2026_Q4` and charges the fee: early $319 (paid on/before 2026-07-31), standard $399, $0 ETHICS. Requires enrollment, license standing active (or application on file), course not already passed, <4 course attempts in 12 months, and no duplicate registration for the course+administration. Creates `exam_registration` status registered with confirmation. Errors: DEADLINE_PASSED, LICENSE_NOT_ACTIVE, COURSE_ALREADY_PASSED, ATTEMPT_LIMIT_REACHED, ALREADY_REGISTERED, WINDOW_CLOSED.

- **get_fall_exam_availability** — Discovery. Returns open `exam_slot`s in `2026_Q4` for a course: dates (Oct 15–Dec 15), start times ET, seats. Errors: ADMINISTRATION_CLOSED, COURSE_UNKNOWN.

- **schedule_fall_exam_date** — Advance (core). Books `slot_id` for a registered, paid exam: consumes a seat, sets `exam_date` and status scheduled. The chosen date becomes the candidate's fall exam date. Errors: REGISTRATION_NOT_FOUND, REGISTRATION_NOT_PAID, EXAM_ALREADY_SCHEDULED, SLOT_TAKEN, DATE_OUTSIDE_WINDOW.

- **list_registrations** — Verify. Returns all registrations (course, administration, status, fee, exam_date, confirmation). Read-only.

- **transfer_exam** — Recovery. Moves a registered/scheduled Fall 2026 exam to Spring 2027 for the $95 non-refundable transfer fee; requires request before 6 p.m. ET on the last business day of the Fall 2026 window. Errors: TRANSFER_DEADLINE_PASSED, EXAM_TAKEN, REGISTRATION_NOT_FOUND.

- **record_exam_result** — Advance/Verify. Records a course exam score: pass (≥70) satisfies `course_<code>`; fail returns same-administration retake fee ($319) and remaining attempts; passing SPPA_300 with all other checklist items satisfied completes the designation and sets `credits_expire_on` = completed_at + 10 years (credits earned on/after 2026-07-01). Errors: RESULT_ALREADY_RECORDED, SCORE_OUT_OF_RANGE, WINDOW_CLOSED.

- **get_fall_lock_status** — Verify (dashboard). Materializes expiry for registrations whose window closed without a result, then returns countdown to the deadline, checklist, enrollment, registrations with exam dates, and lock state. Read-only apart from expiry materialization. Errors: none.

- **lock_fall_exam_date** — Advance (terminal). Before the deadline, verifies napia_member, michigan_license_active, enrollment_complete, and ≥1 Fall 2026 registration with status scheduled + paid; creates the `fall_lock` certificate (locked=true, locked_at, exam_date, confirmation_number, prerequisites_met) and satisfies `fall_exam_locked`. Refuses with the first unmet prerequisite (no state change); after 2026-07-31T23:59:59-04:00 refuses DEADLINE_PASSED. Errors: PREREQUISITE_UNMET, DEADLINE_PASSED, NO_SCHEDULED_EXAM.

5. **State & Rules**

- **R1 [policy] Fall lock deadline**: The Fall 2026 administration (`2026_Q4`, window Oct 15–Dec 15) has lock deadline `2026-07-31T23:59:59-04:00` and early-fee cutoff `2026-07-31`. After the deadline, `register_fall_exam`, `schedule_fall_exam_date`, and `lock_fall_exam_date` refuse DEADLINE_PASSED; new registrations must target the Spring 2027 administration. (Scenario policy, modeled on the firm-policy cutoff pattern in AssuranceStaffWorkspace; all times ET.)

- **R2 Eligibility gate**: `enroll_cppa_program` requires verified active NAPIA membership (real: CPPA candidates must be NAPIA members — NAPIA CPPA program).

- **R3 License gate**: `register_fall_exam` requires `verified_status` active (seeded state) or a NIPR application on file with `application_expires_at` in the future. `lock_fall_exam_date` requires active license standing.

- **R4 License lifecycle**: License statuses are DIFS codes (AC active; AR active-retaliatory; IN inactive; RV revoked; SC suspended-complaint; SE suspended-expired; TE terminated; VS void-superseded). Only AC with future expiration satisfies license standing. Annual renewal window Feb 1–Mar 31 (reference; not exercised in the 11-day scenario).

- **R5 NIPR application clock**: `apply_for_michigan_license` sets `application_expires_at` = application_date + 180 days; the PSI exam must be scheduled and taken before expiry (real NIPR/PSI workflow).

- **R6 PSI exam**: fixed 100 questions / 120 minutes / 71% passing / $41 fee for "Adjuster for the Insured (Public Adjuster)" (PSI Michigan Candidate Information Bulletin).

- **R7 Registration state machine**: `registered` (paid) → `scheduled` (exam_date booked) → `passed` | `failed` | `expired`; `registered`/`scheduled` → `transferred` (moved to Spring 2027, $95 fee). Expiry is materialized by `get_fall_lock_status` when the window's `closes_at` passes without a recorded result.

- **R8 Pricing**: materials $389 (paid courses) / $0 (ETHICS); exam standard $399 / early $319 (paid on/before Jul 31) / $0 (ETHICS); transfer $95; same-administration retake $319. Fees are fixed at registration time by `paid_at` vs. the cutoff.

- **R9 Attempts**: pass = score ≥ 70. Max 4 attempts per course in any 12-month rolling period; retake requires a new `register_fall_exam`/transfer and fee.

- **R10 Exam-date rule**: `schedule_fall_exam_date` only accepts slots whose date lies within [2026-10-15, 2026-12-15]; seats are first-come-first-served; one scheduled exam per registration.

- **R11 Study materials**: six material types per purchased course; SPPA_300 has exactly 7 assignments; the simulated exam is single-use per course.

- **R12 Checklist satisfaction**: napia_member ← membership active; michigan_license_active ← license AC + future expiration; state_exam_passed ← PSI pass; enrollment_complete ← enroll_cppa_program; course_<code> ← The Institutes pass; fall_exam_locked ← lock_fall_exam_date.

- **R13 Designation completion**: when SPPA_300 passes and all other checklist items are satisfied, enrollment status → completed and `credits_expire_on` = completed_at + 10 years (for credits earned on/after 2026-07-01).

6. **Reference Data**

- **CPPA course catalog** (source: The Institutes course catalog as reproduced in the adjacent CPPA workspace reference data):
  | code | title | materials | exam std / early | typical |
  |---|---|---|---|---|
  | AINS_101 | Foundations of Insurance | $389 | $399 / $319 | 4–6 wks |
  | SPPA_300 | Succeeding as a Public Adjuster | $389 | $399 / $319 | 6–8 wks, 7 assignments |
  | AIC_304 | Navigating Claims as a Public Adjuster | $389 | $399 / $319 | 4–6 wks |
  | ETHICS | Ethical Decision Making in Insurance | $0 | $0 / $0 | 2–3 wks |

- **2026 exam administrations** (source: The Institutes quarterly testing windows): 2026_Q1 Winter Jan 15–Mar 15; 2026_Q2 Spring Apr 15–Jun 15; 2026_Q3 Summer Jul 15–Sep 15; 2026_Q4 Fall Oct 15–Dec 15 (lock deadline 2026-07-31T23:59:59-04:00 **[policy]**, early-fee cutoff 2026-07-31).

- **PSI Michigan exam facts** (source: PSI Michigan Candidate Information Bulletin): 100 questions, 120 minutes, passing 71%, fee $41.

- **DIFS license status codes** (source: Michigan DIFS): AC, AR, IN, RV, SC, SE, TE, VS.

- **Study material types** (source: The Institutes online courseware): online_course, printable_study_outline, practice_quiz, mobile_app, flashcards, simulated_exam.

- **Fall 2026 virtual exam slots** **[policy times]**: weekdays 10:00 / 13:00 / 16:00 ET; select Saturdays 10:00 ET; 4 seats per slot; seeded across Oct 15–Dec 15.

- **Fees summary**: materials $389/$0; exam $399/$319/$0; transfer $95; NIPR application $15 + $5; PSI exam $41.

7. **Response Examples**

`get_program_requirements`:
```json
{
  "designation": "Certified Professional Public Adjuster (CPPA)",
  "granting_body": "NAPIA",
  "eligibility": ["Active NAPIA membership", "Active Michigan Adjuster for the Insured (Public Adjuster) license"],
  "curriculum": {
    "courses_required": 4,
    "courses": ["AINS_101", "SPPA_300", "AIC_304", "ETHICS"],
    "passing_score_pct": 70
  },
  "fall_2026_administration": {
    "administration_id": "2026_Q4",
    "season": "Fall",
    "window_opens": "2026-10-15",
    "window_closes": "2026-12-15",
    "lock_deadline": "2026-07-31T23:59:59-04:00",
    "early_fee_cutoff": "2026-07-31"
  },
  "fees": {
    "materials_paid_course_usd": 389,
    "exam_standard_usd": 399,
    "exam_early_usd": 319,
    "transfer_usd": 95,
    "nipi_application_usd": 15,
    "nipi_transaction_usd": 5,
    "psi_state_exam_usd": 41
  },
  "michigan_license_path": {
    "exam_name": "Adjuster for the Insured (Public Adjuster)",
    "total_questions": 100,
    "time_limit_minutes": 120,
    "passing_score_pct": 71,
    "application_valid_days": 180
  }
}
```

`verify_michigan_license_standing` (NIPR PDB-shaped):
```json
{
  "verification_id": "VER-207",
  "candidate_id": "C-5001",
  "npn": "9876543",
  "verified_at": "2026-07-20T09:12:00-04:00",
  "verified_status": "active",
  "records": [
    {
      "state": "MI",
      "license_type": "Adjuster for the Insured",
      "line_of_authority": "Fire and Other Hazards",
      "status": "AC",
      "effective_date": "2021-04-15",
      "expiration_date": "2027-03-31"
    }
  ]
}
```

`enroll_cppa_program`:
```json
{
  "enrollment_id": "ENR-FA26-01",
  "candidate_id": "C-5001",
  "target_designation": "CPPA",
  "target_administration": "2026_Q4",
  "status": "enrolled",
  "enrolled_at": "2026-07-20T09:20:00-04:00",
  "lock_deadline": "2026-07-31T23:59:59-04:00",
  "courses_required": 4,
  "fall_exam_locked": false,
  "locked_exam_date": null,
  "locked_at": null,
  "credits_expire_on": null
}
```

`register_fall_exam`:
```json
{
  "registration_id": "REG-88412",
  "enrollment_id": "ENR-FA26-01",
  "course_code": "SPPA_300",
  "administration_id": "2026_Q4",
  "fee_usd": 319,
  "paid_at": "2026-07-20T09:31:00-04:00",
  "confirmation_number": "TI-482-99310",
  "status": "registered",
  "exam_date": null,
  "attempt_number": 1,
  "attempts_in_12_months": 1
}
```

`get_fall_exam_availability`:
```json
{
  "administration_id": "2026_Q4",
  "course_code": "SPPA_300",
  "slots": [
    { "slot_id": "SL-101", "date": "2026-10-15", "start_time_et": "10:00", "seats_available": 3 },
    { "slot_id": "SL-102", "date": "2026-10-15", "start_time_et": "13:00", "seats_available": 2 },
    { "slot_id": "SL-103", "date": "2026-10-16", "start_time_et": "10:00", "seats_available": 4 },
    { "slot_id": "SL-104", "date": "2026-11-07", "start_time_et": "10:00", "seats_available": 1 }
  ]
}
```

`schedule_fall_exam_date`:
```json
{
  "registration_id": "REG-88412",
  "course_code": "SPPA_300",
  "administration_id": "2026_Q4",
  "status": "scheduled",
  "exam_date": "2026-11-07T10:00:00-05:00",
  "exam_slot_id": "SL-104",
  "confirmation_number": "TI-482-99310",
  "fall_exam_date_locked_in_window": true
}
```

`lock_fall_exam_date`:
```json
{
  "lock_id": "LOCK-FA26-01",
  "candidate_id": "C-5001",
  "locked": true,
  "locked_at": "2026-07-21T08:05:00-04:00",
  "deadline": "2026-07-31T23:59:59-04:00",
  "exam_date": "2026-11-07T10:00:00-05:00",
  "course_code": "SPPA_300",
  "confirmation_number": "TI-482-99310",
  "prerequisites_met": ["napia_member", "michigan_license_active", "state_exam_passed", "enrollment_complete"]
}
```

`get_fall_lock_status` (dashboard):
```json
{
  "candidate_id": "C-5001",
  "now": "2026-07-21T08:06:00-04:00",
  "deadline": "2026-07-31T23:59:59-04:00",
  "days_remaining": 10,
  "checklist": [
    { "item_id": "napia_member", "category": "eligibility", "status": "satisfied", "satisfied_at": "2026-07-20T09:15:00-04:00" },
    { "item_id": "michigan_license_active", "category": "license", "status": "satisfied", "satisfied_at": "2026-07-20T09:12:00-04:00" },
    { "item_id": "state_exam_passed", "category": "license", "status": "satisfied", "satisfied_at": "2021-04-15T11:20:00-04:00" },
    { "item_id": "enrollment_complete", "category": "enrollment", "status": "satisfied", "satisfied_at": "2026-07-20T09:20:00-04:00" },
    { "item_id": "course_SPPA_300", "category": "education", "status": "in_progress" },
    { "item_id": "course_AINS_101", "category": "education", "status": "not_satisfied" },
    { "item_id": "course_AIC_304", "category": "education", "status": "not_satisfied" },
    { "item_id": "course_ETHICS", "category": "education", "status": "not_satisfied" },
    { "item_id": "fall_exam_locked", "category": "commitment", "status": "satisfied", "satisfied_at": "2026-07-21T08:05:00-04:00" }
  ],
  "enrollment": {
    "enrollment_id": "ENR-FA26-01",
    "target_administration": "2026_Q4",
    "status": "active",
    "fall_exam_locked": true,
    "locked_exam_date": "2026-11-07T10:00:00-05:00"
  },
  "registrations": [
    { "registration_id": "REG-88412", "course_code": "SPPA_300", "administration_id": "2026_Q4", "status": "scheduled", "fee_usd": 319, "exam_date": "2026-11-07T10:00:00-05:00" }
  ],
  "study_progress": {
    "SPPA_300": { "materials_purchased": true, "assignments_completed": "0/7", "practice_quiz_avg": null, "simulated_exam": "not_taken" }
  },
  "fall_lock": {
    "lock_id": "LOCK-FA26-01",
    "locked": true,
    "locked_at": "2026-07-21T08:05:00-04:00",
    "exam_date": "2026-11-07T10:00:00-05:00",
    "confirmation_number": "TI-482-99310"
  }
}
```

**Error shape** (all tools): `{ "error": { "code": "DEADLINE_PASSED", "message": "The Fall 2026 lock deadline of 2026-07-31 23:59 ET has passed; register for the Spring 2027 administration instead." } }`

**Sources note**: Because live search/extract were quota-blocked during this session, entity/tool/rule citations above point to the authoritative systems by name — NAPIA CPPA program (napia.com), The Institutes testing windows and fees (theinstitutes.org), NIPR Producer Database (nipr.com), PSI Michigan Candidate Information Bulletin (psiexams.com), and Michigan DIFS (michigan.gov/difs) — with the Fall-2026 July 31 lock deadline and slot times explicitly flagged as **[policy]** scenario rules, matching how adjacent environments model firm/program cutoffs (e.g., AssuranceStaffWorkspace's June 30 registration cutoff).