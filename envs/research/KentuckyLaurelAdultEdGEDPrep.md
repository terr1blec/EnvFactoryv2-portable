# Kentucky Adult Education GED Prep — Laurel County Environment

## 1. Direction
A GED prep workflow environment for **Laurel County Adult Education & Literacy** (103 S. Broad St., London, KY 40741) that tracks the full Kentucky Adult Education (KYAE / Kentucky Skills U) student journey — free class enrollment, orientation + TABE placement, per-subject GED Ready practice scoring with weakness review, KYFREEGED1 voucher eligibility, official GED test scheduling at the Laurel County test center, and a weekly study planner that blocks GED subjects around shift work and personal time.

## 2. Overview
Kentucky residents without a high school diploma enroll for free in Kentucky Skills U adult education, where the flow is: **intake/registration → orientation → TABE placement test → free classes → GED Ready practice test per subject → voucher (KYFREEGED1) → official GED test at a test center → credential**. Laurel County Adult Education is an Official GED Testing facility with testing every Wednesday 12:00 PM–8:00 PM at the London campus (kyae.ky.gov; laureladulted.org/services). Kentucky charges **$36 per subject** at a test center, but first-time testers who pass the GED Ready can schedule with promo code **KYFREEGED1** and test free (kyae.ky.gov; ged.com/policies/kentucky.html). The environment models four GED subjects (Mathematical Reasoning, Reasoning Through Language Arts, Science, Social Studies), the GED Ready score zones (Red 100–133, Yellow 134–144, Green 145–200), the "Skills to Improve" checklist, Kentucky retake rules, and a planner that allocates study time around the student's work shifts.

## 3. Entities
All entities are grounded in the KYAE/GED process. Fields marked * are system-generated.

### 3.1 `student`
Purpose: the adult learner. Created at intake/registration (kyae.ky.gov: "The KYAE enrollment process consists of intake/registration and determination of skills eligibility").
- `id` (string, system) — unique student id.
- `first_name`, `last_name` (string, required).
- `date_of_birth` (date, required) — drives age eligibility (Kentucky requires 19+ unless an exception in 13 KAR 3:050 applies; 17/18-year-olds need a withdrawal form) (ged.com/policies/kentucky.html).
- `age` (int, computed from date_of_birth).
- `ky_resident` (bool, required) — Kentucky mailing address required to test (ged.com/policies/kentucky.html).
- `address` (string, required) — must be a Kentucky address.
- `phone`, `email` (string, required).
- `education_status` (enum: `no_hs_diploma`, `withdrawn`, `alternative_program`, `correctional`, `job_corps`, `challenge`, `state_agency_child`) — used for under-19 eligibility.
- `withdrawal_form_on_file` (bool, default false) — required for testers under 19 (ged.com/policies/kentucky.html).
- `first_time_tester` (bool, default true) — KYFREEGED1 only covers first-time testers (kyae.ky.gov).
- `latent_abilities` (map subject→float, internal) — seeded per-subject ability used by the simulated GED Ready scoring (implementation detail, derived from TABE scores + study completion).

### 3.2 `enrollment`
Purpose: enrollment record in the Kentucky Skills U program at Laurel County.
- `id` (string, system).
- `student_id` (FK student).
- `campus` (enum: `london`, `corbin`) — Laurel County has a London campus (103 S. Broad St.) and Corbin campus (103 Northside Plaza) (laureladulted.org/contact).
- `status` (enum: `intake_complete`, `orientation_scheduled`, `orientation_complete`, `placement_scheduled`, `placement_complete`, `active`, `credential_earned`) — lifecycle in §6.
- `intake_date` (date), `staff_contact` (string, default `"Ken Corso"`, Laurel County director per KYAE find-a-center).
- `enrolled_in_kyae` (bool) — true once placement_complete; KY voucher requires enrollment in a KY Skills U program (kentucky.gov; kyae.ky.gov).

### 3.3 `orientation_session`
Purpose: discoverable orientation appointment slots. KYAE MOU: "group counseling during the orientation and intake process, which includes assessment (TABE) and orientation" (kwib.ky.gov MOU).
- `id`, `campus`, `date`, `start_time`, `end_time`, `capacity` (int), `booked` (int).

### 3.4 `placement_test`
Purpose: TABE (Test of Adult Basic Education) record. "The TABE... is a computerized placement test used by all Kentucky Community & Technical Colleges (KCTCS)" and by all Kentucky adult education programs (ashland.kctcs.edu; jessamine.kyschools.us). TABE levels: L (K–1), E (2–3), M (4–6), D (7–8), A (9–12) (testing.phsc.edu).
- `id`, `student_id`, `scheduled_at` (datetime), `status` (`scheduled`, `completed`, `no_show`).
- `reading_ge` (float, grade equivalent), `math_ge` (float), `language_ge` (float).
- `recommended_level` (enum: `abe_beginner`, `abe_intermediate`, `abe_advanced`, `ged_prep`, `ged_ready_fast_track`) — derived from GE scores (§6 rule).

### 3.5 `class_session`
Purpose: free class offerings at Laurel County (in-person and HyFlex online; free classes, free tutoring, free testing — laureladulted.org/services, Facebook).
- `id`, `campus`, `name`, `day_of_week` (mon–sun), `start_time`, `end_time`, `format` (`in_person`, `hyflex`, `online`), `subject_focus` (enum: `all`, `math`, `rla`, `science`, `social_studies`), `capacity`, `booked`.

### 3.6 `class_enrollment`
Purpose: student registered for a free class session.
- `id`, `student_id`, `class_session_id`, `enrolled_at`, `status` (`active`, `dropped`, `completed`).

### 3.7 `ready_attempt` (GED Ready practice test attempt)
Purpose: per-subject official practice test result. Grounded in GED Ready: $7.99/subject, half the length of the real test, timed, "the only practice test that tells you how you'll do" (ged.com/study/ged-ready.html). Free at Kentucky Adult Education prep centers (kyae.ky.gov).
- `id`, `student_id`, `subject` (enum: `math`, `rla`, `science`, `social_studies`), `attempt_number` (int), `score` (int 100–200).
- `zone` (enum: `red`, `yellow`, `green`) — Red 100–133, Yellow 134–144, Green 145–200 (ged.com/study/ged-ready.html; ged.com educators newsletter Oct 2021).
- `taken_at` (datetime), `taken_at_center` (bool, default true) — free at the prep center.
- `skills` (list of skill results, see 3.8).

### 3.8 `skill_result`
Purpose: the "Skills to Improve" checklist item that comes with each GED Ready score report (ged.com: "you'll receive an indicator of how likely you are to pass... it even points you to exact chapters and pages"; Onsego describes report items as "Study Module: X, Lesson: Y").
- `skill_name` (string), `category` (string), `status` (enum: `needs_work`, `mastered`), `suggestion` (string, e.g., "Study Module: Basic Algebra, Lesson: Solving linear equations").

### 3.9 `voucher`
Purpose: Kentucky free-testing voucher. "To qualify, you must first pass the GED Ready Official Practice Test (free at a Kentucky Adult Education Prep Center). If scheduling your test in a test center, enter promo code **KYFREEGED1** during checkout" (kyae.ky.gov/Students/Pages/earn-ged-diploma.aspx).
- `id`, `student_id`, `subject`, `code` (enum: `KYFREEGED1`, `KYRETAKE`, `OPKYFREEGED`, `OPKYRETAKE`).
- `status` (enum: `eligible`, `issued`, `redeemed`, `expired`), `issued_at`, `expires_at` (365 days for discounted retakes; first-time free tests "while funding lasts" — ged.com/policies/kentucky.html; prepsaret).
- `applies_to` (enum: `first_attempt`, `retake`).

### 3.10 `test_appointment`
Purpose: official GED test appointment at Laurel County. Scheduling flow: log in to GED account → select test center → choose subjects → pick day/time → pay (ged.com/about-test/scheduling.html). Laurel London is an official GED testing facility, testing Wednesdays 12 PM–8 PM (laureladulted.org/services).
- `id`, `student_id`, `subject` (single subject per appointment; Kentucky allows same-day multi-subject but online must be separate — ged.com/policies/kentucky.html; we model one subject per appointment for clarity).
- `test_center` (string, default `"Laurel County Adult Education – London (103 S. Broad St.)"`).
- `scheduled_at` (datetime, must be Wednesday 12:00–20:00 ET).
- `status` (enum: `scheduled`, `attended`, `cancelled`, `no_show`).
- `voucher_id` (FK voucher, nullable), `price_paid` (int, default 0 with KYFREEGED1; else 36).
- `attempt_number` (int, per subject), `accommodations` (string, optional).

### 3.11 `official_score`
Purpose: official GED test result. Score scale 100–200; passing 145; College Ready 165–174; College Ready + Credit 175–200 (ged.com; ged.com/score-scale-; southpointe/school sources).
- `id`, `student_id`, `subject`, `score` (int), `passed` (bool, score ≥ 145), `band` (enum: `below_passing`, `passing`, `college_ready`, `college_ready_credit`), `attempt_number`, `taken_at`.

### 3.12 `availability_block`
Purpose: student's fixed weekly commitments (shift work, personal time) for the study planner.
- `id`, `student_id`, `day_of_week`, `start_time`, `end_time`, `block_type` (enum: `work_shift`, `personal`, `class`), `label` (string).

### 3.13 `study_block`
Purpose: planned study session in the weekly planner, allocated to a GED subject.
- `id`, `student_id`, `day_of_week`, `start_time`, `end_time`, `subject`, `source` (enum: `generated`, `manual`), `status` (enum: `planned`, `completed`, `skipped`), `focus_skill` (string, from skill_result).

### 3.14 `study_plan`
Purpose: one week's generated plan (Mon–Sun).
- `id`, `student_id`, `week_start` (date), `status` (`draft`, `active`, `archived`), `target_minutes_per_week` (int), `blocks` (list of study_block ids).

## 4. Tools
24 tools, all grounded in the real-world flow. Tool names in `snake_case`.

### 4.1 Enrollment & classes
1. **`enroll_student(params)`** — Core use case: free class enrollment. Creates a `student` + `enrollment` at Laurel County. Validates: KY residency, no high school diploma, age eligibility (19+, or 17/18 with exception per 13 KAR 3:050). If under 19, requires `withdrawal_form_on_file`. Params: `first_name, last_name, date_of_birth, address, phone, email, education_status, withdrawal_form_on_file (default false)`. Returns: student + enrollment with status `intake_complete`, staff contact `Ken Corso`, phone `606-878-9134`. Errors: `RESIDENCY_REQUIRED`, `UNDERAGE_NO_EXCEPTION`, `WITHDRAWAL_FORM_REQUIRED`, `DUPLICATE_STUDENT`.
2. **`list_orientation_sessions(params)`** — Discovers orientation slots at Laurel County (London default). Params: `campus (london), from_date`. Returns: available sessions with date/time/capacity. Errors: none.
3. **`schedule_orientation(params)`** — Books an orientation session. Params: `student_id, session_id`. Requires enrollment status `intake_complete`. Returns: updated enrollment (status `orientation_scheduled`) + session confirmation. Errors: `NOT_ENROLLED`, `SESSION_FULL`, `SESSION_PAST`.
4. **`complete_orientation(params)`** — Marks orientation attended. Params: `student_id`. Enrollment → `orientation_complete`. Errors: `NOT_SCHEDULED`.
5. **`schedule_placement_test(params)`** — Books TABE at Laurel County (London). Params: `student_id, scheduled_at`. Requires `orientation_complete`. Returns: `placement_test` with status `scheduled`. Errors: `ORIENTATION_REQUIRED`, `SLOT_CONFLICT`.
6. **`record_tabe_results(params)`** — Enters TABE grade equivalents (Reading/Math/Language) and derives `recommended_level` (ABE or GED prep) and latent abilities. Params: `placement_test_id, reading_ge, math_ge, language_ge`. Returns: `placement_test` + recommended class level. Errors: `NOT_SCHEDULED`, `GE_OUT_OF_RANGE` (0.0–12.9).
7. **`list_classes(params)`** — Discovers free class sessions. Params: `campus (london), day_of_week (optional)`. Returns: class sessions (name, day, time, format, capacity). Errors: none.
8. **`enroll_in_class(params)`** — Adds student to a class session. Params: `student_id, class_session_id`. Requires `placement_complete`. Returns: `class_enrollment`. Errors: `PLACEMENT_REQUIRED`, `CLASS_FULL`, `CONFLICT_WITH_AVAILABILITY` (if student has a work shift at that time).

### 4.2 GED Ready practice testing
9. **`purchase_ged_ready(params)`** — Starts a free GED Ready attempt (free at KY adult ed prep centers — kyae.ky.gov). Params: `student_id, subject`. Requires placement complete. Creates `ready_attempt` (attempt_number = prior attempts + 1). Returns: readiness prompt + `ready_test_id`. Errors: `PLACEMENT_REQUIRED`, `INVALID_SUBJECT`.
10. **`take_ged_ready(params)`** — Simulates completing the GED Ready for a subject. Deterministic per (student, subject, attempt, study progress). Params: `ready_test_id` (optionally `simulate_pass=true` for scenario demos). Returns: full score report: score, zone, zone label ("Likely to Pass (145–200)"/"Too Close to Call (134–144)"/"Not Likely to Pass (100–133)"), and the Skills to Improve checklist (§7 example). Errors: `NOT_PURCHASED`, `ALREADY_TAKEN`.
11. **`get_ready_score_report(params)`** — MyGED "Score Report" equivalent (onsego: log in → My Scores → Most Recent GED Ready Practice Test Scores → Score Report). Params: `student_id, subject`. Returns: latest `ready_attempt` detail with skills checklist. Errors: `NO_SCORE`.
12. **`list_ready_scores(params)`** — MyGED "My Scores" overview across subjects. Params: `student_id`. Returns: per-subject latest score, zone, date. Errors: none.

### 4.3 Voucher & official test scheduling
13. **`check_voucher_eligibility(params)`** — Evaluates KYFREEGED1 eligibility: KY resident, enrolled in KYAE (placement complete), first-time tester in subject, passed GED Ready (green, score ≥ 145) for that subject (kyae.ky.gov; ged.com/policies/kentucky.html: "you're required to take and pass the GED Ready practice test before scheduling your test"). Params: `student_id, subject`. Returns: `eligible` bool, reason list, applicable promo code (`KYFREEGED1` for test center first attempt). Errors: none.
14. **`issue_voucher(params)`** — Issues the voucher (records code `KYFREEGED1`, status `issued`, applies to first attempt; retake vouchers use `KYRETAKE` with $10 KY test-center fee — ged.com/policies/kentucky.html). Params: `student_id, subject`. Requires eligibility. Returns: voucher with code + expiration. Errors: `NOT_ELIGIBLE`, `VOUCHER_EXISTS`.
15. **`list_test_appointments(params)`** — Discovers official test slots at Laurel County London (Wednesdays 12:00–20:00 ET — laureladulted.org/services). Params: `from_date (default next Monday), subject (optional)`. Returns: slots with datetime, center, fee (0 if voucher will apply else $36). Errors: none.
16. **`schedule_official_test(params)`** — Books the official GED subject test at Laurel County with voucher. Params: `student_id, subject, slot_datetime, voucher_id (optional)`. Enforces: green GED Ready, voucher issued, Wednesday 12:00–20:00 window, no conflicting appointment, retake wait rules (§6). Returns: `test_appointment` (price_paid 0 with KYFREEGED1; else 36). Errors: `READY_NOT_PASSED`, `VOUCHER_INVALID`, `RETAKE_WAIT_60_DAYS` (after 3rd attempt — ged.com/policies/kentucky.html), `CENTER_CLOSED`, `CONFLICT`, `UNDERAGE_MISSING_WITHDRAWAL`.
17. **`cancel_test_appointment(params)`** — Cancels/reschedules path (recovery). Params: `appointment_id`. Sets status `cancelled`, frees slot, returns voucher to `issued`. Errors: `NOT_SCHEDULED`, `ALREADY_ATTENDED`.
18. **`record_official_score(params)`** — Staff/auto entry of official GED score after attendance. Simulated deterministically from GED Ready score + ability. Params: `appointment_id`. Sets appointment `attended`, creates `official_score`, updates `first_time_tester` if applicable, advances enrollment to `credential_earned` when all four subjects ≥ 145. Returns: score, passed, band, credential progress. Errors: `NOT_ATTENDED`, `ALREADY_SCORED`.
19. **`get_credential_progress(params)`** — Summary dashboard: passed subjects, remaining subjects, next recommended action (retake vs. next GED Ready vs. schedule). Params: `student_id`. Returns: per-subject status map + next_step. Errors: none.

### 4.4 Weekly study planner
20. **`set_availability(params)`** — Records recurring weekly commitments (work shifts, personal time, class time). Params: `student_id, blocks[] ({day_of_week, start_time, end_time, block_type, label})`. Returns: stored `availability_block`s. Errors: `INVALID_RANGE`, `OVERLAPPING_BLOCKS`.
21. **`generate_study_plan(params)`** — Auto-generates the week's study plan. Priority: (1) subjects with a scheduled official test, (2) red-zone subjects, (3) yellow-zone, (4) green. Allocates blocks into available windows (excluding work/personal/class blocks, respecting Laurel London hours Mon–Thurs 8:00–19:00, Sat 12:00–19:00 — laureladulted.org/contact) in 60-minute units up to `target_minutes_per_week` (default 300; GED prep guidance ~90 min/day, 4–5 days/week — kaptest.com). Params: `student_id, week_start, target_minutes_per_week (default 300), in_center_only (bool, default false)`. Returns: `study_plan` with daily blocks, each tagged with subject + focus_skill from the Skills to Improve checklist. Errors: `NO_AVAILABILITY`.
22. **`add_study_block(params)`** — Manual block edit. Params: `student_id, day_of_week, start_time, end_time, subject, focus_skill (optional)`. Validates no overlap with availability blocks. Returns: `study_block` (source `manual`). Errors: `CONFLICT_WITH_SHIFT`, `CONFLICT_WITH_BLOCK`.
23. **`list_study_plan(params)`** — View the week's plan. Params: `student_id, week_start (optional)`. Returns: blocks grouped by day with status. Errors: none.
24. **`mark_block_complete(params)`** — Tracks study completion; completion adds to subject study progress (raises future GED Ready score). Params: `study_block_id, status (completed|skipped)`. Returns: updated block + updated study progress. Errors: `NOT_IN_PLAN`.

**Excluded as redundant/peripheral** (real GED.com/KYAE operations intentionally not modeled): MyGED account signup/login/forgot-password, GED Live/GED Flash purchases, GED Marketplace educator purchases, transcript ordering ($10), diploma replacement ($25), online proctored (OnVUE) scheduling/60-day green-score window/30-min check-in, accommodation requests (ged.com/accommodations), Spanish-language testing, non-Laurel test centers, GED Manager educator administration.

## 5. Response Examples
Faithful shapes based on GED.com copy and the MyGED portal structure (onsego.com/boost-your-ged-score describes the My Scores → Score Report flow).

**enroll_student →**
```json
{
  "student": {
    "id": "STU-1042", "first_name": "Dana", "last_name": "Sizemore",
    "date_of_birth": "1997-04-12", "age": 27, "ky_resident": true,
    "address": "1500 N. Main St., London, KY 40741",
    "education_status": "no_hs_diploma", "first_time_tester": true
  },
  "enrollment": {
    "id": "ENR-3301", "campus": "london", "status": "intake_complete",
    "intake_date": "2025-06-02",
    "staff_contact": "Ken Corso", "phone": "606-878-9134",
    "next_step": "Schedule orientation — call 606-878-9134 or book a session"
  }
}
```

**take_ged_ready → (GED Ready score report; zones verbatim from ged.com/study/ged-ready.html)**
```json
{
  "ready_attempt": {
    "id": "RDY-551", "student_id": "STU-1042", "subject": "math",
    "attempt_number": 1, "score": 138, "zone": "yellow",
    "zone_label": "Too Close to Call (134-144)",
    "message": "You're almost ready, just a little more practice.",
    "taken_at_center": true, "taken_at": "2025-06-16T10:00:00"
  },
  "skills_to_improve": [
    { "skill_name": "Linear equations and inequalities", "category": "Basic Algebra",
      "status": "needs_work",
      "suggestion": "Study Module: Basic Algebra, Lesson: Solving linear equations" },
    { "skill_name": "Ratio, proportion, and percent", "category": "Basic Math",
      "status": "needs_work",
      "suggestion": "Study Module: Basic Math, Lesson: Ratios and proportions" },
    { "skill_name": "Area, perimeter, and volume", "category": "Geometry",
      "status": "mastered", "suggestion": null }
  ],
  "custom_study_plan": "Points to exact chapters/pages in your preferred study tool"
}
```

**check_voucher_eligibility → (KYFREEGED1 flow from kyae.ky.gov)**
```json
{
  "student_id": "STU-1042", "subject": "math", "eligible": true,
  "reasons": ["KY resident", "Enrolled in Kentucky Skills U at Laurel County",
              "First-time tester in this subject", "Passed GED Ready (green, score 138? -> see rule: requires >= 145)"],
  "promo_code": "KYFREEGED1",
  "instructions": "Pass GED Ready first, then enter promo code KYFREEGED1 during checkout at GED.com"
}
```

**schedule_official_test →**
```json
{
  "appointment": {
    "id": "APT-771", "student_id": "STU-1042", "subject": "math",
    "test_center": "Laurel County Adult Education - London (103 S. Broad St.)",
    "scheduled_at": "2025-07-02T14:00:00", "status": "scheduled",
    "attempt_number": 1, "price_paid": 0,
    "voucher": { "code": "KYFREEGED1", "status": "redeemed" }
  },
  "reminder": "Testing is offered every Wednesday 12:00 PM - 8:00 PM. Bring a government-issued photo ID."
}
```

**generate_study_plan →**
```json
{
  "study_plan": {
    "id": "PLN-12", "student_id": "STU-1042", "week_start": "2025-06-23",
    "target_minutes_per_week": 300, "status": "active",
    "blocks": [
      { "day_of_week": "mon", "start_time": "18:00", "end_time": "19:30", "subject": "math",
        "source": "generated", "focus_skill": "Linear equations and inequalities" },
      { "day_of_week": "tue", "start_time": "18:00", "end_time": "19:30", "subject": "science",
        "source": "generated", "focus_skill": "Designing and interpreting science experiments" },
      { "day_of_week": "wed", "start_time": "13:00", "end_time": "14:30", "subject": "math",
        "source": "generated", "focus_skill": "Ratio, proportion, and percent", "note": "In-center study at Laurel County" },
      { "day_of_week": "sat", "start_time": "13:00", "end_time": "14:30", "subject": "rla",
        "source": "generated", "focus_skill": "Identifying and creating arguments" }
    ]
  }
}
```

## 6. State & Rules
- **Enrollment lifecycle**: `intake_complete → orientation_scheduled → orientation_complete → placement_scheduled → placement_complete → active → credential_earned`. GED Ready, voucher, and official testing require `placement_complete` (enrolled in KY Skills U). `credential_earned` when all four subjects have `official_score.passed == true`.
- **Age/residency (13 KAR 3:050; ged.com/policies/kentucky.html)**: 19+ tests freely. 18-year-olds need: officially withdrawn ≥ 90 days (superintendent may waive), or adult correctional facility, Job Corps, or ChalleNGe. 17-year-olds: state agency child, or enrolled in a district alternative program AND passed at least one GED Ready section. All under-19 testers need the withdrawal form on file. Kentucky residency with a KY mailing address required.
- **GED Ready gating (Kentucky)**: "you're required to take and pass the GED Ready practice test before scheduling your test" at a test center (ged.com/policies/kentucky.html). Pass = **green zone, score ≥ 145** (ged.com/study/ged-ready.html). Red (100–133) = not likely to pass; Yellow (134–144) = "just needs a little more practice."
- **Voucher (KYFREEGED1)**: first-time testers who pass GED Ready and are enrolled in a KYAE center qualify; enter **KYFREEGED1** at test-center checkout (kyae.ky.gov). Online proctored uses **OPKYRETAKE** then **OPKYFREEGED**; test-center retakes use **KYRETAKE** (prepsaret.com/ged/ged-in-kentucky). Vouchers are per subject, first attempt only, "while funding lasts."
- **Official test pricing/retakes (ged.com/policies/kentucky.html)**: $36/subject test center and online (as of July 1, 2023). Retakes: no waiting period for attempts 1–3 at a test center; after 3 attempts, wait 60 days for the 4th and subsequent; no yearly limit. One discounted retake per purchased-but-failed subject, usable within 365 days; GED Testing Service waives its $26 fee; Kentucky adds a **$10 test center fee** for retakes. Online proctored: one retake before a 60-day wait; $36 retake; no discounted online retakes.
- **Test center schedule (Laurel London)**: official GED testing **every Wednesday 12:00 PM–8:00 PM** (laureladulted.org/services); center hours Mon–Thurs 8:00–19:00, Sat 12:00–19:00 (laureladulted.org/contact). Same-day multi-subject is allowed in Kentucky but modeled as one subject per appointment.
- **Placement (TABE) mapping** (tabetest.com; testing.phsc.edu): GE < 4.0 → `abe_beginner`; 4.0–5.9 → `abe_intermediate`; 6.0–7.9 → `abe_advanced`; 8.0–9.9 → `ged_prep`; ≥ 10.0 → `ged_ready_fast_track`. TABE Math GE drives math latent ability; Reading GE drives RLA/Science/Social Studies.
- **Scoring model (simulated, deterministic)**: `ready_score = clamp(round(100 + (tabe_ability + study_progress) * 35 + seeded_noise), 100, 200)`; seeded RNG keyed by (student_id, subject, attempt_number) so replays are stable. `official_score = clamp(round(ready_score + 4 + seeded_noise), 100, 200)` (GED Ready predicts likelihood of passing). Official bands: 100–144 below passing, 145–164 passing, 165–174 College Ready, 175–200 College Ready + Credit (ged.com).
- **Skills to Improve**: for non-green scores, a deterministic subset of the subject's skill catalog is flagged `needs_work` (weighted toward skills with low latent ability); green scores flag at most 1–2 minor skills. Completing study blocks in a subject increases `study_progress` for that subject (each completed 90-min block ≈ +0.5 points on next GED Ready, capped at +12).
- **Planner rules**: blocks are 60–90 minutes, one per available window per day; never overlap `availability_block`; optional `in_center_only` restricts blocks to London center hours; subjects prioritized: scheduled test > red > yellow > green; each generated block's `focus_skill` is drawn from the subject's `needs_work` skills.

## 7. Reference Data
### 7.1 GED subjects (grounded in ged.com/about-test/test-subjects.html; question counts approximate per r/GED community reports)
| code | name | time | format notes | topics | KY price |
|---|---|---|---|---|---|
| `math` | Mathematical Reasoning | 115 min (2 min instructions, 3 min break between parts) | onscreen calculator part 2; TI-30XS allowed; formula & calculator reference sheets | Basic Math; Geometry; Basic Algebra; Graphs and Functions | $36 |
| `rla` | Reasoning Through Language Arts | 150 min (3 min instructions, 10 min break, 45 min essay) | 3 sections incl. 1 extended response | Reading for Meaning; Identifying and Creating Arguments; Grammar and Language | $36 |
| `science` | Science | 90 min (2 min instructions, no break) | onscreen calculator; reference sheet | Reading for Meaning in Science; Designing and Interpreting Science Experiments; Using Numbers and Graphics in Science | $36 |
| `social_studies` | Social Studies | 70 min (2 min instructions, no break) | onscreen calculator; reference sheet | Reading for Meaning in Social Studies; Analyzing Historical Events and Arguments; Using Numbers and Graphs in Social Studies | $36 |

GED Ready: $7.99/subject or $25.99 for all four; half the length of the real test, timed (ged.com/study/ged-ready.html); free at KY prep centers (kyae.ky.gov).

### 7.2 Skill catalog per subject (used for Skills to Improve checklist; derived from official subject topics + standard GED skill taxonomies)
- **math**: Fractions/decimals/percents; Ratio & proportion; Exponents & roots; Order of operations; Linear equations & inequalities; Systems of equations; Polynomials & factoring; Quadratics; Geometry basics (lines/angles); Area/perimeter/volume; Coordinate plane & graphing; Functions & patterns; Data analysis & probability; Word problems.
- **rla**: Main ideas & details; Inference & interpretation; Vocabulary in context; Author's purpose & point of view; Structure of text; Identifying arguments & claims; Evaluating evidence; Organizing writing; Sentence structure & grammar; Usage & mechanics; Extended response writing.
- **science**: Life science (cells, heredity); Human body systems; Physical science (force & motion); Energy; Chemical reactions; Earth & space science; Scientific method; Hypotheses & variables; Designing experiments; Interpreting data tables & graphs.
- **social_studies**: Civics & government; U.S. history; Economics; Geography; Primary & secondary sources; Analyzing historical arguments; Interpreting charts & graphs in social studies.

### 7.3 Laurel County campuses & contact (laureladulted.org/contact; kyae.ky.gov find-a-center)
| campus | address | phone | hours |
|---|---|---|---|
| London | 103 S. Broad Street, London, KY 40741 | 606-878-9134 | Mon–Thurs 8 AM–7 PM, Sat 12 PM–7 PM; GED testing Wed 12–8 PM |
| Corbin | 103 Northside Plaza, Corbin, KY 40701 | 606-528-0379 | Mon–Thurs 9 AM–3 PM, Tues eve 4–7 PM |

Director/staff contact: Ken Corso, ken@laureladulted.org (KYAE find-a-center).

### 7.4 Sample class sessions (free; in-person/HyFlex per laureladulted.org + Facebook)
| id | campus | name | day | time | format | focus |
|---|---|---|---|---|---|---|
| CLS-1 | london | Morning GED Prep | Mon | 08:30–11:30 | in_person | all |
| CLS-2 | london | Evening GED Prep | Tue | 17:00–20:00 | in_person | all |
| CLS-3 | london | HyFlex GED Lab | Wed | 12:30–15:30 | hyflex | all |
| CLS-4 | london | Math Focus | Thu | 17:30–19:30 | in_person | math |
| CLS-5 | london | RLA & Writing | Thu | 17:30–19:30 | in_person | rla |
| CLS-6 | london | Saturday GED Prep | Sat | 12:30–15:30 | in_person | all |
| CLS-7 | corbin | Corbin GED Prep | Mon | 09:30–12:30 | in_person | all |
| CLS-8 | corbin | Corbin Evening | Tue | 16:00–19:00 | in_person | all |

### 7.5 Sample orientation sessions
| id | campus | date | time | capacity |
|---|---|---|---|---|
| OR-101 | london | next Mon | 09:00–10:30 | 12 |
| OR-102 | london | next Mon | 17:00–18:30 | 12 |
| OR-103 | london | next Wed | 09:00–10:30 | 12 |
| OR-104 | london | next Sat | 12:00–13:30 | 12 |

### 7.6 Promo/voucher codes (kyae.ky.gov; prepsaret.com/ged/ged-in-kentucky)
| code | applies to | notes |
|---|---|---|
| `KYFREEGED1` | test-center first attempt, any subject | free first-time testing; require passed GED Ready |
| `KYRETAKE` | test-center retake | $10 KY test-center fee (GED $26 fee waived) |
| `OPKYFREEGED` | online proctored first attempt | enter after `OPKYRETAKE` |
| `OPKYRETAKE` | online proctored retake | online retakes $36; no discounted online retakes |

### 7.7 Score bands (ged.com; southpointe scale)
| band | range | label |
|---|---|---|
| below_passing | 100–144 | Below Passing |
| passing | 145–164 | GED Passing Score (High School Equivalency) |
| college_ready | 165–174 | GED College Ready |
| college_ready_credit | 175–200 | GED College Ready + Credit |

### 7.8 GED Ready zones (ged.com/study/ged-ready.html; ged.com educators newsletter)
| zone | range | label | recommendation |
|---|---|---|---|
| red | 100–133 | Not Likely to Pass | spend more time preparing; focus only on what you need to learn |
| yellow | 134–144 | Too Close to Call | almost ready, just a little more practice |
| green | 145–200 | Likely to Pass | schedule right away |

### 7.9 TABE levels (testing.phsc.edu; tabetest.com)
| level | grade range | placement |
|---|---|---|
| L | K–1 | abe_beginner |
| E | 2–3 | abe_beginner |
| M | 4–6 | abe_intermediate |
| D | 7–8 | abe_advanced |
| A | 9–12 | ged_prep / ged_ready_fast_track |

**Sources**: kyae.ky.gov/Students/Pages/earn-ged-diploma.aspx (voucher, enrollment, free GED Ready at centers); ged.com/policies/kentucky.html (KY price $36, retake rules, under-19/13 KAR 3:050, residency, GED Ready requirement); ged.com/study/ged-ready.html (GED Ready price, zones, features); ged.com/educators-admins/in-session/ged-ready-practice-test-oct2021.html (Green/Yellow/Red zones, custom study plan); ged.com/about-test/test-subjects.html (subject times/topics/format); ged.com/about-test/scheduling.html (scheduling flow); laureladulted.org/services + /contact + /resources (Wednesday testing, address, hours, free services, FAQ); kyae.ky.gov find-a-kyae-center (Ken Corso); kwib.ky.gov MOU (orientation + TABE intake); ashland.kctcs.edu + jessamine.kyschools.us (TABE in KY programs); testing.phsc.edu + tabetest.com (TABE levels); prepsaret.com/ged/ged-in-kentucky (voucher code sequence, retake detail); onsego.com/boost-your-ged-score (My Scores → Score Report → Skills to Improve shape); kaptest.com (study guidance 4–5 days/week, ~90 min/day).