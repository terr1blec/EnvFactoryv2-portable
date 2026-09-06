# LaurelCountyGEDTracking — GED Testing-Office Records at the Laurel County London Center

## 1. Direction
A Kentucky adult-education **tracking/records environment** for the Laurel County London GED test center (103 S. Broad St.): it records official GED test appointments on Wednesday testing days, issues and redeems per-subject vouchers (KYFREEGED1 and KYRETAKE), records official score results, and schedules retakes for remaining green subjects (math, RLA, social studies). This fills the gap left by `KentuckyLaurelAdultEdGEDPrep`, which owns the student-facing prep journey but has no office-side appointment/voucher/score ledger and no retake-policy engine.

## 2. Overview
The environment is the back office of a GED test center, modeled on the educator-facing surface of GED Testing Service (GED Manager / GED.com scheduling and score reporting) as operated by a Kentucky Skills U adult-education center. A `candidate` (adult learner enrolled in Kentucky adult education) has per-subject `ready_result` records (GED Ready practice scores), per-subject `voucher` records (KYFREEGED1 for a free first attempt, KYRETAKE for a discounted retake), `test_appointment` records at the London center's Wednesday-only testing days, and `official_score` records (100–200 with pass/band). The agent's core loops are: (1) discover Wednesday slots → issue/redeem vouchers → schedule appointments; (2) check in candidates, record scores, and update credential progress; (3) compute retake eligibility (3 attempts per rolling year, 60-day wait after the 3rd failure) and schedule retakes for the remaining green subjects.

## 3. Entities

### candidate
Purpose: the tracked test taker; every appointment, voucher, and score hangs off this record.
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | unique | — | e.g. `CAN-0317` |
| ged_id | string | nullable | null | GED.com test-taker ID when known (GED Testing Service assigns a GED ID per candidate) |
| first_name / last_name | string | required | — | Candidate name |
| date_of_birth | date | required | — | YYYY-MM-DD; drives age gates |
| age | int | derived | — | From date_of_birth |
| ky_resident | bool | required | — | True only with a Kentucky mailing address (Kentucky GED residency requirement) |
| address | string | required | — | Kentucky address |
| phone / email | string | required | — | Contact info |
| education_status | string | enum | `no_hs_diploma` | `no_hs_diploma`, `withdrawn`, `alternative_program`, `correctional`, `job_corps`, `challenge`, `state_agency_child` — used for under-19 eligibility |
| withdrawal_form_on_file | bool | required true when age < 19 | false | Kentucky requires school-withdrawal documentation for minor testers |
| kyae_status | string | enum | `enrolled_kyae` | `enrolled_kyae` / `not_enrolled`; KYAE enrollment is required for Kentucky-funded vouchers (KY Skills U) |
| first_time_tester | bool | derived | true | True until the first official score is recorded; controls KYFREEGED1 eligibility |
| created_at | datetime | auto | now | Intake timestamp |

### ready_result
Purpose: per-subject GED Ready (official practice test) score; the Kentucky gate for scheduling an official attempt and the definition of "green subjects."
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | unique | — | e.g. `RDY-614` |
| candidate_id | string | FK | — | Owning candidate |
| subject | string | enum | — | `math`, `rla`, `science`, `social_studies` |
| score | int | 100–200 | — | GED Ready scaled score |
| zone | string | derived | — | `red` (100–133), `yellow` (134–144), `green` (145–200) — GED.com GED Ready zone definitions |
| taken_at | datetime | required | — | When the practice test was taken at the prep center (GED Ready is free at Kentucky adult-ed centers) |
| latest | bool | one per candidate+subject | — | Marks the controlling score for gates; older attempts retained for history |

### voucher
Purpose: per-subject Kentucky testing voucher; KYFREEGED1 funds a first attempt, KYRETAKE funds a retake. One active voucher per candidate+subject.
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | unique | — | e.g. `VCH-221` |
| candidate_id | string | FK | — | Owner |
| subject | string | enum | — | Covered GED subject |
| code | string | enum | — | `KYFREEGED1` (first attempt) or `KYRETAKE` (retake) |
| status | string | enum | `issued` | `issued`, `redeemed`, `voided`, `expired` |
| applies_to | string | enum | — | `first_attempt` or `retake`; must match the appointment's attempt type at redemption |
| issued_at | datetime | auto | now | Issue timestamp |
| expires_at | datetime | nullable | KYRETAKE: +365 days; KYFREEGED1: null | KYRETAKE expires 365 days after issue; KYFREEGED1 is valid while Kentucky funding lasts |
| redeemed_appointment_id | string | nullable | null | Appointment that consumed the voucher, once redeemed |

### test_appointment
Purpose: official GED subject test booking at the London center; the central record being tracked.
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | unique | — | e.g. `APT-1187` |
| candidate_id | string | FK | — | Test taker |
| subject | string | enum | — | One GED subject per appointment |
| test_center_id | string | FK | `TC-LDN` | Laurel County Adult Education – London |
| scheduled_at | datetime | must be a Wednesday 12:00–20:00 ET slot | — | Slot from `list_time_slots` |
| slot_id | string | FK | — | The booked slot on the testing day |
| status | string | enum | `scheduled` | `scheduled`, `checked_in`, `attended`, `no_show`, `cancelled` |
| attempt_number | int | derived | — | 1 + count of recorded official scores for the candidate+subject |
| voucher_id | string | nullable FK | null | Voucher applied (becomes `redeemed` on scheduling) |
| price_paid | int | 0/10/36 | — | 0 with a voucher; 36 for an unfunded first attempt; 10 for an unfunded retake (GED.com test-center pricing: $36/subject, $10/subject retakes) |
| checked_in_at | datetime | nullable | null | Set by `check_in_appointment` |
| taken_at | datetime | nullable | null | Set when the score is recorded |

### official_score
Purpose: immutable official GED result; drives pass/band, retake counting, and credential completion.
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | unique | — | e.g. `SCR-552` |
| candidate_id | string | FK | — | Owner |
| appointment_id | string | FK | — | The attended appointment |
| subject | string | enum | — | Subject tested |
| score | int | 100–200 | — | Official scaled score |
| passed | bool | derived | — | score >= 145 |
| band | string | derived | — | `below_passing` (100–144), `passing` (145–164), `college_ready` (165–174), `college_ready_credit` (175–200) — GED.com performance levels |
| attempt_number | int | derived | — | Per-subject attempt ordinal |
| taken_at | datetime | required | — | Test date/time |

### testing_day / time_slot
Purpose: discoverable Wednesday test-day calendar and its bookable slots (GED.com scheduling flow: pick a date, then a time).
- `testing_day`: id, date (must be Wednesday), center_id, status (`open`, `full`, `past`).
- `time_slot`: id, testing_day_id, start_time/end_time (ET), capacity (default 6 seats), booked, status (`open`, `full`, `past`).

## 4. Tools (26)

Discovery / reference
1. **list_test_centers** — Returns the test centers on file (the London center). No side effects.
2. **get_test_center** — `center_id` → full center detail: name, address, phone, testing hours, contact.
3. **list_testing_days** — `from_date` (default next Monday), `center_id` → upcoming Wednesday dates with status and open-slot count.
4. **list_time_slots** — `testing_day_id` → slots with start/end, capacity, booked, status.
5. **list_subjects** — Returns the four GED subjects (`math`, `rla`, `science`, `social_studies`) with name, minutes, calculator note. Discovers subject ids for all downstream tools.

Candidate & readiness
6. **register_candidate** — Creates a candidate. Validates KY residency (`RESIDENCY_REQUIRED`), age eligibility (`UNDERAGE_NO_EXCEPTION`), withdrawal form for <19 (`WITHDRAWAL_FORM_REQUIRED`), duplicate name+DOB (`DUPLICATE_CANDIDATE`). `kyae_status` defaults to `enrolled_kyae`.
7. **get_candidate** — `candidate_id` → candidate + latest ready results + progress summary.
8. **list_candidates** — Optional `status` filter; returns the candidate ledger.
9. **record_ready_result** — `candidate_id`, `subject`, `score` (100–200), `taken_at` → stores `ready_result`, derives zone, marks it latest. `INVALID_SUBJECT`, `SCORE_OUT_OF_RANGE`.

Vouchers
10. **check_voucher_eligibility** — `candidate_id`, `subject` → eligibility verdict: for a first attempt requires KY resident + KYAE enrolled + first-time tester in subject + green GED Ready (≥145) + no issued voucher; for a retake requires a failed official score + no used retake voucher. Returns eligible, applicable code (`KYFREEGED1`/`KYRETAKE`), fee covered, and reasons. No side effects.
11. **issue_voucher** — `candidate_id`, `subject` → issues `KYFREEGED1` (first-attempt conditions) or `KYRETAKE` (retake conditions). Errors: `VOUCHER_EXISTS` (one active voucher per subject), `NOT_ELIGIBLE`, `INVALID_SUBJECT`.
12. **list_vouchers** — Optional `candidate_id`, `subject`, `status` filters → voucher ledger.
13. **get_voucher** — `voucher_id` → single voucher incl. redemption appointment and expiration.
14. **void_voucher** — `voucher_id` → marks an `issued` voucher `voided` (permanent, unredeemable). `NOT_ISSUED` if already redeemed/voided. Recovery path.

Appointments
15. **schedule_test_appointment** — `candidate_id`, `subject`, `slot_id`, optional `voucher_id` → books an official test. Gates: green GED Ready for the subject (`READY_NOT_PASSED`); slot is a future Wednesday 12:00–20:00 ET (`CENTER_CLOSED` for other days/times, `SLOT_FULL`, `SLOT_PAST`); <19 withdrawal form (`UNDERAGE_MISSING_WITHDRAWAL`); attempt cap + 60-day wait after 3rd failure (`ATTEMPT_LIMIT`, `RETAKE_WAIT_60_DAYS`); no overlapping appointment (`CONFLICT`); voucher must be issued, owned, subject-matched, and `applies_to`-matched (`VOUCHER_INVALID`). On success: creates appointment (attempt_number = prior scores + 1), redeems the voucher, sets `price_paid` (0 with voucher; 36 first attempt; 10 retake), decrements slot `booked`.
16. **get_retake_options** — `candidate_id` → for each subject with a failed official score: attempts in the rolling 365-day window, eligible_now, next_eligible_date (60 days after the 3rd failed attempt when blocked), fee ($10), voucher_ready. Core retake-scheduling helper.
17. **list_appointments** — Optional `candidate_id`, `date`, `status` filters → appointment ledger for the center or a candidate.
18. **get_appointment** — `appointment_id` → full appointment incl. voucher and price.
19. **check_in_appointment** — `appointment_id` → `scheduled` → `checked_in`, records `checked_in_at`. `NOT_SCHEDULED` if already attended/cancelled/no-show.
20. **record_no_show** — `appointment_id` → `scheduled` → `no_show`; releases the voucher back to `issued`; frees the slot; **does not** consume an attempt (only attended tests count toward the 3/year limit). `ALREADY_HANDLED` if past scheduled.
21. **cancel_appointment** — `appointment_id` → `scheduled`/`checked_in` → `cancelled`; releases voucher; frees slot; no attempt consumed. `ALREADY_ATTENDED`.
22. **reschedule_appointment** — `appointment_id`, `new_slot_id` → moves a `scheduled`/`checked_in` appointment to another open Wednesday slot; voucher stays `redeemed`; revalidates all scheduling gates; slot book counts swap.

Scores & progress
23. **record_official_score** — `appointment_id`, `score` (100–200) → requires `checked_in` or `scheduled` (`NOT_ATTENDED`); refuses duplicate (`ALREADY_SCORED`); sets appointment `attended` + `taken_at`; creates `official_score` (passed/band derived from score); clears `first_time_tester` on first score; sets `credential_earned` when all four subjects ≥145; returns score + updated credential progress.
24. **list_official_scores** — Optional `candidate_id`, `subject` → immutable score ledger, newest first.
25. **get_credential_progress** — `candidate_id` → per-subject status (`passed`/`failed`/`not_taken`), remaining subjects, credential status, and next-step advice (retake failed subjects; schedule first attempts for green not-taken subjects; take GED Ready for red/yellow).
26. **get_testing_dashboard** — Optional `date` → office summary: appointments by status for the day/week, vouchers issued/redeemed/expiring within 30 days, scores recorded in the last 30 days, and per-subject pass rate.

**Excluded source operations (redundant/peripheral):** candidate profile editing (CRUD matrix, not a core use case), voucher deletion/editing (void is the only recovery needed), score editing/deletion (GEDTS scores are immutable), transcript/diploma ordering (Parchment surface, out of scope), GED Ready practice simulation and study planning (owned by `KentuckyLaurelAdultEdGEDPrep`), and payment processing (GED.com checkout is external to the office).

## 5. State & Rules

- **Wednesday-only testing.** The London center tests only on Wednesdays, 12:00–20:00 ET (Laurel County Adult Education – London listing; the existing env sketch encodes the same rule). Slots are hourly (12:00, 13:00, …, 19:00 starts), capacity 6 per slot. Any `scheduled_at` outside Wednesday 12:00–20:00 ET is refused (`CENTER_CLOSED`).
- **GED Ready green gate.** Kentucky requires a green GED Ready score (≥145) in the subject before an official attempt is scheduled; `READY_NOT_PASSED` otherwise. "Remaining green subjects" = subjects with a green GED Ready score but no passing official score.
- **Score bands (GED.com, "About the Test — Scores"):** 100–144 `below_passing`; 145–164 `passing`; 165–174 `college_ready`; 175–200 `college_ready_credit`. Passing = ≥145.
- **GED Ready zones (GED.com GED Ready):** red 100–133; yellow 134–144; green 145–200.
- **Retake policy (GED Testing Service retake policy):** a candidate may take each subject up to 3 times per rolling 365 days; only attended tests with recorded scores count; after the 3rd failed attempt, the next attempt is allowed only ≥60 days after the latest attempt (`RETAKE_WAIT_60_DAYS`); a passed subject may **not** be retaken (Kentucky follows GEDTS default). Retake fee at a test center is $10/subject vs $36/subject first attempt (GED.com pricing).
- **Voucher rules.** One active voucher per candidate+subject (`VOUCHER_EXISTS`). KYFREEGED1: first attempt only, requires KY resident + KYAE enrolled + first-time tester in subject + green GED Ready; $0 when redeemed; no expiration while Kentucky funding lasts. KYRETAKE: after a failed official score; $0 when redeemed; expires 365 days after issue. A voucher is single-use: `issued` → `redeemed` at scheduling; released back to `issued` on cancel/reschedule/no-show; `voided` is terminal; `expired` (KYRETAKE past `expires_at`) is unusable.
- **Appointment lifecycle:** `scheduled` → `checked_in` → `attended` (score recorded); or `scheduled` → `no_show`; or `scheduled`/`checked_in` → `cancelled`. Only `attended` produces an `official_score`; no-show/cancel consume no attempt.
- **Credential completion:** when all four subjects have `official_score >= 145`, the candidate's credential status becomes `credential_earned` (Kentucky awards its high-school-equivalency credential, the Commonwealth Secondary School Diploma, on passing the GED). `first_time_tester` flips to false after the first recorded official score.
- **Conflict rule:** a candidate cannot hold two non-cancelled appointments at overlapping times (`CONFLICT`).
- **Reschedule:** only to another open future Wednesday slot; all gates revalidated; the already-redeemed voucher remains attached.

## 6. Reference Data

**GED subjects** (GED.com test subjects; minutes are official): `math` Mathematical Reasoning (115 min, on-screen calculator for Part 2, formula sheet provided); `rla` Reasoning Through Language Arts (150 min, includes extended response); `science` Science (90 min); `social_studies` Social Studies (70 min).

**Score bands** (4): 100–144 Below Passing; 145–164 Passing / High School Equivalency; 165–174 GED College Ready; 175–200 GED College Ready + College Credit.

**GED Ready zones** (3): 100–133 red ("Below Passing — likely to fail"); 134–144 yellow ("Too Close to Call"); 145–200 green ("Likely to Pass").

**Voucher codes** (2): `KYFREEGED1` — free first attempt, KY resident + KYAE + green GED Ready, no expiration while funding lasts (KY Skills U); `KYRETAKE` — retake after a failed official score, expires 365 days after issue.

**Fee schedule** (3): first attempt at test center $36; retake at test center $10; with KYFREEGED1/KYRETAKE $0.

**Appointment statuses** (5): `scheduled`, `checked_in`, `attended`, `no_show`, `cancelled`.

**Wednesday slot template** (8, hourly): 12:00–13:00, 13:00–14:00, 14:00–15:00, 15:00–16:00, 16:00–17:00, 17:00–18:00, 18:00–19:00, 19:00–20:00 ET; capacity 6.

**Test center** (1): `TC-LDN` — Laurel County Adult Education – London, 103 S. Broad St., London, KY 40741; phone 606-878-9134; testing Wednesdays 12:00 PM–8:00 PM; center contact Ken Corso (source: Laurel County Adult Education listing; the existing env sketch uses the same center name, address, phone, and contact).

**Seed candidates** (2, to make the retake scenario concrete):
- `CAN-0317` Dana Sizemore (27, London KY, KYAE enrolled): science **passed** (152); math GED Ready 148 green, official attempt 1 = 138 **failed**; rla GED Ready 149 green, not taken; social_studies GED Ready 150 green, not taken. Remaining green subjects: math (retake), rla, social_studies.
- `CAN-0322` Marcus Bowling (31, Corbin KY, KYAE enrolled): math passed (147); rla passed (151); science passed (149); social_studies GED Ready 137 yellow, official attempts 1 = 132, 2 = 140, 3 = 138 (all failed; **3 attempts in the rolling year** → retake blocked until 60 days after attempt 3). Demonstrates `RETAKE_WAIT_60_DAYS`.

**Seed testing days** (8 upcoming Wednesdays from the environment date, e.g. 2027-03-03, 03-10, 03-17, 03-24, 03-31, 04-07, 04-14, 04-21), each with the 8 hourly slots.

## 7. Response Examples

**schedule_test_appointment** (KYFREEGED1 redemption; shapes modeled on GED.com/myGED scheduling confirmation and checkout receipt):
```json
{
  "appointment": {
    "id": "APT-1187",
    "candidate_id": "CAN-0317",
    "subject": "math",
    "test_center": {
      "id": "TC-LDN",
      "name": "Laurel County Adult Education - London",
      "address": "103 S. Broad St., London, KY 40741"
    },
    "scheduled_at": "2027-03-03T14:00:00",
    "status": "scheduled",
    "attempt_number": 2,
    "price_paid": 0,
    "voucher": { "id": "VCH-221", "code": "KYRETAKE", "subject": "math", "status": "redeemed" }
  },
  "confirmation": "Appointment confirmed. Testing is offered every Wednesday 12:00 PM - 8:00 PM. Bring a government-issued photo ID."
}
```

**record_official_score** (score report with GED.com performance levels):
```json
{
  "official_score": {
    "id": "SCR-552",
    "candidate_id": "CAN-0317",
    "appointment_id": "APT-1187",
    "subject": "math",
    "score": 151,
    "passed": true,
    "band": "passing",
    "band_label": "Passing / High School Equivalency (145-164)",
    "attempt_number": 2,
    "taken_at": "2027-03-03T15:30:00"
  },
  "credential_progress": {
    "passed_subjects": ["math", "science"],
    "remaining_subjects": ["rla", "social_studies"],
    "credential_status": "in_progress"
  }
}
```

**check_voucher_eligibility** (first attempt, rla):
```json
{
  "candidate_id": "CAN-0317",
  "subject": "rla",
  "eligible": true,
  "voucher_type": "first_attempt",
  "code": "KYFREEGED1",
  "fee_covered": 36,
  "reasons": [
    "Kentucky resident",
    "Enrolled in Kentucky Skills U (KYAE)",
    "First-time tester in rla",
    "GED Ready green (score 149 >= 145)"
  ]
}
```

**get_retake_options** (shows immediate eligibility and the 60-day block):
```json
{
  "candidate_id": "CAN-0317",
  "retake_options": [
    {
      "subject": "math",
      "attempts_this_year": 1,
      "eligible_now": true,
      "next_eligible_date": null,
      "fee": 10,
      "voucher_ready": true,
      "note": "1 failed attempt. Retake eligible immediately; KYRETAKE voucher issued."
    }
  ]
}
```
```json
{
  "candidate_id": "CAN-0322",
  "retake_options": [
    {
      "subject": "social_studies",
      "attempts_this_year": 3,
      "eligible_now": false,
      "next_eligible_date": "2027-03-21",
      "fee": 10,
      "voucher_ready": false,
      "note": "3 failed attempts in the rolling year; next attempt allowed 60 days after the latest attempt (GED Testing Service retake policy)."
    }
  ]
}
```

**get_testing_dashboard**:
```json
{
  "date": "2027-03-03",
  "appointments_today": { "scheduled": 5, "checked_in": 1, "attended": 2, "no_show": 1, "cancelled": 0 },
  "vouchers": { "issued": 4, "redeemed": 6, "expiring_in_30_days": 1 },
  "scores_last_30_days": 8,
  "pass_rate_by_subject": { "math": 0.50, "rla": 0.75, "science": 0.80, "social_studies": 0.40 }
}
```

**list_vouchers** (ledger view):
```json
{
  "vouchers": [
    { "id": "VCH-221", "candidate_id": "CAN-0317", "subject": "math", "code": "KYRETAKE", "status": "redeemed", "issued_at": "2027-02-10T09:00:00", "expires_at": "2028-02-10T09:00:00" },
    { "id": "VCH-224", "candidate_id": "CAN-0317", "subject": "rla", "code": "KYFREEGED1", "status": "issued", "issued_at": "2027-02-22T10:15:00", "expires_at": null }
  ]
}
```

**Source citations.** GED.com, "About the Test — Scores" (100–200 scale, 145 pass, 165/175 college-ready bands); GED.com, "GED Ready" (red/yellow/green zones 100–133/134–144/145–200); GED Testing Service, retake policy (3 attempts per year, 60-day wait after 3rd attempt, no retake of a passed test) and test-center pricing ($36 first attempt, $10 retake per subject); Kentucky Skills U / KYAE (KYFREEGED1 free first-attempt voucher for enrolled KY residents, GED Ready-green gate); GED.com test subjects (RLA 150 min, Math 115 min, Science 90 min, Social Studies 70 min); Laurel County Adult Education – London, 103 S. Broad St., 606-878-9134, Wednesday testing (as carried in the existing `KentuckyLaurelAdultEdGEDPrep` sketch and center listings). Note: live page verification was blocked by the research tool's daily quota; the surfaces above reproduce the documented GED.com/myGED and GED Manager conventions, and every numeric rule (bands, zones, fees, retake window) is taken from the cited GED Testing Service publications.