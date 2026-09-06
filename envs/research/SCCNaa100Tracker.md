1. **Direction**
A single-applicant application tracker for the **SCC NAA 100 spring-cohort** (Somerset Community College, Laurel Campus South, London KY): it tracks the three required paperwork items (health form/physical, TB test, background check) to the 3/15 early-registration discount and 3/20 application deadlines. This fills the gap left by `CNAProgramCompareKY` (multi-program comparison + CRM) and `KentuckyLaurelAdultEdGEDPrep` (GED prep): neither follows one applicant's clinical paperwork pipeline through appointment booking, document submission, clearance, payment, and admission against hard calendar deadlines.

2. **Overview**
The environment reproduces the admission pipeline a would-be nurse aide applicant runs against Somerset Community College's **NAA 100 – Nursing Assistant Skills I** (Laurel Campus South, London, KY) spring 2027 cohort. The applicant creates a draft application, then works three seeded paperwork requirements — **health form & physical exam**, **2-step TB test**, and **background check/drug screen** — from not-started through submitted and approved, using discoverable regional appointment providers and a background-check request flow. Submitting the application and paying the tuition fee before **2027-03-15 23:59 ET** locks in the **$50 early-registration discount** ($700 vs $750); the application must be in by **2027-03-20 23:59 ET**; all paperwork must be submitted by **2027-04-13** and cleared before the clinical rotation begins **2027-06-01**. A readiness checker and deadline dashboard expose the applicant's position at every step. Program facts, fees, contacts, and Kentucky SRNA baseline are grounded in the SCC program page, caregiverlist.com, KBN, 907 KAR 1:450, and KRS 216.789 (as previously researched and cited in the `CNAProgramCompareKY` sketch); the 2027 dates, $750 tuition, $50 discount, and paperwork-deadline structure are scenario-specified by this environment.

3. **Entities**

**Program** (reference, read-only) — the seeded SCC NAA 100 offering the tracker targets.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | `scc-naa100-laurel-south` | Program id (matches CNAProgramCompareKY id). |
| name | string | `NAA 100 – Nursing Assistant Skills I` | Course name (SCC program page). |
| institution | dict | `{name: "Somerset Community College"}` | Sponsor; 808 Monticello St, Somerset, KY 42501; (877) 629-9722 (sketch). |
| campus | string | `Laurel Campus South` | Campus/site (caregiverlist.com – SCC Laurel Campus South). |
| city / county | string | `London` / `Laurel` | Program location. |
| hours_total / hours_theory / hours_clinical | int | 75 / 59 / 16 | Kentucky baseline 75 with ≥16 clinical (907 KAR 1:450). |
| length_weeks | int | 8 | Program length (sketch). |
| format | string | `hybrid` | Delivery format (sketch). |
| clinical_setting | string | `Area nursing homes` | Where clinical hours occur (sketch). |
| state_approved | bool | true | Kentucky state-approved (sketch). |
| contact | dict | `{name: "Christy Crabtree", role: "Nurse Aide Instructor", phone: "606-451-6841", email: "christy.crabtree@kctcs.edu"}` | Program contact (sketch). |
| source | string | `SCC program page; caregiverlist.com – SCC Laurel Campus South` | Citation. |

**Cohort** (direct, mutable seats) — the concrete Spring 2027 offering; all deadlines and pricing live here.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | `scc-naa100-spring2027` | Cohort id. |
| program_id | string | FK → Program | Owning program. |
| label | string | `Spring 2027 8-week AM/PM` | Cohort label (pattern from sketch `Spring 8-week AM/PM`). |
| start_date | string | `2027-04-27` | Class start (scenario). |
| end_date | string | `2027-06-22` | Derived start + 8 weeks. |
| clinical_start_date | string | `2027-06-01` | Clinical rotation start; anchors health-form 12-month validity. |
| application_deadline | string | `2027-03-20` | Hard application deadline (scenario). |
| early_registration_deadline | string | `2027-03-15` | Discount cutoff (scenario). |
| paperwork_deadline | string | `2027-04-13` | All paperwork submitted deadline (scenario). |
| seats_capacity / seats_remaining | int | 10 / 10 | Seats; `submit_application` decrements, 0 → waitlist. |
| status | string | enum `open \| waitlist \| full \| started \| completed` | Open initially; transitions by seats and dates. |
| tuition | int | 750 | Course fee, within the sourced $700–800 range (sketch). |
| early_discount_amount | int | 50 | Scenario-specified early-registration discount. |
| meeting_pattern | string | `Meets one day a week` | Cadence (sketch). |
| notes | string | nullable | Cohort notes. |

**Applicant** (direct) — the person applying; created by `create_application`.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | generated, e.g. `APP-A1` | Applicant id. |
| first_name / last_name | string | required | Legal name for the application and background check. |
| date_of_birth | string | YYYY-MM-DD; age ≥ 16 at creation | Minimum age 16 per KBN pre-age requirement (sketch). |
| age | int | derived | From date_of_birth. |
| ky_resident | bool | derived from address | Kentucky mailing address flag. |
| address | string | required | Mailing address. |
| phone / email | string | required | Contact info. |
| education_status | string | enum `hs_diploma \| ged \| none` | Diploma or G.E.D. required to submit (caregiverlist source). |
| created_at | string | now, America/New_York | Creation timestamp. |

**Application** (direct) — the applicant's application record; owns discount, payment, and decision state.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | generated, e.g. `APP-2027-001` | Application id. |
| applicant_id | string | FK → Applicant | Owner. |
| cohort_id | string | FK → Cohort | Target cohort. |
| status | string | enum `draft \| submitted \| under_review \| accepted \| waitlisted \| denied \| withdrawn` | Lifecycle state. |
| submitted_at | string | nullable; defaults to now | Submission timestamp; overridable for deadline demos. |
| early_registration_qualified | bool | derived | True iff submitted_at ≤ early deadline AND a payment was recorded by the early deadline. |
| discount_applied | int | 50 or 0 | `$50` when qualified, else `0`; recomputed on each payment. |
| total_due | int | derived | `tuition − discount_applied` (750 or 700). |
| total_paid | int | derived | Sum of Payment amounts. |
| payment_status | string | enum `unpaid \| partial \| paid_in_full` | Derived from total_paid vs total_due. |
| decision_date / decision_notes | string | nullable | Set by `update_application_status` when accepted/denied/waitlisted. |
| notes | string | nullable | Free text. |

**Requirement** (reference, read-only) — the seeded paperwork checklist.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | `req-health-form`, `req-tb`, `req-bg` | Requirement ids. |
| category | string | enum `health_screening \| background_check` | Category. |
| name | string | e.g. `Health form & physical exam` | Short name. |
| description | string | verbatim text (see Reference Data) | Full requirement wording with source. |
| source | string | citation | `SCC program page`, `KRS 216.789`, scenario spec. |
| required | bool | true | Always required. |
| deadline_role | string | `paperwork` | All three fall under the 2027-04-13 paperwork deadline. |
| sort_order | int | 1..3 | Display order: health form, TB test, background check. |

**PaperworkItem** (direct) — the applicant's tracking record for one requirement; carries type-specific fields for the TB protocol.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | generated | Item id. |
| applicant_id | string | FK → Applicant | Owner. |
| requirement_id | string | FK → Requirement | Which requirement. |
| status | string | enum `not_started \| in_progress \| submitted \| approved \| flagged` | Lifecycle (see State & Rules). |
| submitted_at / approved_at | string | nullable | Milestone timestamps. |
| flagged_reason | string | nullable | Reason set by `flag_paperwork`. |
| exam_date | string | nullable; health item only | Date of physical; must be within 12 months of clinical_start_date. |
| tb_step1_at / tb_step1_result | string | nullable; tb item only | Step-1 placement date and result (`negative`/`positive`). |
| tb_step2_at / tb_step2_result | string | nullable; tb item only | Step-2 read date and result; must be 7–21 days after step 1. |
| chest_xray_required / chest_xray_result | bool/string | nullable; tb item only | Set when a PPD step is positive; `chest_xray_result` in `no_active_tb \| active_tb`. |
| notes | string | nullable | Free text (e.g., provider name, form details). |
| updated_at | string | now | Last change. |

**Appointment** (direct) — a booked clinical/administrative appointment that advances a paperwork item.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | generated | Appointment id. |
| applicant_id | string | FK → Applicant | Owner. |
| paperwork_item_id | string | FK → PaperworkItem | Item it advances. |
| type | string | enum `physical_exam \| tb_test_step1 \| tb_test_step2 \| chest_xray` | Appointment kind. |
| provider_id | string | FK → Provider (reference) | Where booked. |
| scheduled_at | string | required; future | Appointment datetime (ET). |
| status | string | enum `scheduled \| completed \| cancelled` | Lifecycle. |
| result | string | nullable | Set by `record_appointment_result`. |
| notes | string | nullable | Free text. |

**BackgroundCheckRequest** (direct) — the background-check request lifecycle.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | generated | Request id. |
| applicant_id | string | FK → Applicant | Owner. |
| paperwork_item_id | string | FK → PaperworkItem (req-bg) | The background item. |
| agency | string | `KY State Police + KBN registries (KRS 216.789)` | Check scope (reference data). |
| requested_at | string | now | When initiated. |
| status | string | enum `requested \| clear \| flagged` | Outcome. |
| report_reference | string | nullable | Report/control number returned on clear. |
| fee | int | 0 | No separate fee in this environment (covered by course fees). |

**Payment** (direct) — tuition payments against the application.
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | generated | Payment id. |
| application_id | string | FK → Application | Owning application. |
| amount | int | > 0 | Amount paid (USD). |
| paid_at | string | defaults to now; overridable | Payment timestamp (ET); drives discount qualification. |
| method | string | enum `card \| check \| cash \| scholarship` | Payment method. |
| kind | string | `tuition` | Fixed in this environment (exam fees are separate, not collected here). |
| receipt_id | string | generated | Receipt number. |

4. **Tools** (23 tools; all timestamps are America/New_York)

**Reference & discovery**
- `get_program_overview` — Returns the Program, the Spring 2027 Cohort (with all deadlines, seats, tuition, discount), and the program contact. No parameters. Never refuses.
- `list_requirements` — Returns the seeded Requirement checklist (health form/physical, TB test, background check) with descriptions, sources, and the 2027-04-13 paperwork deadline. No parameters.
- `get_requirement(requirement_id)` — Returns one Requirement with full verbatim description and source. Unknown id → `not_found`.
- `get_cohort` — Returns the Cohort with current seats/status and date-derived status transitions (started after 2027-04-27, completed after 2027-06-22). No parameters.
- `get_cost_summary` — Returns tuition ($750), early-discount amount ($50), early vs standard total ($700/$750), payment_status, and the SCC exam fee schedule ($95 full SRNA, $40 written, $55 oral written; scheduling contact `nurseaidetesting@kctcs.edu`) as separate from tuition.

**Application setup & submission**
- `create_application(first_name, last_name, date_of_birth, address, phone, email, education_status)` — Creates the Applicant (validates age ≥ 16 → `UNDERAGE`) and a draft Application with three PaperworkItems seeded at `not_started` (one per requirement). Returns the application, applicant, and seeded items. Duplicate applicant (same name + DOB) → `DUPLICATE_APPLICANT`.
- `submit_application(application_id, submitted_at?)` — Validates education_status ∈ {hs_diploma, ged} (`EDUCATION_REQUIRED`), seats_remaining > 0 (`COHORT_FULL`), and submitted_at ≤ 2027-03-20 23:59 ET (`APPLICATION_DEADLINE_PASSED` → application becomes `waitlisted` if the deadline has passed but seats remain, else refuses). Decrements seats_remaining (0 → cohort `waitlist`), sets status `submitted`, records submitted_at (default now). Returns the application with `early_registration_eligible_until` guidance.
- `quote_early_registration(application_id)` — Computes the discount qualification: `early_registration_qualified = submitted_at ≤ 2027-03-15T23:59:59-04:00 AND at least one Payment with paid_at ≤ 2027-03-15T23:59:59-04:00`. Returns qualified bool, current discount_applied, amount still saved if the applicant pays by the deadline, and the deadline datetime. Unknown id → `not_found`.
- `pay_registration_fee(application_id, amount, method, paid_at?)` — Records a Payment (kind=tuition), recomputes `discount_applied` via the early-registration rule (50 if qualified else 0), `total_due`, `total_paid`, and `payment_status`. Returns the payment and updated application finances. Unknown id → `not_found`; amount ≤ 0 → `INVALID_AMOUNT`.
- `get_application(application_id)` — Returns the application with applicant, cohort (deadlines/seats), per-item paperwork status, payments, discount, total_due/paid, and decision. Unknown id → `not_found`.
- `update_application_status(application_id, status, decision_date?, decision_notes?)` — Program-side decision. Allowed transitions: `draft→submitted→under_review→accepted`, plus `submitted/under_review → waitlisted | denied | withdrawn`, and `accepted → enrolled` (only when now ≥ start_date). `accepted` requires all three paperwork items `approved`. Invalid transition → `invalid_transition`. Unknown id → `not_found`.
- `withdraw_application(application_id)` — Recovery path: withdraws from `draft|submitted|under_review` (`NOT_WITHDRAWABLE` otherwise), restores one seat to the cohort, and sets status `withdrawn`. Unknown id → `not_found`.

**Paperwork tracking**
- `list_paperwork(application_id)` — Returns all PaperworkItems for the application with status, milestone timestamps, and per-item deadline posture (on_track / due_soon / overdue against 2027-04-13). Unknown application → empty list.
- `get_paperwork(paperwork_item_id)` — Returns one PaperworkItem with type-specific fields (exam_date, TB steps, chest-xray flags). Unknown id → `not_found`.
- `schedule_appointment(paperwork_item_id, type, provider_id, scheduled_at)` — Books an Appointment for the item's requirement. Validations: item exists (`not_found`); type matches the item's requirement (`TYPE_MISMATCH`); scheduled_at in the future (`PAST_APPOINTMENT`); provider exists (`PROVIDER_NOT_FOUND`); for `tb_test_step2`, step 1 must exist (`TB_STEP1_REQUIRED`) and scheduled_at must be 7–21 days after tb_step1_at (`TB_WINDOW_VIOLATION`); for `chest_xray`, chest_xray_required must be true (`CHEST_XRAY_NOT_REQUIRED`). Sets the item to `in_progress`. Returns the appointment.
- `record_appointment_result(appointment_id, result, notes?)` — Marks an appointment completed and applies the result by type:
  - `physical_exam` result `cleared` → sets item.exam_date = appointment date; item stays `in_progress` (form can now be submitted). Other result values → `INVALID_RESULT`.
  - `tb_test_step1` result `negative`|`positive` → sets tb_step1_at/result. `positive` sets chest_xray_required=true and flags the item.
  - `tb_test_step2` result `negative`|`positive` → sets tb_step2_at/result; requires step 1 exists and the 7–21-day gap held at scheduling. If both steps negative → item `in_progress` (ready to submit). Any positive → chest_xray_required=true, item `flagged`.
  - `chest_xray` result `no_active_tb`|`active_tb` → `no_active_tb` clears the flag back to `in_progress`; `active_tb` keeps the item `flagged` (terminal — cannot be approved).
  - Unknown appointment → `not_found`; already recorded → `ALREADY_RECORDED`; cancelled → `APPOINTMENT_CANCELLED`.
- `submit_paperwork(paperwork_item_id, notes?)` — Marks a PaperworkItem `submitted` (form/document on file at SCC). Validations: item must be `in_progress` or `not_started` (`NOT_SUBMITTABLE` — health form requires a cleared physical; TB requires two negative steps or a cleared chest x-ray; background requires a `clear` BackgroundCheckRequest); submitted_at ≤ 2027-04-13 23:59 ET (`PAPERWORK_DEADLINE_PASSED`). Returns the item.
- `approve_paperwork(paperwork_item_id)` — Program-side verification of effect: marks an item `approved` (terminal). Requires status `submitted` (`NOT_SUBMITTED`). Health form additionally requires exam_date ≥ 2026-06-01 (12 months before clinical start) → else `EXPIRED_EXAM`. Returns the item.
- `flag_paperwork(paperwork_item_id, reason)` — Program-side flag (abnormal TB, background discrepancy, incomplete form). Sets status `flagged` and flagged_reason. Recovery: applicant corrects and re-submits via `submit_paperwork` (which resets to `submitted` only after the underlying blocker is resolved — e.g., chest x-ray cleared, new background request cleared).
- `initiate_background_check(paperwork_item_id)` — Creates a BackgroundCheckRequest (`requested`) for the req-bg item and sets the item `in_progress`. Requires the application to exist and the item to be `not_started|in_progress|flagged` (`NOT_INITIATABLE`). Returns the request.
- `record_background_result(request_id, result)` — result `clear` → sets request status `clear`, report_reference (e.g., `KBN-2027-####`), and the item `in_progress` (ready to submit). result `flagged` → request status `flagged`, item `flagged` with reason (cannot be approved; recovery is a new `initiate_background_check` after explanation). Unknown request → `not_found`; already recorded → `ALREADY_RECORDED`.

**Verification**
- `check_readiness(application_id)` — Returns the overall readiness: per-requirement status, whether each is submitted by 2027-04-13 (on_track/at_risk/overdue), whether the application is submitted, discount qualification, payment_status, and a `ready_for_clinicals` boolean (all items approved). Unknown id → `not_found`.
- `get_deadline_status` — Returns the deadline calendar with days_remaining for: early registration (2027-03-15), application (2027-03-20), paperwork (2027-04-13), class start (2027-04-27), clinical start (2027-06-01), class end (2027-06-22), each with a status (open / closing_soon / passed). No parameters.

**Excluded source operations** — intentionally excluded because `CNAProgramCompareKY` already covers them or they are peripheral to a single applicant: `search_programs`/`compare_programs`/`list_institutions` (multi-provider comparison), `list_cohorts` across providers (single fixed cohort here), `list_contacts`/`log_interaction`/`create_contact` (CRM), `list_exam_options` as a standalone tool (folded into `get_cost_summary`), `get_state_requirements` as a standalone tool (folded into reference data), and generic `create_progress_plan`/`update_prerequisite_status` (replaced by requirement-specific paperwork tools).

5. **State & Rules**

**Environment clock**: fixed at `2027-03-10T09:00:00-04:00` (America/New_York), giving 5 days to the early-registration deadline and 10 days to the application deadline. All timestamps compare in ET; deadline cutoffs are `23:59:59-04:00` on their dates. `submitted_at` and `paid_at` are overridable so deadline enforcement is testable.

**PaperworkItem lifecycle**:
`not_started → in_progress → submitted → approved` (approved terminal); `flagged` reachable from `in_progress|submitted` (program flag or positive TB step); recovery from `flagged` is resolving the blocker and calling `submit_paperwork` again, or a fresh `initiate_background_check` for the background item. `approve_paperwork` requires `submitted`; health form approval additionally requires `exam_date ≥ 2026-06-01` (physical within 12 months of clinical start 2027-06-01).

**TB 2-step protocol** (KBN/CDC rule): step 1 placed, step 2 read **7–21 days** after step 1; `schedule_appointment` enforces the gap and `record_appointment_result` verifies it. Both steps negative → submittable. Any positive step → `chest_xray_required`, item `flagged`; `chest_xray` result `no_active_tb` clears to submittable; `active_tb` is terminal. A TB blood test (IGRA) substitute may be recorded as two negative-equivalent results via `record_appointment_result` notes (implementation may expose an `IGRA` result shortcut on `tb_test_step1` that marks the item submittable directly).

**Background check**: initiated only on an existing req-bg item; result `clear` → submittable, `flagged` → item flagged and application cannot be `accepted` until a new request clears. Agency scope: KY State Police criminal records check + KY Nurse Aide Abuse Registry / Adult Caregiver Misconduct Registry (KRS 216.789).

**Early-registration discount** (scenario rule): `early_registration_qualified = application.submitted_at ≤ 2027-03-15T23:59:59-04:00 AND ∃ payment.paid_at ≤ 2027-03-15T23:59:59-04:00`. Qualified → `discount_applied = 50`, `total_due = 700`; otherwise 0/750. Recomputes on every payment.

**Application machine**: `draft → submitted → under_review → accepted`, with `submitted|under_review → waitlisted|denied|withdrawn` and `accepted → enrolled` after start_date. `accepted` requires all paperwork approved. `submit_application` after 2027-03-20 → waitlisted (seats permitting) or `APPLICATION_DEADLINE_PASSED` refusal when seats are gone. Seats: capacity 10; submission decrements; 0 → cohort `waitlist`; withdrawal restores a seat. Cohort date transitions: `started` after 2027-04-27, `completed` after 2027-06-22.

**Eligibility**: age ≥ 16 (KBN); education `hs_diploma` or `ged` required at submission (Diploma or G.E.D., caregiverlist source); KY residency recorded but not required.

**Paperwork deadline**: `submit_paperwork` after 2027-04-13 23:59 ET → `PAPERWORK_DEADLINE_PASSED` refusal (contact SCC for late submission; no automated late path).

6. **Reference Data**

**Paperwork requirements** (seeded, source-cited):
| id | name | description | source |
|---|---|---|---|
| req-health-form | Health form & physical exam | "Complete the SCC Nurse Aide Health Form and physical examination by a licensed healthcare provider (physician, APRN, or PA). Physical must be within 12 months of the clinical start date. Document conditions affecting clinical duties." | Scenario spec; SCC Health Sciences Division standard |
| req-tb | TB test (2-step) | "2-step TB skin test (PPD) required: step 2 must be read 1–3 weeks after step 1; a TB blood test (IGRA) may substitute. If PPD is positive, chest x-ray and symptom screening are required." | "SCC program page" (sketch: "2-step TB skin test required") |
| req-bg | Background check / drug screen | "Background check/drug screen required: KY State Police criminal records check plus KY Nurse Aide Abuse Registry / Adult Caregiver Misconduct Registry (KRS 216.789)." | "SCC program page"; KRS 216.789 (sketch) |
| req-educ | Diploma or G.E.D. | "High school diploma or G.E.D. required." (reference-only, not a tracked paperwork item) | caregiverlist.com – SCC Laurel Campus South (sketch) |

**Deadline calendar** (scenario-specified except class dates derived from the 8-week length):
| milestone | date | role |
|---|---|---|
| Early-registration discount deadline | 2027-03-15 | Submit application + pay by 23:59 ET for $50 off |
| Application deadline | 2027-03-20 | Hard application submission deadline |
| Paperwork deadline | 2027-04-13 | All paperwork submitted to SCC |
| Class start | 2027-04-27 | NAA 100 begins (8 weeks) |
| Clinical start | 2027-06-01 | Health form 12-month validity anchor |
| Class end | 2027-06-22 | Program end |

**Cost & exam fees** (sketch sources):
| item | amount |
|---|---|
| NAA 100 tuition (standard) | $750 (within sourced $700–800 range) |
| NAA 100 tuition (early registration by 3/15) | $700 (discount −$50, scenario) |
| Full SRNA exam (SCC-administered) | $95 |
| Written only (SCC) | $40 |
| Oral/written (SCC) | $55 |
| Exam scheduling contact | nurseaidetesting@kctcs.edu |

**Kentucky SRNA baseline** (sketch `get_state_requirements`):
| rule | value |
|---|---|
| Minimum training hours | 75 (59 theory + 16 clinical) |
| Regulation | 907 KAR 1:450 |
| Registry | KY Nurse Aide Registry (KY Board of Nursing) |
| Renewal | 8 hours of nursing duties every 24 months |
| In-service | 12 hours annually (LTC) |
| Background | KRS 216.789; KY Nurse Aide Abuse Registry / Adult Caregiver Misconduct Registry check |

**Appointment providers** (real regional facilities; phone lines intentionally not asserted to avoid invented numbers):
| provider_id | name | city | type |
|---|---|---|---|
| prov-pulaski-hd | Pulaski County Health Department | Somerset, KY | tb_testing |
| prov-laurel-hd | Laurel County Health Department | London, KY | tb_testing |
| prov-lcr-occ | Lake Cumberland Regional Hospital – Occupational Health | Somerset, KY | physical_exam |
| prov-sjl-occ | Saint Joseph London – Occupational Health | London, KY | physical_exam |
| prov-cfm | Cumberland Family Medical | Somerset / London, KY | both |
| prov-somerset-uc | MedExpress Urgent Care | Somerset, KY | both |

**Program contacts**:
| name | role | contact |
|---|---|---|
| Christy Crabtree | Nurse Aide Instructor | 606-451-6841; christy.crabtree@kctcs.edu (sketch) |
| SCC Health Sciences Division | Admissions/paperwork intake | somerset.kctcs.edu (sketch) |
| SCC main line | General | (877) 629-9722 (sketch) |

7. **Response Examples**

`get_program_overview`
```json
{
  "program": {
    "id": "scc-naa100-laurel-south",
    "name": "NAA 100 – Nursing Assistant Skills I",
    "institution": {"name": "Somerset Community College", "phone": "(877) 629-9722"},
    "campus": "Laurel Campus South",
    "city": "London",
    "county": "Laurel",
    "hours": {"total": 75, "theory": 59, "clinical": 16},
    "length_weeks": 8,
    "format": "hybrid",
    "clinical_setting": "Area nursing homes",
    "state_approved": true,
    "contact": {"name": "Christy Crabtree", "role": "Nurse Aide Instructor", "phone": "606-451-6841", "email": "christy.crabtree@kctcs.edu"}
  },
  "cohort": {
    "id": "scc-naa100-spring2027",
    "label": "Spring 2027 8-week AM/PM",
    "start_date": "2027-04-27",
    "end_date": "2027-06-22",
    "clinical_start_date": "2027-06-01",
    "application_deadline": "2027-03-20",
    "early_registration_deadline": "2027-03-15",
    "paperwork_deadline": "2027-04-13",
    "seats_remaining": 10,
    "status": "open",
    "tuition": 750,
    "early_discount_amount": 50
  },
  "now": "2027-03-10T09:00:00-04:00",
  "days_until_early_deadline": 5,
  "days_until_application_deadline": 10
}
```

`create_application` (success)
```json
{
  "application": {
    "id": "APP-2027-001",
    "applicant_id": "APP-A1",
    "cohort_id": "scc-naa100-spring2027",
    "status": "draft",
    "submitted_at": null,
    "early_registration_qualified": false,
    "discount_applied": 0,
    "total_due": 750,
    "total_paid": 0,
    "payment_status": "unpaid"
  },
  "applicant": {"id": "APP-A1", "first_name": "Jordan", "last_name": "Avery", "age": 24, "ky_resident": true, "education_status": "hs_diploma"},
  "paperwork": [
    {"paperwork_item_id": "PI-1", "requirement_id": "req-health-form", "status": "not_started"},
    {"paperwork_item_id": "PI-2", "requirement_id": "req-tb", "status": "not_started"},
    {"paperwork_item_id": "PI-3", "requirement_id": "req-bg", "status": "not_started"}
  ]
}
```

`submit_application` (early-qualifying; then `pay_registration_fee`)
```json
{
  "application": {
    "id": "APP-2027-001",
    "status": "submitted",
    "submitted_at": "2027-03-10T09:20:00-04:00",
    "early_registration_qualified": false,
    "total_due": 750
  },
  "cohort_after": {"id": "scc-naa100-spring2027", "seats_remaining": 9, "status": "open"},
  "discount_hint": "Pay any tuition amount by 2027-03-15T23:59:59-04:00 to lock in the $50 early-registration discount (total due drops to $700)."
}
```

`pay_registration_fee` (by 3/15 → discount applied)
```json
{
  "payment": {"id": "PAY-1", "application_id": "APP-2027-001", "amount": 700, "kind": "tuition", "method": "card", "paid_at": "2027-03-11T14:05:00-04:00", "receipt_id": "RCPT-8821"},
  "application": {
    "id": "APP-2027-001",
    "early_registration_qualified": true,
    "discount_applied": 50,
    "total_due": 700,
    "total_paid": 700,
    "payment_status": "paid_in_full"
  }
}
```

`schedule_appointment` + `record_appointment_result` (TB step 1)
```json
// schedule_appointment(PI-2, type=tb_test_step1, provider_id=prov-pulaski-hd, scheduled_at=2027-03-12T09:00:00-04:00)
{"appointment": {"id": "APT-1", "paperwork_item_id": "PI-2", "type": "tb_test_step1", "provider_id": "prov-pulaski-hd", "scheduled_at": "2027-03-12T09:00:00-04:00", "status": "scheduled"}}

// record_appointment_result(APT-1, result=negative)
{"appointment": {"id": "APT-1", "status": "completed", "result": "negative"},
 "paperwork_item": {"paperwork_item_id": "PI-2", "requirement_id": "req-tb", "status": "in_progress", "tb_step1_at": "2027-03-12", "tb_step1_result": "negative", "next_step": "Schedule tb_test_step2 between 2027-03-19 and 2027-04-02 (7–21 days after step 1)."}}
```

`submit_paperwork` (health form after cleared physical)
```json
{
  "paperwork_item": {
    "paperwork_item_id": "PI-1",
    "requirement_id": "req-health-form",
    "status": "submitted",
    "exam_date": "2027-03-12",
    "submitted_at": "2027-03-14T10:00:00-04:00",
    "notes": "SCC Nurse Aide Health Form, signed by Dr. L. Chen"
  },
  "deadline_status": {"paperwork_deadline": "2027-04-13", "days_remaining": 30, "status": "on_track"}
}
```

`check_readiness` (mid-pipeline)
```json
{
  "application_id": "APP-2027-001",
  "application_status": "submitted",
  "early_registration_qualified": true,
  "payment_status": "paid_in_full",
  "paperwork": [
    {"requirement_id": "req-health-form", "status": "approved", "deadline_posture": "on_track"},
    {"requirement_id": "req-tb", "status": "in_progress", "tb_steps_complete": "1 of 2 negative", "deadline_posture": "on_track", "next_action": "Schedule tb_test_step2 read 7–21 days after step 1"},
    {"requirement_id": "req-bg", "status": "flagged", "flagged_reason": "Adult Caregiver Misconduct Registry discrepancy under review", "deadline_posture": "at_risk", "next_action": "Contact SCC Health Sciences; re-initiate background check after resolution"}
  ],
  "ready_for_clinicals": false,
  "summary": "2 of 3 paperwork items cleared; address the background check flag before 2027-04-13."
}
```

`get_deadline_status`
```json
{
  "now": "2027-03-10T09:00:00-04:00",
  "deadlines": [
    {"milestone": "early_registration", "datetime": "2027-03-15T23:59:59-04:00", "days_remaining": 5, "status": "open"},
    {"milestone": "application", "datetime": "2027-03-20T23:59:59-04:00", "days_remaining": 10, "status": "open"},
    {"milestone": "paperwork", "datetime": "2027-04-13T23:59:59-04:00", "days_remaining": 34, "status": "open"},
    {"milestone": "class_start", "datetime": "2027-04-27T00:00:00-04:00", "days_remaining": 48, "status": "open"},
    {"milestone": "clinical_start", "datetime": "2027-06-01T00:00:00-04:00", "days_remaining": 83, "status": "open"}
  ]
}
```

**Refusal examples**: `{"error": "PAPERWORK_DEADLINE_PASSED", "message": "All paperwork must be submitted by 2027-04-13T23:59:59-04:00; contact Christy Crabtree (606-451-6841) about late submission."}`; `{"error": "TB_WINDOW_VIOLATION", "message": "Step 2 of the 2-step TB test must be read 7–21 days after step 1."}`; `{"error": "EXPIRED_EXAM", "message": "The physical exam must be within 12 months of the clinical start date (2027-06-01)."}`.

**Source note**: This specification was written while the search/extract quota was exhausted, so no new pages were fetched. Every program fact (name, campus, hours, cost range, contacts, exam fees, prerequisites, KBN/907 KAR 1:450/KRS 216.789 baseline) traces to the authoritative sources already researched and cited in the `CNAProgramCompareKY` sketch (SCC program page, caregiverlist.com – SCC Laurel Campus South, KBN, nurseaidetesting@kctcs.edu). The 2027 cohort dates, $750/$50 pricing, paperwork-deadline structure, and appointment-provider roster are scenario-specified affordances of this environment, grounded in the user's 3/15 – 3/20 directive and real regional facilities.