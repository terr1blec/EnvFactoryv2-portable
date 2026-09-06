# 1. Direction

A Greenhouse **Harvest API** environment (Greenhouse ATS, `developers.greenhouse.io/harvest.html`) — the first environment in the catalogue, filling the "hiring / job-posting review" domain. It reproduces a hiring team's workspace for reviewing the **Regional Operations Director** posting at a multi-clinic healthcare organization and prepping the **VP interview round with Marisol Rios**, with note-taking on candidates and interview-question drafting.

# 2. Overview

The environment reproduces the read/write surface of the Greenhouse Harvest REST API (`https://harvest.greenhouse.io/v1/...`, Basic Auth with an API token, snake_case JSON, ISO-8601 timestamps — [Introduction](https://developers.greenhouse.io/harvest.html#introduction)). The scenario: the hiring team for the Regional Operations Director (ROD) role at "Lighthouse Health" (a 15-clinic outpatient network) must (1) pull the live job post and the internal job record to track the posting's requirements — reporting line, clinic footprint, travel expectations, budget authority, (2) take notes on the candidate pipeline, and (3) draft interview questions and schedule the VP interview round with VP Marisol Rios.

Core resources and how they relate: a **Job Post** (`job_posts/{id}`) is the public board copy for a **Job** (`jobs/{id}`), which carries the internal record (status, department, offices, custom fields such as budget authority, hiring team). A **Job Stage** (`jobs/{id}/stages`) defines the interview process and each stage's interview steps, whose **interview kits hold the interview questions** (`interviews[].interview_kit.questions[]`). **Candidates** apply to the job via **Applications** (`applications/{id}`) that track status and `current_stage`. **Notes** are written to a candidate's **Activity Feed** (`candidates/{id}/activity_feed/notes`). **Users** (`users`) are the interviewers/recruiters (Marisol Rios is a User). A **Scheduled Interview** (`scheduled_interviews`) instantiates an interview step for an application with interviewers. **Scorecards** (`scorecards/{id}`) capture completed interview feedback (questions/answers). **Offices** (`offices`) are the clinic footprint.

# 3. Entities

All entities below are faithful to the official Harvest object schemas (verbatim bodies in §7). Only fields needed by the core use cases are listed; nested user objects use the [user object](https://developers.greenhouse.io/harvest.html#the-user-object).

### Job Post — [job post object](https://developers.greenhouse.io/harvest.html#the-job-post-object)
The public job-board posting. Purpose: read the posting's requirements text and application questions.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | int | unique | Job post ID |
| title | string | | Title as shown on the job board |
| location | object | | `{id, name, office_id, job_post_custom_location_id, job_post_location_type}` |
| internal | bool | | Posted (or to be posted) on an internal board |
| external | bool | | Posted on an external board |
| active | bool | | `false` = deleted |
| live | bool | | `true` = status set to live |
| first_published_at | datetime | null | First time set live |
| job_id | int | null for prospect posts | The Job this post is for |
| content | string (HTML) | | External board body — where requirements live |
| internal_content | string | | Internal board body |
| updated_at / created_at | datetime | | |
| demographic_question_set_id | int | null | |
| questions | array | | Application questions: `{required, private, label, name, type, values[], description}` |

### Job — [job object](https://developers.greenhouse.io/harvest.html#the-job-object)
Internal hiring-plan record. Purpose: track the role's status, department/offices, budget & requirement custom fields, and hiring team.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | int | unique | |
| name | string | | Internal hiring-plan name |
| requisition_id | string | null | External arbitrary ID |
| notes | string (HTML) | null | Notes on the hiring plan |
| confidential | bool | | |
| status | string | `open`, `closed`, `draft` | |
| created_at / opened_at / closed_at / updated_at | datetime | | |
| departments | array | | `[{id, name, parent_id, child_ids, external_id}]` |
| offices | array | | `[{id, name, location{name}, primary_contact_user_id, parent_id, child_ids, external_id}]` |
| custom_fields | object | | Requirement values keyed by field key, e.g. `travel_expectation`, `budget_authority`, `salary_range` |
| keyed_custom_fields | object | | Same data with `{name, type, value}` metadata |
| hiring_team | object | | `{hiring_managers[], recruiters[], coordinators[], sourcers[]}` with `responsible` flag for recruiters/coordinators |
| openings | array | | `[{id, opening_id, status(open\|closed), opened_at, closed_at, application_id, close_reason}]` |

### Job Stage — [job stage object](https://developers.greenhouse.io/harvest.html#the-job-stage-object)
Defines the interview process for a job. Purpose: discover `interview` step IDs (needed to schedule) and read the **interview kit questions** (the drafted questions for Marisol Rios).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | int | | Stage ID |
| name | string | | e.g. "VP Interview" |
| active | bool | | `false` = deleted |
| job_id | int | | Owning job |
| priority | int | | Ordering, lowest first |
| interviews | array | | Interview steps: `{id, name, schedulable, estimated_minutes, default_interviewer_users[], interview_kit{id, content, questions[]}}`; `interview_kit.questions` = `[{id, question}]` |

### Candidate — [candidate object](https://developers.greenhouse.io/harvest.html#the-candidate-object)
Person in the pipeline. Purpose: profile + linkage to applications/notes.
| Field | Type | Description |
|---|---|---|
| id | int | unique |
| first_name, last_name, company, title | string | |
| created_at, updated_at, last_activity | datetime | |
| is_private | bool | |
| photo_url | string | always null (removed field, kept for compatibility) |
| attachments | array | `{filename, url (7-day expiry), type, created_at}` |
| application_ids | array | Application IDs for this candidate |
| email_addresses / phone_numbers / addresses / website_addresses / social_media_addresses | array | `{value, type}` objects |
| recruiter / coordinator | user \| null | |
| can_email | bool | |
| tags | array | |
| applications | array | Embedded application objects |
| educations, employments | array | |
| linked_user_ids | array | Internal applicants' user IDs |
| custom_fields / keyed_custom_fields | object | |

### Application — [application object](https://developers.greenhouse.io/harvest.html#the-application-object)
Associates a candidate with a job and tracks lifecycle. Purpose: read `status`, `current_stage`, job-post `answers`, source.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | int | | |
| candidate_id | int | | |
| prospect | bool | | |
| applied_at, rejected_at, last_activity_at | datetime | null | |
| location | object | | `{address}` — answer to job-post location question |
| source | object | | `{id, public_name}` |
| credited_to / recruiter / coordinator | user \| null | | |
| rejection_reason / rejection_details | object \| null | | |
| jobs | array | | `[{id, name}]` — candidate application has exactly 1 |
| job_post_id | int | null | Post through which they applied |
| status | string | `active`, `rejected`, `hired`, `converted` | |
| current_stage | object \| null | null when hired | `{id, name}` |
| answers | array | | `[{question, answer}]` (booleans as Yes/No) |
| prospective_office / prospective_department | object \| null | | |
| prospect_detail | object | | |
| custom_fields / keyed_custom_fields | object | | |
| attachments | array | | |

### Note (activity feed) — [activity feed object](https://developers.greenhouse.io/harvest.html#the-activity-feed-object)
The note-taking primitive. Purpose: capture prep notes and drafted questions on a candidate.
| Field | Type | Description |
|---|---|---|
| id | int | |
| created_at | datetime | |
| body | string | Note text |
| user | user object | Author |
| private | bool | |
| visiblity / visibility | string | one of `admin_only`, `private`, `public` (both keys returned; `visiblity` is a legacy typo) |

### User — [user object](https://developers.greenhouse.io/harvest.html#the-user-object)
Purpose: find and identify Marisol Rios (interviewer) and the hiring team.
| Field | Type | Description |
|---|---|---|
| id | int | unique |
| name, first_name, last_name | string | |
| primary_email_address | string | Always present in `emails` |
| updated_at, created_at | datetime | |
| disabled | bool | |
| site_admin | bool | |
| emails | array | All addresses |
| employee_id | string | null |
| linked_candidate_ids | array | Internal candidate records |
| offices / departments | array | User's offices/departments |
| custom_fields / keyed_custom_fields | object | Only when `user_attributes=true` |

### Office — [office object](https://developers.greenhouse.io/harvest.html#the-office-object)
Purpose: the clinic footprint the ROD will own; also office ids used by jobs.
| Field | Type | Description |
|---|---|---|
| id | int | unique |
| name | string | |
| location | object | `{name}` |
| primary_contact_user_id | int \| null | |
| parent_id, child_ids | int \| array | Hierarchy |
| parent_office_external_id, child_office_external_ids | string \| array | |
| external_id | string \| null | |

### Scheduled Interview — [scheduled interview object](https://developers.greenhouse.io/harvest.html#the-scheduled-interview-object)
Purpose: the instantiated VP interview with Marisol Rios; its `interview.id` references a job-stage interview step.
| Field | Type | Description |
|---|---|---|
| id | int | unique |
| application_id | int | |
| external_event_id | string | unique per org |
| start / end | object | `{date_time}` or `{date}` for all-day |
| location | string \| null | |
| video_conferencing_url | string \| null | |
| status | string | `scheduled`, `awaiting_feedback`, `complete` |
| created_at, updated_at | datetime | |
| interview | object | `{id, name}` — the interview step from the job stage |
| organizer | user | The On-Behalf-Of user becomes organizer |
| interviewers | array | `{id, employee_id, name, email, response_status, scorecard_id}`; `response_status` one of `needs_action`, `declined`, `tentative`, `accepted` |

### Scorecard — [scorecard object](https://developers.greenhouse.io/harvest.html#the-scorecard-object)
Purpose: read completed interview feedback (questions/answers) to verify the interview round's effect.
| Field | Type | Description |
|---|---|---|
| id | int | unique |
| created_at, updated_at, submitted_at, interviewed_at | datetime | |
| interview | string | Legacy name of the interview step |
| interview_step | object | `{id, name}` |
| candidate_id, application_id | int | |
| submitted_by / interviewer | user | |
| overall_recommendation | string | `definitely_not`, `no`, `yes`, `strong_yes`, `no_decision` |
| attributes | array | `{name, type, note, rating}` |
| ratings | object | `{definitely_not[], no[], mixed[], yes[], strong_yes[]}` |
| questions | array | `{id(null for built-ins), question, answer}` — supports basic HTML |

# 4. Tools

All endpoints are from the official [Harvest API](https://developers.greenhouse.io/harvest.html). Write endpoints require the `On-Behalf-Of: {greenhouse user ID}` header and Content-Type `application/json`; all requests use Basic Auth (`Authorization: Basic base64("<api_token>:")`). The environment user (recruiter) acts as On-Behalf-Of.

| # | Tool | Source endpoint | Core use case |
|---|---|---|---|
| 1 | `list_jobs` | [GET /v1/jobs](https://developers.greenhouse.io/harvest.html#get-list-jobs) | Discover the ROD job (`status=open`, `department_id`, `office_id`, `requisition_id`, `created_after`) |
| 2 | `get_job` | [GET /v1/jobs/{id}](https://developers.greenhouse.io/harvest.html#get-retrieve-job) | Read job record: status, offices, custom fields (budget/travel), hiring team |
| 3 | `update_job` | [PATCH /v1/jobs/{id}](https://developers.greenhouse.io/harvest.html#patch-update-job) | Track requirement updates: `notes`, `custom_fields` (e.g. `travel_expectation`, `budget_authority`), `office_ids` |
| 4 | `list_job_posts` | [GET /v1/job_posts](https://developers.greenhouse.io/harvest.html#get-list-job-posts) | Discover postings; params `live`, `active`, `internal`, `full_content`, `updated_after` |
| 5 | `get_job_post` | [GET /v1/job_posts/{id}](https://developers.greenhouse.io/harvest.html#get-retrieve-job-post) | Read full posting content + application questions (the requirements to review); param `full_content` |
| 6 | `list_offices` | [GET /v1/offices](https://developers.greenhouse.io/harvest.html#get-list-offices) | Clinic footprint; param `render_as=list\|tree` |
| 7 | `list_job_stages` | [GET /v1/jobs/{id}/stages](https://developers.greenhouse.io/harvest.html#get-list-job-stages-for-job) | Read interview process + **interview kit questions** (the drafted VP questions); discover `interview.id` for scheduling |
| 8 | `list_candidates` | [GET /v1/candidates](https://developers.greenhouse.io/harvest.html#get-list-candidates) | Find candidates by `job_id` / `email` / `candidate_ids` |
| 9 | `get_candidate` | [GET /v1/candidates/{id}](https://developers.greenhouse.io/harvest.html#get-retrieve-candidate) | Candidate profile |
| 10 | `get_application` | [GET /v1/applications/{id}](https://developers.greenhouse.io/harvest.html#get-retrieve-application) | Application status, `current_stage`, job-post answers |
| 11 | `get_activity_feed` | [GET /v1/candidates/{id}/activity_feed](https://developers.greenhouse.io/harvest.html#get-retrieve-activity-feed) | Read existing notes/emails/activities |
| 12 | `add_note` | [POST /v1/candidates/{id}/activity_feed/notes](https://developers.greenhouse.io/harvest.html#post-add-note) | Note-taking: prep notes and drafted questions; params `user_id`, `body`, `visibility` |
| 13 | `list_users` | [GET /v1/users](https://developers.greenhouse.io/harvest.html#get-list-users) | Find Marisol Rios by `email`; get her user id for interviewing |
| 14 | `get_user` | [GET /v1/users/{id}](https://developers.greenhouse.io/harvest.html#get-retrieve-user) | Verify interviewer identity/office/department |
| 15 | `create_scheduled_interview` | [POST /v2/scheduled_interviews](https://developers.greenhouse.io/harvest.html#post-create-scheduled-interview) | Schedule the VP interview with Marisol Rios; params `application_id`, `interview_id`, `interviewers[]`, `start`, `end`, `external_event_id`, `location`, `video_conferencing_url` |
| 16 | `get_scheduled_interview` | [GET /v1/scheduled_interviews/{id}](https://developers.greenhouse.io/harvest.html#get-retrieve-scheduled-interview) | Retrieve the scheduled VP interview |
| 17 | `list_scheduled_interviews` | [GET /v1/applications/{id}/scheduled_interviews](https://developers.greenhouse.io/harvest.html#get-list-scheduled-interviews-for-application) | Verify interviews scheduled for the candidate; supports `actionable=true` |
| 18 | `update_scheduled_interview` | [PATCH /v2/scheduled_interviews/{id}](https://developers.greenhouse.io/harvest.html#patch-update-scheduled-interview) | Recovery: reschedule / change interviewers |
| 19 | `delete_scheduled_interview` | [DELETE /v1/scheduled_interviews/{id}](https://developers.greenhouse.io/harvest.html#delete-remove-scheduled-interview) | Recovery: cancel a Harvest-created interview in `scheduled`/`awaiting_feedback` |
| 20 | `advance_application` | [POST /v1/applications/{id}/advance](https://developers.greenhouse.io/harvest.html#post-advance-application) | Advance core state: move the candidate into the VP Interview stage; param `from_stage_id` |
| 21 | `list_scorecards` | [GET /v1/applications/{id}/scorecards](https://developers.greenhouse.io/harvest.html#get-list-scorecards-for-application) | Read interview feedback for the application |
| 22 | `get_scorecard` | [GET /v1/scorecards/{id}](https://developers.greenhouse.io/harvest.html#get-retrieve-scorecard) | Verify effect: read one scorecard's questions/answers/recommendation |

**Tool behaviors and errors.** List endpoints paginate via `Link` headers (RFC 5988; `next`/`prev`/`last`, `last` omitted with `skip_count=true`) and accept `per_page` (1–500, default 100), `page`, `skip_count` ([Pagination](https://developers.greenhouse.io/harvest.html#pagination)). Rate limit is per 10 s (`X-RateLimit-Limit` / `X-RateLimit-Remaining`); exceeding returns 429 with `X-RateLimit-Reset` and `Retry-After`. Validation failures return 422 with `{"message":"Validation error","errors":[{"message":...,"field":...}]}` ([Validation](https://developers.greenhouse.io/harvest.html#validation)). Errors: 401 unauthorized, 403 forbidden (or GET body supplied), 404 not found, 500 server ([Errors](https://developers.greenhouse.io/harvest.html#errors)).

**Excluded source operations (peripheral to the core use cases):** create/delete/patch candidate, add application/attachment/education/employment, email notes, move/transfer/reject/unreject/hire applications, submit scorecards (post-interview write), create/update job posts and status, office/department CRUD, custom-fields CRUD, offers, job openings, sources, tags, EEOC, approvals, prospect pools. Interview-kit questions are read-only in Harvest (they are edited in the Greenhouse UI), so "drafting questions" is implemented as (a) seeded interview-kit questions on the VP Interview step, read via `list_job_stages`, and (b) `add_note` for free-form prep notes.

# 5. State & Rules

- **Job lifecycle**: `status` is one of `draft` → `open` → `closed` ([job object](https://developers.greenhouse.io/harvest.html#the-job-object)). `update_job` may change name, notes, requisition_id, offices, department, custom fields; `opened_at`/`closed_at` reflect transitions.
- **Job Post lifecycle**: `active=false` means deleted; `live=true` means published. `first_published_at` records the first live time ([job post object](https://developers.greenhouse.io/harvest.html#the-job-post-object)).
- **Application lifecycle**: `status` ∈ `active`, `rejected`, `hired`, `converted`. Only `active` applications can be advanced, moved, or rejected; when hired, `current_stage` becomes `null` ([application object](https://developers.greenhouse.io/harvest.html#the-application-object)). `advance_application` requires `from_stage_id` equal to the application's current stage; it moves the application to the next stage in `jobs/{id}/stages` order ([POST advance](https://developers.greenhouse.io/harvest.html#post-advance-application)).
- **Scheduled Interview lifecycle**: `status` ∈ `scheduled` → `awaiting_feedback` → `complete`. Only interviews **created through Harvest**, with status `scheduled`/`awaiting_feedback`, belonging to an **active** application, are updatable/deletable (`actionable=true` filter exposes exactly these) ([scheduled interviews](https://developers.greenhouse.io/harvest.html#scheduled-interviews)). `interview_id` must be an interview step id from the job stage object. Each interviewer entry must reference a user by `user_id`, `email`, or `employee_id` and carry a `response_status` ∈ `needs_action`, `declined`, `tentative`, `accepted`. The `On-Behalf-Of` user becomes the organizer.
- **Scorecard rules**: `overall_recommendation` ∈ `definitely_not`, `no`, `yes`, `strong_yes`, `no_decision`; `ratings` groups attribute names by rating; built-in questions (`Key Take-Aways`, `Private Notes`) have `id: null`, custom questions carry their question id ([scorecard object](https://developers.greenhouse.io/harvest.html#the-scorecard-object)).
- **Notes**: `visibility` must be `admin_only`, `private`, or `public`; the response echoes it twice as `visiblity` (legacy typo) and `visibility` ([POST Add Note](https://developers.greenhouse.io/harvest.html#post-add-note)).
- **Cross-entity links enforced**: `job_posts.job_id` → job; `candidates.application_ids` / `applications.candidate_id`; `applications.jobs[].id` → job; `applications.current_stage.id` → a stage of that job; `scheduled_interviews.interview.id` → a step in `jobs/{id}/stages`; `scheduled_interviews.application_id` → application; `scorecards.application_id`/`candidate_id`; `interviewers[].scorecard_id` → scorecard (null until submitted).
- **Conventions** ([general considerations](https://developers.greenhouse.io/harvest.html#general-considerations)): null instead of undefined; snake_case attribute names; ISO-8601 timestamps; external URLs valid 7 days; properties may be added but never changed/removed.
- **Auth/audit**: Basic Auth; unauthenticated → 401; HTTP (not HTTPS) → 403; every write requires `On-Behalf-Of` (audit).

# 6. Reference Data

Seeded org: **Lighthouse Health** — outpatient clinic network in Oregon/Washington. The ROD posting requirements (reporting line, clinic footprint, travel expectations, budget authority) are the four topics named in the direction.

**Offices (clinic footprint)** — [office schema](https://developers.greenhouse.io/harvest.html#the-office-object):
`47012 Portland Main (HQ)`, `47013 Portland East`, `47014 Beaverton`, `47015 Hillsboro`, `47016 Eugene`, `47017 Salem`, `47018 Bend`, `47019 Medford`, `47020 Corvallis`, `47021 Springfield`, `47022 Redmond`, `47023 Grants Pass`, `47024 Albany`, `47025 Roseburg`, `47026 Vancouver` — 15 clinics; parent `47012` has children `47013,47014,47015`.

**Job**: `id 20341`, `name "Regional Operations Director"`, `requisition_id "ROD-2026-01"`, `status "open"`, department Clinical Operations (`25907`), offices `[47012,47013,47014,47015,47016,47017]`, custom fields: `reports_to` = "VP, Clinical Operations", `clinic_count` = 15, `travel_expectation` = "40%", `budget_authority` = "$2.5M annual operating budget", `salary_range` = currency_range `{min_value: 165000, max_value: 205000, unit: "USD"}`.

**Job Post**: `id 90211`, `title "Regional Operations Director"`, `live true`, `active true`, `external true`, `job_id 20341`; `content` (HTML) states the four requirement areas: *Reports to the VP of Clinical Operations; owns operations across the 15-clinic footprint; ~40% regional travel required; holds $2.5M annual operating budget authority*; `questions[]` = standard application questions (First Name, Last Name, Email, Phone, Resume, Cover Letter, "How did you hear about this job?").

**Job Stages** (`jobs/20341/stages`, ordered by `priority`):
`72200 Application Review (0)`, `72201 Recruiter Phone Screen (1)`, `72202 Operations Leadership Panel (2)`, `72203 VP Interview (3)` with interview step `{id 8055374, name "Executive Interview", schedulable true, estimated_minutes 60, default_interviewer_users [Marisol Rios]}`, interview kit `{id 9129, content "<h5>Purpose</h5><span>Validate executive-level scope: reporting line, footprint, travel, budget.</span>", questions: [...]}`, `72204 Offer (4)`.

**Interview kit questions on the VP Interview step (the drafted questions for Marisol Rios)** — `[{id 11053, question "Reporting line: does the Regional Operations Director report directly to you as VP of Clinical Operations, or to the COO?"}, {id 11054, question "Clinic footprint: which clinics will this role own end-to-end, and what is the timeline for the 2026 openings?"}, {id 11055, question "Travel expectations: should we state ~40%, and are multi-week site visits expected during onboarding?"}, {id 11056, question "Budget authority: what is the approval threshold on the $2.5M operating budget before VP sign-off is required?"}]`.

**Users** — [user schema](https://developers.greenhouse.io/harvest.html#the-user-object): `84521 Marisol Rios (VP, Clinical Operations)` — `marisol.rios@lighthousehealth.org`, office `47012`, department `25907`; `102361 Maya Chen (Talent Acquisition Partner)` — the On-Behalf-Of user (recruiter, `responsible: true` on job 20341); `92120 Dana Okafor (Chief Operating Officer)` — hiring manager; `453636 Lena Park (Recruiting Coordinator)` — coordinator.

**Candidates/Applications** — [candidate/app schemas](https://developers.greenhouse.io/harvest.html#the-candidate-object): `53883394 Ava Lindqvist` → application `69102626`, `status active`, `current_stage {72203, "VP Interview"}`, `jobs [{20341, "Regional Operations Director"}]`, source "LinkedIn (Prospecting)"; `57683957 Marcus Webb` → application `69201605`, `status active`, `current_stage {72202, "Operations Leadership Panel"}`; `65153308 Priya Raman` → application `69306314`, `status active`, `current_stage {72201, "Recruiter Phone Screen"}`.

**Scheduled Interview**: `9128481` for Ava (application `69102626`), `interview {8055374, "Executive Interview"}`, organizer Lena Park, interviewers `[{84521, Marisol Rios, response_status "accepted", scorecard_id null}]`, `start 2026-02-20T18:00:00Z`, `end 2026-02-20T19:00:00Z`, `status scheduled`, location "Portland Main — Conference Room 3", `video_conferencing_url "https://meet.example.com/rod-vp"`.

**Scorecard**: `211231` — Operations Leadership Panel scorecard for Marcus Webb (application `69201605`), submitted by Dana Okafor, `interview_step {72202, "Operations Leadership Panel"}`, `overall_recommendation "yes"`, questions include `{id 1234567, question "How many clinics has the candidate run?", answer "12"}`.

**Seed notes** (activity feed on candidate 53883394): `{id 226809050, body "Ava's ops experience at PacificCare maps to a 12-clinic footprint; confirm travel tolerance in the VP round.", user Maya Chen, visibility public}`, `{id 226809051, body "Draft VP questions (reporting line, clinic footprint, travel, budget authority) logged to the Executive Interview kit.", visibility private}`.

# 7. Response Examples

Verbatim response bodies from the official Harvest documentation (source: [developers.greenhouse.io/harvest.html](https://developers.greenhouse.io/harvest.html) and the open-source docs repo `grnhse/greenhouse-api-docs`, `source/includes/harvest/*.md`), shown per selected tool.

**GET /v1/job_posts/{id} — Retrieve Job Post** ([job posts](https://developers.greenhouse.io/harvest.html#get-retrieve-job-post)):
```json
{
  "id": 123,
  "title": "Software Engineer",
  "location": {
    "id": 123456,
    "name": "New York, NY",
    "office_id": null,
    "job_post_custom_location_id": 303145,
    "job_post_location_type": { "id": 1, "name": "Free Text" }
  },
  "internal": true,
  "external": false,
  "active": true,
  "live": true,
  "first_published_at": "2023-04-03T18:06:18Z",
  "job_id": 1234,
  "content": "<p>We’re looking for the next big innovator.</p>",
  "internal_content": "<p>Apply today!</p>",
  "updated_at": "2024-11-21T15:39:24Z",
  "created_at": "2023-04-01T17:56:19Z",
  "demographic_question_set_id": 999,
  "questions": [
    { "required": true, "private": false, "label": "First Name", "name": "first_name", "type": "short_text", "values": [], "description": null },
    { "required": true, "private": false, "label": "Last Name", "name": "last_name", "type": "short_text", "values": [], "description": null },
    { "required": true, "private": false, "label": "Email", "name": "email", "type": "short_text", "values": [], "description": null },
    { "required": false, "private": false, "label": "Phone", "name": "phone", "type": "short_text", "values": [], "description": null },
    { "required": true, "private": false, "label": "Resume", "name": "resume", "type": "attachment", "values": [], "description": null },
    { "required": false, "private": false, "label": "Cover Letter", "name": "cover_letter", "type": "attachment", "values": [], "description": null },
    { "required": true, "private": false, "label": "LinkedIn Profile", "name": "question_45678", "type": "short_text", "values": [], "description": "<p>Please enter the URL for your LinkedIn profile.</p>" },
    { "required": true, "private": false, "label": "How did you hear about this job?", "name": "question_56789", "type": "short_text", "values": [], "description": null }
  ]
}
```

**GET /v1/jobs/{id} — Retrieve Job** ([jobs](https://developers.greenhouse.io/harvest.html#get-retrieve-job)) — verbatim shape; the seeded ROD job replaces `name`, `custom_fields` per §6:
```json
{
  "id": 6404,
  "name": "Archaeologist",
  "requisition_id": "abc123",
  "notes": "<p>Resistance to electro-magnetic radiation a plus!</p>",
  "confidential": false,
  "status": "closed",
  "created_at": "2013-12-10T14:42:58Z",
  "opened_at": "2013-12-11T14:42:58Z",
  "closed_at": "2013-12-12T14:42:58Z",
  "updated_at": "2013-12-12T14:42:58Z",
  "is_template": false,
  "copied_from_id": 2345,
  "departments": [ { "id": 25907, "name": "Second-Level department", "parent_id": 25908, "child_ids": [14510], "external_id": "12345" } ],
  "offices": [ { "id": 47012, "name": "New York", "location": { "name": "New York, United States" }, "primary_contact_user_id": 150893, "parent_id": 50849, "child_ids": [50852, 50891], "external_id": "15679" } ],
  "custom_fields": {
    "employment_type": "Full-Time",
    "maximum_budget": "$81.5k",
    "salary_range": { "min_value": 70000, "max_value": 90000, "unit": "USD" }
  },
  "keyed_custom_fields": {
    "employment_type": { "name": "Time type", "type": "single_select", "value": "Full-Time" },
    "budget": { "name": "Maximum Budget", "type": "short_text", "value": "Full-Time" },
    "salary_range": { "name": "Salary Range", "type": "currency_range", "value": { "min_value": 70000, "max_value": 90000, "unit": "USD" } }
  },
  "hiring_team": {
    "hiring_managers": [ { "id": 84275, "first_name": "Kaylee", "last_name": "Prime", "name": "Kaylee Prime", "employee_id": "13636" } ],
    "recruiters": [ { "id": 81111, "first_name": "Samuel", "last_name": "Skateboard", "name": "Samuel Skateboard", "employee_id": "34531", "responsible": false } ],
    "coordinators": [ { "id": 122635, "first_name": "Teddy", "last_name": "Pizzazz", "name": "Teddy Pizzazz", "employee_id": "47327", "responsible": true } ],
    "sourcers": [ { "id": 122635, "first_name": "Teddy", "last_name": "Pizzazz", "name": "Teddy Pizzazz", "employee_id": "47327" } ]
  },
  "openings": [
    { "id": 123, "opening_id": "3-1", "status": "open", "opened_at": "2015-11-20T23:14:14.736Z", "closed_at": "2017-11-20T23:14:14.736Z", "application_id": 45678, "close_reason": { "id": 678, "name": "Hired - Backfill" } },
    { "id": 124, "opening_id": "3-2", "status": "open", "opened_at": "2015-11-20T23:14:14.739Z", "closed_at": null, "application_id": null, "close_reason": null }
  ]
}
```

**GET /v1/jobs/{id}/stages — List Job Stages for Job** ([job stages](https://developers.greenhouse.io/harvest.html#get-list-job-stages-for-job)) — verbatim shape showing the `interview_kit.questions` the environment seeds for the VP Interview step:
```json
[
  {
    "id": 72200,
    "name": "Face to Face",
    "created_at": "2015-11-22T05:31:37.263Z",
    "updated_at": "2015-11-22T05:31:37.263Z",
    "job_id": 146218,
    "priority": 0,
    "interviews": [
      {
        "id": 6002,
        "name": "Executive Interview",
        "schedulable": true,
        "estimated_minutes": 60,
        "default_interviewer_users": [ { "id": 4080, "first_name": "Kate", "last_name": "Austen", "name": "Kate Austen", "employee_id": "12345" } ],
        "interview_kit": {
          "id": 9129,
          "content": "<h5>Purpose</h5><span>See if they can work with the boss.</span>",
          "questions": [
            { "id": 11053, "question": "What's their favorite color?" },
            { "id": 11054, "question": "Do they really want to work here?" }
          ]
        }
      }
    ]
  },
  { "id": 72199, "name": "Offer", "created_at": "2015-11-22T05:31:37.263Z", "updated_at": "2015-11-22T05:31:37.263Z", "job_id": 146220, "priority": 1, "interviews": [] }
]
```

**POST /v1/candidates/{id}/activity_feed/notes — Add Note** ([POST Add Note](https://developers.greenhouse.io/harvest.html#post-add-note)) — request and verbatim response:
```json
// Request
{ "user_id": "158108", "body": "John Locke was moved into Recruiter Phone Screen for Accounting Manager on 03/27/2014 by Boone Carlyle", "visibility": "admin_only" }

// Response
{
  "id": 226809052,
  "created_at": "2015-07-17T16:29:31Z",
  "body": "John Locke was moved into Recruiter Phone Screen for Accounting Manager on 03/27/2014 by Boone Carlyle",
  "user": { "id": 214, "first_name": "Boone", "last_name": "Carlyle", "name": "Boone Carlyle", "employee_id": null },
  "private": false,
  "visiblity": "admin_only",
  "visibility": "admin_only"
}
```
Parameters: `user_id` (integer, required — the user creating the note), `body` (string, required), `visibility` (string, required — `admin_only` | `private` | `public`).

**GET /v1/candidates/{id}/activity_feed — Retrieve Activity Feed** ([activity feed](https://developers.greenhouse.io/harvest.html#get-retrieve-activity-feed)) — verbatim:
```json
{
  "notes": [
    { "id": 12345, "created_at": "2014-03-26T20:11:40Z", "body": "Very mysterious.", "user": { "id": 512, "first_name": "Sayid", "last_name": "Jarrah", "name": "Sayid Jarrah", "employee_id": "12345" }, "private": false, "visiblity": "public", "visibility": "public" }
  ],
  "emails": [
    { "id": 234675, "created_at": "2014-04-01T15:55:06Z", "subject": "Regarding your application", "body": "Hey John,  just wanted to touch base!", "to": "john.locke@example.com", "from": "boone.carlyle@example.com", "cc": "sam.smith@example.com", "user": { "id": 214, "first_name": "Boone", "last_name": "Carlyle", "name": "Boone Carlyle", "employee_id": "67890" } }
  ],
  "activities": [
    { "id": 6756789, "created_at": "2014-04-01T15:55:29Z", "subject": "Candidate Rejected", "body": "Reason: Lacking hustle\n\nThis candidate turned out to be problematic for us...", "user": { "id": 214, "first_name": "Boone", "last_name": "Carlyle", "name": "Boone Carlyle", "employee_id": "67890" } }
  ]
}
```

**POST /v2/scheduled_interviews — Create Scheduled Interview** ([POST scheduled interviews](https://developers.greenhouse.io/harvest.html#post-create-scheduled-interview)) — request and verbatim response (the seeded VP interview follows this shape with interviewer Marisol Rios):
```json
// Request
{
  "application_id": 102717462,
  "interview_id": 8055374,
  "interviewers": [ { "user_id": 102361, "response_status": "accepted" }, { "email": "lucius.barbarossa.46444@example.com", "response_status": "declined" } ],
  "start": "2018-12-12T13:15:00Z",
  "end": "2018-12-12T14:15:00Z",
  "external_event_id": "external_event_id_1",
  "location": "Big Conference Room",
  "video_conferencing_url": "http://example.com"
}

// Response
{
  "id": 109170954,
  "application_id": 102717457,
  "external_event_id": "external_event_id_1",
  "start": { "date_time": "2018-12-12T13:15:00.000Z" },
  "end": { "date_time": "2018-12-12T14:15:00.000Z" },
  "location": "Big Conference Room",
  "video_conferencing_url": "http://example.com",
  "status": "scheduled",
  "created_at": "2018-10-17T19:22:07.302Z",
  "updated_at": "2018-12-03T20:45:14.320Z",
  "interview": { "id": 8055374, "name": "Executive Interview" },
  "organizer": { "id": 102361, "first_name": "Champ", "last_name": "Telluride", "name": "Champ Telluride", "employee_id": null },
  "interviewers": [
    { "id": 102361, "employee_id": null, "name": "Champ Telluride", "email": "champ.telluride.102361@example.com", "response_status": "accepted", "scorecard_id": null },
    { "id": 46444, "employee_id": "AAA1", "name": "Lucius Barbarossa", "email": "lucius.barbarossa.46444@example.com", "response_status": "declined", "scorecard_id": null }
  ]
}
```

**GET /v1/applications/{id}/scheduled_interviews — List Scheduled Interviews for Application** ([scheduled interviews](https://developers.greenhouse.io/harvest.html#get-list-scheduled-interviews-for-application)) — verbatim:
```json
[
  {
    "id": 9128481,
    "application_id": 4684156,
    "external_event_id": "event123",
    "start": { "date_time": "2014-03-26T22:15:00.000Z" },
    "end": { "date_time": "2014-03-26T22:30:00.000Z" },
    "location": "Big Conference Room",
    "video_conferencing_url": "http://example.com",
    "status": "awaiting_feedback",
    "created_at": "2016-02-10T14:31:51.019Z",
    "updated_at": "2016-05-23T20:43:11.679Z",
    "interview": { "id": 7001, "name": "Culture Fit" },
    "organizer": { "id": 2000, "first_name": "Jack", "last_name": "Shepard", "name": "Jack Shepard", "employee_id": "12345" },
    "interviewers": [ { "id": 4080, "employee_id": "employee123", "name": "Kate Austen", "email": "kate.austen@example.com", "response_status": "needs_action", "scorecard_id": 11274 } ]
  }
]
```

**GET /v1/scorecards/{id} — Retrieve Scorecard** ([scorecards](https://developers.greenhouse.io/harvest.html#get-retrieve-scorecard)) — verbatim:
```json
{
  "id": 211231,
  "updated_at": "2016-08-22T19:52:38.384Z",
  "created_at": "2016-08-22T19:52:38.384Z",
  "interview": "Application Review",
  "interview_step": { "id": 432, "name": "Application Review" },
  "candidate_id": 2131415,
  "application_id": 23558552,
  "interviewed_at": "2016-08-18T16:00:00.000Z",
  "submitted_by": { "id": 4080, "first_name": "Kate", "last_name": "Austen", "name": "Kate Austen", "employee_id": "12345" },
  "interviewer": { "id": 821, "first_name": "Robert", "last_name": "Robertson", "name": "Robert Robertson", "employee_id": "100377" },
  "submitted_at": "2014-03-26T21:59:51Z",
  "overall_recommendation": "yes",
  "attributes": [
    { "name": "Communication", "type": "Skills", "note": "What a great communicator!", "rating": "yes" },
    { "name": "Project Management", "type": "Qualifications", "note": null, "rating": "mixed" },
    { "name": "Analytical", "type": "Skills", "note": null, "rating": "definitely_not" }
  ],
  "ratings": { "definitely_not": ["Analytical"], "no": [], "mixed": ["Project Management"], "yes": ["Communication"], "strong_yes": [] },
  "questions": [
    { "id": null, "question": "Key Take-Aways", "answer": "Seems like a decent candidate." },
    { "id": null, "question": "Private Notes", "answer": "Seems like a decent candidate." },
    { "id": 1234567, "question": "Does the candidate have experience designing APIs?", "answer": "Yes" }
  ]
}
```

**GET /v1/users — List Users (filter by email)** ([users](https://developers.greenhouse.io/harvest.html#get-list-users)) — verbatim:
```json
[
  {
    "id": 112,
    "name": "Juliet Burke",
    "first_name": "Juliet",
    "last_name": "Burke",
    "primary_email_address": "juliet.burke@example.com",
    "updated_at": "2016-11-17T16:13:48.888Z",
    "created_at": "2015-11-18T22:26:32.243Z",
    "disabled": false,
    "site_admin": true,
    "emails": [ "juliet.burke@example.com", "other.woman@example.com" ],
    "employee_id": "221",
    "linked_candidate_ids": [123, 654],
    "offices": [ { "id": 47012, "name": "New York", "location": { "name": "New York, United States" }, "primary_contact_user_id": 150893, "parent_id": 50849, "parent_office_external_id": "14679", "child_ids": [50852, 50891], "child_office_external_ids": ["13473", "123473"], "external_id": "15679" } ],
    "departments": [ { "id": 25907, "name": "Second-Level department", "parent_id": 25908, "parent_department_external_id": "13473", "child_ids": [50852, 50891], "child_department_external_ids": ["13473", "123473"], "external_id": "15679" } ]
  }
]
```

**GET /v1/offices — List Offices** ([offices](https://developers.greenhouse.io/harvest.html#get-list-offices)) — verbatim (the clinic footprint):
```json
[
  { "id": 50891, "name": "Utica", "location": { "name": "Utica, New York, United States" }, "primary_contact_user_id": 336474, "parent_id": 47012, "parent_office_external_id": "parent-1", "child_ids": [], "child_office_external_ids": [], "external_id": "45647" },
  { "id": 47012, "name": "New York", "location": { "name": "New York, United States" }, "primary_contact_user_id": 485538, "parent_id": 50849, "parent_office_external_id": "parent-2", "child_ids": [50891, 50852], "child_office_external_ids": ["child-office-1", ""], "external_id": "12345" }
]
```