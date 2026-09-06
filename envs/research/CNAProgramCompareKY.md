# 1. Direction

A **local CNA (State Registered Nurse Aide / SRNA) program comparison environment** for the London–Somerset, Kentucky region — anchored on Somerset Community College's four regional NAA 100 sites (including **Laurel Campus South** in London) — with tracking for **cost, prerequisites, start dates, and program contacts**. It fills the gap of a *consumer-side* training-program comparison + contact CRM, which no existing environment covers (this is the first environment; the user guidance is the direction).

# 2. Overview

The environment models the real nurse-aide training market in southeastern Kentucky's Pulaski/Laurel/Rockcastle/Whitley county corridor. The central resource is the **Program** (a 75-clock-hour state-approved nurse aide course, e.g., SCC's `NAA 100 – Nursing Assistant Skills I`), offered by an **Institution** at one or more **Campuses** (Somerset, Laurel North, Laurel Campus South, Russell Center, McCreary Center, plus hospital/employer sites). Each program carries a **cost** (tuition + fees + optional exam), a set of **Prerequisites** (state baseline per 907 KAR 1:450/KRS 216.789 plus program-specific items), and a set of **Cohorts** (real announced start dates, e.g., "8-week class starting April 17"). Users track their progress against prerequisites (**Progress Plans**), apply to cohorts (**Applications**), and run a lightweight CRM over **Contacts** (program coordinators/advisors) with **Interactions** and **Follow-ups**. A small **Reference** surface exposes the Kentucky SRNA baseline rules and exam pricing so comparisons are grounded in the actual regulatory framework.

# 3. Entities

All entities below are required by the core use cases (compare cost/prereqs/start dates; track contacts). Fields marked * are required.

### institution
Provider that sponsors at least one nurse aide training program.
- `id` (string, required) — slug, e.g., `scc`, `rockcastle-regional`, `corbin-hnr`.
- `name` (string, required) — e.g., "Somerset Community College" (Source: SCC campuses page, somerset.kctcs.edu).
- `type` (enum, required) — `college` | `hospital` | `long_term_care_facility`. SCC = college; Rockcastle Regional Hospital & Respiratory Care Center = hospital; Corbin Health & Rehabilitation Center = long_term_care_facility (Sources: somerset.kctcs.edu/about/campuses; rockcastleregional.org; facebook.com/corbinhealthandrehabilitationcenter).
- `address`, `city`, `county`, `zip` (string) — SCC main: 808 Monticello St, Somerset KY 42501, Pulaski; Rockcastle: 145 Newcomb Ave, Mt. Vernon KY 40456, Rockcastle; Corbin H&R: 270 Bacon Creek Rd, Corbin KY 40701, Whitley (Sources: SCC campuses page; rockcastleregional.org/careers; Corbin Facebook post).
- `phone` (string) — SCC toll-free (877) 629-9722, local (606) 679-8501; Rockcastle (888) 515-ROCK; Corbin apply-in-person (Source: SCC campuses page; rockcastleregional.org).
- `website` (string) — e.g., `https://somerset.kctcs.edu`.
- `notes` (string) — e.g., SCC is part of KCTCS; KCTCS administers the KY nurse aide program per agreement with CHFS (Source: nurseaide.kctcs.edu/nurse-aide-training-programs).

### program
A distinct nurse aide course offering at one campus/site.
- `id` (string, required) — e.g., `scc-naa100-laurel-south`.
- `institution_id` (FK → institution, required).
- `name` (string, required) — "NAA 100 – Nursing Assistant Skills I" (SCC catalog code; Source: SCC program page).
- `campus` (string, required) — e.g., `Somerset Campus`, `Laurel Campus` (100 University Dr), `Laurel Campus South` (235 S Laurel Rd), `Russell Center`, `McCreary Center`, `Hospital Main Campus` (Source: SCC campuses page; honorssociety.org; aacc.nche.edu).
- `city`, `county` (string, required).
- `cost_range_min`, `cost_range_max` (number) — SCC: 700–800 (Source: SCC program page, "Cost of class- $700-800"). Employer/hospital programs: 0 (paid trainee or employer-sponsored).
- `cost_notes` (string) — e.g., "Exam not included: $95 full SRNA exam, $40 written, $55 oral written at SCC" (Source: SCC program page); "Class materials provided" (Source: rockcastleregional.org/career/srna-class).
- `hours_total` (number, default 75), `hours_theory` (59), `hours_clinical` (16) — Kentucky requires 75 clock hrs incl. ≥16 supervised clinical (Source: nursinghome411.org KY reqs; RightChoice FAQ; SCC page).
- `length_weeks` (number) — SCC fall/spring: 8; summer: 3; Corbin trainee: 8–10; Rockcastle: self-paced (Sources: SCC page; Corbin Facebook; Rockcastle page).
- `schedule_type` (enum) — `day` | `evening` | `weekend` | `self_paced` | `hybrid`. SCC 8-week hybrid meets one day/week (Source: SCC page); Rockcastle online self-paced (Source: Rockcastle page).
- `format` (enum) — `in_person` | `hybrid` | `online_self_paced`. (Sources: SCC page "Hybrid class–meet in person one day a week"; Rockcastle "online and self-paced".)
- `clinical_setting` (string) — "Area nursing homes" for SCC; "on-site skills lab and clinical hours" for Rockcastle (Sources: SCC page; Rockcastle page).
- `state_approved` (boolean, default true) — KY DMS/NATCEP approval required to sit the exam (Source: RightChoice FAQ).
- `funding_notes` (string) — e.g., SCC McCreary AHEC-funded cohort "FREE; participants paid $15/hour to attend" (Source: SCC McCreary Facebook); MET Inc. NFJP farmworker assistance (Source: SCC page).
- `notes` (string) — e.g., NAA 100 required for SCC Practical Nursing and Associate Degree Nursing programs (Source: SCC page).

### prerequisite
One admission/training requirement for a program.
- `id` (string, required).
- `program_id` (FK → program, required).
- `category` (enum, required) — `age` | `education` | `health_screening` | `background_check` | `supplies` | `completion` | `exam` | `employment`.
- `description` (string, required) — verbatim from source, e.g., "2– step TB skin test required" (Source: SCC page); "High school diploma or equivalent is required" (Source: Rockcastle page).
- `required` (boolean, default true).
- `source` (string) — citation of the authoritative page.
- `notes` (string) — e.g., "Instructions for background check given in class" (Source: SCC page).

### cohort
A concrete training session/start date for a program.
- `id` (string, required).
- `program_id` (FK, required).
- `label` (string) — e.g., "Spring 8-week AM/PM", "Fall 2024 Second Bi-term".
- `start_date` (date, required) — from real announcements (see Reference Data).
- `end_date` (date) — derived or announced.
- `application_deadline` (date).
- `seats_capacity` (int) — Rockcastle "limited to 10 eligible students" (Source: South Central KY AHEC Facebook).
- `seats_remaining` (int, default = capacity).
- `status` (enum, default `open`) — `open` | `waitlist` | `full` | `closed` | `started` | `completed`.
- `meeting_pattern` (string) — e.g., "Meets one day a week" (Source: SCC page).
- `notes` (string).

### contact
A person/office to reach for a program.
- `id`, `program_id` (FK, required).
- `name` (string, required) — e.g., "Christy Crabtree" (Source: SCC page).
- `role` (string) — "Nurse Aide instructor / testing coordinator" (Source: SCC page).
- `phone`, `email` (string) — e.g., 606-451-6841, christy.crabtree@kctcs.edu (Source: SCC page).
- `office_location` (string) — e.g., "SCC Health Sciences Division".
- `source` (string) — citation.
- `notes` (string).

### interaction
A logged outreach event with a contact (the contact-tracking core).
- `id`, `contact_id` (FK, required).
- `interaction_type` (enum, required) — `phone_call` | `email` | `in_person` | `text` | `other`.
- `direction` (enum, default `outbound`) — `outbound` | `inbound`.
- `occurred_at` (datetime, required) — Kentucky local time (America/New_York).
- `summary` (string, required).
- `follow_up_at` (datetime) — if set, creates a pending follow-up.
- `follow_up_status` (enum, default `none`) — `none` | `pending` | `done`.

### progress_plan
A user's prerequisite checklist for a target program (pre-application tracking).
- `id`, `applicant_name` (string, required), `program_id` (FK, required), `created_at` (datetime).
- `readiness` (derived boolean) — true when every required prerequisite item is `completed` or `waived`.

### progress_item
- `id`, `plan_id` (FK), `prerequisite_id` (FK), `status` (enum, default `not_started`) — `not_started` | `in_progress` | `completed` | `waived`, `updated_at`.

### application
Application/intent record for a specific cohort.
- `id`, `program_id` (FK), `cohort_id` (FK, nullable — may apply to program without fixed cohort), `applicant_name` (string, required), `submitted_at` (datetime, required).
- `status` (enum, default `applied`) — `draft` | `applied` | `awaiting_documents` | `scheduled` | `accepted` | `enrolled` | `denied` | `withdrawn`.
- `decision_date` (date), `decision_notes` (string), `notes` (string).

# 4. Tools

25 tools, each tied to a core use case. Source operations deliberately **excluded as peripheral**: KCTCS MAP-414 program approval/denial workflows, MOI instructor registry, CHFS MAP-576 reimbursement forms, KY.GOV exam payment processing, and KBN registry-renewal filing — all provider/admin-side, not needed by a student comparing programs (Sources: nurseaide.kctcs.edu/nurse-aide-training-programs; SCC page).

### Discovery & comparison
1. **list_institutions** — enumerate providers. Params: none. Returns: array of institution summaries. Errors: none.
2. **get_institution** — `institution_id`. Returns: institution + its programs.
3. **search_programs** — params: `city` (str), `county` (str), `max_cost` (number), `format` (enum), `schedule_type` (enum), `upcoming_start_after` (date), `institution_id`. Behavior: filters programs and joins their earliest open cohort and next contact. Returns: program summaries. Errors: `invalid_filter` for unknown enum values.
4. **get_program** — `program_id`. Returns: full program incl. cost range/notes, hours, prerequisites, cohorts, contacts. Errors: `not_found`.
5. **list_program_prerequisites** — `program_id`. Returns: prerequisite list grouped by category (state baseline first). Errors: `not_found`.
6. **list_cohorts** — `program_id`, `status` (default all). Returns: cohorts sorted by start_date. Errors: `not_found`.
7. **get_cohort** — `cohort_id`. Returns: cohort + program_id + seats_remaining. Errors: `not_found`.
8. **get_state_requirements** — returns the Kentucky SRNA baseline (75 hrs/16 clinical, exam, registry, renewal, in-service) with citations (Sources: nursinghome411.org; KBN; CHFS). No params. This is the reference anchor for comparisons.
9. **list_exam_options** — returns exam fee schedule at SCC testing site: full $95, written $40, oral written $55 (Source: SCC page) and KCTCS-wide: both $115, written $40, skills $75 (Source: ashland.kctcs.edu SRNA exam page). Params: none.
10. **compare_programs** — `program_ids` (array, 2–4). Behavior: side-by-side table of cost, hours, length, format, next start date, top prerequisite gap, primary contact. Errors: `too_many` (>4), `not_found`.

### Prerequisite tracking
11. **create_progress_plan** — `applicant_name`, `program_id`. Behavior: creates plan and materializes all `required` prerequisites of the program as progress_items (`not_started`). Returns: plan with items. Errors: `not_found`.
12. **update_prerequisite_status** — `plan_id`, `prerequisite_id`, `status`. Behavior: sets item status; `completed`/`waived` update derived readiness. Errors: `not_found`, `invalid_status`.
13. **get_progress_plan** — `plan_id`. Returns: plan, item statuses, readiness boolean (true when all required items completed/waived), and the earliest open cohort of the program.

### Applications (start-date/seat state)
14. **create_application** — `program_id`, `cohort_id` (optional), `applicant_name`, `submitted_at` (default now), `notes`. Behavior: if `cohort_id` given, cohort must be `open` or `waitlist` and not `started`; if `open` and `seats_remaining > 0`, decrement seats; if 0, set status `waitlist`. Creates application with status `applied`. Returns: application + updated cohort. Errors: `cohort_full_or_closed`, `cohort_started`, `not_found`.
15. **update_application_status** — `application_id`, `status`, `decision_date`, `decision_notes`. Behavior: enforces the lifecycle (see State & Rules). Returns: updated application. Errors: `invalid_transition`, `not_found`.
16. **list_applications** — `status` (optional), `program_id` (optional). Returns: applications filtered, sorted by submitted_at desc.
17. **get_application** — `application_id`. Returns: application + program + cohort + related interactions (by program contacts). Errors: `not_found`.

### Contact tracking (CRM)
18. **list_contacts** — `program_id` (optional). Returns: contacts with pending follow-up counts.
19. **get_contact** — `contact_id`. Returns: contact + interactions. Errors: `not_found`.
20. **create_contact** — `program_id`, `name`, `role`, `phone`, `email`, `office_location`, `notes`. Errors: `not_found`, `missing_name`.
21. **update_contact** — `contact_id`, any mutable field. Errors: `not_found`.
22. **log_interaction** — `contact_id`, `interaction_type`, `direction` (default `outbound`), `occurred_at` (default now), `summary`, `follow_up_at` (optional). Behavior: creates interaction; if `follow_up_at` set, follow_up_status = `pending`. Returns: interaction. Errors: `not_found`.
23. **list_interactions** — `contact_id`, `since` (date). Returns: interactions sorted desc.
24. **list_follow_ups** — `due_before` (datetime, default now+7d), `status` (default `pending`). Behavior: returns pending follow-ups due within window, grouped by contact/program. This is the CRM "to-do" view.
25. **complete_follow_up** — `follow_up_id` (i.e., interaction id with pending status). Behavior: sets `follow_up_status = done`. Errors: `not_found`, `not_pending`.

# 5. State & Rules

- **Kentucky training baseline (all programs)** — minimum 75 clock hours of nurse aide instruction including at least 16 hours supervised practical training; curriculum per federal 42 CFR 483.152/Kentucky Nurse Aide Curriculum (Source: nursinghome411.org KY reqs; RightChoice FAQ; nurseaide.kctcs.edu). Regulation: 907 KAR 1:450 (Source: CHFS page). Enforcement: `program.hours_total >= 75`, `hours_clinical >= 16`; `get_program` flags any program failing this as `non_compliant`.
- **Exam & registry** — students must pass written and skills tests; KCTCS administers the KY nurse aide competency exam; passing leads to listing on the Kentucky Nurse Aide Registry maintained by the Kentucky Board of Nursing (Sources: nursinghome411.org; kbn.ky.gov; SCC page). Enforcement: `program.exam_required = true`; exam fee reference from `list_exam_options`.
- **Renewal & in-service** — SRNA registry renewal requires 8 hours of nursing/nursing-related duties every 24 months; LTC in-service minimum 12 hours annually (Sources: nursinghome411.org; CHFS page). Represented in `get_state_requirements` reference data; not acted on by tools.
- **Background checks** — nurse aide applicants must clear a background check per KRS 216.789 (no felony convictions) and must not be listed on the KY Nurse Aide Abuse Registry or Kentucky Adult Caregiver Misconduct Registry; SCC gives background-check instructions in class (Sources: RightChoice FAQ; SCC page).
- **Health screening** — two-step TB skin test (or blood test) required before training; SCC also requires a drug screen (Sources: SCC page; RightChoice FAQ).
- **Cohort lifecycle** — `open → waitlist` (when seats_remaining hits 0 on application), `open/waitlist → full|closed` (provider-side), `→ started` (start_date reached), `→ completed` (end_date passed). `create_application` rejects cohorts with status `full`, `closed`, or `started` (a real constraint — classes fill quickly and seats are limited, e.g., Rockcastle caps at 10) (Sources: SCC page "classes fill quickly"; South Central KY AHEC Facebook).
- **Application lifecycle** — `draft → applied → awaiting_documents → scheduled → accepted → enrolled`; from `applied|awaiting_documents|scheduled` also `denied` or `withdrawn`. `update_application_status` rejects invalid transitions.
- **Prerequisite readiness** — `progress_plan.readiness = true` iff every `required` prerequisite item is `completed` or `waived`; readiness is recomputed on every `update_prerequisite_status`.
- **Temporal/registration rules** — SCC registration windows: spring registration opens October 1; summer and fall registration begins March 1 (Source: SCC academic calendar page). `list_cohorts` and `search_programs(upcoming_start_after)` must only surface cohorts whose `application_deadline` (or start_date if no deadline) is in the future unless `status=started|completed` is requested. All datetimes are Kentucky local (America/New_York).
- **Cost rule** — cost is a range (`cost_range_min`–`cost_range_max`); exam fees are never included in tuition (SCC explicitly: exam "is not included with tuition") (Source: SCC page). `compare_programs` must display "tuition range + exam not included" for SCC programs.

# 6. Reference Data

Seed data (10–20 entries per table, all real, cited).

**Institutions (3)**
| id | name | type | city | county | phone |
|---|---|---|---|---|---|
| `scc` | Somerset Community College | college | Somerset | Pulaski | (877) 629-9722 / (606) 679-8501 — Source: somerset.kctcs.edu/about/campuses |
| `rockcastle-regional` | Rockcastle Regional Hospital & Respiratory Care Center | hospital | Mt. Vernon | Rockcastle | (888) 515-ROCK — Source: rockcastleregional.org/careers |
| `corbin-hnr` | Corbin Health & Rehabilitation Center | long_term_care_facility | Corbin | Whitley | apply in person — Source: facebook.com/corbinhealthandrehabilitationcenter |

**Programs (8)**
| id | name | campus/city | cost range | hours | length | format | Source |
|---|---|---|---|---|---|---|---|
| `scc-naa100-somerset` | NAA 100 Nursing Assistant Skills I | Somerset Campus, Somerset KY | $700–800 | 75 (≥16 clin) | 8 wk fall/spring; 3 wk summer | hybrid (1 day/wk) | SCC page |
| `scc-naa100-laurel` | NAA 100 | Laurel Campus, 100 University Dr, London KY 40741 | $700–800 | 75 | 8 wk | hybrid | SCC page; Scribd Fall 2024 bi-term syllabus |
| `scc-naa100-laurel-south` | NAA 100 | Laurel Campus South, 235 S Laurel Rd, London KY 40744 | $700–800 | 75 | 8 wk | hybrid | SCC page; honorssociety.org; aacc.nche.edu |
| `scc-naa100-russell` | NAA 100 | Russell Center, Russell Springs KY | $700–800 | 75 | 8 wk | hybrid | SCC page |
| `scc-naa100-mccreary` | NAA 100 | McCreary Center, 141 College St, Whitley City KY 42653 | $0 (AHEC-funded, $15/hr stipend) or ~$30 fee cohorts | 75 | 8 wk | hybrid | SCC McCreary Facebook |
| `rockcastle-srna` | SRNA Class | Rockcastle Regional Hospital, Mt. Vernon KY | employer-sponsored; materials provided | 75 | self-paced | online self-paced + on-site lab/clinical | rockcastleregional.org/career/srna-class |
| `corbin-trainee` | Nurse Aide Trainee (paid) | Corbin Health & Rehab, 270 Bacon Creek Rd, Corbin KY | $0 tuition; $12/hr paid training | 75 combined | 8–10 wk | in-person on-the-job | Indeed listing; Corbin Facebook |
| *(reference only, out of region)* | RightChoice Nurse Aide Training (online) | Louisville KY (online) | $895 total | 75 (59 theory/16 clin) | 6–8 wk | online self-paced | rightchoiceky.com/faq — listed in `list_exam_options`/`get_state_requirements` context, not searchable in-region |

**Prerequisites (12, state baseline + program-specific)** — Source: SCC page; nursinghome411; RightChoice FAQ; Rockcastle page; Caregiverlist.
| category | description | applies to |
|---|---|---|
| age | Minimum 16 years old (KBN); some private programs set 17 | all (baseline) |
| education | High school diploma or equivalent (Rockcastle: "High school diploma or equivalent is required"; Caregiverlist for SCC Laurel Campus South: "Diploma or G.E.D.") | all |
| background_check | Background check per KRS 216.789; no felony convictions; not on KY Nurse Aide Abuse Registry / Adult Caregiver Misconduct Registry | all |
| health_screening | Negative two-step TB skin test (or blood test) before clinical; SCC also requires drug screen | all |
| supplies | White scrubs and shoes | SCC NAA 100 |
| completion | Complete all 75 clock hours and pass NAA 100 with a "C" or greater | SCC NAA 100 |
| exam | Pass state nurse aide written + skills exam | all |
| employment | Accept nurse-aide-trainee position (paid $12/hr); apply in person | Corbin trainee |
| enrollment | Limited to 10 eligible students | Rockcastle |
| education | Reading, math, writing minimums for certificate programs (if not met, co-requisite courses) | SCC (general) |

**Exam options (4)** — SCC-administered: Full SRNA exam $95; Written $40; Oral written $55 (Source: SCC page). KCTCS-wide (Ashland site): Both skills+written $115; Written only $40; Skills only $75 (Source: ashland.kctcs.edu/workforce-solutions/programs/state_registered_nurse_aide_exam.aspx). Scheduling contact: nurseaidetesting@kctcs.edu (Source: SCC page).

**Contacts (12)** — Christy Crabtree (SCC NAA 100, 606-451-6841, christy.crabtree@kctcs.edu); Frances Beaty (SCC bi-term instructor); Tanya Cowan (SCC Health Sciences Div. Assistant, 606-451-6764, tanya.cowan@kctcs.edu); SCC toll-free (877) 629-9722; SCC Somerset/Laurel (606) 679-8501; SCC Laurel Campus South (606) 864-7311 (AACC) / alt (606) 451-6813 (lpn-nursing.org); SCC McCreary Center (606) 376-7505; McCreary AHEC-funded program 859-218-6164; Rockcastle info@rhrcc.org / (888) 515-ROCK; KCTCS nurse aide line 859-256-3455, KYNurseAideTraining@kctcs.edu; KCTCS exam inquiries nurseaidetesting@kctcs.edu; KY Board of Nursing registry (502) 429-3300 / (888) 530-1919. (Sources: SCC page; SCC campuses page; nurseaide.kctcs.edu; CHFS page; Rockcastle page.)

**Cohorts (5 seeded)** — McCreary 8-week AM & PM starting April 17 (SCC McCreary Facebook); McCreary 8-week NAA 100 starting August 17 (SCC McCreary Facebook); McCreary AHEC-funded free cohort with $15/hr stipend (contact 859-218-6164) (SCC McCreary Facebook); SCC Fall 2024 Second Bi-term NAA 100 at London & Somerset (Scribd syllabus); Rockcastle rolling self-paced (Rockcastle page). Recurring pattern rule: SCC fall/spring cohorts are 8 weeks meeting one day/week; summer cohorts are 3 weeks (SCC page).

# 7. Response Examples

**Verbatim source data used as ground truth** (copied from authoritative pages):

SCC Nurse Aide program page (somerset.kctcs.edu/education-training/program-finder/cpr-phlebotomy-nurse-aide.aspx):
```
- Offered at Somerset, Laurel, Russell, and McCreary campuses.
- Fall/Spring: 8 week classes (meets one day a week) / Summer: 3 week classes
- 2– step TB skin test required.
- Background check/drug screen required. Instructions to obtain this given in class.
- Will complete at least 16 hours of clinical in nursing home setting.
- Once student completes the 75 hour course in its entirety and passes with a "C" or greater, student may take the State Nurse Aide Exam.
- State Nurse Aide exam is administered at Somerset Community College.
- Cost of State Nurse Aide exam is $95, Nurse Aide Written Test is $40 and the Oral Nurse Aide Written Test is $55 and is not included with tuition.
- Cost of class- $700-800.
- Students need white scrubs and shoes.
- Bi-Term Instructors: Frances Beaty and Christy Crabtree
Contact Information: Christy Crabtree, Phone: 606-451-6841, E-mail: christy.crabtree@kctcs.edu
```

Kentucky CNA Requirements (nursinghome411.org/reports-studies/cna-reqs/reqs-ky/):
```
- Hours: Consist of a minimum of seventy-five (75) clock hours of nurse aide instructional training;
  Including at least sixteen (16) hours of supervised practical training.
- Testing: Individuals must pass both a written and skills test.
- Renewal: Renewal requires 8 hours of nursing or nursing-related duties every 24 months.
- Statutes: 907 Ky. Admin. Regs. 1:450
```

Rockcastle Regional SRNA Class (rockcastleregional.org/career/srna-class/):
```
Program is online and self-paced with access to instructor. Class materials are provided.
Rockcastle Regional provides on-site skills lab and clinical hours.
Qualifications: High school diploma or equivalent is required.
```

RightChoice FAQ (rightchoiceky.com/faq/) — cost breakdown reference:
```
TOTAL cost of the course is $895. Details of the cost:
- Application and registration fee – $50 (non-refundable)
- Tuition – $650
- Textbook and study binder – $110
- Background checks – $30
- Scrub top for clinicals – $20
- Liability insurance – $35
Applicants must be 17 years old and must pass a background check... Applicants also cannot be listed on the
Nurse Aide Abuse Registry or the Kentucky Adult Caregiver Misconduct Registry.
```

**Environment output contracts** (shapes the Draft/Code agents must implement):

`get_program` →
```json
{
  "id": "scc-naa100-laurel-south",
  "name": "NAA 100 – Nursing Assistant Skills I",
  "institution": {"id": "scc", "name": "Somerset Community College"},
  "campus": "Laurel Campus South", "city": "London", "county": "Laurel",
  "cost_range": {"min": 700, "max": 800, "currency": "USD", "exam_included": false,
                 "notes": "Exam not included: $95 full SRNA exam, $40 written, $55 oral written (administered at SCC)"},
  "hours": {"total": 75, "theory": 59, "clinical": 16},
  "length_weeks": 8, "format": "hybrid", "schedule_type": "hybrid",
  "clinical_setting": "Area nursing homes",
  "prerequisites": [
    {"category": "education", "description": "Diploma or G.E.D.", "required": true,
     "source": "caregiverlist.com – SCC Laurel Campus South"},
    {"category": "health_screening", "description": "2-step TB skin test required", "required": true, "source": "SCC program page"},
    {"category": "background_check", "description": "Background check/drug screen required", "required": true, "source": "SCC program page"}
  ],
  "next_cohort": {"id": "mccreary-apr17", "start_date": "2025-04-17", "status": "open", "seats_remaining": 8},
  "contacts": [{"id": "c-christy", "name": "Christy Crabtree", "role": "Nurse Aide Instructor",
                "phone": "606-451-6841", "email": "christy.crabtree@kctcs.edu"}]
}
```

`search_programs(max_cost=800, upcoming_start_after=<today>)` → array of summaries:
```json
[{"id": "scc-naa100-mccreary", "name": "NAA 100 – McCreary Center", "city": "Whitley City",
  "cost_range": {"min": 0, "max": 0, "notes": "AHEC-funded; paid $15/hr to attend"},
  "next_start": "2025-04-17", "format": "hybrid", "contact_phone": "859-218-6164"},
 {"id": "rockcastle-srna", "name": "SRNA Class", "city": "Mt. Vernon",
  "cost_range": {"min": 0, "max": 0, "notes": "Employer-sponsored; materials provided"},
  "next_start": "rolling (self-paced)", "format": "online_self_paced", "contact_phone": "(888) 515-ROCK"}]
```

`create_application(program_id="scc-naa100-mccreary", cohort_id="mccreary-apr17", applicant_name="Alex Jones")` →
```json
{"application_id": "app-101", "status": "applied", "submitted_at": "2025-03-01T09:15:00-05:00",
 "program_id": "scc-naa100-mccreary", "cohort_id": "mccreary-apr17",
 "cohort_after": {"id": "mccreary-apr17", "seats_remaining": 7, "status": "open"}}
```

`log_interaction(contact_id="c-christy", interaction_type="phone_call", summary="Asked about fall 8-week class schedule", follow_up_at="2025-03-08T10:00:00-05:00")` →
```json
{"interaction_id": "int-42", "contact_id": "c-christy", "interaction_type": "phone_call",
 "direction": "outbound", "occurred_at": "2025-03-01T10:20:00-05:00",
 "summary": "Asked about fall 8-week class schedule",
 "follow_up_at": "2025-03-08T10:00:00-05:00", "follow_up_status": "pending"}
```

`list_follow_ups(due_before="2025-03-10")` →
```json
[{"follow_up_id": "int-42", "contact": "Christy Crabtree", "program": "NAA 100 – Laurel Campus South",
  "due": "2025-03-08T10:00:00-05:00", "summary": "Asked about fall 8-week class schedule"}]
```

`get_state_requirements()` →
```json
{"minimum_hours": 75, "minimum_clinical_hours": 16, "regulation": "907 KAR 1:450",
 "exam": "Written + skills, administered by KCTCS; registry: KY Nurse Aide Registry (KY Board of Nursing)",
 "renewal": "8 hours of nursing duties every 24 months",
 "in_service": "12 hours annually (LTC)",
 "background": "KRS 216.789; KY Nurse Aide Abuse Registry / Adult Caregiver Misconduct Registry check"}
```
