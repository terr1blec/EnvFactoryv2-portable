# 1. Direction

A **HubSpot CRM-style communication workspace** (contacts + phone/email engagement logging + follow-up tasks + meetings) so Antonio can research and contact JSPOA's center coordinator Ms. Delgado about the volunteer building-maintenance coordinator opening — with call logs, email message tracking, and follow-up reminders for scheduling a walkthrough before Friday's deadline. This fills the gap of an *outbound outreach / engagement-tracking* environment (the canonical real-world API for exactly this workflow: log a call, track an email, set a reminder task, schedule a meeting — all attached to a contact record).

# 2. Overview

The environment faithfully reproduces the **HubSpot CRM API v3 object and engagement APIs** (`api.hubapi.com`). The core resource is the **Contact** record (Ms. Delgado). Around it hang five **engagement** objects that HubSpot itself calls "activities": **Calls** (call logs with status, duration, and outcome), **Emails** (outbound messages with send status tracking and reply detection), **Tasks** (follow-up reminders with due dates and reminder times), **Meetings** (the scheduled walkthrough), and **Notes** (free-form context). Contacts belong to **Companies** (JSPOA) and are owned by **Owners** (Antonio). Engagements are attached to records through **associations** (typed, directional links). All objects share the same CRUD/search surface: `POST /crm/v3/objects/{object}`, `GET/PATCH/DELETE /crm/v3/objects/{object}/{id}`, and `POST /crm/v3/objects/{object}/search`. Sources: [HubSpot Using Object APIs](https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis), [Calls guide](https://developers.hubspot.com/docs/api/crm/calls), [Emails guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/emails/guide), [Tasks guide](https://developers.hubspot.com/docs/api/crm/tasks), [Meetings guide](https://developers.hubspot.com/docs/api/crm/meetings), [Notes guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/notes/guide), [Contacts guide](https://developers.hubspot.com/docs/api/crm/contacts), [Search guide](https://developers.hubspot.com/docs/api/crm/search).

# 3. Entities

**Shared record shape.** Every CRM record (contact, company, call, email, task, meeting, note) returned by create/read/search has this exact envelope (source: [Using Object APIs](https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis), [Search guide](https://developers.hubspot.com/docs/api/crm/search)):

```json
{
  "id": "65059681027",
  "properties": { "property_name": "string value", ... },
  "createdAt": "2024-11-20T20:12:09.236Z",
  "updatedAt": "2024-11-20T20:12:10.610Z",
  "archived": false
}
```

All property values are strings. System properties: `createdate`/`hs_createdate`, `lastmodifieddate`/`hs_lastmodifieddate`, `hs_object_id` (always auto-populated). Timestamps accept ISO-8601 UTC strings or Unix milliseconds; `hs_task_reminders` accepts Unix milliseconds only (source: [Tasks guide](https://developers.hubspot.com/docs/api/crm/tasks)).

## 3.1 Owner (read-only)
The HubSpot user who owns records — **Antonio** in this environment. Source: [Owners guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/owners/guide).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | required | – | Owner ID; used as `hubspot_owner_id` on records/engagements |
| email | string | – | – | Owner email |
| type | string | `PERSON` | – | Owner type |
| firstName / lastName | string | – | – | Display name |
| userId / userIdIncludingInactive | int | – | – | User IDs (do **not** use `userId` for assignment) |
| createdAt / updatedAt | string (ISO) | – | – | Timestamps |
| archived | bool | – | false | Soft-deleted flag |
| teams | array[{id,name,primary}] | – | [] | Team membership |

## 3.2 Company
**JSPOA** (the org running the center). Source: [Companies guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/companies/guide).

| Property | Type | Constraints | Description |
|---|---|---|---|
| name | string | at least one of `name`/`domain` required | Organization name |
| domain | string | at least one of `name`/`domain` required; primary unique identifier | Website domain |
| phone | string | – | Main phone |
| website | string | – | Full URL |
| city / state / industry | string | – | Address/industry |
| description | string | – | Free text |
| lifecyclestage | string enum | see Reference Data | Forward-only transitions |
| hubspot_owner_id | string | – | Owning owner ID |

## 3.3 Contact
**Ms. Delgado**, JSPOA center coordinator. Source: [Contacts guide](https://developers.hubspot.com/docs/api/crm/contacts).

| Property | Type | Constraints | Description |
|---|---|---|---|
| email | string | recommended; **primary unique identifier** (dedup key) | Email address |
| firstname | string | at least one of `email`/`firstname`/`lastname` recommended | First name |
| lastname | string | at least one of `email`/`firstname`/`lastname` recommended | Last name |
| phone | string | – | Phone number |
| mobilephone | string | – | Mobile phone |
| jobtitle | string | – | Job title ("Center Coordinator") |
| company | string | – | Company name (denormalized) |
| website | string | – | Website |
| address / city / state / country / zip | string | – | Postal address |
| lifecyclestage | string enum | see Reference Data; forward-only | Lifecycle stage |
| hubspot_owner_id | string | – | Owning owner (Antonio) |

## 3.4 Call (engagement)
A logged phone call. Source: [Calls guide](https://developers.hubspot.com/docs/api/crm/calls).

| Property | Type | Constraints | Description |
|---|---|---|---|
| hs_timestamp | string | **required**; ISO-8601 or Unix ms | Call time; position on record timeline |
| hs_call_title | string | – | Call title |
| hs_call_body | string | – | Call notes/description |
| hs_call_direction | string enum | `INBOUND` \| `OUTBOUND` | Perspective of the HubSpot user (Antonio dials out → `OUTBOUND`) |
| hs_call_status | string enum | 10 values, see Reference Data | System status (e.g. `COMPLETED`, `NO_ANSWER`) |
| hs_call_disposition | string (GUID) | 6 default GUIDs, see Reference Data | Outcome label ("Left voicemail", "No answer", …) |
| hs_call_duration | string (int ms) | – | Duration in milliseconds |
| hs_call_from_number / hs_call_to_number | string | – | Caller / recipient phone numbers |
| hs_call_recording_url | string | HTTPS only | Recording URL (.mp3/.wav) |
| hs_call_source | string | must be `INTEGRATIONS_PLATFORM` if set | Source of the call |
| hs_call_has_voicemail | string bool | – | `true`/`false`/`null`; inbound voicemail flag |
| hubspot_owner_id | string | – | Call creator (Antonio) |

## 3.5 Email (engagement)
An email with send-status tracking and reply detection. Source: [Emails guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/emails/guide).

| Property | Type | Constraints | Description |
|---|---|---|---|
| hs_timestamp | string | **required** | Email time |
| hs_email_direction | string enum | **required**; `EMAIL` \| `INCOMING_EMAIL` \| `FORWARDED_EMAIL` | `EMAIL` = sent from CRM; `INCOMING_EMAIL` = a reply to a logged outgoing email |
| hs_email_status | string enum | `BOUNCED` \| `FAILED` \| `SCHEDULED` \| `SENDING` \| `SENT` | Send status — the message-tracking signal |
| hs_email_subject | string | – | Subject line |
| hs_email_text | string | – | Plain-text body |
| hs_email_html | string | – | HTML body (not searchable) |
| hs_email_headers | string (JSON-escaped) | – | Sets/derives the read-only header fields |
| hubspot_owner_id | string | – | Sender owner (Antonio) |
| hs_email_from_email / _from_firstname / _from_lastname | string | **read-only**, populated from `hs_email_headers` | Sender identity |
| hs_email_to_email / _to_firstname / _to_lastname | string | **read-only**, populated from `hs_email_headers` | Recipient identity (Ms. Delgado) |

## 3.6 Task (engagement) — follow-up reminders
A to-do with a due date and reminder. Source: [Tasks guide](https://developers.hubspot.com/docs/api/crm/tasks).

| Property | Type | Constraints | Description |
|---|---|---|---|
| hs_timestamp | string | **required**; ISO-8601 or Unix ms | **Due date** of the task |
| hs_task_subject | string | – | Task title |
| hs_task_body | string | – | Task notes |
| hs_task_status | string enum | `NOT_STARTED` \| `WAITING` \| `COMPLETED` (official table: `COMPLETED`/`NOT_STARTED`; official example also uses `WAITING`) | Status |
| hs_task_priority | string enum | `LOW` \| `MEDIUM` \| `HIGH` | Priority |
| hs_task_type | string enum | `EMAIL` \| `CALL` \| `TODO` | Task type |
| hs_task_reminders | string (Unix ms) | must precede `hs_timestamp` | When to fire the reminder |
| hubspot_owner_id | string | – | Assignee (Antonio) |

## 3.7 Meeting (engagement) — the walkthrough
A scheduled/logged meeting. Source: [Meetings guide](https://developers.hubspot.com/docs/api/crm/meetings).

| Property | Type | Constraints | Description |
|---|---|---|---|
| hs_timestamp | string | **required**; defaults to `hs_meeting_start_time` when missing | Meeting occurrence time |
| hs_meeting_title | string | – | Meeting title (e.g. "Maintenance walkthrough") |
| hs_meeting_body | string | – | Description |
| hs_meeting_start_time | string | should match `hs_timestamp` | Start time |
| hs_meeting_end_time | string | must be after start | End time |
| hs_meeting_location | string | – | Physical address, room, video link, or phone |
| hs_meeting_outcome | string enum | `SCHEDULED` \| `COMPLETED` \| `RESCHEDULED` \| `NO_SHOW` \| `CANCELED` | Outcome (docs labels: scheduled/completed/rescheduled/no show/canceled) |
| hs_meeting_external_url | string | – | Calendar link (Google/Outlook/Zoom) |
| hs_internal_meeting_notes | string | – | Internal-only notes |
| hubspot_owner_id | string | – | Meeting owner (Antonio) |

## 3.8 Note (engagement)
Free-text timeline entry. Source: [Notes guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/notes/guide).

| Property | Type | Constraints | Description |
|---|---|---|---|
| hs_timestamp | string | **required** | Note time |
| hs_note_body | string | ≤ 65,536 chars | Note text |
| hubspot_owner_id | string | – | Note author (Antonio) |

## 3.9 Association (relationship, not a record)
Directional typed link between two records. Source: [Associations guide](https://developers.hubspot.com/docs/api-reference/latest/crm/associations/associate-records/guide). Fields: `fromObjectType`/`fromObjectId`, `toObjectType`/`toObjectId`, `associationCategory` (`HUBSPOT_DEFINED`), `associationTypeId` (numeric). Engagements are associated to contacts at creation via the `associations` array in the POST body.

# 4. Tools

Base URL `https://api.hubapi.com`. All tools require the object's required properties (Section 5). Parameter names below are the tool surface; the JSON body preserves HubSpot's exact `properties`/`associations`/`filterGroups` shapes.

**Shared parameter blocks** (used by multiple tools):
- `properties` (object): map of property name → string value, exactly as HubSpot's `properties` object.
- `associations` (array, optional): `[{"to": {"id": "<recordId>"}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": <int>}]}]` — type IDs in Reference Data.
- Search block: `query` (string, optional, free-text over default searchable properties), `filter_groups` (array of `{filters:[{property_name, operator, value?, high_value?, values?}]}`), `properties` (array, optional, extra properties to return), `sorts` (array of `{property_name, direction: "ASCENDING"|"DESCENDING"}`), `limit` (int, default 10, max 200), `after` (string, paging token).
- Filter operators (source: [Search guide](https://developers.hubspot.com/docs/api/crm/search)): `LT, LTE, GT, GTE, EQ, NEQ, BETWEEN (value+highValue), IN (values[]), NOT_IN (values[]), HAS_PROPERTY, NOT_HAS_PROPERTY, CONTAINS_TOKEN (wildcards * allowed), NOT_CONTAINS_TOKEN`.

| # | Tool | HTTP mapping | Core use case |
|---|---|---|---|
| 1 | `owners_get` | `GET /crm/v3/owners` | Discover Antonio's owner id for `hubspot_owner_id` |
| 2 | `company_search` | `POST /crm/v3/objects/companies/search` | Find JSPOA company |
| 3 | `company_create` | `POST /crm/v3/objects/companies` | Create JSPOA if absent |
| 4 | `company_update` | `PATCH /crm/v3/objects/companies/{id}` | Correct company data |
| 5 | `contact_search` | `POST /crm/v3/objects/contacts/search` | **Discover Ms. Delgado** (by `email`, `lastname`, `jobtitle`, `company`) |
| 6 | `contact_create` | `POST /crm/v3/objects/contacts` | Create Ms. Delgado contact (+ company association) |
| 7 | `contact_get` | `GET /crm/v3/objects/contacts/{id}` (or `?idProperty=email`) | Verify contact details by id or email |
| 8 | `contact_update` | `PATCH /crm/v3/objects/contacts/{id}` | Fix phone/email/title |
| 9 | `call_create` | `POST /crm/v3/objects/calls` | **Log a phone call** to Ms. Delgado (+ contact association 194) |
| 10 | `call_update` | `PATCH /crm/v3/objects/calls/{id}` | Set status (`NO_ANSWER`→`COMPLETED`), duration, disposition |
| 11 | `call_search` | `POST /crm/v3/objects/calls/search` | **Call-log history** for the contact |
| 12 | `email_create` | `POST /crm/v3/objects/emails` | **Send/track email** to Ms. Delgado (+ contact association 198) |
| 13 | `email_update` | `PATCH /crm/v3/objects/emails/{id}` | Advance `hs_email_status` (SCHEDULED→SENT), log incoming reply |
| 14 | `email_search` | `POST /crm/v3/objects/emails/search` | **Message tracking**: find by subject/status/direction |
| 15 | `task_create` | `POST /crm/v3/objects/tasks` | **Follow-up reminder** due before Friday (+ contact association 204) |
| 16 | `task_update` | `PATCH /crm/v3/objects/tasks/{id}` | Complete task, adjust reminder/due date |
| 17 | `task_search` | `POST /crm/v3/objects/tasks/search` | List open follow-ups |
| 18 | `meeting_create` | `POST /crm/v3/objects/meetings` | **Schedule walkthrough** before Friday (+ contact association 200) |
| 19 | `meeting_update` | `PATCH /crm/v3/objects/meetings/{id}` | Reschedule start/end, set outcome |
| 20 | `meeting_search` | `POST /crm/v3/objects/meetings/search` | Verify walkthrough is on the calendar |
| 21 | `note_create` | `POST /crm/v3/objects/notes` | Log context ("left voicemail, she returns calls after 2pm") |
| 22 | `note_search` | `POST /crm/v3/objects/notes/search` | Read timeline context |
| 23 | `object_get` | `GET /crm/v3/objects/{object}/{id}?properties=&associations=` | Verify any single record by id (`object` ∈ contacts, companies, calls, emails, meetings, notes, tasks) |
| 24 | `object_delete` | `DELETE /crm/v3/objects/{object}/{id}` | Recovery path (soft delete; emails permanent) |
| 25 | `association_create` | `PUT /crm/v3/objects/{object}/{id}/associations/{toObject}/{toId}/{typeId}` | Attach an engagement to a record after creation |
| 26 | `association_remove` | `DELETE /crm/v3/objects/{object}/{id}/associations/{toObject}/{toId}/{typeId}` | Detach a wrongly-linked engagement |

**Tool behaviors, returns, and errors** (sources: [Using Object APIs](https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis), [Error handling](https://developers.hubspot.com/docs/api-reference/error-handling)):

- **owners_get**(`archived`=false, `limit`=100, `after`=null) → `{"results": [Owner...]}`. No errors beyond auth/rate-limit.
- **Search tools** (2,5,11,14,17,20,22) take the Search block → `{"total": int, "results": [Record...], "paging": {"next": {"after": "..."}}}`. Errors: 400 `VALIDATION_ERROR` (too many groups/filters, >3000-char query, limit>200), archived records never returned.
- **Create tools** (3,6,9,12,15,18,21) take `properties` + optional `associations` → 201-created Record (same envelope as GET). Errors: 400 `VALIDATION_ERROR` (missing required property, bad enum, invalid property name `PROPERTY_DOESNT_EXIST`), 409 `CONFLICT` (duplicate contact `email`).
- **Update tools** (4,8,10,13,16,19) take `record_id` + `properties` → updated Record. Unknown/read-only properties are silently ignored; empty string clears a value. Errors: 404 `OBJECT_NOT_FOUND`, 400 `VALIDATION_ERROR` (e.g., lifecyclestage moved backward).
- **object_get**(`object`, `record_id`, `properties`=null, `associations`=null) → Record. `object` accepts plural object names or object type IDs (`0-1`, `0-2`, `0-48`, `0-49`, `0-47`, `0-46`, `0-27`). Errors: 404 `OBJECT_NOT_FOUND`.
- **object_delete**(`object`, `record_id`) → `204 No Content`. Contacts/companies/calls/meetings/notes/tasks go to the recycling bin (`archived=true`, excluded from search); **emails are permanently deleted** (source: [Emails guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/emails/guide)).
- **association_create / association_remove**(`object`, `record_id`, `to_object`, `to_record_id`, `association_type_id`) → `200 OK` (empty body). Errors: 400/404 if a record or type is invalid.

**Excluded as redundant/peripheral** (per the "no mechanical CRUD matrix" rule): batch create/read/update/archive endpoints, batch upsert, the properties API, deals/tickets/quotes/products, postal mail & communications (SMS) engagements, `hs_pinned_engagement_id` pinning, v4 association labels, GET-list-all endpoints (search supersedes them), and `hs_attachment_ids` file handling.

# 5. State & Rules

**Required properties at creation** (source: [Using Object APIs — required-properties table](https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis)):

| Object | Required properties |
|---|---|
| Company | at least one of `domain` (recommended) or `name` |
| Contact | none required; at least one of `email`/`firstname`/`lastname` recommended |
| Call | `hs_timestamp` |
| Email | `hs_timestamp` + `hs_email_direction` |
| Meeting | `hs_timestamp` (defaults to `hs_meeting_start_time`) |
| Note | `hs_timestamp` |
| Task | `hs_timestamp` (the due date) |

**Lifecycle.** `POST` → active record (`archived:false`). `DELETE` → soft delete (`archived:true`; hidden from all search; restorable in real HubSpot for 90 days; emails permanent). Search reflects creates/updates immediately in this environment (real HubSpot may lag a few moments — source: [Search guide](https://developers.hubspot.com/docs/api/crm/search)).

**Enum validation.** Property values must match canonical internal values (Reference Data). Enumerations are stored uppercase where shown (e.g., `hs_meeting_outcome: "SCHEDULED"` per the [Meetings guide](https://developers.hubspot.com/docs/api/crm/meetings) example); `lifecyclestage` uses lowercase internal names (e.g., `marketingqualifiedlead`).

**Contact uniqueness.** `email` is the primary unique identifier for deduplication; creating a contact whose email already exists fails with `409 CONFLICT` (source: [Contacts guide](https://developers.hubspot.com/docs/api/crm/contacts) — "email address is the primary unique identifier to avoid duplicate contacts").

**lifecyclestage forward-only.** For contacts and companies, `lifecyclestage` may only move forward in stage order (`subscriber → lead → marketingqualifiedlead → salesqualifiedlead → opportunity → customer → evangelist` per [Contacts guide](https://developers.hubspot.com/docs/api/crm/contacts)); moving backward requires first clearing the value.

**Meeting temporal rule.** `hs_meeting_end_time` must be after `hs_meeting_start_time`; `hs_meeting_start_time` should match `hs_timestamp` (source: [Meetings guide](https://developers.hubspot.com/docs/api/crm/meetings)).

**Task reminder rule.** `hs_task_reminders` must be a Unix-ms timestamp earlier than the task's due date `hs_timestamp` (source: [Tasks guide](https://developers.hubspot.com/docs/api/crm/tasks) — "reminder for the due date of the task").

**Scenario deadline (environment rule, not a HubSpot rule).** The environment clock starts **Wednesday 2026-07-15T14:00:00Z**; the deadline is **Friday 2026-07-17T17:00:00Z** (seed note on the JSPOA company record states it). The environment rejects any walkthrough meeting whose `hs_meeting_end_time` is ≥ the deadline with `400 VALIDATION_ERROR` ("Meeting end time must be before the Friday deadline"). Follow-up task due dates are not rejected but are part of the scenario success criteria.

**Documented engagement lifecycles (scenario realism, not hard API transitions — HubSpot does not enforce them):**
- Call: `QUEUED → CONNECTING/RINGING → IN_PROGRESS → COMPLETED`; terminal outcomes `NO_ANSWER`, `BUSY`, `CANCELED`, `FAILED`, `CALLING_CRM_USER`; voicemail indicated by disposition GUID `Left voicemail` (and `hs_call_has_voicemail` for missed inbound calls).
- Email (message tracking): `SCHEDULED → SENDING → SENT`; terminal `FAILED`/`BOUNCED`. A reply from Ms. Delgado arrives as a **new** email engagement with `hs_email_direction: "INCOMING_EMAIL"` (source: [Emails guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/emails/guide)).
- Task: `NOT_STARTED → COMPLETED` (with `WAITING` accepted per the official example body).

**Search rules** (source: [Search guide](https://developers.hubspot.com/docs/api/crm/search)): archived records excluded; max 5 `filterGroups`, 6 filters per group, 18 total; `limit` ≤ 200, default 10; query ≤ 3,000 chars; 10,000-result cap; enumeration filter values are case-sensitive; string `IN`/`NOT_IN` values must be lowercase; `BETWEEN` uses `value` + `highValue`; cross-object search via pseudo-property `associations.{objectType}` with `EQ` on the record id (e.g., find all calls associated with contact id X); phone search ignores country code (`hs_searchable_calculated_*`).

**Association rules** (source: [Associations guide](https://developers.hubspot.com/docs/api-reference/latest/crm/associations/associate-records/guide)): associations are **directional** — the type ID depends on which object is "from". Creating an engagement with a contact association uses the engagement→contact ID (194 call, 198 email, 200 meeting, 202 note, 204 task). Contact→company uses 279 (unlabeled) or 1 (primary). Associating to a nonexistent record fails.

**Update rules** (source: [Using Object APIs](https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis)): PATCH merges only the supplied properties; read-only and nonexistent property values are ignored; empty string clears a value; invalid enum/property → 400.

# 6. Reference Data

**Seed data (environment ships pre-loaded):**
- **Owners** (source shape: [Owners guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/owners/guide)): Antonio (id `11349275740`, email `antonio.rivera@example.com`, type PERSON, archived false, teams []), plus a second owner Marisol Vega (id `64492917`) so the list is non-trivial.
- **Companies** (4): **JSPOA** (name "JSPOA", domain "jspoa.org", phone "(504) 555-0134", city "New Orleans", state "LA", industry "Nonprofit / Community Center", hubspot_owner_id Antonio); "Riverview Estates HOA", "Magnolia Gardens POA", "Bayou Maintenance Co." (realistic neighbor orgs).
- **Contacts** (8): **Ms. Delgado** (email `lucia.delgado@jspoa.org`, firstname "Lucia", lastname "Delgado", phone "(504) 555-0134", jobtitle "Center Coordinator", company "JSPOA", lifecyclestage `lead`, hubspot_owner_id Antonio, associated to JSPOA); 7 other coordinators/board members across the seeded companies (distinct emails/phones) so `contact_search` requires filtering.
- **Seed note** on the JSPOA record: `hs_note_body` = "Volunteer building-maintenance coordinator opening. Walkthrough must be scheduled before Friday 2026-07-17 17:00 UTC. Contact center coordinator Ms. Delgado to arrange." (`hs_timestamp` = seed time).

**Call dispositions — GUID labels** (verbatim from [Calls guide](https://developers.hubspot.com/docs/api/crm/calls)):

| Label | GUID |
|---|---|
| Busy | `9d9162e7-6cf3-4944-bf63-4dff82258764` |
| Connected | `f240bbac-87c9-4f6e-bf70-924b57d47db7` |
| Left live message | `a4c4c377-d246-4b32-a13b-75a56a4cd0ff` |
| Left voicemail | `b2cf5968-551e-4856-9783-52b3da59a7d0` |
| No answer | `73a0d17f-1163-4015-bdd5-ec830791da20` |
| Wrong number | `17b47fee-58de-441e-a44c-c6300d46f273` |

**Enums** (sources: [Calls](https://developers.hubspot.com/docs/api/crm/calls), [Emails](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/emails/guide), [Tasks](https://developers.hubspot.com/docs/api/crm/tasks), [Meetings](https://developers.hubspot.com/docs/api/crm/meetings), [Contacts](https://developers.hubspot.com/docs/api/crm/contacts) guides):
- `hs_call_status`: `BUSY`, `CALLING_CRM_USER`, `CANCELED`, `COMPLETED`, `CONNECTING`, `FAILED`, `IN_PROGRESS`, `NO_ANSWER`, `QUEUED`, `RINGING`
- `hs_call_direction`: `INBOUND`, `OUTBOUND`
- `hs_email_direction`: `EMAIL`, `INCOMING_EMAIL`, `FORWARDED_EMAIL`
- `hs_email_status`: `BOUNCED`, `FAILED`, `SCHEDULED`, `SENDING`, `SENT`
- `hs_task_status`: `NOT_STARTED`, `WAITING`, `COMPLETED`
- `hs_task_priority`: `LOW`, `MEDIUM`, `HIGH`
- `hs_task_type`: `EMAIL`, `CALL`, `TODO`
- `hs_meeting_outcome`: `SCHEDULED`, `COMPLETED`, `RESCHEDULED`, `NO_SHOW`, `CANCELED`
- `lifecyclestage`: `subscriber`, `lead`, `marketingqualifiedlead`, `salesqualifiedlead`, `opportunity`, `customer`, `evangelist`

**Association type IDs used (HUBSPOT_DEFINED)** (verbatim from [Associations guide — type ID tables](https://developers.hubspot.com/docs/api-reference/latest/crm/associations/associate-records/guide)): Call→Contact `194`, Email→Contact `198`, Meeting→Contact `200`, Note→Contact `202`, Task→Contact `204`; reverse Contact→Call `193`, Contact→Email `197`, Contact→Meeting `199`, Contact→Note `201`, Contact→Task `203`; Contact→Company `279` (unlabeled), Contact→Primary Company `1`; Call→Company `182`, Email→Company `186`, Meeting→Company `188`, Note→Company `190`, Task→Company `192`.

**Object type IDs** (verbatim from [Using Object APIs](https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis)): Contacts `0-1`, Companies `0-2`, Notes `0-46`, Meetings `0-47`, Calls `0-48`, Emails `0-49`, Tasks `0-27`.

**Default searchable properties** (verbatim from [Search guide](https://developers.hubspot.com/docs/api/crm/search)): contacts — `firstname,lastname,email,phone,hs_additional_emails,fax,mobilephone,company,hs_marketable_until_renewal`; companies — `website,phone,name,domain`; calls — `hs_call_title,hs_body_preview`; emails — `hs_email_subject`; meetings — `hs_meeting_title,hs_meeting_body`; notes — `hs_note_body`; tasks — `hs_task_body,hs_task_subject`.

**Default returned properties on search** (verbatim from [Search guide](https://developers.hubspot.com/docs/api/crm/search)): contacts — `firstname,lastname,email,lastmodifieddate,hs_object_id,createdate`; companies — `name,domain,createdate,hs_lastmodifieddate,hs_object_id`; calls/emails/meetings/notes/tasks — `hs_createdate,hs_lastmodifieddate,hs_object_id`.

**Scenario calendar**: seed clock `2026-07-15T14:00:00Z` (Wed) → deadline `2026-07-17T17:00:00Z` (Fri).

# 7. Response Examples

All examples below are verbatim from HubSpot's official docs.

**Create a call + associations — request body** (source: [Calls guide](https://developers.hubspot.com/docs/api/crm/calls)):
```json
{"properties": {"hs_timestamp":"2021-03-17T01:32:44.872Z","hs_call_title":"Support call","hubspot_owner_id":"11349275740","hs_call_body":"Resolved issue","hs_call_duration":"3800","hs_call_from_number":"(857) 829 5489","hs_call_to_number":"(509) 999 9999","hs_call_recording_url":"https://api.twilio.com/2010-04-01/Accounts/AC890b8e6fbe0d989bb9158e26046a8dde/Recordings/RE3079ac919116b2d22","hs_call_status":"COMPLETED"},"associations": [{"to": {"id":500},"types": [{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":194}]},{"to": {"id":1234},"types": [{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":220}]}]}
```

**Create an email + associations — request body** (source: [Emails guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/emails/guide)):
```json
{"properties": {"hs_timestamp":"2019-10-30T03:30:17.883Z","hubspot_owner_id":"11349275740","hs_email_direction":"EMAIL","hs_email_status":"SENT","hs_email_subject":"Let's talk","hs_email_text":"Thanks for your interest let's find a time to connect"},"associations": [{"to": {"id":601},"types": [{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":210}]},{"to": {"id":602},"types": [{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":198}]}]}
```

**Create a task + associations — request body** (source: [Tasks guide](https://developers.hubspot.com/docs/api/crm/tasks)):
```json
{"properties": {"hs_timestamp":"2019-10-30T03:30:17.883Z","hs_task_body":"Send Proposal","hubspot_owner_id":"64492917","hs_task_subject":"Follow-up for Brian Buyer","hs_task_status":"WAITING","hs_task_priority":"HIGH","hs_task_type":"CALL"},"associations": [{"to": {"id":101},"types": [{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":204}]},{"to": {"id":102},"types": [{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":204}]}]}
```

**Create a meeting + associations — request body** (source: [Meetings guide](https://developers.hubspot.com/docs/api/crm/meetings)):
```json
{"properties": {"hs_timestamp":"2021-03-23T01:02:44.872Z","hubspot_owner_id":"11349275740","hs_meeting_title":"Intro meeting","hs_meeting_body":"The first meeting to discuss options","hs_internal_meeting_notes":"These are the meeting notes","hs_meeting_external_url":"https://Zoom.com/0000","hs_meeting_location":"Remote","hs_meeting_start_time":"2021-03-23T01:02:44.872Z","hs_meeting_end_time":"2021-03-23T01:52:44.872Z","hs_meeting_outcome":"SCHEDULED"},"associations": [{"to": {"id":101},"types": [{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":200}]},{"to": {"id":102},"types": [{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":200}]}]}
```

**GET a single record (meeting) — response** (source: [Using Object APIs](https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis); create/update return the same shape):
```json
{"id":"65059681027","properties": {"hs_createdate":"2024-11-20T20:12:09.236Z","hs_lastmodifieddate":"2024-11-20T20:12:10.610Z","hs_meeting_body":"<div style=\"\"dir=\"auto\"data-top-level=\"true\"><p style=\"margin:0;\">New meeting</p></div>","hs_object_id":"65059681027","hs_timestamp":"2024-11-20T20:12:03.054Z"},"createdAt":"2024-11-20T20:12:09.236Z","updatedAt":"2024-11-20T20:12:10.610Z","archived":false}
```

**Search request + response** (source: [Search guide](https://developers.hubspot.com/docs/api/crm/search)):
Request: `POST /crm/v3/objects/contacts/search`
```json
{"filterGroups": [{"filters": [{"propertyName":"email","operator":"CONTAINS_TOKEN","value":"*@hubspot.com"}]}]}
```
Response:
```json
{"total":2,"results": [{"id":"100451","properties": {"createdate":"2024-01-17T19:55:04.281Z","email":"testperson@hubspot.com","firstname":"Test","hs_object_id":"100451","lastmodifieddate":"2024-09-11T13:27:39.356Z","lastname":"Person"},"createdAt":"2024-01-17T19:55:04.281Z","updatedAt":"2024-09-11T13:27:39.356Z","archived":false},{"id":"57156923994","properties": {"createdate":"2024-09-11T18:21:50.012Z","email":"emailmaria@hubspot.com","firstname":"Maria","hs_object_id":"57156923994","lastmodifieddate":"2024-10-21T21:36:02.961Z","lastname":"Johnson (Sample Contact)"},"createdAt":"2024-09-11T18:21:50.012Z","updatedAt":"2024-10-21T21:36:02.961Z","archived":false}]}
```

**List contacts — paging example** (source: [Contacts guide](https://developers.hubspot.com/docs/api/crm/contacts)):
```json
{"results": [{"id":"33451","properties": {"createdate":"2022-06-01T14:31:48.469Z","email":"lorelai@thedragonfly.com","firstname":"Lorelai","hs_object_id":"33451","lastmodifieddate":"2025-07-07T20:27:17.947Z","lastname":"Gilmore"},"createdAt":"2022-06-01T14:31:48.469Z","updatedAt":"2025-07-07T20:27:17.947Z","archived":false}],"paging": {"next": {"after":"33452","link":"https://api.hubspot.com/crm/objects/v3/contacts?limit=1"}}}
```

**Owners list — response** (source: [Owners guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/owners/guide)):
```json
{"results": [{"id":"41629779","email":"email@hubspot.com","type":"PERSON","firstName":"HubSpot","lastName":"Test Owner","userId":9586504,"userIdIncludingInactive":9586504,"createdAt":"2019-12-25T13:01:35.228Z","updatedAt":"2023-08-22T13:40:26.790Z","archived":false,"teams": [{"id":"368389","name":"Sales Team","primary":true}]}]}
```

**Error response — shape** (source: [Error handling](https://developers.hubspot.com/docs/api-reference/error-handling)):
```json
{"status":"error","message":"This will be a human readable message with details about the error.","errors": [{"message":"discount was not a valid number","code":"INVALID_INTEGER","context": {"propertyName": ["discount"]}}],"category":"VALIDATION_ERROR","correlationId":"a43683b0-5717-4ceb-80b4-104d02915d8c"}
```
400 example with an unknown property (source: [Using Object APIs](https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis)):
```json
{"status":"error","message":"Property values were not valid: [{\"isValid\":false,\"message\":\"Property\\\"testproperty\\\"does not exist\",\"error\":\"PROPERTY_DOESNT_EXIST\",...}]","correlationId":"8a3f6c3a-8296-4002-b0a6-2a06fecf7c0c","errors": [{"message":"Property\"testproperty\"does not exist","code":"PROPERTY_DOESNT_EXIST","context": {"propertyName": ["testproperty"]}}],"category":"VALIDATION_ERROR"}
```

**Association batch read — response** (source: [Associations guide](https://developers.hubspot.com/docs/api-reference/latest/crm/associations/associate-records/guide)):
```json
{"status":"COMPLETE","results": [{"from": {"id":"33451"},"to": [{"toObjectId":5790939450,"associationTypes": [{"category":"HUBSPOT_DEFINED","typeId":1,"label":"Primary"},{"category":"HUBSPOT_DEFINED","typeId":279,"label":null}]}]}],"startedAt":"2024-10-21T20:22:42.152Z","completedAt":"2024-10-21T20:22:42.167Z"}
```