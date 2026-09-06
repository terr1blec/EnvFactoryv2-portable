# 1. Direction

**AdmissionsOutreach** — an email and outreach environment for corresponding with graduate program admissions advisors about shortlisted programs, confirming Spring 2027 application deadlines, prerequisites, and transcript requirements, and scheduling virtual info sessions. It fills the gap of an end-to-end *admissions-campaign* environment: a Gmail API v1 mailbox (send/reply/draft/thread), a Calendly API v2 + Scheduling API booking layer (event types → available times → create invitee), and a program/advisor tracker seeded with real Spring 2027 admissions facts (Boston University GRS, NYU SPS).

# 2. Overview

The user is an applicant assembling a Spring 2027 graduate school application. They maintain a **shortlist of Programs**, each linked to an **Advisor** (an admissions office mailbox). Correspondence happens through a faithful **Gmail API v1** surface: the applicant drafts, sends, replies within **Threads**, and reads inbound advisor replies as **Messages** with standard labels. When the advisor confirms a fact (deadline round, prerequisite, transcript rule), the applicant records it on the Program's confirmation flags (`deadline_confirmed`, `prerequisites_confirmed`, `transcripts_confirmed`). Virtual info sessions are booked through a faithful **Calendly API v2** surface: advisors own **EventTypes** (e.g., "Graduate Admissions Info Session – 30 min"), the applicant queries **available times** and books via `POST /invitees`, producing a **ScheduledEvent** and **Invitee** with cancel/reschedule links. The three layers relate as: Program → Advisor → Thread(s)/Messages; Program → EventType (advisor's) → ScheduledEvent/Invitee; confirmation flags are advanced only from evidence in advisor correspondence.

Primary sources: Gmail API v1 REST reference (`users.messages`, `users.threads`, `users.drafts`, `users.messages.send`, `users.messages.get`), Calendly API v2 + Scheduling API ("Schedule Events with AI Agents" guide, `GET /event_types`, `GET /scheduled_events`, `POST /invitees`), and real admissions pages: BU GRS MA/MS Application Requirements & Deadlines (spring 2027) and NYU SPS Graduate Admissions (spring 2027 rounds, transcript and international requirements).

# 3. Entities

### Program
A shortlisted graduate program for the Spring 2027 term. Fields reflect real published admissions facts plus confirmation state.

| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | auto | Stable environment ID. |
| `name` | string | required | e.g. "MS in Applied Economics & Data Science" (BU GRS apply page). |
| `institution` | string | required | e.g. "Boston University". |
| `school` | string | required | e.g. "Graduate School of Arts & Sciences". |
| `term` | enum | `spring_2027` (fixed) | Target application term. |
| `delivery` | enum | `on_campus` \| `online` \| `hybrid` | Program modality (BU GRS lists "Computer Science & Artificial Intelligence (Online)"). |
| `deadline_priority` | date | nullable | Priority deadline (BU: Oct 15; NYU: Aug 1). |
| `deadline_main` | date | nullable | Main deadline where published (BU online CS&AI: Nov 15). |
| `deadline_final` | date | required | Final deadline (BU: Nov 15 or Jan 1; NYU: Nov 15). |
| `decision_priority` / `decision_regular` / `decision_final` | date | nullable | NYU SPS decision-release dates (Oct 15 / Nov 15 / Dec 20). |
| `gre_required` | bool | default `false` | From program pages ("GRE? Yes / Not required"). |
| `prerequisites` | string[] | default `[]` | Seed from program pages; unpublished ones start `["To be confirmed with advisor"]`. |
| `transcript_requirements` | string[] | default `[]` | Seed from NYU SPS (unofficial for review; official direct from institution; course-by-course eval for international). |
| `english_proficiency` | string[] | default `[]` | Seed from NYU SPS minimums (TOEFL/IELTS/Duolingo/PTE). |
| `advisor_id` | string | FK → Advisor | Contact mailbox for outreach. |
| `status` | enum | `shortlisted` | See State & Rules state machine. |
| `deadline_confirmed` / `prerequisites_confirmed` / `transcripts_confirmed` | bool | `false` | Set via `update_program` after advisor correspondence confirms the fact. |
| `confirmed_at` | timestamp | nullable | Set when all three flags become true. |
| `info_session_event_uri` | string | nullable | Calendly scheduled-event URI for the booked info session. |
| `thread_ids` | string[] | `[]` | Gmail thread IDs linked to this program's correspondence. |
| `notes` | string | `""` | Free text. |
| `created_at` / `updated_at` | timestamp | auto | |

### Advisor
Admissions contact (office mailbox or named advisor) for one or more programs.

| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | auto | |
| `name` | string | required | Display name, e.g. "GRS MA & MS Admissions Office" (BU) or "NYU SPS Office of Admissions". |
| `title` | string | required | e.g. "Graduate Admissions Advisor", "Office of Admissions", "Program Coordinator". |
| `email` | string (email) | required, unique | Real verified mailboxes: `grsmams@bu.edu`, `sps.admissions@nyu.edu`, `spsdocuments@nyu.edu`, `sps.feewaiver@nyu.edu`, `gradadmissions@grad.arizona.edu`. |
| `institution` | string | required | |
| `phone` | string | nullable | e.g. BU "617-353-2696", NYU SPS "212-998-7100" (BU/NYU contact pages). |
| `timezone` | string (IANA) | default `America/New_York` | Calendly requires IANA timezones (Scheduling API guide). |
| `scheduling_url` | string (URL) | nullable | Calendly profile link, e.g. `https://calendly.com/nyusps-admissions`. |
| `office_hours` | string | default `"Mon–Fri 09:00–16:30"` | NYU SPS: "we gladly schedule appointments Monday through Friday between 9:00 a.m. and 4:30 p.m." |

### Message (Gmail)
Faithful to the Gmail `Message` resource (Gmail API, users.messages): `id`, `threadId`, `labelIds[]`, `snippet`, `historyId`, `internalDate` (epoch ms int64), `payload` (MessagePart), `sizeEstimate` (int), `raw` (base64url RFC 2822). MessagePart: `partId`, `mimeType`, `filename`, `headers[]` (`{name,value}`), `body` (`{attachmentId,size,data}`), `parts[]`. Only system/user labels in the shipped Label table are valid `labelIds`.

### Thread (Gmail)
Faithful to the Gmail `Thread` resource: `id`, `snippet`, `historyId`, `messages[]`.

### Draft (Gmail)
Faithful to the Gmail `Draft` resource: `id`, `message` (Message). Created with the `DRAFT` label (Gmail docs, users.drafts.create).

### Label
`id`, `name`, `type` (`system` \| `user`). System labels: INBOX, SENT, DRAFT, UNREAD, IMPORTANT, SPAM, TRASH, STARRED (Gmail standard system labels). User labels shipped: Admissions, Spring 2027, Info Sessions, Follow-up.

### EventType (Calendly)
Faithful to Calendly's `EventType` resource (GET /event_types): `uri` (`https://api.calendly.com/event_types/{uuid}`), `name`, `active`, `booking_method` (`instant`), `color`, `created_at`, `updated_at`, `description_html`, `duration` (minutes), `internal_note`, `kind` (`solo`), `pooling_type` (`null`), `profile` (`{name, type, owner}`), `scheduling_url`, `slug`, `type` (`StandardEventType`). Location kind for virtual info sessions: `zoom_conference`.

### ScheduledEvent (Calendly)
Faithful to Calendly's `ScheduledEvent` resource (GET /scheduled_events): `uri`, `status` (`active` \| `canceled`), `name`, `start_time`, `end_time`, `event_type` (URI), `invitees_counter` (`{active, limit, total}`), `location` (`{type: "zoom", join_url}`), `tracking`, `created_at`, `updated_at`.

### Invitee (Calendly)
Faithful to Calendly's `Invitee` resource (GET /scheduled_events/{uuid}/invitees): `uri`, `cancel_url`, `created_at`, `email`, `event` (URI), `name`, `new_invitee`, `old_invitee`, `reschedule_url`, `status`, `text_reminder_number`, `timezone`, `tracking`, `updated_at`, `canceled`, plus `questions_and_answers` (`[{question, answer, position}]`) from the Scheduling API.

### AvailableTime (response shape, not stored)
From Calendly `GET /event_type_available_times`: `{status: "available", start_time, invitee_start_time, invitee_scheduled, location}`.

# 4. Tools

26 tools. Sources: Gmail API v1 endpoints (users.messages.*, users.threads.*, users.drafts.*) and Calendly API v2 / Scheduling API endpoints (event_types, event_type_available_times, invitees, scheduled_events). All Gmail calls act on `userId = "me"` (the applicant's mailbox).

**Programs & advisors (shortlist management)**

1. `add_program` — adds a shortlisted program (source of truth: BU GRS / NYU SPS pages). Params: `name`, `institution`, `school`, `delivery`, `deadline_priority?`, `deadline_main?`, `deadline_final`, `gre_required?`, `prerequisites[]?`, `transcript_requirements[]?`, `advisor_id`, `notes?`. Returns `Program`. Errors: 409 `ALREADY_EXISTS` if same institution+name+term; 404 if `advisor_id` unknown.
2. `list_programs` — discover valid program IDs. Params: `status?`, `institution?`, `term=spring_2027`. Returns `Program[]` (summaries).
3. `get_program` — full details incl. confirmation flags, thread IDs, info-session event URI. Params: `program_id`. Returns `Program`.
4. `update_program` — advance state. Params: `program_id`, optional `{deadline_priority?, deadline_main?, deadline_final?, prerequisites?, transcript_requirements?, deadline_confirmed?, prerequisites_confirmed?, transcripts_confirmed?, notes?, status?, advisor_id?}`. Returns `Program`. Rule: setting all three `*_confirmed` true sets `status=confirmed` and `confirmed_at=now`; lowering a confirmed flag back to false resets status from `confirmed` to `awaiting_reply`.
5. `list_advisors` — discover advisor IDs. Params: `institution?`. Returns `Advisor[]`.
6. `get_advisor` — advisor contact + `scheduling_url` + office hours. Params: `advisor_id`. Returns `Advisor`.

**Email (Gmail API v1)**

7. `send_message` — send a new email (maps to `users.messages.send`: POST `https://gmail.googleapis.com/gmail/v1/users/{userId}/messages/send`, body `Message{raw}` base64url RFC 2822). Params: `to[]`, `cc[]?`, `bcc[]?`, `subject`, `body_text`, `body_html?`, `thread_id?`, `references[]?`, `in_reply_to?`, `label_ids[]?`. Returns `Message` (with `SENT` label, thread linkage). Errors: 400 invalid/missing To; 404 unknown thread; 403 policy. If `to` includes `program.advisor.email`, links/creates the program's outreach thread and sets `status=contacted`.
8. `send_reply` — reply inside an existing thread (Gmail threading contract: set `threadId` on the Message, set `References` + `In-Reply-To` per RFC 2822, keep matching `Subject` — Gmail docs, users.messages). Params: `thread_id`, `body_text`, `body_html?`, `cc[]?`, `bcc[]?`. Returns `Message`.
9. `create_draft` — maps to `users.drafts.create` (POST …/drafts, upload raw). Params: `to[]`, `subject`, `body_text`, `body_html?`, `thread_id?`, `references[]?`, `in_reply_to?`. Returns `Draft` (with `DRAFT` label).
10. `update_draft` — maps to `users.drafts.update` (replaces content). Params: `draft_id`, `message{...}`. Returns `Draft`.
11. `send_draft` — maps to `users.drafts.send`. Params: `draft_id`. Returns `Message` (draft removed; message gets `SENT`; thread linkage applies).
12. `list_drafts` — maps to `users.drafts.list`. Params: `q?`, `max_results=100`, `page_token?`. Returns `{drafts:[{id, message:{id, threadId}}], next_page_token, result_size_estimate}`.
13. `get_draft` — maps to `users.drafts.get`. Params: `draft_id`, `format=full|raw|minimal|metadata`. Returns `Draft`.
14. `delete_draft` — maps to `users.drafts.delete` (recovery path). Params: `draft_id`. Returns `{}`.
15. `list_threads` — maps to `users.threads.list` (GET …/threads). Params: `q?` (Gmail search operators: `from:`, `to:`, `subject:`, `is:unread`, `label:`, `newer_than:`), `label_ids[]?`, `max_results=100`, `page_token?`. Returns `{threads:[{id, snippet, historyId}], next_page_token, result_size_estimate}`.
16. `get_thread` — maps to `users.threads.get`. Params: `thread_id`, `format=full|minimal|metadata`, `metadata_headers[]?`. Returns `Thread` (full messages array).
17. `list_messages` — maps to `users.messages.list` (this is Gmail's search endpoint; `q` is the search query). Params: `q?`, `label_ids[]?`, `include_spam_trash=false`, `max_results=100`, `page_token?`. Returns `{messages:[{id, threadId}], next_page_token, result_size_estimate}`.
18. `get_message` — maps to `users.messages.get` (GET …/messages/{id}). Params: `message_id`, `format=minimal|full|raw|metadata`, `metadata_headers[]?`. Returns `Message`.
19. `modify_message` — maps to `users.messages.modify` (POST …/messages/{id}/modify). Params: `message_id`, `add_label_ids[]?`, `remove_label_ids[]?`. Returns `Message`. Covers mark read/unread (UNREAD), archive (remove INBOX), and user labels (Admissions, Info Sessions, Follow-up).

**Info sessions (Calendly API v2 + Scheduling API)**

20. `list_event_types` — maps to `GET https://api.calendly.com/event_types?user={user_uri}`. Params: `advisor_id`, `active_only=true`. Returns `{collection: EventType[], pagination}`.
21. `get_event_type_available_times` — maps to `GET https://api.calendly.com/event_type_available_times?event_type={uri}&start_time=&end_time=`. Params: `event_type_uri`, `start_time`, `end_time` (UTC ISO-8601), `timezone?` (IANA). Rule: range must not span more than 31 days (Scheduling API guide). Returns `{collection: AvailableTime[], pagination}`.
22. `create_event_invitee` — book a virtual info session; maps to `POST https://api.calendly.com/invitees`. Params: `event_type_uri`, `start_time` (UTC, trailing Z), `invitee{name, email, timezone}`, `location{kind="zoom_conference"}`, `event_guests[]?`, `questions_and_answers[]?`, `tracking?`. Returns `Invitee` (+ `event` URI, `cancel_url`, `reschedule_url`). Errors: 400 validation; 404 event type/slot not found; 409 slot no longer available (must re-query). On success, links the booking to the program whose advisor owns the event type and sets `status=info_session_scheduled` + `info_session_event_uri`.
23. `list_scheduled_events` — maps to `GET https://api.calendly.com/scheduled_events`. Params: `advisor_id?`, `status?` (`active`\|`canceled`), `min_start_time?`, `max_start_time?`. Returns `{collection: ScheduledEvent[], pagination}`.
24. `get_scheduled_event` — maps to `GET https://api.calendly.com/scheduled_events/{uuid}`. Params: `event_uri`. Returns `ScheduledEvent`.
25. `cancel_scheduled_event` — maps to `POST https://api.calendly.com/scheduled_events/{uuid}/cancellation`. Params: `event_uri`, `reason?`, `canceler_type=invitee|host`. Returns `{resource: {canceler_type, cancel_reason, canceled_at}}` (Calendly API v2, Cancel Event). Recovery path: rescheduling a booking is done via cancel + book (the real API exposes only the hosted `reschedule_url`).

**Tracking**

26. `get_outreach_summary` — environment-native projection over Program + linked Threads + ScheduledEvents (not a source API endpoint). Params: `term=spring_2027`. Returns one row per program: `program_id`, `program`, `institution`, `status`, `confirmations {deadline, prerequisites, transcripts}`, `days_until_final_deadline` (computed against `deadline_final`), `advisor_email`, `last_thread_snippet`, `info_session {scheduled, event_uri, start_time}`. Used to verify effects and decide next actions.

**Excluded source operations (redundant/peripheral):** Gmail `messages.import/insert/delete/batchDelete/batchModify/trash/untrash`, `threads.delete/modify/trash/untrash`, `attachments.get`, label CRUD, `settings`, `history` — mailbox maintenance not needed for the outreach core; recovery is covered by `delete_draft`, `modify_message` (archive), and `cancel_scheduled_event`. Calendly `users/me`, `organization_memberships`, `webhook_subscriptions`, `activity_log`, event-type create/update/delete (event types are seeded), `scheduled_events/{uuid}/invitees` single-get (covered by `get_scheduled_event`), routing forms, availability schedules — admin/ops surface.

# 5. State & Rules

**Program lifecycle** (`status`): `shortlisted` → `contacted` (first outbound message to advisor's mailbox in a subject referencing the program/term) → `awaiting_reply` (inbound advisor message in a linked thread while confirmations incomplete) → `confirmed` (all three `*_confirmed` flags true via `update_program`) → `info_session_scheduled` (active Calendly booking for the advisor's event type). `withdrawn` is settable via `update_program` as a manual recovery. Setting a confirmed flag back to `false` regresses `confirmed` → `awaiting_reply`.

**Thread–program linkage.** A thread links to a program when (a) `send_message`/`send_draft`/`send_reply` is called with `to` = `program.advisor.email`, or (b) `get_thread`/`list_threads` shows the advisor's mailbox in From/To and the subject contains the program name or "Spring 2027". Linked threads are recorded on `program.thread_ids`.

**Gmail threading contract (real API rules).** To join a message/draft to a thread: `threadId` must be supplied on the Message or Draft.Message; `References` and `In-Reply-To` must be set per RFC 2822; `Subject` must match (Gmail docs, users.messages). `internalDate` is epoch ms; `raw` is base64url RFC 2822; `snippet` is a short text extract. `format` on get: `minimal | full | raw | metadata`; `metadataHeaders` filters METADATA format (users.messages.get).

**Calendly booking contract (real API rules).** `POST /invitees` requires `start_time` that corresponds to a valid open slot from `event_type_available_times`, normalized to UTC with trailing Z (e.g., `2026-08-24T14:00:00Z`); `invitee.timezone` must be IANA; `location.kind` is required unless the event type specifies no location — virtual info sessions use `zoom_conference`; `event_guests` adds CCs; `questions_and_answers` carries `{question, answer, position}`. `event_type_available_times` requires both `start_time` and `end_time`, range ≤ 31 days. All timestamps are UTC ISO-8601 (Calendly API). Scheduled events expose `invitees_counter {active, limit, total}`; cancel returns `canceler_type`, `cancel_reason`, `canceled_at`.

**Temporal rules.** Environment "today" = **2026-08-20T12:00:00Z**. Spring 2027 deadlines to confirm (BU GRS spring 2027 page; NYU SPS spring 2027 rounds): BU economics/art-history/preservation Priority **2026-10-15**, Final **2026-11-15**; BU CS & AI (Online) Priority **2026-10-01**, Main **2026-11-15**, Final **2027-01-01**; NYU SPS Priority **2026-08-01** (decision 2026-10-15), Regular **2026-10-01** (decision 2026-11-15), Final **2026-11-15** (decision 2026-12-20). `days_until_final_deadline` is derived; priority ≤ main ≤ final must hold for any program. Info sessions may only be booked Mon–Fri 09:00–16:30 in the advisor's timezone (NYU SPS: "we gladly schedule appointments Monday through Friday between 9:00 a.m. and 4:30 p.m.") — seeded availability respects this; `create_event_invitee` rejects slots outside returned availability.

**Cross-entity rules.** `program.advisor_id` must exist; `program.info_session_event_uri` must reference an active ScheduledEvent whose `event_type` belongs to that advisor's EventTypes. Confirmation flags advance only after evidence appears in a linked thread (agent reads the advisor reply via `get_thread`, then records via `update_program`). Sending mail to an advisor mailbox auto-advances the linked program to `contacted`; inbound advisor mail while incomplete advances to `awaiting_reply`.

# 6. Reference Data

**Programs (shortlist seed — real Spring 2027 entries; BU GRS apply page; NYU SPS Graduate Admissions page).** Term = spring_2027. Column order: Program | Institution/School | Delivery | Priority | Main | Final | GRE | Advisor email.

1. MS in Applied Economics & Data Science | Boston University / GRS | on_campus | 2026-10-15 | – | 2026-11-15 | Required | grsmams@bu.edu
2. MS in Economic Policy & Practice | Boston University / GRS | on_campus | 2026-10-15 | – | 2026-11-15 | Required | grsmams@bu.edu
3. MS in Quantitative Economics | Boston University / GRS | on_campus | 2026-10-15 | – | 2026-11-15 | Required | grsmams@bu.edu
4. MS in Computer Science & Artificial Intelligence (Online) | Boston University / GRS | online | 2026-10-01 | 2026-11-15 | 2027-01-01 | Not required | grsmams@bu.edu
5. MA in History of Art & Architecture | Boston University / GRS | on_campus | 2026-10-15 | – | 2026-11-15 | No | grsmams@bu.edu
6. MA in Preservation Studies | Boston University / GRS | on_campus | 2026-10-15 | – | 2026-11-15 | No | grsmams@bu.edu
7. MS in Integrated Marketing | NYU SPS | on_campus/online | 2026-08-01 | 2026-10-01 | 2026-11-15 | Not required | sps.admissions@nyu.edu
8. MS in Management & Analytics | NYU SPS | online/onsite | 2026-08-01 | 2026-10-01 | 2026-11-15 | Not required | sps.admissions@nyu.edu
9. MS in Project Management | NYU SPS | online/onsite | 2026-08-01 | 2026-10-01 | 2026-11-15 | Not required | sps.admissions@nyu.edu
10. MS in Human Capital Analytics & Technology | NYU SPS | online/onsite | 2026-08-01 | 2026-10-01 | 2026-11-15 | Not required | sps.admissions@nyu.edu
11. MS in Financial Planning | NYU SPS | on_campus | 2026-08-01 | 2026-10-01 | 2026-11-15 | Not required | sps.admissions@nyu.edu
12. MS in Real Estate | NYU SPS | on_campus | 2026-08-01 | 2026-10-01 | 2026-11-15 | Not required | sps.admissions@nyu.edu
13. MS in Publishing | NYU SPS | online | 2026-08-01 | 2026-10-01 | 2026-11-15 | Not required | sps.admissions@nyu.edu
14. MS in Public Relations & Corporate Communication | NYU SPS | online/onsite | 2026-08-01 | 2026-10-01 | 2026-11-15 | Not required | sps.admissions@nyu.edu

NYU SPS decision releases: Priority → 2026-10-15; Regular → 2026-11-15; Final → 2026-12-20 (NYU SPS page).

**Advisors (~10; verified mailboxes marked ✔, others representative composites built from documented titles/patterns).** | Name | Title | Email | Institution | Phone | Scheduling URL |

1. GRS MA & MS Admissions Office ✔ | Graduate Admissions Office | grsmams@bu.edu | Boston University | 617-353-2696 | https://calendly.com/bu-grs-admissions
2. NYU SPS Office of Admissions ✔ | Office of Admissions | sps.admissions@nyu.edu | NYU SPS | 212-998-7100 | https://calendly.com/nyusps-admissions
3. NYU SPS Admissions Documents ✔ | Document Processing | spsdocuments@nyu.edu | NYU SPS | – | –
4. NYU SPS Fee Waiver Desk ✔ | Admissions Support | sps.feewaiver@nyu.edu | NYU SPS | – | –
5. University of Arizona Graduate College ✔ | Graduate Admissions & Degree Services | gradadmissions@grad.arizona.edu | U. Arizona | – | –
6. Jordan Avery (representative) | Graduate Admissions Advisor | gradadvisor.cs@example-u.edu | Example University | – | https://calendly.com/jordan-avery/info-session
7. Priya Raman (representative) | Senior Admissions Counselor | sps.raman@example-u.edu | Example University | – | https://calendly.com/priya-raman
8. Marcus Lee (representative) | Program Coordinator, MS CS & AI | cs-online@example-u.edu | Example University | – | https://calendly.com/marcus-lee
9. Sofia Alvarez (representative) | International Admissions Specialist | intl.grad@example-u.edu | Example University | – | https://calendly.com/sofia-alvarez
10. David Chen (representative) | Director of Graduate Admissions | graddean@example-u.edu | Example University | – | https://calendly.com/david-chen

**Event types (info sessions, Calendly `EventType` seed; `kind=solo`, `booking_method=instant`, location kind `zoom_conference`).** | uri suffix | name | duration | scheduling_url |

1. ET-ADM-30 | Graduate Admissions Info Session – 30 min | 30 | https://calendly.com/bu-grs-admissions/info-30
2. ET-ADM-15 | Ask an Admissions Advisor – 15 min | 15 | https://calendly.com/nyusps-admissions/ask-15
3. ET-ADM-45 | Program Q&A – 45 min | 45 | https://calendly.com/bu-grs-admissions/qa-45
4. ET-ADM-30R | Application Requirements Consult – 30 min | 30 | https://calendly.com/nyusps-admissions/req-30
5. ET-INT-30 | International Applicant Q&A – 30 min | 30 | https://calendly.com/nyusps-admissions/intl-30
6. ET-CSAI-45 | MS CS & AI (Online) Program Deep Dive – 45 min | 45 | https://calendly.com/marcus-lee/csai-45
7. ET-ECON-30 | Economics MS Program Overview – 30 min | 30 | https://calendly.com/bu-grs-admissions/econ-30
8. ET-AID-30 | Financial Aid & Scholarships Info Session – 30 min | 30 | https://calendly.com/nyusps-admissions/aid-30
9. ET-PORT-20 | Portfolio Review Consult – 20 min | 20 | https://calendly.com/nyusps-admissions/portfolio-20
10. ET-GA-15 | Guaranteed Admission Eligibility Chat – 15 min | 15 | https://calendly.com/nyusps-admissions/ga-15

**Labels.** system: INBOX, SENT, DRAFT, UNREAD, IMPORTANT, SPAM, TRASH, STARRED. user: Admissions, Spring 2027, Info Sessions, Follow-up.

**Transcript/credential evaluation agencies (approved list, NYU SPS).** Educational Credential Evaluators (ECE); Educational Perspectives, nfp; Foreign Academic Credential Service (FACS); Transcript Research; The Evaluation Company (TEC); World Education Services (WES).

**English proficiency minimums (NYU SPS, "all other programs" unless noted).** TOEFL iBT (original) 100 (Business/Schack: 110); IELTS 7 (Business/Schack: 8); Duolingo 125; PTE Academic 70; Cambridge English C1 Academic or C2 Proficiency.

**Prerequisites seed (programs where unpublished start "To be confirmed with advisor" — the outreach core).** BU Economics MSs: "Calculus I–II; intermediate microeconomics; statistics/econometrics (confirm with advisor)". BU CS & AI Online: "Bachelor's degree; programming proficiency; data structures & algorithms; discrete math (confirm with advisor)". NYU SPS programs: "Bachelor's degree from accredited institution (NYU SPS FAQ); degree-specific items e.g., writing portfolio for MS in Professional Writing; confirm with advisor". Transcript rules seed (NYU SPS): "Unofficial transcripts accepted for review; official final transcripts must be sent directly by the institution (electronically via Parchment/E-Scripts/National Student Clearinghouse or registrar email); international applicants who completed >half of a program abroad need a course-by-course evaluation from an approved agency, submitted directly by the agency."

# 7. Response Examples

**Gmail `Message` — verbatim JSON representation (Gmail API docs, users.messages):**
```json
{
  "id": string,
  "threadId": string,
  "labelIds": [string],
  "snippet": string,
  "historyId": string,
  "internalDate": string,
  "payload": { "partId": string, "mimeType": string, "filename": string,
               "headers": [{ "name": string, "value": string }],
               "body": { "attachmentId": string, "size": integer, "data": string },
               "parts": [ MessagePart ] },
  "sizeEstimate": integer,
  "raw": string
}
```

**Gmail `Thread` — verbatim JSON representation (Gmail API docs, users.threads):**
```json
{ "id": string, "snippet": string, "historyId": string, "messages": [ Message ] }
```

**Gmail `Draft` — verbatim JSON representation (Gmail API docs, users.drafts):**
```json
{ "id": string, "message": Message }
```

**Populated `send_message` response (schema-conformant example; advisor reply shape):**
```json
{
  "id": "18f7d2a1b3c4e5f6",
  "threadId": "18f7d2a1b3c4e5f6",
  "labelIds": ["INBOX", "UNREAD", "Admissions"],
  "snippet": "Dear applicant, Thank you for your interest in the MS in Applied Economics and Data Science. For Spring 2027, the final deadline is November 15, 2026...",
  "historyId": "9876543210",
  "internalDate": "1752890400000",
  "payload": {
    "partId": "",
    "mimeType": "multipart/alternative",
    "filename": "",
    "headers": [
      { "name": "From", "value": "GRS MA & MS Admissions <grsmams@bu.edu>" },
      { "name": "To", "value": "applicant@example.com" },
      { "name": "Subject", "value": "Re: Spring 2027 application questions - MS in Applied Economics & Data Science" },
      { "name": "Date", "value": "Fri, 17 Jul 2026 10:00:00 -0400" },
      { "name": "In-Reply-To", "value": "<MSG123.abcdef@example.com>" },
      { "name": "References", "value": "<MSG123.abcdef@example.com>" }
    ],
    "body": { "size": 0 },
    "parts": [
      { "partId": "0", "mimeType": "text/plain", "filename": "", "headers": [],
        "body": { "size": 512, "data": "RGVhciBhcHBsaWNhbnQsIHRoYW5rIHlvdSBmb3IgeW91ciBpbnRlcmVzdC4uLg==" } },
      { "partId": "1", "mimeType": "text/html", "filename": "", "headers": [],
        "body": { "size": 2048, "data": "PGRpdiBkaXI9Imx0ciI+VGhhbmsgeW91IGZvciB5b3VyIGludGVyZXN0PC9kaXY+" } }
    ]
  },
  "sizeEstimate": 4500,
  "raw": "R0lNQVMtdjE..."
}
```

**Calendly `POST /invitees` — verbatim minimum request body (Calendly "Schedule Events with AI Agents" guide):**
```json
{
  "event_type": "https://api.calendly.com/event_types/AAAAAAAAAAAAAA",
  "start_time": "2019-08-07T06:05:04.321123Z",
  "invitee": {
    "name": "John Smith",
    "first_name": "John",
    "last_name": "Smith",
    "email": "test@example.com",
    "timezone": "America/New_York"
  },
  "location": { "kind": "zoom_conference" }
}
```
Response highlights (per the same guide): `event` (scheduled event URI), `status`, `timezone`, `cancel_url`, `reschedule_url`, `questions_and_answers`, `text_reminder_number`, lifecycle `created_at`/`updated_at`, reschedule metadata (`rescheduled`, `old_invitee`, `new_invitee`).

**Calendly `GET /scheduled_events` — verbatim example response (Calendly API docs via developer guide):**
```json
{
  "resource": {
    "uri": "https://api.calendly.com/scheduled_events/ABC123",
    "status": "active",
    "tracking": { "utm_campaign": "spring_sale", "utm_source": "email", "utm_medium": "newsletter" },
    "created_at": "2026-03-24T10:00:00Z",
    "end_time": "2026-03-25T11:00:00Z",
    "event_type": "https://api.calendly.com/event_types/ETC123",
    "invitees_counter": { "active": 1, "limit": 1, "total": 1 },
    "location": { "type": "zoom", "join_url": "https://zoom.us/j/123456789" },
    "start_time": "2026-03-25T10:30:00Z",
    "updated_at": "2026-03-24T10:00:00Z"
  }
}
```

**Calendly `GET /scheduled_events/{EVENT_ID}/invitees` — verbatim example response:**
```json
{
  "resource": [
    {
      "cancel_url": "https://calendly.com/cancellations/ABC123",
      "created_at": "2026-03-24T10:00:00Z",
      "email": "jane@example.com",
      "event": "https://api.calendly.com/scheduled_events/ABC123",
      "name": "Jane Smith",
      "new_invitee": null,
      "old_invitee": null,
      "reschedule_url": "https://calendly.com/reschedulings/ABC123",
      "status": "active",
      "text_reminder_number": "+15551234567",
      "timezone": "America/New_York",
      "tracking": { "utm_campaign": null, "utm_source": null },
      "updated_at": "2026-03-24T10:00:00Z",
      "uri": "https://api.calendly.com/scheduled_event_invitees/INV123",
      "canceled": null
    }
  ]
}
```

**Calendly `GET /event_types` — verbatim example response (single collection item):**
```json
{
  "uri": "https://api.calendly.com/event_types/ETC123",
  "active": true,
  "booking_method": "instant",
  "color": "#0066FF",
  "created_at": "2024-01-15T10:00:00Z",
  "description_html": "<p>30-minute consultation</p>",
  "duration": 30,
  "internal_note": "Use Zoom link",
  "kind": "solo",
  "name": "30 Min Consultation",
  "pooling_type": null,
  "profile": { "name": "John Doe", "type": "User", "owner": "https://api.calendly.com/users/ABC123" },
  "scheduling_url": "https://calendly.com/johndoe/30min",
  "slug": "30min",
  "type": "StandardEventType"
}
```

**Calendly error example (422, verbatim pattern):**
```json
{ "title": "Validation Error", "message": "Invalid parameter: url must be a valid HTTPS URL" }
```

**`get_event_type_available_times` response shape (Calendly API v2 `event_type_available_times`):**
```json
{ "collection": [
    { "status": "available", "start_time": "2026-08-24T14:00:00Z",
      "invitee_start_time": "2026-08-24T10:00:00-04:00",
      "invitee_scheduled": null, "location": { "kind": "zoom_conference" } }
  ],
  "pagination": { "count": 5, "next_page": null } }
```

**`get_outreach_summary` row (environment-native projection):**
```json
{
  "program_id": "prg_04",
  "program": "MS in Computer Science & Artificial Intelligence (Online)",
  "institution": "Boston University",
  "status": "awaiting_reply",
  "confirmations": { "deadline": false, "prerequisites": false, "transcripts": false },
  "days_until_final_deadline": 134,
  "advisor_email": "grsmams@bu.edu",
  "last_thread_snippet": "Our Online MS CS & AI program for Spring 2027 has a priority deadline of October 1, 2026...",
  "info_session": { "scheduled": false, "event_uri": null, "start_time": null }
}
```