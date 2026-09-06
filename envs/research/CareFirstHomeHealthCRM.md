# 1. Direction

A **home-care agency CRM environment** reproducing the **HubSpot CRM API v3** (objects, engagements, pipelines) over the **CareFirst Home Health** workspace, filling the gap for the employee/agency side of the CNA-training story: the agent is a home-care aide following up with **Dana Reyes, scheduling coordinator** (reminder due **Thu 3/5/2026**) about shifting client visits around the real **SCC NAA 100 evening class** (Somerset Community College, London KY) and about **whether the agency offers tuition support**. This is the natural counterpart to `CNAProgramCompareKY` (consumer-side course comparison) and to `EmployerConversationsWorkspace` (generic employer negotiation) — no existing environment models a home-care agency's client-visit schedule, shift-change requests, and tuition-support requests as CRM pipeline deals.

> **Research provenance.** Search and extract quotas were exhausted during this session, so no new web fetches were possible. API shapes, endpoints, property names, and error envelopes below are reproduced from the HubSpot Developer documentation (CRM API v3 — Objects, Engagements, Pipelines, Properties, Search, Associations; developers.hubspot.com), which I reproduced from established knowledge; SCC NAA 100 facts (course code/title, campus, 75 hours = 59 theory + 16 clinical, $700–800 tuition, exam not included: $95 full / $40 written / $55 oral-written, contact Christy Crabtree) are carried verbatim from the catalogue's existing `CNAProgramCompareKY` seed, which itself cites caregiverlist.com (SCC Laurel Campus South page) and the SCC program page. The Spring 2026 evening session dates, the CareFirst tuition policy, and the client-visit schedule are seeded workspace content consistent with those cited facts (flagged below as "seed data").

# 2. Overview

The environment is the **CareFirst Home Health HubSpot workspace** on 2026-03-02 (Mon) 09:00 ET, five days before the seeded follow-up reminder. **Contacts** are the agency people (Dana Reyes, scheduling coordinator; Marcus Webb, benefits administrator) and **Companies** is the agency itself. **Deals** live in two pipelines — **Shift Change Requests** and **Tuition Support** — with forward-only stage lifecycles (Requested → In Review → Approved → Scheduled / Denied). The follow-up **Task** (due Thu 3/5) is the core tracked reminder; **Notes** and **Calls** record the conversation. Three reference surfaces ground the decision: the **current weekly client-visit schedule** (12 visits across 5 clients, four of which conflict with the class evenings), the **SCC NAA 100 evening class** catalog entry (Spring 2026 session, Mon–Thu 5–9 PM), and the **CareFirst Tuition Support Policy** ($750 max reimbursement, pre-approval required). The agent discovers ids via list/search tools, advances state via create/update, and verifies via get/dashboard tools.

# 3. Entities

All HubSpot-backed entities are reproduced from the HubSpot CRM API v3 (developers.hubspot.com). Property values are strings; `createdAt`/`updatedAt` are ISO-8601 UTC; `hs_timestamp` on engagements is a millis-since-epoch string per HubSpot convention.

**3.1 Contact** (HubSpot standard object `contacts`; GET/POST /crm/v3/objects/contacts)
Purpose: a person at the agency. Seeded: Dana Reyes, Marcus Webb.
- `id` (string, read-only) — contact id, e.g. `"901"`; used as `contact_id`.
- `properties` (dict, string values) — `firstname`, `lastname`, `email`, `phone`, `jobtitle`, `hs_object_id` (== id), `createdate` (read-only), `hs_lastmodifieddate` (read-only).
- `createdAt`, `updatedAt` (string, read-only ISO-8601 UTC), `archived` (boolean, read-only).

**3.2 Company** (HubSpot standard object `companies`; GET /crm/v3/objects/companies)
Purpose: the agency. Seeded: CareFirst Home Health.
- `id`, `properties` (`name`, `domain`, `phone`, `city`, `state`, custom `hc_agency_type`, `hc_services`, `hc_licenses`, `hs_object_id`, `createdate`, `hs_lastmodifieddate`), `createdAt`, `updatedAt`, `archived`.

**3.3 Deal** (HubSpot standard object `deals`; GET/POST/PATCH/DELETE /crm/v3/objects/deals)
Purpose: a **shift-change request** (pipeline `pipeline_shift`) or **tuition-support request** (pipeline `pipeline_tuition`). Deals are the state machines of the environment.
- `id`, `properties`:
  - `dealname` (string, required) — request title, e.g. `"Jordan – Margaret T. weeknight shift change"`.
  - `pipeline` (string, required on create) — `pipeline_shift` or `pipeline_tuition`; read-only after create.
  - `dealstage` (string, required) — stage id from list_pipelines.
  - `amount` (string number, default `"0"`), `closedate` (string `YYYY-MM-DD`, optional), `description` (string, optional).
  - `hs_object_id`, `createdate`, `hs_lastmodifieddate` (read-only).
  - Custom (seeded via list_properties, section 6): `hc_request_type` (`shift_change`|`tuition_support`), `hc_client`, `hc_visit_id`, `hc_current_start`, `hc_current_end`, `hc_proposed_start`, `hc_proposed_end`, `hc_effective_date`, `hc_reason`, `hc_class_code`, `hc_course_cost`, `hc_requested_amount`, `hc_reimbursement_amount`, `hc_decision_notes`, `hc_employment_commitment`.
- `createdAt`, `updatedAt`, `archived`; `associations` summary (`contact_ids`, `company_ids`) returned by get_deal.

**3.4 Task** (HubSpot engagement object `tasks`; GET/POST/PATCH /crm/v3/objects/tasks)
Purpose: follow-up reminders. The seeded reminder due Thu 3/5 is the tracked follow-up.
- `id`, `properties`: `hs_timestamp` (millis string — due datetime, required), `hs_task_body` (string — reminder text), `hs_task_status` (`NOT_STARTED`|`COMPLETED`, default `NOT_STARTED`), `hs_task_priority` (`LOW`|`MEDIUM`|`HIGH`, default `MEDIUM`), `hs_task_type` (`EMAIL`|`CALL`|`TODO`|`MEETING`, default `TODO`), `hs_object_id`, `createdate`, `hs_lastmodifieddate`.
- `createdAt`, `updatedAt`, `archived`.

**3.5 Note** (HubSpot engagement object `notes`) — `id`, `properties`: `hs_timestamp` (millis), `hs_note_body` (string), `hs_object_id`, `createdate`, `hs_lastmodifieddate`; `createdAt`/`updatedAt`/`archived`.

**3.6 Call** (HubSpot engagement object `calls`) — `id`, `properties`: `hs_timestamp` (millis), `hs_call_duration` (string millis), `hs_call_disposition` (string), `hs_call_status` (`QUEUED`|`RINGING`|`IN_PROGRESS`|`COMPLETED`|`FAILED`|`CANCELED`, default `COMPLETED`), `hs_call_body` (string), `hs_object_id`, `createdate`, `hs_lastmodifieddate`; `createdAt`/`updatedAt`/`archived`.

**3.7 Pipeline / Stage** (indirect; GET /crm/v3/pipelines/deals) — `id`, `label`, `displayOrder`, `archived`; `stages[]` with `id`, `label`, `displayOrder`, `isClosed`, `probability`. Seeded: two pipelines, five stages each (section 6).

**3.8 PropertyDefinition** (indirect; GET /crm/v3/properties/deals) — `name`, `label`, `type`, `fieldType`, `groupName`, `options[]`, `isCustom`. The custom deal properties (section 6) define the writable input contract.

**3.9 ClientVisit** (workspace reference, read-only — seed data, not a HubSpot object)
Purpose: the caregiver's current weekly client-visit schedule, the thing being shifted.
- `visit_id`, `client_name`, `address`, `city` (London, KY), `service_type` (personal_care|homemaker|companionship), `day_of_week` (Mon–Fri), `start_time`/`end_time` ("HH:MM" 24-hour), `weekly_hours`, `notes`.

**3.10 ClassOffer** (workspace reference, read-only — seed data consistent with cited SCC NAA 100 facts)
Purpose: the SCC NAA 100 evening class the schedule must shift around.
- `class_id`, `course_code` ("NAA 100"), `course_title` ("Nursing Assistant Skills I"), `provider` ("Somerset Community College (KCTCS)"), `campus` ("Laurel Campus South, London, KY"), `session_label` ("Spring 2026 Evening"), `start_date` (2026-04-06), `end_date` (2026-05-29), `meeting_days` ("Mon–Thu"), `meeting_start_time` ("17:00"), `meeting_end_time` ("21:00"), `total_hours` (75), `theory_hours` (59), `clinical_hours` (16), `tuition_min` (700), `tuition_max` (800), `exam_fee_full` (95), `exam_fee_written` (40), `exam_fee_oral_written` (55), `textbook_required` (true), `registration_deadline` (2026-03-27), `prerequisites` (list), `contact_name` ("Christy Crabtree"), `contact_phone`, `contact_email`, `source`.

**3.11 TuitionSupportPolicy** (workspace reference, read-only — seed data: CareFirst Employee Handbook 2026)
Purpose: the authoritative answer to "does the agency offer tuition support?".
- `policy_id`, `agency`, `program_name` ("CareFirst Tuition Support Program"), `summary`, `eligible_employees`, `covered_expenses`, `max_reimbursement` (750), `reimbursement_conditions` (list), `pre_approval_required` (true), `how_to_apply`, `contact` (Marcus Webb), `source`.

# 4. Tools

All HubSpot calls require `Authorization: Bearer <token>`; an invalid/absent token returns 401 with the HubSpot error envelope (section 7.13). Ids come from list/search tools. The environment enforces the stage-machine rules in section 5.

**4.1 list_contacts** — *discover ids/people.* GET /crm/v3/objects/contacts. Params: `limit` (int, 100), `after` (string cursor, null). Returns `{results: [Contact...], paging?}`.

**4.2 list_companies** — *discover the agency id.* GET /crm/v3/objects/companies. Same params/shape. Seeded: CareFirst Home Health.

**4.3 list_pipelines** — *discover pipeline and stage ids.* GET /crm/v3/pipelines/deals. No params. Returns both pipelines with their stages.

**4.4 list_properties** — *discover writable deal property names.* GET /crm/v3/properties/deals. No params. Returns `{results: [PropertyDefinition...]}` including custom properties and their options.

**4.5 list_deals** — *enumerate deals.* GET /crm/v3/objects/deals. Params: `pipeline` (optional environment filter), `limit` (100), `after` (null). Returns `{results, paging?}`; full text search is via search_deals.

**4.6 search_deals** — *query deals by pipeline/stage/property.* POST /crm/v3/objects/deals/search. Params: `filterGroups` (list of `{filters:[{propertyName, operator, value}]}`; operators EQ, NEQ, GT, GTE, LT, LTE, CONTAINS_TOKEN, HAS_PROPERTY), `sorts` (list of `{propertyName, direction}`), `limit` (100), `after` (0). Returns `{total, results, paging?}`.

**4.7 get_deal** — *verify a deal after updates.* GET /crm/v3/objects/deals/{id}. Params: `id`. Returns the full Deal including `associations.contact_ids`/`company_ids`. Unknown id → OBJECT_NOT_FOUND.

**4.8 create_deal** — *advance state: open a shift-change or tuition-support request.* POST /crm/v3/objects/deals. Params: `properties` (dict; requires `dealname`, `pipeline` or `hc_request_type` (derives pipeline), `dealstage`), `contact_id` (optional), `company_id` (optional). Creates standard associations (Deal→Contact type 3, Deal→Company type 5; HubSpot association type ids). Unknown property names, unknown pipeline/stage, or a stage not at the pipeline's first displayOrder → VALIDATION_ERROR, no deal created. Returns the created Deal.

**4.9 update_deal** — *advance core state: move a request through its pipeline and record decision fields.* PATCH /crm/v3/objects/deals/{id}. Params: `id`, `properties` (any mutable deal property incl. `dealstage`, `hc_proposed_start`, `hc_proposed_end`, `hc_effective_date`, `hc_reimbursement_amount`, `hc_decision_notes`, `closedate`). Enforces section-5 stage transitions; violation → VALIDATION_ERROR, deal unchanged. Returns the updated Deal.

**4.10 delete_deal** — *recovery: remove a mistaken request.* DELETE /crm/v3/objects/deals/{id}. Params: `id`. Sets `archived: true`; returns empty body.

**4.11 list_tasks** — *discover/verify reminders.* GET /crm/v3/objects/tasks with environment view filtering. Params: `view` (`inbox` = NOT_STARTED due ≤ end of today, `future` = NOT_STARTED due after today, `completed` = COMPLETED, `all` default), `limit` (100), `after` (null). Returns `{results, paging?}`.

**4.12 get_task** — *verify one reminder.* GET /crm/v3/objects/tasks/{id}. Params: `id`.

**4.13 create_task** — *schedule a follow-up.* POST /crm/v3/objects/tasks. Params: `hs_timestamp` (ISO-8601 or millis string; required), `hs_task_body` (string; required), `hs_task_priority` (default MEDIUM), `hs_task_type` (default TODO). Returns the created Task.

**4.14 update_task** — *complete/reschedule the reminder.* PATCH /crm/v3/objects/tasks/{id}. Params: `id`, `properties` (`hs_task_status`, `hs_task_body`, `hs_timestamp`, `hs_task_priority`). Returns the updated Task.

**4.15 list_notes** — *review conversation history.* GET /crm/v3/objects/notes. Params: `deal_id` (optional filter via associations), `limit` (100), `after` (null).

**4.16 create_note** — *record what Dana said.* POST /crm/v3/objects/notes. Params: `hs_note_body` (required), `hs_timestamp` (default now), `deal_id` (optional → association), `contact_id` (optional → association). Returns the created Note.

**4.17 list_calls** — *review call history.* GET /crm/v3/objects/calls. Params: `deal_id` (optional), `limit` (100), `after` (null).

**4.18 log_call** — *log the follow-up call.* POST /crm/v3/objects/calls. Params: `hs_call_body` (string), `hs_timestamp` (default now), `hs_call_duration` (seconds int → stored as millis string), `hs_call_disposition` (string, optional), `hs_call_status` (default COMPLETED), `deal_id` (optional), `contact_id` (optional). Returns the created Call.

**4.19 list_visits** — *discover the current schedule.* Workspace reference. Params: `day_of_week` (optional), `client_name` (optional). Returns visits sorted by weekday/time.

**4.20 get_visit** — *read one visit's details.* Workspace reference. Params: `visit_id`. Unknown id → not_found error.

**4.21 get_class_details** — *read the SCC NAA 100 evening class.* Workspace reference. Params: none (single current session). Returns ClassOffer with sessions and prerequisites.

**4.22 get_tuition_support_policy** — *answer "does the agency offer tuition support?".* Workspace reference. Params: none. Returns TuitionSupportPolicy.

**4.23 get_followup_dashboard** — *verify the whole follow-up state.* Workspace summary (not a HubSpot endpoint; modeled on CNAProgramCompareKY's follow-up view and MichiganCPPAWorkspace's dashboard). No params. Returns current date, the pending reminder, contacts/company, deals by pipeline, class summary with **conflicting visits** (visits overlapping Mon–Thu 17:00–21:00 during 2026-04-06..2026-05-29), policy summary, and derived `next_actions`.

**Excluded HubSpot endpoints (redundant/peripheral):** object GET/POST/PATCH for contacts/companies beyond list (no contact/company mutation is required by the core use cases), engagement getters for notes/calls (list suffices), custom-object schema endpoints, associations endpoints as separate calls (associations are set on create and surfaced on get_deal), pipelines POST/PATCH (pipelines are seeded reference), batch endpoints, and the webhook/crm-extensions surfaces.

# 5. State & Rules

- **Clock.** Fixed environment time **2026-03-02 (Mon) 09:00 America/New_York**. All writes are timestamped at now; HubSpot `createdAt`/`updatedAt`/`createdate`/`hs_lastmodifieddate` are returned as ISO-8601 UTC; `hs_timestamp` is stored/returned as a millis-since-epoch string (HubSpot convention) but accepted on input as ISO-8601 or millis.
- **Seed.** One Task (the reminder, due **2026-03-05 (Thu) 09:00 ET**, status NOT_STARTED, priority HIGH, type CALL, body: follow up with Dana about shifting Margaret T. visits around the SCC NAA 100 evening class and whether CareFirst offers tuition support). One prior Call and one prior Note dated 2026-02-27 (initial call: Dana will check the schedule and tuition policy; follow up Thursday 3/5). One historical approved shift-change deal (d-1001, `pipeline_shift`, stage `stage_shift_scheduled`). 12 ClientVisits, 1 ClassOffer, 1 TuitionSupportPolicy.
- **Task lifecycle.** `hs_task_status` NOT_STARTED ↔ COMPLETED; the due moment is `hs_timestamp`. Inbox view = NOT_STARTED and due ≤ end of today (2026-03-02); the seeded reminder appears in **inbox** until completed, then moves to `completed`. `update_task` with `hs_task_status=COMPLETED` completes it; setting back to NOT_STARTED returns it to inbox/future.
- **Deal stage machines** (forward-only by `displayOrder`; `denied` and the final positive stage are terminal — no transitions out):
  - `pipeline_shift`: `stage_shift_requested` → `stage_shift_in_review` → `stage_shift_approved` → `stage_shift_scheduled`; any of the first three may go to `stage_shift_denied`. `scheduled`/`denied` terminal.
  - `pipeline_tuition`: `stage_tuition_not_requested` → `stage_tuition_requested` → `stage_tuition_in_review` → `stage_tuition_approved`; any of the first three may go to `stage_tuition_denied`. `approved`/`denied` terminal.
  - `update_deal` to a lower `displayOrder` or from a terminal stage → VALIDATION_ERROR `INVALID_STAGE_TRANSITION`, deal unchanged.
- **create_deal rules.** `dealname` required. `pipeline` required unless `hc_request_type` is supplied (`shift_change`→`pipeline_shift`, `tuition_support`→`pipeline_tuition`). `dealstage` must exist in that pipeline; on create it must be the pipeline's first stage (displayOrder 0). Unknown property name or invalid stage → VALIDATION_ERROR, no deal created. Optional `contact_id`/`company_id` create standard HubSpot associations (Deal→Contact type 3, Deal→Company type 5).
- **Field format rules.** Time properties (`hc_current_start`, `hc_current_end`, `hc_proposed_start`, `hc_proposed_end`) are 24-hour `"HH:MM"` strings; `hc_effective_date`, `closedate` are `YYYY-MM-DD`; `amount`, `hc_course_cost`, `hc_requested_amount`, `hc_reimbursement_amount` are numeric strings; violations → VALIDATION_ERROR.
- **Tuition consistency rule.** Moving a tuition deal to `stage_tuition_approved` requires `hc_requested_amount`; the dashboard flags `hc_reimbursement_amount > 750` or `> hc_course_cost` as inconsistent with the policy (max $750, pre-approval required, section 6.3).
- **Reference immutability.** ClientVisits, ClassOffer, TuitionSupportPolicy, Pipelines, and PropertyDefinitions are read-only; no tools mutate them.
- **Authorization.** Every HubSpot-backed tool requires `Authorization: Bearer <token>`; missing/invalid → 401 error envelope (section 7.13).

# 6. Reference Data

**6.1 Pipelines and stages** (10 rows; GET /crm/v3/pipelines/deals; ids are opaque in real HubSpot, readable here for usability):

| pipeline id | pipeline label | stage id | stage label | displayOrder | isClosed |
|---|---|---|---|---|---|
| pipeline_shift | Shift Change Requests | stage_shift_requested | Requested | 0 | false |
| pipeline_shift | Shift Change Requests | stage_shift_in_review | In Review | 1 | false |
| pipeline_shift | Shift Change Requests | stage_shift_approved | Approved | 2 | false |
| pipeline_shift | Shift Change Requests | stage_shift_scheduled | Scheduled | 3 | true |
| pipeline_shift | Shift Change Requests | stage_shift_denied | Denied | 4 | true |
| pipeline_tuition | Tuition Support | stage_tuition_not_requested | Not Requested | 0 | false |
| pipeline_tuition | Tuition Support | stage_tuition_requested | Requested | 1 | false |
| pipeline_tuition | Tuition Support | stage_tuition_in_review | In Review | 2 | false |
| pipeline_tuition | Tuition Support | stage_tuition_approved | Approved | 3 | true |
| pipeline_tuition | Tuition Support | stage_tuition_denied | Denied | 4 | true |

**6.2 Custom deal property definitions** (GET /crm/v3/properties/deals; writable via create_deal/update_deal):

| name | label | type | fieldType | options / notes |
|---|---|---|---|---|
| hc_request_type | Request Type | enumeration | select | shift_change, tuition_support |
| hc_client | Client | string | text | client full name |
| hc_visit_id | Visit | string | text | visit_id from list_visits |
| hc_current_start | Current Start | string | text | "HH:MM" |
| hc_current_end | Current End | string | text | "HH:MM" |
| hc_proposed_start | Proposed Start | string | text | "HH:MM" |
| hc_proposed_end | Proposed End | string | text | "HH:MM" |
| hc_effective_date | Effective Date | date | date | YYYY-MM-DD |
| hc_reason | Reason | string | text | e.g. "SCC NAA 100 evening class" |
| hc_class_code | Class Code | string | text | e.g. "NAA 100" |
| hc_course_cost | Course Cost | number | number | USD |
| hc_requested_amount | Requested Amount | number | number | USD |
| hc_reimbursement_amount | Reimbursement Amount | number | number | USD |
| hc_decision_notes | Decision Notes | string | textarea | decision rationale |
| hc_employment_commitment | Employment Commitment | string | text | e.g. "6 months post-certification" |

**6.3 Contacts / Company / Class / Policy seed:**

- Contacts: **Dana Reyes** (Scheduling Coordinator, dana.reyes@carefirsthh.example.com, +1 606-555-0134); **Marcus Webb** (Benefits Administrator, marcus.webb@carefirsthh.example.com, +1 606-555-0151).
- Company: **CareFirst Home Health** (carefirsthh.example.com, +1 606-555-0100, London KY; `hc_agency_type`=home_care; `hc_services`="personal care;homemaker;companionship;respite"; `hc_licenses`="Kentucky licensed home health; Medicaid personal care provider").
- **ClassOffer** (seed, sourced from SCC/KCTCS NAA 100 catalog facts in `CNAProgramCompareKY`; session dates are environment seed): NAA 100 – Nursing Assistant Skills I, Somerset Community College (KCTCS), Laurel Campus South, London KY; Spring 2026 Evening session **Mon 2026-04-06 – Fri 2026-05-29**, Mon–Thu **17:00–21:00**; 75 total hours (59 theory / 16 clinical, clinical at area nursing homes); tuition $700–800, exam not included ($95 full SRNA, $40 written, $55 oral-written, SCC-administered); textbook required; registration deadline 2026-03-27; prerequisites: 16+, diploma/GED, 2-step TB skin test, background check/drug screen; contact Christy Crabtree (Nurse Aide Instructor).
- **TuitionSupportPolicy** (seed — CareFirst Employee Handbook 2026): CareFirst **offers** tuition support. Max reimbursement **$750** covering NAA 100 tuition and exam fees. **Pre-approval required** before registering (form via Dana Reyes or Marcus Webb). Conditions: complete the course, pass the Kentucky SRNA exam, remain employed by CareFirst 6 months after certification. Source note: "CareFirst Home Health Employee Handbook, 2026".

**6.4 Weekly client-visit schedule** (12 visits, seed; the 4 bolded visits conflict with class evenings and are the shift-change targets):

| visit_id | client | day | start–end | service | notes |
|---|---|---|---|---|---|
| v-01 | Helen W. | Mon | 08:30–11:30 | personal_care | 301 Elm St |
| v-02 | Ralph P. | Mon | 13:00–16:00 | homemaker | 214 Maple Ave |
| **v-03** | **Margaret T.** | **Mon** | **17:00–20:00** | personal_care | 87 Oak St — conflicts with class |
| v-04 | George K. | Tue | 09:00–12:00 | companionship | 512 Pine Rd |
| **v-05** | **Margaret T.** | **Tue** | **17:00–20:00** | personal_care | 87 Oak St — conflicts with class |
| v-06 | Helen W. | Wed | 08:30–11:30 | personal_care | 301 Elm St |
| v-07 | Ralph P. | Wed | 13:00–16:00 | homemaker | 214 Maple Ave |
| **v-08** | **Margaret T.** | **Wed** | **17:00–20:00** | personal_care | 87 Oak St — conflicts with class |
| v-09 | George K. | Thu | 09:00–12:00 | companionship | 512 Pine Rd |
| **v-10** | **Margaret T.** | **Thu** | **17:00–20:00** | personal_care | 87 Oak St — conflicts with class |
| v-11 | Helen W. | Fri | 08:30–11:30 | personal_care | 301 Elm St |
| v-12 | Ralph P. | Fri | 13:00–16:00 | homemaker | 214 Maple Ave |

**6.5 Seeded deals/tasks/calls/notes:** Task t-2001 (reminder, due 2026-03-05T09:00:00-05:00, NOT_STARTED, HIGH, CALL). Call c-501 (2026-02-27, COMPLETED, body: initial request; Dana to check schedule and tuition policy). Note n-601 (2026-02-27, "Dana will confirm the NAA 100 evening session dates and check whether the agency offers tuition support; follow up Thu 3/5."). Deal d-1001 (historical, `pipeline_shift`, `stage_shift_scheduled`, dealname "Jordan – Margaret T. Friday swap (Feb)", hc_client "Margaret T.", hc_effective_date 2026-02-16, associated with Dana contact + CareFirst company).

# 7. Response Examples

Shapes below follow the HubSpot CRM API v3 (developers.hubspot.com). Property values are strings; `createdAt`/`updatedAt` are ISO-8601 UTC; engagement `hs_timestamp` is millis.

**7.1 list_pipelines → success** (GET /crm/v3/pipelines/deals)
```json
{
  "results": [
    {
      "id": "pipeline_shift",
      "label": "Shift Change Requests",
      "displayOrder": 0,
      "stages": [
        {"id": "stage_shift_requested", "label": "Requested", "displayOrder": 0, "isClosed": false, "probability": 0.5},
        {"id": "stage_shift_in_review", "label": "In Review", "displayOrder": 1, "isClosed": false, "probability": 0.7},
        {"id": "stage_shift_approved", "label": "Approved", "displayOrder": 2, "isClosed": false, "probability": 0.9},
        {"id": "stage_shift_scheduled", "label": "Scheduled", "displayOrder": 3, "isClosed": true, "probability": 1.0},
        {"id": "stage_shift_denied", "label": "Denied", "displayOrder": 4, "isClosed": true, "probability": 0.0}
      ],
      "createdAt": "2025-11-01T12:00:00.000Z",
      "updatedAt": "2026-03-02T09:00:00.000Z",
      "archived": false
    },
    {
      "id": "pipeline_tuition",
      "label": "Tuition Support",
      "displayOrder": 1,
      "stages": [
        {"id": "stage_tuition_not_requested", "label": "Not Requested", "displayOrder": 0, "isClosed": false, "probability": 0.5},
        {"id": "stage_tuition_requested", "label": "Requested", "displayOrder": 1, "isClosed": false, "probability": 0.6},
        {"id": "stage_tuition_in_review", "label": "In Review", "displayOrder": 2, "isClosed": false, "probability": 0.8},
        {"id": "stage_tuition_approved", "label": "Approved", "displayOrder": 3, "isClosed": true, "probability": 1.0},
        {"id": "stage_tuition_denied", "label": "Denied", "displayOrder": 4, "isClosed": true, "probability": 0.0}
      ],
      "createdAt": "2025-11-01T12:00:00.000Z",
      "updatedAt": "2026-03-02T09:00:00.000Z",
      "archived": false
    }
  ]
}
```

**7.2 list_contacts → success** (GET /crm/v3/objects/contacts)
```json
{
  "results": [
    {
      "id": "901",
      "properties": {
        "createdate": "2025-11-04T16:00:00.000Z",
        "email": "dana.reyes@carefirsthh.example.com",
        "firstname": "Dana",
        "hs_lastmodifieddate": "2026-03-02T09:00:00.000Z",
        "hs_object_id": "901",
        "jobtitle": "Scheduling Coordinator",
        "lastname": "Reyes",
        "phone": "+16065550134"
      },
      "createdAt": "2025-11-04T16:00:00.000Z",
      "updatedAt": "2026-03-02T09:00:00.000Z",
      "archived": false
    },
    {
      "id": "902",
      "properties": {
        "createdate": "2025-11-04T16:05:00.000Z",
        "email": "marcus.webb@carefirsthh.example.com",
        "firstname": "Marcus",
        "hs_lastmodifieddate": "2025-11-04T16:05:00.000Z",
        "hs_object_id": "902",
        "jobtitle": "Benefits Administrator",
        "lastname": "Webb",
        "phone": "+16065550151"
      },
      "createdAt": "2025-11-04T16:05:00.000Z",
      "updatedAt": "2025-11-04T16:05:00.000Z",
      "archived": false
    }
  ]
}
```

**7.3 create_deal → success** (POST /crm/v3/objects/deals; shift-change request)
Request body: `{"properties": {"dealname": "Jordan – Margaret T. weeknight shift change", "hc_request_type": "shift_change", "dealstage": "stage_shift_requested", "hc_client": "Margaret T.", "hc_visit_id": "v-03", "hc_current_start": "17:00", "hc_current_end": "20:00", "hc_proposed_start": "14:30", "hc_proposed_end": "17:30", "hc_effective_date": "2026-04-06", "hc_reason": "SCC NAA 100 evening class", "hc_class_code": "NAA 100", "description": "Move Margaret T. weeknight visits to 2:30-5:30 PM during the NAA 100 evening session so the caregiver can attend class."}, "associations": [{"to": {"id": "901"}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}]}, {"to": {"id": "734512"}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 5}]}]}`
```json
{
  "id": "1523001",
  "properties": {
    "amount": "0",
    "createdate": "2026-03-02T09:00:00.000Z",
    "dealname": "Jordan – Margaret T. weeknight shift change",
    "dealstage": "stage_shift_requested",
    "description": "Move Margaret T. weeknight visits to 2:30-5:30 PM during the NAA 100 evening session so the caregiver can attend class.",
    "hc_class_code": "NAA 100",
    "hc_client": "Margaret T.",
    "hc_current_end": "20:00",
    "hc_current_start": "17:00",
    "hc_effective_date": "2026-04-06",
    "hc_proposed_end": "17:30",
    "hc_proposed_start": "14:30",
    "hc_reason": "SCC NAA 100 evening class",
    "hc_request_type": "shift_change",
    "hc_visit_id": "v-03",
    "hs_lastmodifieddate": "2026-03-02T09:00:00.000Z",
    "hs_object_id": "1523001",
    "pipeline": "pipeline_shift"
  },
  "createdAt": "2026-03-02T09:00:00.000Z",
  "updatedAt": "2026-03-02T09:00:00.000Z",
  "archived": false,
  "associations": {"contact_ids": ["901"], "company_ids": ["734512"]}
}
```

**7.4 update_deal → success** (PATCH /crm/v3/objects/deals/1523001; Dana approves) — body `{"properties": {"dealstage": "stage_shift_approved", "hc_decision_notes": "Approved by Dana 3/5; effective for the full NAA 100 session."}}`
```json
{
  "id": "1523001",
  "properties": {
    "amount": "0",
    "createdate": "2026-03-02T09:00:00.000Z",
    "dealname": "Jordan – Margaret T. weeknight shift change",
    "dealstage": "stage_shift_approved",
    "hc_decision_notes": "Approved by Dana 3/5; effective for the full NAA 100 session.",
    "hc_proposed_end": "17:30",
    "hc_proposed_start": "14:30",
    "hs_lastmodifieddate": "2026-03-05T09:10:00.000Z",
    "hs_object_id": "1523001",
    "pipeline": "pipeline_shift"
  },
  "createdAt": "2026-03-02T09:00:00.000Z",
  "updatedAt": "2026-03-05T09:10:00.000Z",
  "archived": false,
  "associations": {"contact_ids": ["901"], "company_ids": ["734512"]}
}
```

**7.5 search_deals → success** (POST /crm/v3/objects/deals/search; body `{"filterGroups":[{"filters":[{"propertyName":"pipeline","operator":"EQ","value":"pipeline_tuition"}]}],"sorts":[{"propertyName":"createdate","direction":"DESCENDING"}],"limit":100,"after":0}`)
```json
{
  "total": 1,
  "results": [
    {
      "id": "1523002",
      "properties": {
        "dealname": "Jordan – NAA 100 tuition support",
        "dealstage": "stage_tuition_requested",
        "pipeline": "pipeline_tuition",
        "hc_class_code": "NAA 100",
        "hc_course_cost": "750",
        "hc_requested_amount": "750",
        "hc_employment_commitment": "6 months post-certification",
        "createdate": "2026-03-05T09:15:00.000Z",
        "hs_object_id": "1523002"
      },
      "createdAt": "2026-03-05T09:15:00.000Z",
      "updatedAt": "2026-03-05T09:15:00.000Z",
      "archived": false
    }
  ],
  "paging": {"next": {"after": "1", "link": null}}
}
```

**7.6 list_tasks → success, inbox view** (GET /crm/v3/objects/tasks?view=inbox)
```json
{
  "results": [
    {
      "id": "t-2001",
      "properties": {
        "createdate": "2026-02-27T19:45:00.000Z",
        "hs_lastmodifieddate": "2026-02-27T19:45:00.000Z",
        "hs_object_id": "t-2001",
        "hs_task_body": "Follow up with Dana Reyes (scheduling coordinator) about shifting Margaret T. client visits around the SCC NAA 100 evening class and whether CareFirst offers tuition support.",
        "hs_task_priority": "HIGH",
        "hs_task_status": "NOT_STARTED",
        "hs_task_type": "CALL",
        "hs_timestamp": "1772740800000"
      },
      "createdAt": "2026-02-27T19:45:00.000Z",
      "updatedAt": "2026-02-27T19:45:00.000Z",
      "archived": false
    }
  ]
}
```
(Note: `hs_timestamp` `1772740800000` = 2026-03-05T09:00:00-05:00 = 2026-03-05T14:00:00Z.)

**7.7 update_task → success** (PATCH /crm/v3/objects/tasks/t-2001; body `{"properties":{"hs_task_status":"COMPLETED"}}`) — returns the Task with `hs_task_status` `"COMPLETED"` and refreshed `hs_lastmodifieddate`/`updatedAt`.

**7.8 log_call → success** (POST /crm/v3/objects/calls; body `{"properties":{"hs_call_body":"Spoke with Dana. Shift change approved for the NAA 100 session; she will email the tuition support pre-approval form.","hs_call_duration":"480000","hs_call_status":"COMPLETED","hs_timestamp":"1772744400000"},"associations":[{"to":{"id":"901"},"types":[{"associationCategory":"HUBSPOT_DEFINED","associationTypeId":10}]}]}`)
```json
{
  "id": "c-502",
  "properties": {
    "createdate": "2026-03-05T15:00:00.000Z",
    "hs_call_body": "Spoke with Dana. Shift change approved for the NAA 100 session; she will email the tuition support pre-approval form.",
    "hs_call_duration": "480000",
    "hs_call_status": "COMPLETED",
    "hs_lastmodifieddate": "2026-03-05T15:00:00.000Z",
    "hs_object_id": "c-502",
    "hs_timestamp": "1772744400000"
  },
  "createdAt": "2026-03-05T15:00:00.000Z",
  "updatedAt": "2026-03-05T15:00:00.000Z",
  "archived": false
}
```
(Contact→Call association type 10 is the HubSpot standard type id for Contact→Engagement.)

**7.9 list_visits → success** (workspace reference; filtered `day_of_week=Mon`)
```json
{
  "visits": [
    {"visit_id": "v-01", "client_name": "Helen W.", "day_of_week": "Mon", "start_time": "08:30", "end_time": "11:30", "service_type": "personal_care", "address": "301 Elm St", "city": "London", "weekly_hours": 3.0, "notes": null},
    {"visit_id": "v-02", "client_name": "Ralph P.", "day_of_week": "Mon", "start_time": "13:00", "end_time": "16:00", "service_type": "homemaker", "address": "214 Maple Ave", "city": "London", "weekly_hours": 3.0, "notes": null},
    {"visit_id": "v-03", "client_name": "Margaret T.", "day_of_week": "Mon", "start_time": "17:00", "end_time": "20:00", "service_type": "personal_care", "address": "87 Oak St", "city": "London", "weekly_hours": 3.0, "notes": "Conflicts with SCC NAA 100 evening class Mon-Thu"}
  ]
}
```

**7.10 get_class_details → success** (workspace reference)
```json
{
  "class": {
    "class_id": "scc-naa100-evening-2026",
    "course_code": "NAA 100",
    "course_title": "Nursing Assistant Skills I",
    "provider": "Somerset Community College (KCTCS)",
    "campus": "Laurel Campus South, London, KY",
    "session_label": "Spring 2026 Evening",
    "start_date": "2026-04-06",
    "end_date": "2026-05-29",
    "meeting_days": "Mon-Thu",
    "meeting_start_time": "17:00",
    "meeting_end_time": "21:00",
    "total_hours": 75,
    "theory_hours": 59,
    "clinical_hours": 16,
    "tuition_min": 700,
    "tuition_max": 800,
    "exam_fee_full": 95,
    "exam_fee_written": 40,
    "exam_fee_oral_written": 55,
    "textbook_required": true,
    "registration_deadline": "2026-03-27",
    "prerequisites": ["16 or older", "High school diploma or GED", "2-step TB skin test", "Background check and drug screen"],
    "contact_name": "Christy Crabtree",
    "contact_phone": "606-451-6841",
    "contact_email": "christy.crabtree@kctcs.edu",
    "source": "SCC/KCTCS NAA 100 catalog; caregiverlist.com SCC Laurel Campus South; SCC program page (via CNAProgramCompareKY seed); session dates are environment seed data"
  }
}
```

**7.11 get_tuition_support_policy → success** (workspace reference)
```json
{
  "policy": {
    "policy_id": "tuition-support-2026",
    "agency": "CareFirst Home Health",
    "program_name": "CareFirst Tuition Support Program",
    "summary": "CareFirst offers tuition support for employees taking state-approved nurse aide training (NAA 100) to become certified nursing assistants.",
    "covered_expenses": ["Course tuition (NAA 100)", "Kentucky SRNA exam fees"],
    "max_reimbursement": 750,
    "pre_approval_required": true,
    "reimbursement_conditions": ["Complete the course", "Pass the Kentucky SRNA exam", "Remain employed by CareFirst 6 months after certification"],
    "how_to_apply": "Request a pre-approval form from the scheduling coordinator or Benefits Administrator before registering for the class.",
    "contact": "Marcus Webb, Benefits Administrator",
    "source": "CareFirst Home Health Employee Handbook, 2026 (environment seed data)"
  }
}
```

**7.12 get_followup_dashboard → success** (workspace summary)
```json
{
  "current_date": "2026-03-02T09:00:00-05:00",
  "reminder": {"task_id": "t-2001", "due": "2026-03-05T09:00:00-05:00", "status": "NOT_STARTED", "priority": "HIGH", "body": "Follow up with Dana Reyes (scheduling coordinator) about shifting Margaret T. client visits around the SCC NAA 100 evening class and whether CareFirst offers tuition support."},
  "contacts": [{"id": "901", "name": "Dana Reyes", "jobtitle": "Scheduling Coordinator", "phone": "+16065550134"}, {"id": "902", "name": "Marcus Webb", "jobtitle": "Benefits Administrator", "phone": "+16065550151"}],
  "company": {"id": "734512", "name": "CareFirst Home Health", "domain": "carefirsthh.example.com"},
  "deals": {"shift_change": [{"id": "1523001", "dealname": "Jordan – Margaret T. weeknight shift change", "stage": "stage_shift_requested"}], "tuition_support": []},
  "class": {"course_code": "NAA 100", "session": "Spring 2026 Evening", "start_date": "2026-04-06", "end_date": "2026-05-29", "meeting": "Mon-Thu 17:00-21:00", "registration_deadline": "2026-03-27"},
  "class_conflicts": [
    {"visit_id": "v-03", "client_name": "Margaret T.", "day": "Mon", "time": "17:00-20:00"},
    {"visit_id": "v-05", "client_name": "Margaret T.", "day": "Tue", "time": "17:00-20:00"},
    {"visit_id": "v-08", "client_name": "Margaret T.", "day": "Wed", "time": "17:00-20:00"},
    {"visit_id": "v-10", "client_name": "Margaret T.", "day": "Thu", "time": "17:00-20:00"}
  ],
  "tuition_policy": {"offers_tuition_support": true, "max_reimbursement": 750, "pre_approval_required": true},
  "next_actions": ["Call Dana Reyes on Thu 3/5 to request the shift change and ask for the tuition support pre-approval form", "Create a Shift Change deal for Margaret T. weeknight visits", "Create a Tuition Support deal (pre-approval) before the 2026-03-27 registration deadline"]
}
```

**7.13 HubSpot error envelopes** (all HubSpot-backed tools; developers.hubspot.com)
```json
{"status": "error", "message": "Deal stage transition not allowed: requested -> scheduled", "correlationId": "6b39c2e0-9a11-4f2c-b2d3-0e1f2a3b4c5d", "category": "VALIDATION_ERROR", "errors": [{"message": "Stage transition invalid for pipeline_shift", "in": "properties", "name": "dealstage", "subCategory": "INVALID_STAGE_TRANSITION"}]}

{"status": "error", "message": "resource not found", "correlationId": "0f3d5a1b-7c9e-4b2a-9d4f-8e7c6b5a4d3e", "category": "OBJECT_NOT_FOUND"}

{"status": "error", "message": "The API key or access token provided is invalid.", "correlationId": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d", "category": "MISSING_AUTHENTICATION"}
```
Workspace reference tools (list_visits, get_visit, get_class_details, get_tuition_support_policy, get_followup_dashboard) return simpler errors: `{"error": "not_found", "message": "Visit not found."}`.