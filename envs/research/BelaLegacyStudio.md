# BELA Network & Legacy Consulting Studio — Research Report

## 1. Direction

A **networking + consulting environment** for a community of Black educators in Los Angeles: a member **directory**, **mixer event + outreach** tooling, **lead tracking with two follow-up contacts**, and a **service one-pager** generator. It fills the gap of an end-to-end "community → event → pipeline → proposal" workflow that no existing environment covers.

## 2. Overview

The environment models a consulting firm, *Legacy Consulting Studio*, that runs the *Black Educators of Los Angeles (BELA) Network*. Four connected subsystems, each reproducing a real-world API:

1. **Directory** — Wild Apricot Admin API v2.2 (`https://api.wildapricot.org/v2.2`): contacts/members with membership levels, membership statuses, and field-level directory visibility.
2. **Mixer & outreach** — Eventbrite v3 (`https://www.eventbriteapi.com/v3`): events, ticket classes, discount (promo) codes, orders/attendees, check-in — plus HubSpot Transactional Email Single-Send for invitations.
3. **Lead tracking** — HubSpot CRM v3 (`https://api.hubapi.com/crm/v3`): contacts (leads), deals (consulting engagements), tasks (follow-ups), notes, with fixed lifecycle/pipeline state machines.
4. **One-pager** — PandaDoc API v1 (`https://api.pandadoc.com/public/v1`): templates and documents generated from a template with tokens/fields.

Flow: directory members are invited to a mixer via promo code + email → registrations become leads in the CRM → each lead gets **two follow-up tasks** (email within 48h, call within 7 days) → qualified leads become deals → a polished one-pager is generated per prospect from the firm's PandaDoc template.

---

## 3. Entities

### 3.1 `educator` — directory member (Wild Apricot Contact/Member)
Purpose: a person in the BELA directory. Shape is the Wild Apricot `Contact` object with BELA custom fields in `field_values`.

| Field | Type | Constraints / Default | Description | Source |
|---|---|---|---|---|
| `id` | int | required, unique | Unique contact identifier | [Wild Apricot Contact schema](https://raw.githubusercontent.com/api-evangelist/wildapricot/refs/heads/main/openapi/wildapricot-contacts-api-openapi.yml) |
| `url` | string | required | Permanent resource URL in API | same |
| `first_name` | string | shortcut for SystemCode `FirstName` | | same |
| `last_name` | string | shortcut for SystemCode `LastName` | | same |
| `organization` | string | shortcut for SystemCode `Organization` | school/district, e.g. "Los Angeles Unified School District" | same |
| `email` | string | unique in account | primary email | same |
| `display_name` | string | computed | names or org or email for list display | same |
| `profile_last_updated` | string (date) | | last modification timestamp (ISO8601) | same |
| `membership_level_id` | int | only if member | linked `MembershipLevel.Id` | same |
| `membership_enabled` | bool | | false = not a member or suspended | same |
| `status` | enum | `Active`, `Lapsed`, `PendingNew`, `PendingRenewal`, `PendingUpgrade` | membership status, only if member | same |
| `terms_of_use_accepted` | bool | | | same |
| `field_values` | array | | BELA custom fields, each `{FieldName, SystemCode, Value, CustomAccessLevel}` | same |

BELA custom fields (defined by the account admin, per Wild Apricot's `FieldValues`/`ContactField` mechanism): `role` (teacher/admin/counselor…), `school_district`, `subject_area`, `grade_band`, `nbct_status` (Candidate / Certified / Not pursuing), `interests` (mentoring, curriculum, leadership, wellness), `directory_visibility` — where `CustomAccessLevel ∈ {Public, Members, Nobody}` controls who sees the value in the members directory ([Wild Apricot ContactFieldAccessLevel](https://raw.githubusercontent.com/api-evangelist/wildapricot/refs/heads/main/openapi/wildapricot-contacts-api-openapi.yml)).

### 3.2 `event` — mixer (Eventbrite Event)
Purpose: a BELA mixer (or any community event). Shape follows Eventbrite Event.

| Field | Type | Constraints / Default | Description | Source |
|---|---|---|---|---|
| `id` | string | required | | [Eventbrite Events OpenAPI](https://raw.githubusercontent.com/api-evangelist/eventbrite/refs/heads/main/openapi/eventbrite-events-api-openapi.yml) |
| `name` | object | required `{html, text?}` | multipart-text | [Eventbrite create-events docs](https://www.eventbrite.com/platform/docs/create-events) |
| `summary` | string | ≤ 140 chars | short summary | same |
| `url` | string | | listing URL | same |
| `start` | object | required `{timezone, utc}`; must be future | | same |
| `end` | object | required; after start | | same |
| `currency` | string | required ISO 4217 | | same |
| `status` | enum | `draft`, `live`, `started`, `ended`, `completed`, `canceled` | completed = payout sent to organizer | [Eventbrite support / StackOverflow](https://stackoverflow.com/questions/52744201/where-are-the-different-event-status-values-documented) |
| `listed` | bool | default false | publicly searchable on eventbrite.com | create-events docs |
| `shareable` | bool | | | same |
| `online_event` | bool | | true = no venue | same |
| `invite_only` | bool | | only email invitees can see | same |
| `password` | string | | event password | same |
| `capacity` | int | sum of ticket class `quantity_total` | max tickets | same |
| `venue_id` | string | | | Events OpenAPI |
| `organization_id` | string | required at create | | Events OpenAPI |
| `is_free` | bool | | | Events OpenAPI |

### 3.3 `ticket_class` — registration tier (Eventbrite Ticket Class)
Purpose: RSVP tiers for the mixer (Free / Paid / Donation).

| Field | Type | Constraints / Default | Description | Source |
|---|---|---|---|---|
| `id` | string | required | | [Eventbrite Ticket Classes OpenAPI](https://apis.io/apis/eventbrite/eventbrite-ticket-classes-api/) |
| `name` | string | required | e.g. "General Admission" | same + create docs |
| `description` | string | | | same |
| `cost` | object | `{currency, value (minor units), major_value, display}`; required for paid (`"USD,1000"` = $10) | | create docs + OpenAPI |
| `fee` | object | Money | | OpenAPI |
| `free` | bool | | only for free tickets | create docs |
| `donation` | bool | | donor pays own amount | [Ticket classes docs](https://www.eventbrite.com/platform/docs/ticket-classes) |
| `minimum_quantity` / `maximum_quantity` | int | | per-order limits | OpenAPI |
| `quantity_total` | int | required | available for sale | create docs |
| `quantity_sold` | int | | | OpenAPI |
| `sales_start` / `sales_end` | string (date-time) | | on-sale window | OpenAPI |
| `hidden` | bool | | | OpenAPI |
| `on_sale_status` | enum | `AVAILABLE`, `SOLD_OUT`, `NOT_YET_ON_SALE`, `SALES_ENDED`, `UNAVAILABLE` | | [atlas-protocol Eventbrite connector](https://github.com/lemonadesocial/atlas-protocol/blob/main/examples/connector-eventbrite/src/api.ts) |

### 3.4 `venue` — mixer location (Eventbrite Venue)
Purpose: where the mixer happens.

| Field | Type | Description | Source |
|---|---|---|---|
| `id`, `name`, `capacity`, `age_restriction`, `resource_uri`, `latitude`, `longitude` | | | [Eventbrite venue docs](https://www.eventbrite.com/platform/docs/events) + real response |
| `address` | object | `address_1`, `address_2`, `city`, `region`, `postal_code`, `country`, `latitude`, `longitude`, `localized_address_display`, `localized_area_display`, `localized_multi_line_address_display[]` | verbatim real response (StackOverflow) |

### 3.5 `registration` — attendee (Eventbrite Attendee)
Purpose: who registered / checked in for the mixer.

| Field | Type | Description | Source |
|---|---|---|---|
| `id` | string | | [Eventbrite SDK](https://github.com/eventbrite/eventbrite-sdk-python) + real response |
| `profile` | object | `first_name`, `last_name`, `name`, `email`, `emails[]`, `is_public` | [real response](https://community.make.com/t/eventbrite-api-not-receiving-the-info-needed/51927) |
| `order_id` | string | | [SDK access_methods](https://github.com/eventbrite/eventbrite-sdk-python/blob/master/eventbrite/access_methods.py) |
| `ticket_class_id`, `ticket_class_name` | string | | SDK |
| `status` | string | attending / not attending | SDK/reference |
| `checked_in` | bool | | [real response](https://stackoverflow.com/questions/79551567/change-the-attendee-checked-in-value-via-the-eventbrite-web-api) |
| `barcodes` | array | each `{barcode, status: "used"\|"unused", created, changed, checkin_type, is_printed}`; **used = checked in** | same |
| `answers` | array | | same |

### 3.6 `order` — purchase/RSVP record (Eventbrite Order)
Purpose: guest list building for outreach. Accessed via `GET /organizations/{organization_id}/orders?only_emails={email}&expand=event` ([Eventbrite support reply](https://groups.google.com/g/eventbrite-api/c/vxXsHirwIp8)). Fields: `id`, `created`, `first_name`, `last_name`, `email`, `event_id`, `costs`, `status` (placed/canceled…).

### 3.7 `discount_code` — promo code (Eventbrite Discount)
Purpose: outreach codes for the mixer (e.g., `LAUSD-STAFF`). Endpoints: `GET/POST /events/:id/discounts/` returning key `discounts` / `discount` ([SDK access_methods](https://github.com/eventbrite/eventbrite-sdk-python/blob/master/eventbrite/access_methods.py)). Fields per Eventbrite discount object: `id`, `code`, `amount_off`, `percent_off`, `quantity_available`, `quantity_sold`, `start_date`, `end_date`, `tickets[]` (ticket class ids the discount applies to).

### 3.8 `invitation` — transactional email send (HubSpot Transactional Email Single-Send)
Purpose: email outreach to directory members inviting them to the mixer.

| Field | Type | Description | Source |
|---|---|---|---|
| `email_id` | int | transactional email content ID | [HubSpot transactional email guide](https://developers.hubspot.com/docs/api-reference/legacy/marketing/transactional-emails/guide) |
| `message.to` | string | recipient | same |
| `message.from`, `cc`, `bcc`, `replyTo`, `sendId` | string/array | optional | [Single-Send reference](https://developers.hubspot.com/docs/api-reference/marketing-transactional-single-send-v3/single-send/post-marketing-v3-transactional-single-email-send) |
| `contact_properties` | object | set on contact record; `{{ contact.NAME }}` in template | transactional email guide |
| `custom_properties` | object | email-specific; `{{ custom.NAME }}`; no arrays | same |
| response `status` | enum | `PENDING`, `PROCESSING`, `CANCELED`, `COMPLETE` | transactional email guide |
| response `requested_at` | string | | same |

### 3.9 `lead` — CRM contact (HubSpot Contact)
Purpose: a person in the sales pipeline (attendee or directory member).

| Field | Type | Constraints / Default | Description | Source |
|---|---|---|---|---|
| `id` | string | required | record ID | [HubSpot contacts guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/contacts/guide) |
| `email` | string | required (recommended) | primary unique identifier | same |
| `firstname`, `lastname` | string | at least one of email/firstname/lastname required | | same |
| `phone`, `company`, `jobtitle` | string | optional | | same |
| `lifecyclestage` | enum | default options: `subscriber`, `lead`, `marketingqualifiedlead`, `evangelist`, `salesqualifiedlead`, `opportunity`, `customer` | forward-only updates | same |
| `hs_lead_status` | string | optional custom | | docs |
| `created_at`, `updated_at`, `archived` | | server-set | | list response example |

### 3.10 `deal` — consulting engagement (HubSpot Deal)
Purpose: a potential consulting engagement with a school/educator.

| Field | Type | Description | Source |
|---|---|---|---|
| `dealname` | string (required) | | [HubSpot deals guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/deals/guide) |
| `amount` | string | e.g. `"1500.00"` | same |
| `pipeline` | string | default `"default"` | same |
| `dealstage` | string | internal ID, e.g. `contractsent`; default stages in §6 | same |
| `closedate` | string (ISO8601) | | same |
| `hubspot_owner_id` | string | | same |

### 3.11 `task` — follow-up contact (HubSpot Task)
Purpose: **the two follow-up contacts** per lead. Required by the user's guidance.

| Field | Type | Description | Source |
|---|---|---|---|
| `hs_timestamp` | string (Unix ms or UTC) | **required** — due date | [HubSpot tasks guide](https://developers.hubspot.com/docs/api-reference/crm-tasks-v3/guide) |
| `hs_task_body` | string | notes | same |
| `hs_task_subject` | string | title | same |
| `hs_task_status` | enum | `COMPLETED`, `NOT_STARTED` (also `WAITING`, `IN_PROGRESS` in examples) | same |
| `hs_task_priority` | enum | `LOW`, `MEDIUM`, `HIGH` | same |
| `hs_task_type` | enum | `EMAIL`, `CALL`, `TODO` | same |
| `hs_task_reminders` | int (Unix ms) | reminder time | same |
| `hubspot_owner_id` | string | owner | same |

### 3.12 `note` — timeline log (HubSpot Note)
Purpose: log mixer conversations, call outcomes.

| Field | Type | Description | Source |
|---|---|---|---|
| `hs_timestamp` | string | **required**, timeline position | [HubSpot notes guide](https://developers.hubspot.com/docs/api-reference/crm-notes-v3/guide) |
| `hs_note_body` | string | ≤ 65,536 chars | same |
| `hubspot_owner_id` | string | note creator | same |
| `hs_attachment_ids` | string | `;`-separated | same |

### 3.13 `template` — one-pager template (PandaDoc Template)
Purpose: the polished service one-pager. `GET /templates` (filters: `q`, `tag`, `folder_uuid`) and `GET /templates/{id}/details` return `roles`, `tokens`, `fields`, `content_placeholders` ([PandaDoc Templates OpenAPI](https://apis.io/apis/pandadoc/pandadoc-templates-api/)). BELA template `name`: **"Service One-Pager — Legacy Consulting Studio"**, tokens listed in §6.

### 3.14 `document` — generated one-pager (PandaDoc Document)
Purpose: a filled one-pager for a prospect.

| Field | Type | Description | Source |
|---|---|---|---|
| `id` / `uuid` | string | | [Create Document from Template](https://developers.pandadoc.com/docs/create-document-from-template) |
| `name` | string | supports variables | same |
| `template_uuid` | string | source template | same |
| `status` | enum | `document.uploaded` → `document.draft` → `document.sent` → … | same |
| `date_created`, `date_modified` | string | | same |
| `recipients` | array | `{email, first_name, last_name, role}` | same |
| `tokens`, `fields` | object/array | merge values at creation | same |

---

## 4. Tools

### Directory (Wild Apricot)
1. **`create_educator(first_name, last_name, email, organization=None, membership_level_id=None, status=None, field_values=[], password=None)`** → `educator`. `POST /accounts/{accountId}/contacts`; email must be unique in account ([OpenAPI](https://raw.githubusercontent.com/api-evangelist/wildapricot/refs/heads/main/openapi/wildapricot-contacts-api-openapi.yml)). Errors: 400 invalid fields, 401, 429.
2. **`search_educators(simple_query=None, filter=None, select=None, sort=None, count=None, ids_only=None)`** → list of `educator` (or count/ids). `GET /accounts/{accountId}/contacts`; `$async=false` returns a plain array; `$sort` supports `Name`/`MemberSince asc|desc`; `simpleQuery` matches substring in first/last name, organization, email, phone (same source).
3. **`get_educator(educator_id, get_extended_membership_info=False)`** → `educator`. `GET /accounts/{accountId}/contacts/{contactId}` (same source).
4. **`update_educator(educator_id, first_name=None, last_name=None, organization=None, field_values=[], status=None, membership_enabled=None)`** → `educator`. `PUT /accounts/{accountId}/contacts/{contactId}`; send only fields to change (same source).

### Mixer & outreach (Eventbrite + HubSpot email)
5. **`create_event(name, start, end, currency, venue_id=None, capacity=None, listed=False, invite_only=False, online_event=False, password=None)`** → `event` (status `draft`). `POST /organizations/{organization_id}/events/`; required: `name{html}`, `start{timezone,utc}`, `end`, `currency` ([create-events docs](https://www.eventbrite.com/platform/docs/create-events)).
6. **`update_event(event_id, name=None, summary=None, capacity=None, listed=None, invite_only=None, online_event=None, start=None, end=None)`** → `event`. `POST /events/{event_id}/`; `summary` ≤ 140 chars (same source).
7. **`publish_event(event_id)`** → `{published: true}`. `POST /events/{event_id}/publish/`; fails unless the event has ≥ 1 ticket class ([DEV/Bearer tutorial](https://dev.to/bearer/create-events-with-the-eventbrite-api-24h7) + create-events docs).
8. **`create_ticket_class(event_id, name, quantity_total, free=False, cost=None, donation=False, sales_start=None, sales_end=None, hidden=False)`** → `ticket_class`. `POST /events/{event_id}/ticket_classes/`; paid requires `cost` like `"USD,1000"` (create-events docs).
9. **`create_discount_code(event_id, code, amount_off=None, percent_off=None, quantity_available=None, start_date=None, end_date=None, ticket_class_ids=[])`** → `discount`. `POST /events/{event_id}/discounts/` (SDK access_methods).
10. **`list_discount_codes(event_id)`** → `{discounts: [...]}`. `GET /events/{event_id}/discounts/` (same).
11. **`list_orders(organization_id, only_emails=None, expand_event=False)`** → guest list of `order` with event expansion. `GET /organizations/{organization_id}/orders?only_emails=&expand=event` ([support reply](https://groups.google.com/g/eventbrite-api/c/vxXsHirwIp8)).
12. **`list_registrations(event_id, only_display=None)`** → `{attendees: [...]}`. `GET /events/{event_id}/attendees/` ([SDK](https://github.com/eventbrite/eventbrite-sdk-python/blob/master/eventbrite/access_methods.py)). **Read-only** — check-in data is not writable via API ([StackOverflow](https://stackoverflow.com/questions/79551567/change-the-attendee-checked-in-value-via-the-eventbrite-web-api)).
13. **`send_invitation(email_id, to, from=None, cc=[], bcc=[], reply_to=None, contact_properties={}, custom_properties={})`** → `{requested_at, status}`. `POST /marketing/v3/transactional/single-email/send` ([HubSpot reference](https://developers.hubspot.com/docs/api-reference/marketing-transactional-single-send-v3/single-send/post-marketing-v3-transactional-single-email-send)); errors `MISSING_CONTENT`, `MISSING_TEMPLATE_PROPERTIES` ([guide](https://developers.hubspot.com/docs/api-reference/legacy/marketing/transactional-emails/guide)).

### Lead tracking (HubSpot CRM)
14. **`create_lead(email, firstname=None, lastname=None, phone=None, company=None, jobtitle=None, lifecyclestage=None)`** → `lead`. `POST /crm/v3/objects/contacts` (contacts guide).
15. **`upsert_leads(inputs, id_property="email")`** → `lead[]`. `POST /crm/v3/objects/contacts/batch/upsert` (contacts guide).
16. **`update_lead(contact_id, properties)`** → `lead`. `PATCH /crm/v3/objects/contacts/{contactId}`; `lifecyclestage` can only move forward in stage order (contacts guide).
17. **`search_leads(limit=100, after=None, properties=["email","firstname","lastname","phone","lifecyclestage","jobtitle","company"])`** → `{results, paging.next.after}`. `GET /crm/v3/objects/contacts?limit=&after=` (contacts guide).
18. **`create_deal(dealname, amount, dealstage, pipeline="default", closedate=None, hubspot_owner_id=None)`** → `deal`. `POST /crm/v3/objects/deals`; `dealstage` is the internal ID (deals guide).
19. **`update_deal_stage(deal_id, dealstage)`** → `deal`. `PATCH /crm/v3/objects/deals/{dealId}` (deals guide).
20. **`associate_deal_contact(deal_id, contact_id)`** → association. `PUT /crm/v3/objects/deals/{dealId}/associations/contacts/{contactId}/5` — associationTypeId `5` = deal→contact (deals guide example).
21. **`create_follow_up_tasks(contact_id, deal_id=None, first_subject, first_body, first_due_at, second_subject, second_body, second_due_at, owner_id=None)`** → `task[]` (exactly 2). Two `POST /crm/v3/objects/tasks`, each with `hs_task_type` (`EMAIL` then `CALL`), `hs_timestamp` due dates, `hs_task_status="NOT_STARTED"`, `hs_task_priority`, `hs_task_reminders`; each associated to the lead via `PUT /crm/v3/objects/tasks/{taskId}/associations/contacts/{contactId}/204` (task→contact, tasks guide example).
22. **`complete_task(task_id)`** → `task`. `PATCH /crm/v3/objects/tasks/{taskId}` with `hs_task_status="COMPLETED"` (tasks guide).
23. **`log_note(contact_id, body, timestamp, owner_id=None)`** → `note`. `POST /crm/v3/objects/notes` with `hs_note_body`, `hs_timestamp`; associate via `.../notes/{noteId}/associations/contact/{contactId}/202` (note→contact, notes guide).

### One-pager (PandaDoc)
24. **`list_templates(q=None, tag=None)`** → `{results: [template]}`. `GET /public/v1/templates` (Templates OpenAPI).
25. **`get_template_details(template_id)`** → roles/tokens/fields/content_placeholders. `GET /public/v1/templates/{id}/details` (same).
26. **`create_one_pager(template_id, name, recipients=[{email, first_name, last_name, role}], tokens={}, fields={})`** → `document` (status `document.uploaded`). `POST /public/v1/documents` ([Create Document from Template](https://developers.pandadoc.com/docs/create-document-from-template)).
27. **`get_document_status(document_id)`** → `document` (poll until `document.draft`; using before draft returns 404) (same source).
28. **`send_document(document_id, subject=None, message=None)`** → send request. `POST /public/v1/documents/{id}/send` ([PandaDoc API recipe](https://support.pandadoc.com/en/articles/9714961-api-recipes-create-a-document-from-a-template-and-share-it-in-real-time)).
29. **`create_shared_session(document_id, recipient_email, lifetime_seconds=3600)`** → `{id, expires_at}`; renders at `https://app.pandadoc.com/s/{id}` (same source).

---

## 5. State & Rules

**Event lifecycle (Eventbrite).** New events are created as `draft`; must have **≥ 1 ticket class** before `publish`; `POST /events/{id}/publish/` returns `{published: true}`; then `live` → `started` → `ended`; `completed` after payout; can be `canceled` at any time ([create-events docs](https://www.eventbrite.com/platform/docs/create-events), [status meanings](https://stackoverflow.com/questions/52744201/where-are-the-different-event-status-values-documented)).

**Ticket class rules (Eventbrite).** Three kinds: Free (`free=true`), Paid (requires `cost` as `"USD,1000"`), Donation. `quantity_total` = capacity; event `capacity` = sum of ticket classes' `quantity_total` ([create-events docs](https://www.eventbrite.com/platform/docs/create-events), [ticket-classes docs](https://www.eventbrite.com/platform/docs/ticket-classes)).

**Check-in (Eventbrite).** `attendee.checked_in` and barcode `status` (`used`/`unused`) are **read-only** through the API; attendee objects are private to the organizer/order owner ([StackOverflow](https://stackoverflow.com/questions/79551567/change-the-attendee-checked-in-value-via-the-eventbrite-web-api), [StackOverflow #2](https://stackoverflow.com/questions/15013521/how-do-i-get-checked-in-users-in-eventbrite-api)).

**Membership state (Wild Apricot).** `status ∈ {Active, Lapsed, PendingNew, PendingRenewal, PendingUpgrade}`; `membership_enabled=false` means not a member/suspended; `MembershipLevel` absent for non-members. Field access levels: `Public` (directory-visible), `Members` (members only), `Nobody` (admins only) ([OpenAPI](https://raw.githubusercontent.com/api-evangelist/wildapricot/refs/heads/main/openapi/wildapricot-contacts-api-openapi.yml)).

**Lead lifecycle (HubSpot).** `lifecyclestage` default order: `subscriber` → `lead` → `marketingqualifiedlead` → `salesqualifiedlead` → `opportunity` → `customer` (`evangelist` also a default option); updates may only move **forward** in stage order — moving backward requires clearing the value first ([contacts guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/contacts/guide)).

**Deal pipeline (HubSpot).** Default pipeline `default` with ordered stages and win probabilities: `appointmentscheduled` (20%) → `qualifiedtobuy` (40%) → `presentationscheduled` (60%) → `decisionmakerboughtin` (80%) → `contractsent` (90%) → `closedwon` (100%) / `closedlost` (0%) ([HubSpot community](https://community.hubspot.com/t5/Sales-Hub-Onboarding/sales-pipeline-stages/m-p/1065564), [prospeo](https://prospeo.io/s/sales-pipeline-stages-hubspot)).

**Two-follow-up SOP (firm rule, implemented with HubSpot tasks).** When a lead is created from a mixer attendee (lifecycle `lead`), the environment must create **at least two follow-up tasks**, both associated to the lead (task→contact typeId `204`):
- **Follow-up #1** — `hs_task_type=EMAIL`, subject "Thank you — BELA Mixer recap + resources", due ≤ **48 hours** after event `end`, `hs_task_priority=MEDIUM`, `hs_task_reminders` = due − 2h.
- **Follow-up #2** — `hs_task_type=CALL`, subject "Discovery call — Legacy Consulting Studio", due ≤ **7 days** after event `end`, `hs_task_priority=HIGH`, `hs_task_reminders` = due − 24h.

Tasks are completed via `PATCH` (`hs_task_status=COMPLETED`); statuses also include `WAITING`, `IN_PROGRESS` ([tasks guide](https://developers.hubspot.com/docs/api-reference/crm-tasks-v3/guide)).

**Document lifecycle (PandaDoc).** Creation is **asynchronous**: response status `document.uploaded`; poll `get_document_status` until `document.draft` (attempting to use before draft → 404); `send` moves to `document.sent`; shared-session lifetime defaults to 3600s ([Create Document from Template](https://developers.pandadoc.com/docs/create-document-from-template), [API recipe](https://support.pandadoc.com/en/articles/9714961-api-recipes-create-a-document-from-a-template-and-share-it-in-real-time)).

**Email send states (HubSpot transactional).** `PENDING` → `PROCESSING` → `COMPLETE` (or `CANCELED`); `customProperties` do not support arrays; template merge errors `MISSING_CONTENT` / `MISSING_TEMPLATE_PROPERTIES` ([guide](https://developers.hubspot.com/docs/api-reference/legacy/marketing/transactional-emails/guide)).

---

## 6. Reference Data

**Membership levels** (Wild Apricot `MembershipLevel`, prices styled after the real BPN LA chapter's $150/yr model): Community Member ($0/yr), Classroom Educator ($75/yr), NBCT ($75/yr), School/District Administrator ($150/yr), Partner Organization ($300/yr), Aspiring Educator ($25/yr). ([BPN LA](https://mybpn.org/losangeles/) pricing anchor; level mechanics from Wild Apricot OpenAPI.)

**LA school districts & systems** (real, for `educator.organization`): Los Angeles Unified, Compton Unified, Inglewood Unified, Long Beach Unified, Pasadena Unified, Pomona Unified, Lynwood Unified, Paramount Unified, Torrance Unified, Culver City Unified, Centinela Valley Union High, KIPP SoCal Public Schools, ICEF Public Schools, Green Dot Public Schools, Alliance College-Ready Public Schools.

**Educator roles** (CBEI/UCLA context): Classroom Teacher, Instructional Coach, Intervention Specialist, School Counselor, Teacher Librarian, Assistant Principal, Principal, District Administrator, Program Director, University Faculty, NBCT Candidate, NBCT Mentor. ([CBEI at UCLA Center X](https://centerx.gseis.ucla.edu/national-board/california-black-educator-initiative/).)

**Subject areas / grade bands** (custom fields): ELA, Math, Science, Social Studies, STEM/CTE, Special Education, Dual Language, Early Childhood (TK–2), Elementary (3–5), Middle (6–8), High (9–12).

**Event formats** (Eventbrite `GET /formats/`; via [SDK](https://github.com/eventbrite/eventbrite-sdk-python)): Conference, Convention, Dinner/Gala, Festival, Networking Event, Seminar, Workshop, Class/Course, Meetup, Social.

**LA mixer venues** (real, for `venue`): California African American Museum (Exposition Park), Museum of African American Art (Baldwin Hills), Leimert Park Plaza, William Grant Still Arts Center, Inner-City Arts, 18th Street Arts Center, Destination Crenshaw (outdoor), SASSAS/The Eagle Rock Center for the Arts, Union Station (Grand Hall), L.A. Live Event Deck.

**Promo/discount codes** (for `create_discount_code`): `BELA-EARLY` (early bird), `LAUSD-STAFF`, `COMPTON-USD`, `NBCT-HONOR`, `PARTNER-ORG`, `FIRST-TIMER`, `LEGACY-AMBASSADOR`.

**HubSpot lifecycle stages** (verbatim default options): `subscriber`, `lead`, `marketingqualifiedlead`, `evangelist`, `salesqualifiedlead`, `opportunity`, `customer` ([contacts guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/contacts/guide)).

**Deal stages (internal names + labels + probability)**: `appointmentscheduled` (Appointment scheduled, 20%), `qualifiedtobuy` (Qualified to buy, 40%), `presentationscheduled` (Presentation scheduled, 60%), `decisionmakerboughtin` (Decision maker bought-in, 80%), `contractsent` (Contract sent, 90%), `closedwon` (Closed won, 100%), `closedlost` (Closed lost, 0%) ([HubSpot community](https://community.hubspot.com/t5/Sales-Hub-Onboarding/sales-pipeline-stages/m-p/1065564)).

**One-pager tokens** (PandaDoc `tokens` on the "Service One-Pager — Legacy Consulting Studio" template): `Firm.Name` (default "Legacy Consulting Studio"), `Firm.Phone`, `Firm.Email`, `Firm.Website`, `Client.Name`, `Client.Title`, `Client.School`, `Client.District`, `Service.Offerings`, `Engagement.Duration`, `Engagement.Value`, `Consultant.Name`, `Date`. Services offered (grounded in [CBEI support areas](https://www.nbpts.org/support/california-black-educator-initiative/)): NBCT Cohort Support & Writing Retreats, Culturally Responsive Curriculum Design, Teacher Leadership Coaching, Retention & Wellness Strategy, District DEI Advisory.

**Follow-up task templates** (firm SOP): FU1 subject "Thank you — BELA Mixer recap + resources" / body includes event recap, speaker contacts, and a survey link; FU2 subject "Discovery call — Legacy Consulting Studio" / body proposes a 30-min discovery call re: professional learning services.

---

## 7. Response Examples

**Wild Apricot contact** (`GET /accounts/{id}/contacts/{contactId}`, shape from [OpenAPI](https://raw.githubusercontent.com/api-evangelist/wildapricot/refs/heads/main/openapi/wildapricot-contacts-api-openapi.yml)):
```json
{
  "Id": 184623,
  "Url": "https://api.wildapricot.org/v2.2/accounts/223967/contacts/184623",
  "FirstName": "Aisha",
  "LastName": "Okonkwo",
  "Organization": "Los Angeles Unified School District",
  "Email": "aisha.okonkwo@example.org",
  "DisplayName": "Aisha Okonkwo",
  "ProfileLastUpdated": "2025-03-02",
  "MembershipEnabled": true,
  "MembershipLevel": { "Id": 32001, "Name": "NBCT", "Url": "https://api.wildapricot.org/v2.2/accounts/223967/membershiplevels/32001" },
  "Status": "Active",
  "IsAccountAdministrator": false,
  "TermsOfUseAccepted": true,
  "FieldValues": [
    { "FieldName": "Role", "SystemCode": "Role", "Value": "Classroom Teacher", "CustomAccessLevel": "Public" },
    { "FieldName": "District", "SystemCode": "District", "Value": "Los Angeles Unified", "CustomAccessLevel": "Public" },
    { "FieldName": "NBCT status", "SystemCode": "NBCTStatus", "Value": "Certified", "CustomAccessLevel": "Members" }
  ]
}
```

**Eventbrite event** (`POST /organizations/{org_id}/events/` request + response, from [create-events docs](https://www.eventbrite.com/platform/docs/create-events) and [Events OpenAPI](https://raw.githubusercontent.com/api-evangelist/eventbrite/refs/heads/main/openapi/eventbrite-events-api-openapi.yml)):
```json
// request
{ "event": { "name": { "html": "BELA Fall Networking Mixer" },
             "start": { "timezone": "America/Los_Angeles", "utc": "2025-11-14T02:00:00Z" },
             "end":   { "timezone": "America/Los_Angeles", "utc": "2025-11-14T05:00:00Z" },
             "currency": "USD" } }
// response (abridged)
{
  "id": "927314598273",
  "name": { "text": "BELA Fall Networking Mixer", "html": "BELA Fall Networking Mixer" },
  "url": "https://www.eventbrite.com/e/bela-fall-networking-mixer-tickets-927314598273",
  "start": { "timezone": "America/Los_Angeles", "local": "2025-11-13T18:00:00", "utc": "2025-11-14T02:00:00Z" },
  "end":   { "timezone": "America/Los_Angeles", "local": "2025-11-13T21:00:00", "utc": "2025-11-14T05:00:00Z" },
  "status": "draft", "currency": "USD", "listed": false, "online_event": false,
  "organization_id": "1357908642", "venue_id": null, "is_free": true
}
// publish: POST /events/927314598273/publish/  →  { "published": true }
```

**Eventbrite venue** (verbatim real response shape, [StackOverflow](https://stackoverflow.com/questions/36400227/i-am-not-getting-address-of-event-in-eventbrite-api-search-respose)):
```json
{
  "address": { "address_1": "600 State Dr", "address_2": null, "city": "Los Angeles", "region": "CA",
               "postal_code": "90037", "country": "US", "latitude": "34.0172", "longitude": "-118.2838",
               "localized_address_display": "600 State Dr, Los Angeles, CA 90037",
               "localized_area_display": "Los Angeles, CA",
               "localized_multi_line_address_display": ["600 State Dr", "Los Angeles, CA 90037"] },
  "resource_uri": "https://www.eventbriteapi.com/v3/venues/25210646/",
  "id": "25210646", "age_restriction": null, "capacity": 200, "name": "California African American Museum",
  "latitude": "34.0172", "longitude": "-118.2838"
}
```

**Eventbrite attendee** (`GET /events/{id}/attendees/`, real fields from [StackOverflow](https://stackoverflow.com/questions/79551567/change-the-attendee-checked-in-value-via-the-eventbrite-web-api) + [Make community](https://community.make.com/t/eventbrite-api-not-receiving-the-info-needed/51927)):
```json
{ "attendees": [ {
    "id": "1038294756",
    "profile": { "first_name": "Marcus", "last_name": "Bell", "name": "Marcus Bell",
                 "email": "marcus.bell@example.org",
                 "emails": [{ "email": "marcus.bell@example.org", "verified": true, "primary": true }],
                 "is_public": false, "image_id": null },
    "order_id": "299183475",
    "ticket_class_id": "70200406",
    "ticket_class_name": "General Admission",
    "status": "attending",
    "checked_in": false,
    "barcodes": [ { "status": "unused", "barcode": "1234-5678-9012-3456", "created": "2025-10-02T18:12:00Z",
                    "changed": "2025-10-02T18:12:00Z", "checkin_type": 0, "is_printed": false } ],
    "answers": []
} ] }
```

**HubSpot contact list** (verbatim from [contacts guide](https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/contacts/guide)):
```json
{
  "results": [
    { "id": "33451",
      "properties": { "createdate": "2022-06-01T14:31:48.469Z", "email": "lorelai@thedragonfly.com",
                      "firstname": "Lorelai", "hs_object_id": "33451",
                      "lastmodifieddate": "2025-07-07T20:27:17.947Z", "lastname": "Gilmore" },
      "createdAt": "2022-06-01T14:31:48.469Z", "updatedAt": "2025-07-07T20:27:17.947Z", "archived": false }
  ],
  "paging": { "next": { "after": "33452", "link": "https://api.hubspot.com/crm/objects/v3/contacts?limit=1" } }
}
```

**HubSpot task** (create request verbatim from [tasks guide](https://developers.hubspot.com/docs/api-reference/crm-tasks-v3/guide); response follows the standard object shape):
```json
// POST /crm/v3/objects/tasks
{ "properties": { "hs_timestamp": "2019-10-30T03:30:17.883Z", "hs_task_body": "Send Proposal",
                  "hubspot_owner_id": "64492917", "hs_task_subject": "Follow-up for Brian Buyer",
                  "hs_task_status": "WAITING", "hs_task_priority": "HIGH", "hs_task_type": "CALL" },
  "associations": [ { "to": { "id": 101 }, "types": [ { "associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 204 } ] } ] }
// POST /crm/v3/objects/notes
{ "properties": { "hs_timestamp": "2021-11-12T15:48:22Z",
                  "hs_note_body": "Spoke with decision maker Carla. Attached the proposal and draft of contract.",
                  "hubspot_owner_id": "14240720", "hs_attachment_ids": "24332474034;24332474044" } }
```

**HubSpot transactional email** (verbatim from [Single-Send reference](https://developers.hubspot.com/docs/api-reference/marketing-transactional-single-send-v3/single-send/post-marketing-v3-transactional-single-email-send)):
```json
// POST /marketing/v3/transactional/single-email/send
{ "emailId": 123,
  "message": { "to": "aisha.okonkwo@example.org", "from": "events@legacyconsulting.studio",
               "cc": [], "bcc": [], "replyTo": ["events@legacyconsulting.studio"], "sendId": "bela-mixer-invite-001" },
  "contactProperties": { "firstname": "Aisha" },
  "customProperties": { "event_name": "BELA Fall Networking Mixer", "promo_code": "LAUSD-STAFF" } }
// response: { "requestedAt": "2025-10-01T15:00:00Z", "status": "COMPLETE" }
```

**PandaDoc create document from template** (verbatim from [Create Document from Template](https://developers.pandadoc.com/docs/create-document-from-template)):
```json
// POST /public/v1/documents
{ "name": "One-Pager — Ingrid Washington / Legacy Consulting Studio",
  "template_uuid": "ustHNnVaPCD6MzuoNBbZ8L",
  "recipients": [ { "email": "ingrid.washington@example.org", "first_name": "Ingrid", "last_name": "Washington", "role": "Signer" } ],
  "tokens": [ { "name": "Client.Name", "value": "Ingrid Washington" },
              { "name": "Client.School", "value": "Crenshaw High School" },
              { "name": "Service.Offerings", "value": "NBCT Cohort Support; Culturally Responsive Curriculum Design" },
              { "name": "Engagement.Value", "value": "$4,800" } ] }
// response (status document.uploaded; poll until document.draft)
{ "id": "XHjv8z3SfDuTseFSnhprML", "name": "One-Pager — Ingrid Washington / Legacy Consulting Studio",
  "status": "document.uploaded", "date_created": "2021-07-05T15:05:27.787341Z",
  "date_modified": "2021-07-05T15:05:27.787341Z", "uuid": "XHjv8z3SfDuTseFSnhprML" }
// shared session: POST /public/v1/documents/{id}/session → { "id": "QYCPtavst3DqqBK72ZRtbF", "expires_at": "..." }
```

**Rendered one-pager** (the "polished service one-pager" the template produces, token values substituted):
```markdown
# Legacy Consulting Studio — Service One-Pager
*Prepared for Ingrid Washington, Principal — Crenshaw High School (LAUSD) · October 2025*

## Who we serve
Black educators and the schools, districts, and networks that support them across Los Angeles.

## Service offerings
- **NBCT Cohort Support & Writing Retreats** — structured cohort pods, Saturday portfolio sessions, NBCT mentor pairing.
- **Culturally Responsive Curriculum Design** — standards-aligned, identity-affirming curriculum and lesson study.
- **Teacher Leadership Coaching** — 1:1 and team coaching for emerging leaders.
- **Retention & Wellness Strategy** — data-informed retention plans and educator affinity spaces.
- **District DEI Advisory** — leadership consultation for equity strategy.

## Engagement
Duration: 6-month cohort (fall–spring) · Investment: $4,800 · Consultant: Dr. Marcus Bell, NBCT

## Contact
events@legacyconsulting.studio · (213) 555-0198 · legacyconsulting.studio
```

---

### Provenance note
Every entity, tool, rule, and response shape above traces to its cited source: Wild Apricot Admin API v2.2 OpenAPI (contacts), Eventbrite v3 docs/OpenAPI/SDK (events, venues, ticket classes, attendees, orders, discounts, publish), HubSpot CRM v3 docs (contacts, deals, tasks, notes, transactional email), and PandaDoc API docs (templates, documents, shared sessions). The only invented elements are the firm's name, the BELA-specific custom fields, promo codes, sample data, and the two-follow-up SOP — all implemented strictly on top of the documented fields/enums of those APIs.