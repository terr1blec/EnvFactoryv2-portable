# 1. Direction

**Employer Conversations Workspace — Close CRM API.** This is the first environment; it fills the "personal CRM / outreach tracking" gap with a call-centric workspace for logging conversations with employers about **scheduling flexibility** and **tuition assistance**, including call logs, notes, and follow-up reminders. It faithfully reproduces the real-world **Close CRM REST API** (developer.close.com), scoped to the employer-conversation use case.

# 2. Overview

Close CRM is "an inside-sales CRM with calling, email, SMS, and WhatsApp built in" whose API "exposes leads, contacts, opportunities, tasks, activities (calls, emails, SMS, meetings, notes), pipelines, custom objects, sequences, smart views, scheduling, phone numbers, reporting, and webhooks" (source: api-evangelist Close profile, apis.yml). The core data model is: a **Lead** represents a company/organization (here: an *employer*); it *contains* **Contacts** (the people at the employer — HR reps, store managers, schedulers), **Activities** (**Calls**, **Notes**, **Tasks**), and **Opportunities** — these child objects "must be children of a Lead" (source: Close Leads API doc). **Custom fields** store arbitrary data on Leads/Contacts (here: the status of the *scheduling flexibility* request and the *tuition assistance* request). **Tasks** are follow-up reminders assigned to a user with a due date; incomplete tasks surface in the user's inbox, complete tasks go to the archive (source: Close Tasks API doc). The workspace is therefore: employers = Leads, people you talk to = Contacts, phone conversations = Call activities, meeting/conversation details = Note activities, follow-ups = Tasks, and the two tracked topics (schedule flexibility, tuition assistance) = Lead custom fields plus Lead status (conversation stage).

Base URL: `https://api.close.com/api/v1` (older docs also show `https://app.close.io/api/v1`; source: Close OpenAPI spec `servers.url`, philfreo getting-started gist). Auth: HTTP Basic with the API key as the **username** and an **empty password** (source: Close OpenAPI `securitySchemes`, getting-started guide: `curl "https://app.close.io/api/v1/me/" -u yourapikey:`).

# 3. Entities

## 3.1 Lead — *the employer*
Purpose: primary object; a company/organization you are negotiating with. Must contain all other objects. (Source: Close Leads API doc — "Leads are the most important object in Close. They represent a company or organization and can contain contacts, tasks, opportunities, and activities.")

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | read-only | e.g. `lead_abc123` |
| `name` | string\|null | | Employer name, e.g. "Starbucks" |
| `display_name` | string | read-only, computed | Human-readable name |
| `description` | string\|null | | Freeform context about the employer |
| `status_id` | string | required on create if `status` not sent; else org default (first) status | Lead status id (see LeadStatus) |
| `status_label` | string | read-only | Human label of current status |
| `contacts` | array\<Contact\> | read-only | Nested contacts (can be sent nested on create) |
| `contact_ids` | array\<string\> | read-only | |
| `contacts_summary` | string | read-only | |
| `addresses` | array\<LeadAddress\> | | `{address_1, address_2, city, state, zipcode, country, label, tz_ids}` |
| `primary_address_summary` | string\|null | read-only | |
| `primary_email` | ContactEmail\|null | read-only | |
| `primary_phone` | ContactPhone\|null | read-only | |
| `tasks` | array | read-only | |
| `opportunities` | array\<Opportunity\> | read-only | |
| `recent_calls` | array | read-only | |
| `html_url` | string | read-only | `https://app.close.com/lead/{id}/` |
| `url` | string\|null | | Employer website |
| `organization_id` | string | read-only | |
| `created_by` / `created_by_name` | string\|null | read-only | User id / name |
| `date_created` / `date_updated` | datetime | read-only | ISO-8601 with offset |
| `updated_by` / `updated_by_name` | string\|null | read-only | |
| `source` | string\|null | | Where the lead came from |
| `custom.<FIELD_ID>` | any | write via `custom.cf_...` key | Custom field values, returned flattened as `custom.FIELD_ID` (source: Close Leads API doc + OpenAPI create description) |

## 3.2 Contact — *person at the employer*
Purpose: an individual you speak with (HR manager, scheduler, store manager). "Each contact belongs to exactly one Lead and can contain multiple phone numbers, email addresses and URLs" (source: Close Contacts API doc).

| Field | Type | Constraints | Description |
|---|---|---|---|
| `id` | string | read-only | e.g. `cont_456` |
| `name` | string\|null | | "Dana Reyes" |
| `display_name` | string | read-only, computed | |
| `title` | string\|null | | "Store Manager", "HR Coordinator" |
| `lead_id` | string | required on create (else a new lead named after the contact is created) | Parent employer |
| `organization_id` | string | read-only | |
| `phones` | array\<ContactPhone\> | | `{phone (E.164), phone_formatted, type, country, outbound_sms_blocked, tz_ids}` |
| `emails` | array\<ContactEmail\> | | `{email, type, is_unsubscribed}` |
| `urls` | array\<ContactUrl\> | | `{url, type}` |
| `timezone` / `timezone_source` | string\|null | | e.g. `America/Los_Angeles` |
| `recent_calls` | array\<ContactRecentCall\> | read-only | `{id, status, duration, finish_timestamp, dialer_id}` |
| `subscriptions` | array | read-only | Sequence subscriptions |
| `created_by` / `updated_by` | string\|null | read-only | |
| `date_created` / `date_updated` | datetime | read-only | |
| `custom.<FIELD_ID>` | any | | Contact custom fields |

## 3.3 CallActivity — *call log*
Purpose: record a phone conversation with an employer. Logged via the "log an external Call activity" endpoint ("Use this endpoint to log calls made outside of the Close built-in VoIP system") (source: Close Calls OpenAPI `POST /activity/call/`).

| Field | Type | Constraints | Description |
|---|---|---|---|
| `id` | string | read-only | e.g. `call_987` |
| `_type` | string | read-only, `"Call"` | |
| `activity_at` | datetime\|null | | When the call happened |
| `lead_id` | string | required | Parent employer |
| `contact_id` | string\|null | must belong to `lead_id` | Who you spoke to |
| `organization_id` | string | read-only | |
| `user_id` / `user_name` / `users` | string / string / array | | The user who made/received the call |
| `direction` | string | `inbound` \| `outbound` | |
| `disposition` | string | enum: `answered`, `no-answer`, `vm-answer`, `vm-left`, `busy`, `blocked`, `error`, `abandoned` (source: Close Calls API doc) | Outcome of connecting |
| `status` | string | enum: `created`, `in-progress`, `completed`, `cancel`, `no-answer`, `busy`, `failed`, `timeout`; **default `completed`** on create (source: Calls OpenAPI) | |
| `duration` | integer\|null | seconds | |
| `phone` | string\|null | E.164 format | Number dialed/answered |
| `note` / `note_html` | string\|null | setting one overwrites the other; `note_html` takes precedence (source: Close Calls API doc) | Call summary |
| `outcome_id` | string\|null | | Custom call outcome (see CallOutcome) |
| `cost` | decimal | read-only; US cents | |
| `call_method` | string | `regular` \| `power` \| `predictive` (source: Close Calls API doc) | |
| `source` | string | `Close.io` \| `External` (read-only for logged calls = `External`) | |
| `recording_url` / `voicemail_url` | string\|null | `recording_url` must be `https://` (source: Calls OpenAPI) | |
| `sequence_id` / `sequence_name` / `sequence_subscription_id` | string\|null | read-only | |
| `created_by` / `created_by_name` / `updated_by` / `updated_by_name` | string\|null | read-only | |
| `date_created` / `date_updated` | datetime | read-only | |
| `recording_transcript` / `voicemail_transcript` | object | only when requested via `_fields` | `{utterances:[{speaker_label, speaker_side, start, end, text}], summary_text, summary_html}` (source: Close Calls API doc) |

## 3.4 NoteActivity — *conversation note*
Purpose: "a freeform text activity on a Lead" (source: Close Notes API doc). Same `note_html`/`note` semantics as calls.

| Field | Type | Constraints | Description |
|---|---|---|---|
| `id` | string | read-only | e.g. `note_321` |
| `_type` | string | read-only, `"Note"` | |
| `activity_at` | datetime\|null | | |
| `lead_id` | string | required | Parent employer |
| `contact_id` | string\|null | | |
| `organization_id` | string | read-only | |
| `user_id` | string\|null | | Author |
| `note` / `note_html` | string | one overwrites the other; `note_html` preferred | Plaintext / rich HTML (subset of HTML) |
| `created_by` / `updated_by` | string\|null | read-only | |
| `date_created` / `date_updated` | datetime | read-only | |

## 3.5 Task — *follow-up reminder*
Purpose: "action items with a given date that are assigned to a sales rep. Incomplete tasks (`is_complete` is false) show in the sales rep's inbox, whereas complete tasks are shown in the archive" (source: Close Tasks API doc).

| Field | Type | Constraints | Description |
|---|---|---|---|
| `id` | string | read-only | e.g. `task_555` |
| `_type` | string | only `lead` and `outgoing_call` can be **created** (source: Tasks OpenAPI); all types: `lead`, `incoming_email`, `email_followup`, `missed_call`, `answered_detached_call`, `voicemail`, `opportunity_due`, `incoming_sms`, `outgoing_call` (source: Close Tasks API doc) | Task kind |
| `lead_id` | string | required for `lead` tasks | Employer |
| `contact_id` | string\|null | | Person to follow up with |
| `organization_id` | string | read-only | |
| `assigned_to` / `assigned_to_name` | string / string | | User id / name |
| `created_by` / `updated_by` | string\|null | read-only | |
| `date` | string | date-only `2015-01-05` or date-time `2015-01-10T05:00:00+00:00` | When actionable / appears in inbox |
| `due_date` | string\|null | **deprecated, do not use** (source: Close Tasks API doc) | |
| `is_complete` | boolean | default `false` | Complete tasks → archive |
| `is_dateless` | boolean | | Task with no date |
| `text` | string | updatable only for `lead` type (source: Tasks OpenAPI) | Reminder text |
| `priority` | string | `high` \| `medium` (source: Tasks OpenAPI `TaskPriority`) | |
| `object_type` / `object_id` | string\|null | null for `lead` tasks (source: Tasks doc) | |
| `resolution` | string\|null | `abandoned` \| `skipped` (source: Tasks OpenAPI) | |
| type-specific extras | varied | for `missed_call`/`voicemail`/etc.: `phone`, `local_phone`, `voicemail_duration`, `voicemail_url`, `remote_phone`, `attachments`, `emails`, `subject`, `body_preview` (source: Tasks doc) | |
| `date_created` / `date_updated` | datetime | read-only | |

## 3.6 CustomField — *lead custom field*
Purpose: "let you store arbitrary data on Leads, Contacts, Opportunities, and Custom Activities" (source: Close Custom Fields doc). Here: the tracking fields for the two topics.

| Field | Type | Constraints | Description |
|---|---|---|---|
| `id` | string | read-only, `cf_...` | Used as `custom.<id>` key on Lead |
| `name` | string | | "Scheduling Flexibility Status" |
| `description` | string\|null | | |
| `type` | string | `text`, `textarea`, `date`, `datetime`, `number`, `single_choice`, `multiple_choice`, `yes_no` | Choice types accept a `choices` array (source: Leads OpenAPI "Custom Choice Field", `accepts_multiple_values`) |
| `accepts_multiple_values` | boolean | default `false` | For choice fields: `true` → array value; write replaces whole list, `.add`/`.remove` mutate (source: Leads/Contacts OpenAPI) |
| `choices` | array\<string\> | required for choice types | e.g. `["not_requested","requested","in_review","approved","denied"]` |
| `is_required` | boolean | default `false` | |
| `organization_id` | string | read-only | |
| `created_by` | string | read-only | |
| `date_created` / `date_updated` | datetime | read-only | |

## 3.7 LeadStatus — *conversation stage*
Purpose: stage of the employer relationship; referenced by `Lead.status_id` / rendered as `status_label`. "Post either `status` or `status_id` (but not both). If neither is provided, the organization's default (first) status will be used. Using `status_id` is recommended so that users can rename statuses in the UI without breaking your implementation." (source: Close Leads OpenAPI create description).

| Field | Type | Constraints | Description |
|---|---|---|---|
| `id` | string | read-only, `stat_...` | |
| `label` | string | | "In Conversation" |
| `type` | string | `Potential` \| `Active` \| `Inactive` | Status family |
| `is_default` | boolean | | First status used when none given |
| `organization_id` | string | read-only | |

## 3.8 User / CallOutcome
- **User**: `id` (`user_...`), `email`, `first_name`, `last_name`, `is_admin`, `organization_id`, `date_created`, `date_updated`. Used for `assigned_to`, `user_id`, `created_by` (source: Tasks/Calls OpenAPI field references; Close `/user/` API referenced in apis.yml).
- **CallOutcome**: `id`, `label` (user-defined, e.g. "Discussed Schedule"), `organization_id`, `date_created`. "Calls that connected may be assigned a custom user-defined outcome that will be present in the `outcome_id` field" (source: Close Calls API doc; Close `/outcome/` API referenced in apis.yml).

# 4. Tools

All endpoints: base URL `https://api.close.com/api/v1`, HTTP Basic auth (API key as username, empty password), trailing slash required. List responses return `{"data": [...], "has_more": bool}`; pagination via `_limit` (default 100) and `_skip` (default 0); `_fields` limits returned fields (sources: Leads/Contacts/Calls OpenAPI; apitracker tip "include a forward slash at the end of every API call"). **26 tools total.**

### Discovery & setup
1. **`list_lead_statuses`** — `GET /status/lead/`. Use case: discover valid `status_id`s. Params: `_limit=100`, `_skip=0`. Returns `{data: [LeadStatus], has_more}`.
2. **`list_users`** — `GET /user/`. Use case: discover `user_id`/`assigned_to` values. Params: `_limit=100`. Returns `{data: [User], has_more}`.
3. **`list_call_outcomes`** — `GET /outcome/`. Use case: discover valid `outcome_id`s for call logging. Params: `_limit=100`. Returns `{data: [CallOutcome], has_more}`.
4. **`list_custom_fields`** — `GET /custom_fields/lead/`. Use case: discover `cf_...` IDs to read/write `custom.*`. Params: `_limit`, `_skip`, `_fields`. Returns `{data: [CustomField], has_more}`.
5. **`create_custom_field`** — `POST /custom_fields/lead/`. Use case: set up the two topic-tracking fields (schedule flexibility, tuition assistance) plus any workspace-specific fields. Params: `name`, `type`, `choices` (choice types), `accepts_multiple_values=false`, `is_required=false`, `description`. Returns the created `CustomField`.

### Leads (employers)
6. **`list_leads`** — `GET /lead/`. Use case: search employers and discover `lead_id`s using Close's search query syntax. Params: `query` (e.g. `status:"In Conversation"`, `custom.cf_x:"approved"`, `name:Starbucks`, `latest_call_direction:Inbound`, `sort:updated` — sources: philfreo guide, closeio-api README), `_limit=100`, `_skip=0`, `_fields`, `_order_by` (e.g. `-date_updated`). Returns `{data: [Lead], has_more}`.
7. **`create_lead`** — `POST /lead/`. Use case: add an employer; nested `contacts`, `addresses`, and `custom.*` accepted in one call. Params: `name`, `description`, `url`, `status_id`, `contacts`, `addresses`, `custom.<FIELD_ID>`, `source`. Returns the created `Lead` (with `status_label`).
8. **`get_lead`** — `GET /lead/{id}/`. Use case: verify full record (contacts, tasks, opportunities, custom fields). Params: `id`, `_fields`. Returns `Lead`.
9. **`update_lead`** — `PUT /lead/{id}/`. Use case: advance conversation stage (`status_id`) and update topic statuses (`custom.<FIELD_ID>`; unset with `null`; choice-list mutation via `custom.<FIELD_ID>.add` / `.remove`). Params: `id`, `name`, `description`, `url`, `status_id`, `custom.*`. Returns updated `Lead`.
10. **`delete_lead`** — `DELETE /lead/{id}/`. Use case: recovery/cleanup; cascades to contacts, activities, tasks. Params: `id`. Returns empty body.

### Contacts
11. **`list_contacts`** — `GET /contact/`. Use case: discover contact ids for an employer (filter `lead_id`). Params: `lead_id`, `_limit=100`, `_skip=0`, `_fields`. Returns `{data: [Contact], has_more}`.
12. **`create_contact`** — `POST /contact/`. Use case: add the HR/manager you talk to. Params: `lead_id`, `name`, `title`, `phones`, `emails`, `urls`, `timezone`. Returns `Contact`.
13. **`update_contact`** — `PUT /contact/{id}/`. Use case: keep contact info current (new phone, title change). Params: `id`, `name`, `title`, `phones`, `emails`, `urls`, `custom.*` (+ `.add`/`.remove`). Returns updated `Contact`.
14. **`delete_contact`** — `DELETE /contact/{id}/`. Use case: cleanup. Params: `id`. Returns empty body.

### Calls (call logs)
15. **`list_calls`** — `GET /activity/call/`. Use case: review call history for an employer/contact; verify logged calls. Params: `lead_id`, `contact_id`, `user_id`, `activity_at__gte`, `activity_at__lte`, `date_created__gte`, `_limit=100`, `_skip=0`. Returns `{data: [CallActivity], has_more}`.
16. **`log_call`** — `POST /activity/call/`. Use case: **log a phone conversation** about scheduling flexibility / tuition assistance. Params: `lead_id`, `contact_id`, `direction` (`outbound` default context / `inbound`), `status` (default `completed`), `duration`, `phone` (E.164), `note` or `note_html`, `outcome_id`, `activity_at`, `recording_url` (https), `voicemail_url`, `user_id`. Returns `CallActivity`.
17. **`update_call`** — `PUT /activity/call/{id}/`. Use case: correct a log / annotate outcome after the fact ("Most commonly used to update `note_html` or `outcome_id`" — Calls OpenAPI). Params: `id`, `note`/`note_html`, `outcome_id`, `duration`, `activity_at`, `contact_id`, `phone`. Returns updated `CallActivity`.
18. **`delete_call`** — `DELETE /activity/call/{id}/`. Use case: recovery. Params: `id`. Returns empty body.

### Notes
19. **`list_notes`** — `GET /activity/note/`. Use case: review conversation history for an employer. Params: `lead_id`, `contact_id`, `user_id`, `date_created__gte`, `_limit=100`, `_skip=0`. Returns `{data: [NoteActivity], has_more}`.
20. **`create_note`** — `POST /activity/note/`. Use case: capture details of a conversation/meeting (decisions, deadlines, names). Params: `lead_id`, `contact_id`, `note_html` (preferred) or `note`, `activity_at`, `user_id`. Returns `NoteActivity`.
21. **`update_note`** — `PUT /activity/note/{id}/`. Use case: correct/expand a note. Params: `id`, `note_html` or `note`. Returns updated `NoteActivity`.
22. **`delete_note`** — `DELETE /activity/note/{id}/`. Use case: recovery. Params: `id`. Returns empty body.

### Tasks (follow-up reminders)
23. **`list_tasks`** — `GET /task/`. Use case: see follow-up reminders for today (`view=inbox`), upcoming (`view=future`), or completed (`view=archive`); filter by employer. Params: `view` (`inbox`/`future`/`archive`), `lead_id`, `is_complete`, `_type`, `_order_by` (`date` or `-date`), `date__gte`, `date__lt`, `_limit=100`, `_skip=0`. Returns `{data: [Task], has_more}`.
24. **`create_task`** — `POST /task/`. Use case: schedule a follow-up reminder ("Email Dana the tuition form by Friday"). Params: `_type` (`lead` or `outgoing_call`), `lead_id`, `contact_id`, `text`, `date` (date-only or date-time), `assigned_to`, `is_complete=false`, `priority`. Returns created `Task`.
25. **`update_task`** — `PUT /task/{id}/`. Use case: complete a reminder (`is_complete=true`), reschedule (`date`), reassign (`assigned_to`); `text` editable for `lead` tasks only. Params: `id`, `text`, `date`, `assigned_to`, `is_complete`. Returns updated `Task`.
26. **`delete_task`** — `DELETE /task/{id}/`. Use case: remove stale reminders. Params: `id`. Returns empty body.

**Excluded as redundant/peripheral** (documented Close resources not needed by the core use cases): Opportunities & Pipelines (deal/value tracking — the two topics are tracked via custom fields instead), Sequences & Sequence Subscriptions (automated follow-up email/SMS campaigns), Email/SMS/WhatsApp/Meeting activities, Bulk actions, Smart Views, Lead merge, Exports & Reporting, Webhooks, Phone numbers & Dialers, Scheduling links, Custom objects & custom activity types, Blocked phone numbers, Playbooks, Groups/Roles, Connected accounts, Field enrichment, Comment threads, Send-as/email templates. Within selected resources, thin getters were folded into list endpoints (single-contact GET, custom-field update/delete, status/outcome/user CRUD are admin-level in Close and not required).

# 5. State & Rules

**Authentication & transport.** HTTP Basic: API key as username, empty password (source: OpenAPI `securitySchemes`; philfreo guide). Requests may include `x-tz-offset` (e.g. `-8`) which Close uses to interpret task dates and the inbox/future day boundary (source: Close Tasks doc). All list calls paginate with `_limit` (default 100) / `_skip` (default 0) and return `{data, has_more}` (source: Leads/Contacts/Calls OpenAPI). Endpoints require trailing slash.

**Ownership hierarchy.** "Contacts, tasks, opportunities, and activities … *must* be children of a Lead" (source: Close Leads doc). Consequences: `lead_id` is required on call/note/task creation; a contact's `lead_id` is set at creation and the contact belongs to exactly one lead (source: Contacts doc); deleting a lead removes its child contacts, activities, and tasks.

**Lead lifecycle.** Created with optional `status_id` (defaults to org's first status). Status is advanced via `update_lead` (`status_id` preferred over `status` label; send only one). Custom field values are read/written as `custom.<FIELD_ID>`; a `null` write unsets a field; for multi-value choice fields the write replaces the entire list, and `custom.<FIELD_ID>.add` / `.remove` mutate a single element (source: Leads OpenAPI create/update descriptions). Deletion is the recovery path (cascade).

**Call logging rules.** `status` defaults to `completed`; `direction` is `inbound`/`outbound`; `phone` must be E.164; `recording_url` must be `https://` (source: Calls OpenAPI). `note_html` and `note` are mutually overwriting — setting one clears/derives the other; when both are sent, `note_html` wins; `note_html` supports a subset of HTML and `note` stores the plaintext representation (source: Calls/Notes docs). Connected calls can carry `outcome_id`. Dispositions are one of `answered, no-answer, vm-answer, vm-left, busy, blocked, error, abandoned` (source: Calls doc).

**Note rules.** Same `note_html`/`note` precedence as calls (source: Notes doc). Notes are freeform; they are the conversation record.

**Task lifecycle & temporal rules.** Only `_type=lead` and `_type=outgoing_call` can be created (source: Tasks OpenAPI). `date` is date-only or date-time; `due_date` is deprecated. Incomplete tasks appear in the inbox; complete tasks appear in the archive; archived tasks of certain types are auto-deleted after a time (source: Tasks doc). Inbox = incomplete tasks with `date` up to end of today (in the user's time zone); future = from tomorrow; archive = complete (source: Tasks doc/OpenAPI `view`). When ordering by date, a date-only task at a given date sorts before a date-time task on the same date, timezone-aware (source: Tasks doc). Updates: `assigned_to`, `date`, `is_complete` on all tasks; `text` only for `lead` tasks; bulk-update (`PUT /task/` with GET filters) only touches `assigned_to`, `date`, `is_complete` (source: Tasks OpenAPI).

**Search query syntax** (for `list_leads.query`): space-separated `field:value` terms; quote values with spaces (`status:"In Conversation"`); special terms: `custom.<FIELD_ID>:value`, `latest_call_direction:Inbound`, `sort:updated`; combine with `_fields` and `_order_by` (sources: philfreo guide, closeio-api README).

**Reference-data immutability.** Statuses, users, outcomes, and custom-field definitions are treated as workspace configuration: they are seeded (see Reference Data) and only listed via the API in this environment; edits happen outside the tool surface (matching Close's settings-level management).

# 6. Reference Data

The environment ships the following lookup tables (seeded via the API's own create/list contracts).

**Lead statuses** (type enum: `Potential`/`Active`/`Inactive`; labels are workspace-configured, as Close allows arbitrary labels):

| id | label | type |
|---|---|---|
| stat_01 | New Lead | Potential |
| stat_02 | Contacted | Potential |
| stat_03 | Request in Review | Active |
| stat_04 | In Conversation | Active |
| stat_05 | Approved | Active |
| stat_06 | Declined | Inactive |
| stat_07 | Not Interested | Inactive |
| stat_08 | No Response | Inactive |
| stat_09 | On Hold | Inactive |
| stat_10 | Resolved | Inactive |

**Call dispositions** (verbatim enum from Close Calls doc): `answered`, `no-answer`, `vm-answer`, `vm-left`, `busy`, `blocked`, `error`, `abandoned`.

**Call statuses** (verbatim enum from Calls OpenAPI): `created`, `in-progress`, `completed`, `cancel`, `no-answer`, `busy`, `failed`, `timeout`.

**Call outcomes** (user-defined labels; seeded for this workspace): `outc_01` Spoke to HR, `outc_02` Left Voicemail, `outc_03` Discussed Schedule, `outc_04` Tuition Info Sent, `outc_05` Requested Paperwork, `outc_06` Will Call Back, `outc_07` No Answer, `outc_08` Not Interested, `outc_09` Appointment Set, `outc_10` Decision Made.

**Task types** (verbatim from Close Tasks doc): `lead`, `incoming_email`, `email_followup`, `missed_call`, `answered_detached_call`, `voicemail`, `opportunity_due`, `incoming_sms`, `outgoing_call`.

**Seeded lead custom fields** (the two core topics + supporting fields):

| cf id | name | type | choices / notes |
|---|---|---|---|
| cf_sched_flex | Scheduling Flexibility Status | single_choice | `not_requested`, `requested`, `in_review`, `approved`, `denied` |
| cf_tuition | Tuition Assistance Status | single_choice | `not_requested`, `requested`, `in_review`, `approved`, `denied` |
| cf_tuition_amount | Tuition Assistance Amount (USD) | number | |
| cf_desired_hours | Desired Hours / Week | number | |
| cf_avail_notes | Availability & Scheduling Notes | textarea | |

**Workspace users**: `user_me` Alex Morgan (you), `user_2` Jordan Lee (co-worker).

**Domain context — common employer tuition-assistance programs** (public knowledge; useful when logging conversations; figures are commonly published amounts and vary by role/tenure/location; the IRS §127 tax-free cap is $5,250/year): Starbucks College Achievement Plan (full ASU online tuition), Walmart Live Better U ($1/day, 100% tuition/books/ fees), Target Dream to Be (100% upfront tuition), Chipotle (100% tuition for first degrees in high-demand fields), Amazon Career Choice (100% upfront tuition/books), McDonald's Archways to Opportunity, Taco Bell Live Más, UPS Earn and Learn, FedEx (up to $5,250/yr), Home Depot (up to $5,000/yr), Publix (up to $3,200/yr), Costco (up to $2,500/yr), Lowe's (up to $2,500/yr).

# 7. Response Examples

Verbatim output contracts (composed strictly from the Close OpenAPI schemas and official docs; IDs use Close's real prefixes `lead_`, `cont_`, `call_`, `note_`, `task_`, `stat_`, `cf_`, `user_`, `org_`).

**POST /lead/ → 200 Lead** (nested contact + custom fields; source: Lead schema from Leads OpenAPI):

```json
{
  "id": "lead_abc123",
  "name": "Starbucks",
  "display_name": "Starbucks",
  "description": null,
  "status_id": "stat_04",
  "status_label": "In Conversation",
  "contacts": [
    {
      "id": "cont_456",
      "name": "Dana Reyes",
      "display_name": "Dana Reyes",
      "title": "Store Manager",
      "lead_id": "lead_abc123",
      "organization_id": "org_1",
      "phones": [{"phone": "+14155550132", "phone_formatted": "(415) 555-0132", "type": "office", "country": "US", "outbound_sms_blocked": false, "tz_ids": []}],
      "emails": [{"email": "dana.reyes@starbucks.example.com", "type": "work", "is_unsubscribed": false}],
      "urls": [],
      "timezone": "America/Los_Angeles",
      "timezone_source": null,
      "recent_calls": [],
      "subscriptions": [],
      "date_created": "2026-01-14T18:22:10.123000+00:00",
      "date_updated": "2026-01-14T18:22:10.123000+00:00",
      "created_by": "user_me",
      "updated_by": null
    }
  ],
  "contact_ids": ["cont_456"],
  "contacts_summary": "Dana Reyes",
  "addresses": [{"address_1": "4100 S 4th St", "address_2": null, "city": "Leavenworth", "state": "WA", "zipcode": "98826", "country": "US", "label": "work", "tz_ids": ["America/Los_Angeles"]}],
  "primary_address_summary": "4100 S 4th St, Leavenworth, WA 98826",
  "primary_email": {"email": "dana.reyes@starbucks.example.com", "type": "work", "is_unsubscribed": false},
  "primary_phone": {"phone": "+14155550132", "phone_formatted": "(415) 555-0132", "type": "office", "country": "US", "outbound_sms_blocked": false, "tz_ids": []},
  "tasks": [],
  "opportunities": [],
  "recent_calls": [],
  "html_url": "https://app.close.com/lead/lead_abc123/",
  "url": "https://starbucks.example.com",
  "organization_id": "org_1",
  "created_by": "user_me",
  "created_by_name": "Alex Morgan",
  "date_created": "2026-01-14T18:22:10.123000+00:00",
  "date_updated": "2026-01-14T18:22:10.123000+00:00",
  "updated_by": null,
  "updated_by_name": null,
  "source": "manual",
  "custom.cf_sched_flex": "requested",
  "custom.cf_tuition": "in_review"
}
```

**GET /lead/?query=... → 200** (list envelope; source: `leads_list_Response_200`):

```json
{ "data": [ { "id": "lead_abc123", "name": "Starbucks", "display_name": "Starbucks", "status_id": "stat_04", "status_label": "In Conversation", "custom.cf_tuition": "in_review" } ], "has_more": false }
```

**POST /activity/call/ → 200 CallActivity** (request → response; source: `CreateCallActivity` + `CallActivity` schemas and Calls doc prose fields):

Request:
```json
{
  "lead_id": "lead_abc123",
  "contact_id": "cont_456",
  "direction": "outbound",
  "status": "completed",
  "duration": 624,
  "phone": "+14155550132",
  "note": "Spoke with Dana about reducing Friday closing shifts. She asked me to email the tuition assistance form by Friday.",
  "outcome_id": "outc_03",
  "activity_at": "2026-01-20T15:04:00+00:00"
}
```
Response:
```json
{
  "id": "call_987",
  "_type": "Call",
  "activity_at": "2026-01-20T15:04:00+00:00",
  "lead_id": "lead_abc123",
  "contact_id": "cont_456",
  "organization_id": "org_1",
  "user_id": "user_me",
  "user_name": "Alex Morgan",
  "users": ["user_me"],
  "direction": "outbound",
  "disposition": "answered",
  "status": "completed",
  "duration": 624,
  "phone": "+14155550132",
  "note": "Spoke with Dana about reducing Friday closing shifts. She asked me to email the tuition assistance form by Friday.",
  "note_html": "<p>Spoke with Dana about reducing Friday closing shifts. She asked me to email the tuition assistance form by Friday.</p>",
  "outcome_id": "outc_03",
  "cost": 0,
  "call_method": "regular",
  "source": "External",
  "sequence_id": null,
  "sequence_name": null,
  "sequence_subscription_id": null,
  "created_by": "user_me",
  "created_by_name": "Alex Morgan",
  "date_created": "2026-01-20T15:05:12.456000+00:00",
  "date_updated": "2026-01-20T15:05:12.456000+00:00",
  "updated_by": null,
  "updated_by_name": null
}
```

**POST /activity/note/ → 200 NoteActivity** (source: Notes doc + standard activity envelope):

Request: `{"lead_id": "lead_abc123", "contact_id": "cont_456", "note_html": "<p>Dana can approve schedule changes if I submit the request 2 weeks ahead. Tuition program runs through ASU; form due Friday.</p>"}`
Response:
```json
{
  "id": "note_321",
  "_type": "Note",
  "activity_at": "2026-01-20T15:06:00+00:00",
  "lead_id": "lead_abc123",
  "contact_id": "cont_456",
  "organization_id": "org_1",
  "user_id": "user_me",
  "note": "Dana can approve schedule changes if I submit the request 2 weeks ahead. Tuition program runs through ASU; form due Friday.",
  "note_html": "<p>Dana can approve schedule changes if I submit the request 2 weeks ahead. Tuition program runs through ASU; form due Friday.</p>",
  "created_by": "user_me",
  "updated_by": null,
  "date_created": "2026-01-20T15:06:10.789000+00:00",
  "date_updated": "2026-01-20T15:06:10.789000+00:00"
}
```

**POST /task/ → 200 Task** (source: Tasks doc + `UpdateNotification` schema):

Request:
```json
{
  "_type": "lead",
  "lead_id": "lead_abc123",
  "contact_id": "cont_456",
  "text": "Email Dana the tuition assistance form (benefit enrollment closes Friday)",
  "date": "2026-01-23",
  "assigned_to": "user_me",
  "is_complete": false
}
```
Response:
```json
{
  "id": "task_555",
  "_type": "lead",
  "lead_id": "lead_abc123",
  "contact_id": "cont_456",
  "organization_id": "org_1",
  "assigned_to": "user_me",
  "assigned_to_name": "Alex Morgan",
  "created_by": "user_me",
  "date": "2026-01-23",
  "due_date": null,
  "is_complete": false,
  "is_dateless": false,
  "text": "Email Dana the tuition assistance form (benefit enrollment closes Friday)",
  "priority": "medium",
  "object_type": null,
  "object_id": null,
  "resolution": null,
  "date_created": "2026-01-20T15:10:00.123000+00:00",
  "date_updated": "2026-01-20T15:10:00.123000+00:00",
  "updated_by": null
}
```

**GET /task/?view=inbox → 200** (list envelope): `{ "data": [ { "id": "task_555", "lead_id": "lead_abc123", "text": "Email Dana the tuition assistance form (benefit enrollment closes Friday)", "date": "2026-01-23", "is_complete": false, "assigned_to": "user_me" } ], "has_more": false }`

**POST /custom_fields/lead/ → 200 CustomField** (source: Custom Fields doc + `cf_` IDs from Leads OpenAPI):

```json
{
  "id": "cf_v6S011I6MqcbVvB2FA5Nk8dr5MkL8sWuCiG8cUleO9c",
  "name": "Tuition Assistance Status",
  "description": "Where the tuition assistance request stands with this employer",
  "type": "single_choice",
  "accepts_multiple_values": false,
  "choices": ["not_requested", "requested", "in_review", "approved", "denied"],
  "is_required": false,
  "organization_id": "org_1",
  "created_by": "user_me",
  "date_created": "2026-01-10T09:00:00+00:00",
  "date_updated": "2026-01-10T09:00:00+00:00"
}
```

**GET /status/lead/ → 200** (list envelope): `{ "data": [ {"id": "stat_01", "label": "New Lead", "type": "Potential", "is_default": true, "organization_id": "org_1"}, {"id": "stat_04", "label": "In Conversation", "type": "Active", "is_default": false, "organization_id": "org_1"} ], "has_more": false }`

**Error contract** (Close's standard error envelope; returned for 400/401/404): `{ "error": { "error": "validation_error", "message": "Invalid lead_id" } }`