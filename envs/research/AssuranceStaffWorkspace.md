# Assurance Staff Workspace — FAR Study & Engagement Coordination Hub

## 1. Direction
An assurance-staff workspace for **Fernando**, an audit associate, that combines four real subsystems — a personal calendar (Google Calendar API v3), email (Gmail API v1), a CPA **FAR study planner** (grounded in the AICPA CPA Exam Blueprint and Becker's FAR course structure), and the firm's internal **National Training Week** registration catalog (modeled on the Canvas LMS REST API). It fills the gap of a professional-services coordination environment: personal study planning, client-team scheduling, and firm learning registration that must be reconciled against one another.

## 2. Overview
The environment simulates a real work-and-study window in Fernando's life. Calendar and email are reproduced from Google Workspace APIs (Calendar v3 `calendar#event` / `freeBusy`, Gmail v1 `users.messages` / `users.drafts` / `users.threads`); the study planner reproduces the structure the AICPA and Becker publish for FAR (3 content areas with allocation ranges, 50 MCQ + 7 TBS, 4-hour exam, 75 pass score, 120–150 recommended hours, study schedule broken down by weeks); the learning catalog reproduces the Canvas LMS course/enrollment model (`Course`, `Section`, `Enrollment`) for the firm's August learning-week sessions. The core tension: Fernando must block 7–8 weeks of FAR study while leaving room for late-June interim controls testing (client fieldwork), the August National Training Week, and the FAR exam day — coordinating the June–July testing schedule and the exam day off with the engagement manager **by email**, and registering for learning-week sessions **before the June 30 cutoff**.

Timeline seed (environment clock = **2026-06-08**): interim controls testing proposed **Jun 22–26** and **Jul 6–10**; National Training Week **Aug 3–7**; FAR exam target **Aug 18, 2026** (Q3 testing window Jul 1–Sep 10); learning registration cutoff **Jun 30, 23:59 ET**.

## 3. Entities
Only entities needed by the core use cases. All fields trace to the cited source APIs; environment-added policy fields are marked *(policy)*.

### 3.1 `calendar` (Google Calendar API — [Events reference](https://developers.google.com/workspace/calendar/api/v3/reference/events))
Purpose: Fernando's personal calendar container; the environment seeds one calendar, `primary`.
- `id` string — calendar ID; always `"primary"` for Fernando.
- `summary` string — "Fernando Reyes".
- `time_zone` string — IANA name, `"America/New_York"`.
- `access_role` string — `"owner"`.

### 3.2 `event` (`calendar#event` — [Events reference](https://developers.google.com/workspace/calendar/api/v3/reference/events))
Purpose: all calendar blocks — FAR study blocks (`eventType=focusTime`), interim testing fieldwork days, FAR exam appointment, National Training Week sessions, out-of-office.
- `id` string, auto-generated, read-only; 5–1024 chars.
- `status` string, default `confirmed`; `confirmed|tentative|cancelled`.
- `summary` string — event title.
- `description` string — optional, may contain HTML.
- `location` string — free-form; e.g., `"Prometric – 5 Penn Plaza, NY"`, `"Client site: Meridian Aerospace"`.
- `start` object — `{date}` for all-day (`yyyy-mm-dd`) or `{dateTime, timeZone}` RFC3339 with IANA timezone.
- `end` object — same shape as `start`; must be after `start`.
- `event_type` string, default `default`; `default|focusTime|outOfOffice|workingLocation|birthday` (fromGmail is not creatable).
- `transparency` string, default `opaque`; `opaque` (busy) | `transparent` (free) — controls free/busy.
- `recurrence` [string] — RRULE lines (e.g., `"RRULE:FREQ=DAILY;COUNT=5"`); DTSTART/DTEND not allowed in this field.
- `attendees` [{`email`, `displayName`, `responseStatus`: `needsAction|tentative|accepted|declined`, `optional`}] — e.g., inviting the engagement manager to an interim-testing calendar event.
- `reminders` — `{useDefault: bool, overrides: [{method: "email"|"popup", minutes}]}`.
- `extended_properties.private` map — e.g., `{"kind":"cpa_exam","nts":"12345678"}`.
- `color_id` string — 1–11 (e.g., study = 5, work = 3).
- `created`, `updated` datetime, read-only.

### 3.3 `message` (Gmail `Message` — [users.messages reference](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages))
Purpose: emails to/from the engagement manager (and L&D), including the interim-testing thread and exam-day-off request.
- `id` string — immutable message ID.
- `thread_id` string — thread the message belongs to.
- `label_ids` [string] — e.g., `INBOX`, `SENT`, `UNREAD`, `IMPORTANT`.
- `snippet` string — short text preview.
- `internal_date` string (int64 ms epoch) — determines inbox ordering.
- `payload` object — `MessagePart` (below).
- `raw` string — base64url RFC 2822 message; only present when `format=RAW` (send/create input).
- `size_estimate` integer — bytes.

`MessagePart`: `part_id`, `mime_type` (`text/plain`, `text/html`, `multipart/alternative`…), `filename`, `headers` [{`name`, `value`} — includes `To`, `From`, `Subject`, `References`, `In-Reply-To`], `body` `{size, data}`, `parts[]` (child MIME parts).

### 3.4 `draft` (Gmail `Draft` — [users.drafts reference](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts))
Purpose: compose-before-send coordination emails.
- `id` string — draft ID.
- `message` object — a `Message` (contains `raw` for the unsent RFC 2822 content).

### 3.5 `thread` (Gmail `Thread` — [users.threads reference](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.threads), `threadId` semantics on the [users.messages page](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages))
Purpose: the full EM conversation ("June–July interim controls testing schedule", "FAR exam day off") read in order.
- `id` string — thread ID.
- `history_id` string.
- `messages` [Message] — all messages in the thread, oldest first.
Gmail thread-append rule (source): adding a message to a thread requires the `threadId` on the message plus `References` and `In-Reply-To` headers and a matching `Subject`.

### 3.6 `study_plan` (environment domain, grounded in [Becker FAR guide](https://www.becker.com/blog/cpa/the-complete-guide-to-the-far-cpa-exam) and [NASBA windows](https://nasba.org/exams/cpaexam/examfaq/))
Purpose: Fernando's 7–8 week FAR plan: weekly schedule mapped to blueprint content areas, with target hours and progress.
- `id` string — plan ID.
- `section` string — `"FAR"`.
- `exam_date` date — must fall inside an open NASBA testing window (Q3 2026: Jul 1–Sep 10).
- `start_date`, `end_date` date — `end_date` computed as the last day of the final week before the exam.
- `total_weeks` integer — `ceil((exam_date − start_date) / 7)`, 7–8 in the scenario.
- `hours_per_week` number — target weekly study hours (e.g., 20).
- `target_total_hours` number — default 150, min 120 (Becker recommendation).
- `status` string — `planned|active|completed`.
- `weeks` [plan_week] — see below.

`plan_week`: `week_number` (1..n), `start_date`, `end_date` (Mon–Sun), `content_area` (`Financial Reporting|Select Balance Sheet Accounts|Select Transactions`), `focus` (topic, e.g., "Leases"), `target_hours`, `tasks` [string] (e.g., `["Lecture: F8 Leases", "30 MCQs", "2 TBSs"]`), `hours_logged` number, `status` `not_started|in_progress|completed`.
Hour allocation across content areas uses the blueprint/Becker ranges (Financial Reporting 30–40%, Select Balance Sheet Accounts 30–40%, Select Transactions 25–35%); the planner splits `target_total_hours` at the midpoints (35/35/30).

### 3.7 `learning_course` (Canvas `Course` — [Courses API](https://developerdocs.instructure.com/services/canvas/resources/courses))
Purpose: a National Training Week session in the catalog (e.g., "Audit Data Analytics Foundations", "Sustainability Reporting & ESG Assurance").
- `id` integer.
- `name` string; `course_code` string (e.g., `LDA-101`).
- `workflow_state` string — `unpublished|available|completed`.
- `start_at`, `end_at` datetime (ISO8601) — session date/time.
- `total_students` integer — enrolled count.
- `public_description` string — session blurb.
- `self_enrollment` boolean — whether students can self-enroll via code.
- `restrict_enrollments_to_course_dates` boolean.
- `term` object — `{id, name, start_at, end_at}`.
- `registration_deadline` datetime *(policy)* — firm cutoff, Jun 30 2026 23:59 ET, enforced by the environment.
- `capacity` integer *(policy)* — firm seat cap per session (e.g., 40).

### 3.8 `learning_section` (Canvas `Section` — [Courses `include=sections`](https://developerdocs.instructure.com/services/canvas/resources/courses))
Purpose: a specific offering (AM/PM) of a session with its own date/time.
- `id` integer; `name` string (e.g., "LDA-101-A (Mon Aug 3, 9:00–12:00)").
- `course_id` integer; `start_at`, `end_at` datetime; `total_students` integer.

### 3.9 `learning_enrollment` (Canvas `Enrollment` — [Enrollments API](https://developerdocs.instructure.com/services/canvas/resources/enrollments))
Purpose: Fernando's registration record for a session.
- `id` integer; `course_id` integer; `course_section_id` integer.
- `enrollment_state` string — `active|invited|completed|inactive|deleted|rejected|creation_pending`.
- `type` string — `"StudentEnrollment"`.
- `user_id` integer — Fernando's user ID (`1` or `self` on self-enroll).
- `created_at`, `updated_at`, `start_at`, `end_at` datetime (ISO8601).
- `self_enrolled` boolean.

### 3.10 `person` (seed data)
`name`, `email`, `role`. See Reference Data — used as `To`/attendee targets.

## 4. Tools
23 tools, all traceable to the cited source APIs. Grouped by subsystem; each maps to a core use case. Source operations excluded as redundant/peripheral are noted per group.

### Calendar — Google Calendar API v3 ([Events methods](https://developers.google.com/workspace/calendar/api/v3/reference/events))
1. **`calendar_events_list(calendar_id="primary", time_min, time_max, q, max_results=100, single_events=true)`** → `events.list`. *UC: discover existing commitments (interim testing, training week, team meetings) to plan study blocks around.* Returns `{kind:"calendar#events", items:[event]}`.
2. **`calendar_event_get(calendar_id, event_id)`** → `events.get`. *UC: verify an effect — confirm a study block or exam appointment exists with correct details.* Returns a single `event`. Errors: 404 `notFound`.
3. **`calendar_event_insert(calendar_id, summary, start, end, description, location, event_type="default", transparency="opaque", recurrence, attendees, reminders, extended_properties, color_id)`** → `events.insert`. *UC: block 7–8 weeks of FAR study (recurring `focusTime` blocks), create interim testing fieldwork days, the FAR exam day, and OOO.* Returns the created `event`. Validations: `end` after `start`; if `extended_properties.private.kind=="cpa_exam"`, exam date must be inside an open NASBA testing window (see State & Rules); RRULE strings RFC 5545. Errors: 400 `invalid`, 409 `conflict` (duplicate id).
4. **`calendar_event_patch(calendar_id, event_id, ...any subset of fields)`** → `events.patch`. *UC: shift study blocks / exam day when the EM replies with different interim dates.* Patch semantics: unspecified fields unchanged. Errors: 404 `notFound`.
5. **`calendar_event_delete(calendar_id, event_id)`** → `events.delete`. *UC: remove a study block that collides with newly scheduled fieldwork; recovery path.* Errors: 404 `notFound`.
6. **`calendar_freebusy_query(time_min, time_max, time_zone="UTC", items=[{id}])`** → `freebusy.query`. *UC: find open slots for study and propose realistic interim-testing dates to the EM; items may include `primary` and the EM's calendar.* Returns `calendar#freeBusy` (below).

*Excluded from Calendar API:* `events.quickAdd`, `events.import`, `events.move`, `events.watch`, `events.instances`, calendarList/calendars management, `colors` — peripheral or admin.

### Mail — Gmail API v1 ([users.messages](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages), [users.drafts](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts), [users.threads](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.threads))
7. **`gmail_messages_list(user_id="me", q, label_ids, max_results=100)`** → `messages.list`. *UC: find EM emails and the L&D learning-week announcement; check for replies.* Query syntax mirrors the Gmail search box (`from:priya.sharma@firm.com`). Returns `{messages:[{id, threadId}], resultSizeEstimate}`.
8. **`gmail_message_get(user_id, id, format="full")`** → `messages.get`. *UC: read the EM's proposed interim schedule and the exam-day-off approval.* `format` ∈ `minimal|full|raw|metadata`. Returns a `Message` with parsed `payload`.
9. **`gmail_message_send(user_id, to, subject, body, thread_id, references, in_reply_to, cc)`** → `messages.send`. *UC: propose the June–July interim controls testing schedule; request FAR exam day off; confirm learning registrations.* Sends an RFC 2822 message (base64url `raw`). To append to an existing thread, `thread_id` + `References`/`In-Reply-To` headers + matching `Subject` are required (Gmail rule). Returns the sent `Message` (with `id`, `threadId`, `labelIds` incl. `SENT`).
10. **`gmail_draft_create(user_id, to, subject, body, thread_id)`** → `drafts.create`. *UC: compose the coordination email before sending (and reply to the EM thread).* Returns `Draft` with `id`.
11. **`gmail_draft_send(user_id, draft_id)`** → `drafts.send`. *UC: send a composed draft.* Returns the sent `Message`.
12. **`gmail_drafts_list(user_id, q, max_results)`** → `drafts.list`. *UC: discover unsent drafts (recovery path if a draft id is lost).* Returns `{drafts:[{id, message:{id,threadId}}]}`.
13. **`gmail_thread_get(user_id, thread_id, format="full")`** → `threads.get`. *UC: read the whole EM conversation — proposal, negotiation, approval — in chronological order.* Returns a `Thread` `{id, historyId, messages:[Message]}`.

*Excluded from Gmail API:* `messages.import`, `messages.insert`, `messages.batchDelete/batchModify`, `messages.modify`, `messages.trash/untrash`, attachments, labels management, settings, `drafts.delete/update/get` — peripheral or admin.

### Study planner — grounded in [AICPA/Becker FAR](https://www.becker.com/blog/cpa/the-complete-guide-to-the-far-cpa-exam) + [NASBA windows](https://nasba.org/exams/cpaexam/examfaq/)
14. **`study_plan_create(section="FAR", exam_date, start_date, hours_per_week, target_total_hours=150)`** → creates `study_plan`. *UC: block 7–8 weeks of FAR study; plan weeks are then rendered as `focusTime` calendar events via `calendar_event_insert`.* Validates `exam_date` within an open NASBA testing window (Q3 2026: Jul 1–Sep 10); computes `total_weeks`; splits target hours across content areas at allocation midpoints (FR 35% / SBSA 35% / ST 30%); marks weeks overlapping firm busy dates (interim testing Jun 22–26 & Jul 6–10; NTW Aug 3–7) as reduced-load weeks. Errors: 400 `exam_date outside testing window`, 400 `end before start`.
15. **`study_plan_get(plan_id)`** → `study_plan` with `weeks[]` and computed progress (`hours_logged`, `% complete`). *UC: verify plan state.*
16. **`study_plan_reschedule(plan_id, new_exam_date)`** → regenerates weeks; returns updated plan. *UC: recovery when the exam appointment moves (e.g., after EM scheduling conflict).* Re-validates the testing-window rule.
17. **`study_progress_log(plan_id, week_number, hours, status, tasks_completed)`** → *UC: log nightly study; mark a week/module `completed`; drives plan progress.* Returns updated `plan_week` + plan progress summary.
18. **`study_module_list()`** → reference curriculum: 3 content areas × representative topics (below), each with `target_hours` derived from the allocation ranges. *UC: choose focus topics per week.* (Read-only reference tool.)

*Excluded:* no admin operations — the study planner is intentionally not a CRUD API; it reproduces only the planning/progress behavior of Becker's study planner (weekly topics + practice tests + simulated exams) with the AICPA blueprint content.

### Learning catalog — Canvas LMS API ([Courses](https://developerdocs.instructure.com/services/canvas/resources/courses), [Enrollments](https://developerdocs.instructure.com/services/canvas/resources/enrollments))
19. **`learning_course_list(state="available", include=[...])`** → `courses.index`. *UC: browse National Training Week sessions.* Returns `[Course]` (optionally with `sections`, `total_students`).
20. **`learning_course_get(course_id, include=["sections","total_students"])`** → `courses.show`. *UC: get session dates, description, cutoff, capacity for the two target sessions.* Returns a `Course`.
21. **`learning_enrollment_create(course_id, user_id="self", course_section_id, enrollment_state, self_enrollment_code, notify=true)`** → `enrollments.create`. *UC: register for "Audit Data Analytics Foundations" and "Sustainability Reporting & ESG Assurance" before the Jun 30 cutoff.* With `self_enrollment_code` the state is forced `active` and `user_id` must be `self` (Canvas rule); without a code, state defaults `invited`. Environment enforces the cutoff (after Jun 30 23:59 ET → 403 `registration closed`) and session capacity. Returns an `Enrollment`. Errors: 404 `notFound`, 409 `already enrolled`.
22. **`learning_enrollment_list(user_id="self", state)`** → `enrollments.index` (`GET /users/:user_id/enrollments`). *UC: verify both registrations are `active`.* Returns `[Enrollment]`.
23. **`learning_enrollment_withdraw(enrollment_id, task="delete")`** → `enrollments.destroy`. *UC: drop a session (recovery) — e.g., if a session conflicts with the FAR exam day.* `task` ∈ `conclude|delete|inactivate|deactivate`. Returns the updated `Enrollment`.

*Excluded from Canvas API:* course create/update/delete, bulk enrollment, accept/reject invitation endpoints, enrollments by ID, sections CRUD, users, files, assignments, progress — admin/peripheral for this scenario.

## 5. State & Rules

**Calendar rules** ([Events reference](https://developers.google.com/workspace/calendar/api/v3/reference/events))
- `start` must precede `end`; all-day events use `date`, timed events use `dateTime`+`timeZone` (IANA).
- Event lifecycle: `confirmed` → `cancelled` (delete); `tentative` for unconfirmed. `list` returns cancelled events only with `showDeleted`/incremental sync.
- Busy/free: `opaque` events (study blocks, fieldwork, exam, training, OOO) appear as `busy` in `freebusy.query`; `transparent` events appear free.
- Study blocks are created as `eventType=focusTime` (auto-decline overlapping invites, per Google's [focus time properties](https://developers.google.com/workspace/calendar/api/v3/reference/events)); exam day as `eventType=default` with `extended_properties.private.kind="cpa_exam"`.
- Recurring study blocks use RFC 5545 RRULE; changing one instance is out of scope (single events preferred for the 7–8 week plan).

**Exam appointment rules** ([NASBA FAQ](https://nasba.org/exams/cpaexam/examfaq/), [Prometric/CPA](https://www.prometric.com/exams/cpa/))
- The FAR appointment must fall inside an open testing window: 2026 Q3 = **Jul 1 – Sep 10** (windows: Jan 1–Mar 10, Apr 1–Jun 10, Jul 1–Sep 10, Oct 1–Dec 10).
- NASBA recommends scheduling ≥ 45 days in advance; no rescheduling/cancellation fee ≥ 61 days out; fees apply with less notice; candidates confirm the appointment ~24 hours before.
- Exam day should not collide with National Training Week sessions or interim-testing fieldwork (soft rule enforced with a warning when inserting the exam event).

**Study planner rules** ([Becker FAR guide](https://www.becker.com/blog/cpa/the-complete-guide-to-the-far-cpa-exam))
- Total study time: 120–150 hours recommended; plan default 150.
- Content-area hour split at blueprint allocation midpoints: Financial Reporting 30–40% (≈35%), Select Balance Sheet Accounts 30–40% (≈35%), Select Transactions 25–35% (≈30%).
- Plan is weekly (Mon–Sun), topics mapped to weeks, with practice MCQs/TBSs and a simulated-exam week before the exam ("building in time for practice tests and simulated exams").
- Weeks overlapping firm busy dates get reduced `target_hours` (interim testing Jun 22–26, Jul 6–10; NTW Aug 3–7) — the planner must not schedule study blocks during those daytime blocks.
- `study_progress_log` accumulates `hours_logged`; a week becomes `completed` when `hours_logged ≥ target_hours`; the plan becomes `completed` after the final week.

**Mail rules** ([users.messages](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages), [users.drafts](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts))
- Outbound messages are RFC 2822, base64url-encoded in `raw`; replies to the EM thread must carry the thread's `threadId`, set `References`/`In-Reply-To`, and match `Subject` (Gmail thread-append rule).
- Sent messages carry `labelIds` incl. `SENT`; received carry `INBOX`, `UNREAD` (cleared on read via `format=metadata`? No — read/unread is modeled by label presence; `gmail_message_get` marks `UNREAD` removed).
- **Simulated counterparty:** the engagement manager (Priya Sharma) replies deterministically to outbound mail: proposing interim dates (seed), approving the interim schedule, and approving the exam day off unless the requested day falls on a firm event (then a counter-proposal). L&D sends the NTW catalog announcement before Jun 30.

**Learning rules** ([Enrollments API](https://developerdocs.instructure.com/services/canvas/resources/enrollments))
- Enrollment before the firm cutoff (Jun 30 2026 23:59 ET) and before the session's `start_at`; after cutoff, `learning_enrollment_create` fails with `registration closed`.
- `self_enrollment_code` (Canvas rule: `user_id` must be `self`, state forced `active`); otherwise state `invited`.
- Enrollment state machine: `invited` → `active`; `active` → `completed` (after end date); `active` → `deleted` via withdraw; `inactive`/`rejected`/`creation_pending` exist as states.
- Firm policy *(policy)*: sessions have `capacity` (e.g., 40); creating an enrollment at capacity fails with `session at capacity`.
- Duplicate enrollment in the same course/section → `already enrolled`.

## 6. Reference Data
Seed tables the environment ships.

### People (emails used in `gmail_message_send`, attendees, freebusy items)
| name | email | role |
|---|---|---|
| Fernando Reyes | fernando.reyes@meridianllp.com | Audit Associate (self) |
| Priya Sharma | priya.sharma@meridianllp.com | Engagement Manager, Meridian Aerospace audit |
| Marcus Chen | marcus.chen@meridianllp.com | Senior Associate |
| L&D National Training | learning@meridianllp.com | Learning & Development |

### FAR content areas & topics (from [Becker/AICPA FAR guide](https://www.becker.com/blog/cpa/the-complete-guide-to-the-far-cpa-exam); allocation = source)
- **Financial Reporting (30–40%)**: general purpose financial reporting & ratios/performance metrics (for-profit and NFP); disclosures & SEC filing requirements; special purpose frameworks; state and local government concepts.
- **Select Balance Sheet Accounts (30–40%)**: cash & cash equivalents; trade receivables; inventory; property, plant & equipment; investments; intangible assets; payables & accrued liabilities; long-term debt & financial liabilities; equity transactions.
- **Select Transactions (25–35%)**: accounting changes & error corrections; contingencies & commitments; revenue recognition; accounting for income taxes; fair value measurement & classification; leases; subsequent events.

### CPA testing windows & score release (NASBA, [schedule](https://www.aicpa-cima.com/resources/article/find-out-when-youll-get-your-cpa-exam-score))
| Window | Dates |
|---|---|
| Q1 | Jan 1 – Mar 10 |
| Q2 | Apr 1 – Jun 10 |
| Q3 | Jul 1 – Sep 10 |
| Q4 | Oct 1 – Dec 10 |

Score release examples around the scenario (2026 Core schedule): administration Aug 15 → release Aug 25; administration Sep 7 → release Sep 15; administration Sep 30 → release Oct 8.

### National Training Week catalog (Canvas courses; firm seed data; cutoff Jun 30 2026, capacity 40)
| code | course | day/time (Aug 2026) |
|---|---|---|
| LDA-101 | Audit Data Analytics Foundations | Mon Aug 3 9:00–12:00 |
| LDA-102 | Advanced Analytics: Power Query & ACL | Mon Aug 3 13:00–16:00 |
| LSR-201 | Sustainability Reporting & ESG Assurance Basics | Tue Aug 4 9:00–12:00 |
| LSR-202 | SASB / ISSB Standards Deep Dive | Tue Aug 4 13:00–16:00 |
| LDA-103 | Data Visualization with Tableau for Audit Evidence | Wed Aug 5 9:00–12:00 |
| LSK-301 | Professional Skepticism & Fraud Red Flags | Wed Aug 5 13:00–16:00 |
| LTC-401 | IT General Controls Testing | Thu Aug 6 9:00–12:00 |
| LDA-104 | Analytics in Substantive Procedures | Thu Aug 6 13:00–16:00 |
| LEX-501 | Audit Documentation Best Practices | Fri Aug 7 9:00–12:00 |
| LEX-502 | Mental Wellbeing & Peak Performance | Fri Aug 7 13:00–16:00 |

### Firm policy constants (environment seed; grounding: scenario + Canvas `restrict_enrollments_to_course_dates`)
- NTW dates: **Aug 3–7, 2026**; registration cutoff: **Jun 30, 2026 23:59 ET**.
- Interim testing (EM proposal seed): **Jun 22–26** and **Jul 6–10, 2026** (client site).
- Exam appointment: **Aug 18, 2026**, Prometric (within Q3 window).
- Study plan: **Jun 15 – Aug 14, 2026**, 8 weeks, exam Aug 18.

## 7. Response Examples
Verbatim output shapes from the source APIs (fields as published), with realistic values.

### 7.1 `calendar_event_insert` / `calendar_event_get` → `calendar#event` ([Events reference](https://developers.google.com/workspace/calendar/api/v3/reference/events))
```json
{
  "kind": "calendar#event",
  "etag": "\"3182523515294000\"",
  "id": "abc123def456",
  "status": "confirmed",
  "htmlLink": "https://www.google.com/calendar/event?eid=abc123def456",
  "created": "2026-06-08T09:00:00.000Z",
  "updated": "2026-06-08T09:00:00.000Z",
  "summary": "FAR Study – Leases (F8)",
  "description": "Lecture + 30 MCQs + 2 TBSs",
  "location": "Home",
  "colorId": "5",
  "creator": {"email": "fernando.reyes@meridianllp.com", "self": true},
  "organizer": {"email": "fernando.reyes@meridianllp.com", "self": true},
  "start": {"dateTime": "2026-06-15T18:00:00-04:00", "timeZone": "America/New_York"},
  "end": {"dateTime": "2026-06-15T21:00:00-04:00", "timeZone": "America/New_York"},
  "eventType": "focusTime",
  "transparency": "opaque",
  "extendedProperties": {"private": {"planWeek": "1", "kind": "study"}},
  "reminders": {"useDefault": false, "overrides": [{"method": "popup", "minutes": 15}]}
}
```
Exam-day variant: `"summary": "FAR CPA Exam – Prometric"`, `"eventType": "default"`, `"extendedProperties": {"private": {"kind": "cpa_exam", "nts": "12345678"}}`, `"start": {"dateTime": "2026-08-18T08:00:00-04:00", ...}`, `"end": {"dateTime": "2026-08-18T12:30:00-04:00", ...}`.

### 7.2 `calendar_freebusy_query` → `calendar#freeBusy` ([freebusy reference](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query))
Request: `POST /calendar/v3/freeBusy` `{"timeMin":"2026-06-22T00:00:00-04:00","timeMax":"2026-06-27T00:00:00-04:00","timeZone":"America/New_York","items":[{"id":"primary"}]}`
```json
{
  "kind": "calendar#freeBusy",
  "timeMin": "2026-06-22T00:00:00-04:00",
  "timeMax": "2026-06-27T00:00:00-04:00",
  "calendars": {
    "primary": {
      "busy": [
        {"start": "2026-06-22T09:00:00-04:00", "end": "2026-06-22T18:00:00-04:00"},
        {"start": "2026-06-23T09:00:00-04:00", "end": "2026-06-23T18:00:00-04:00"}
      ]
    }
  }
}
```

### 7.3 `gmail_message_get` → `Message` ([users.messages reference](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages))
```json
{
  "id": "18f9e2c1b3a4",
  "threadId": "18f9e2c1b3a4",
  "labelIds": ["INBOX", "IMPORTANT", "UNREAD"],
  "snippet": "Hi Fernando – proposed interim controls testing dates are June 22-26 and July 6-10...",
  "internalDate": "1749405600000",
  "payload": {
    "partId": "",
    "mimeType": "multipart/alternative",
    "headers": [
      {"name": "From", "value": "priya.sharma@meridianllp.com"},
      {"name": "To", "value": "fernando.reyes@meridianllp.com"},
      {"name": "Subject", "value": "Interim controls testing schedule – Meridian Aerospace"}
    ],
    "body": {"size": 0},
    "parts": [
      {"partId": "0", "mimeType": "text/plain", "filename": "",
       "headers": [], "body": {"size": 412, "data": "SGkgRmVybmFuZG8uLi4="}, "parts": []}
    ]
  },
  "sizeEstimate": 1900
}
```

### 7.4 `gmail_draft_create` → `Draft` ([users.drafts reference](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts))
```json
{
  "id": "r-123456789",
  "message": {
    "id": "draft-msg-1",
    "threadId": "18f9e2c1b3a4",
    "labelIds": ["DRAFT"],
    "payload": {"mimeType": "text/plain",
      "headers": [{"name": "Subject", "value": "Re: Interim controls testing schedule – Meridian Aerospace"}]},
    "raw": "RnJvbTogZmVybmFuZG8ucmV5ZXNAbWVyaWRpYW5sbHAuY29tDQpUbzogcHJpeWEuc2hhcm1hQG1lcmlkaWFubGxwLmNvbQ0KU3ViamVjdDogUmU6IEludGVyaW0gY29udHJvbHMgdGVzdGluZyBzY2hlZHVsZQ0KDQpIaSBQcml5YSwgdGhlIHByb3Bvc2VkIGRhdGVzIHdvcmsuLi4="
  }
}
```

### 7.5 `gmail_thread_get` → `Thread` ([users.threads reference](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.threads))
```json
{
  "id": "18f9e2c1b3a4",
  "historyId": "987654",
  "messages": [
    {"id": "18f9e2c1b3a4", "threadId": "18f9e2c1b3a4",
     "snippet": "Hi Fernando – proposed interim controls testing dates are June 22-26 and July 6-10...", "internalDate": "1749405600000"},
    {"id": "18f9e2c1b3a4b", "threadId": "18f9e2c1b3a4",
     "snippet": "Hi Priya – those dates work. Also requesting Aug 18 off for the FAR exam...", "internalDate": "1749492000000"},
    {"id": "18f9e2c1b3a4c", "threadId": "18f9e2c1b3a4",
     "snippet": "Approved. Aug 18 is fine – no firm events that day.", "internalDate": "1749578400000"}
  ]
}
```

### 7.6 `learning_enrollment_create` → `Enrollment` ([Enrollments API](https://developerdocs.instructure.com/services/canvas/resources/enrollments))
```json
{
  "id": 4242,
  "course_id": 101,
  "course_section_id": 10101,
  "enrollment_state": "active",
  "type": "StudentEnrollment",
  "user_id": 1,
  "created_at": "2026-06-20T15:04:00Z",
  "updated_at": "2026-06-20T15:04:00Z",
  "start_at": "2026-08-03T13:00:00Z",
  "end_at": "2026-08-03T16:00:00Z",
  "self_enrolled": true,
  "user": {"id": 1, "name": "Fernando Reyes", "sortable_name": "Reyes, Fernando", "short_name": "Fernando"}
}
```

### 7.7 `learning_course_list` → `Course` (subset shown; [Courses API](https://developerdocs.instructure.com/services/canvas/resources/courses))
```json
[
  {
    "id": 101,
    "name": "Audit Data Analytics Foundations",
    "course_code": "LDA-101",
    "workflow_state": "available",
    "start_at": "2026-08-03T13:00:00Z",
    "end_at": "2026-08-03T16:00:00Z",
    "total_students": 27,
    "public_description": "Intro to data analytics in audit: sampling, anomaly detection, and evidence documentation.",
    "self_enrollment": true,
    "restrict_enrollments_to_course_dates": true,
    "term": {"id": 2, "name": "National Training Week 2026", "start_at": "2026-08-03T00:00:00Z", "end_at": "2026-08-07T23:59:59Z"},
    "registration_deadline": "2026-06-30T23:59:59-04:00",
    "capacity": 40
  },
  {
    "id": 201,
    "name": "Sustainability Reporting & ESG Assurance Basics",
    "course_code": "LSR-201",
    "workflow_state": "available",
    "start_at": "2026-08-04T13:00:00Z",
    "end_at": "2026-08-04T16:00:00Z",
    "total_students": 31,
    "public_description": "Sustainability disclosure frameworks and assurance considerations for ESG information.",
    "self_enrollment": true,
    "restrict_enrollments_to_course_dates": true,
    "term": {"id": 2, "name": "National Training Week 2026", "start_at": "2026-08-03T00:00:00Z", "end_at": "2026-08-07T23:59:59Z"},
    "registration_deadline": "2026-06-30T23:59:59-04:00",
    "capacity": 40
  }
]
```
(`registration_deadline` and `capacity` are firm-policy fields added by the environment, not Canvas API fields.)

### 7.8 `study_plan_get` → `study_plan` (environment domain; grounded in [Becker study planner](https://www.becker.com/blog/cpa/the-complete-guide-to-the-far-cpa-exam) + [AICPA allocations](https://www.becker.com/blog/cpa/the-complete-guide-to-the-far-cpa-exam))
```json
{
  "id": "plan_far_2026",
  "section": "FAR",
  "exam_date": "2026-08-18",
  "start_date": "2026-06-15",
  "end_date": "2026-08-14",
  "total_weeks": 8,
  "hours_per_week": 19,
  "target_total_hours": 150,
  "status": "active",
  "progress": {"hours_logged": 12, "percent_complete": 8},
  "weeks": [
    {"week_number": 1, "start_date": "2026-06-15", "end_date": "2026-06-21",
     "content_area": "Financial Reporting", "focus": "General purpose financial reporting",
     "target_hours": 19, "hours_logged": 12, "status": "in_progress",
     "tasks": ["Lecture: F1 Conceptual Framework", "30 MCQs", "1 TBS"]},
    {"week_number": 2, "start_date": "2026-06-22", "end_date": "2026-06-28",
     "content_area": "Financial Reporting", "focus": "Disclosures & SEC filings",
     "target_hours": 8, "hours_logged": 0, "status": "not_started",
     "tasks": ["Lecture: F2 Disclosures", "15 MCQs"], "note": "Reduced load – interim controls testing Jun 22-26"},
    {"week_number": 8, "start_date": "2026-08-10", "end_date": "2026-08-14",
     "content_area": "Select Transactions", "focus": "Final review + simulated exam",
     "target_hours": 12, "hours_logged": 0, "status": "not_started",
     "tasks": ["Simulated exam (4h, 50 MCQ + 7 TBS)", "Review weak areas"]}
  ]
}
```

---

**Source index (all facts above trace to these):**
- Google Calendar API v3 — [Events resource](https://developers.google.com/workspace/calendar/api/v3/reference/events), [Events: list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list), [Freebusy: query](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)
- Gmail API v1 — [users.messages](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages), [users.drafts](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts), [users.threads](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.threads)
- CPA Exam — [Becker 2026 FAR guide](https://www.becker.com/blog/cpa/the-complete-guide-to-the-far-cpa-exam) (format, content areas & allocations, skill levels, 120–150 hours, 75 pass, 50/50 MCQ-TBS), [AICPA exam blueprints](https://www.aicpa-cima.com/resources/landing/exam-blueprints), [NASBA Candidate FAQ](https://nasba.org/exams/cpaexam/examfaq/) (testing windows, 45-day recommendation, 61-day no-fee reschedule), [AICPA score release schedule](https://www.aicpa-cima.com/resources/article/find-out-when-youll-get-your-cpa-exam-score), [Prometric CPA](https://www.prometric.com/exams/cpa/) (24-hour confirmation)
- Audit fieldwork — [AU-C 330](https://www.journalofaccountancy.com/issues/2019/jul/evaluating-internal-control/) tests of controls through an interim date and roll-forward evidence; [PCAOB AS 13](https://pcaobus.org/oversight/standards/archived-standards/pre-reorganized-auditing-standards-interpretations/details/Auditing_Standard_13) timing of tests of controls
- Learning catalog — [Canvas LMS Courses API](https://developerdocs.instructure.com/services/canvas/resources/courses), [Canvas LMS Enrollments API](https://developerdocs.instructure.com/services/canvas/resources/enrollments)