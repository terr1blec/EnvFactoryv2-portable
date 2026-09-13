## 1. Direction

**Environment: `access_request_workspace` — an IT-service-management access-request triage desk.**

Gap filled: no environment yet covers the **pre-provisioning triage stage** of identity governance — the step where already-submitted access-request tickets are validated against a catalogue of standard role templates, queued by team/status/needed-by date, escalated to a hiring manager for non-standard roles, and finally collapsed into an executable provisioning plan. This is deliberately *not* a generic ticketing system and *not* IAM admin CRUD; it is the request-fulfillment workflow that Identity Governance tools (SailPoint Identity Security Cloud, Okta Identity Governance, Microsoft Entra entitlement management) sit on top of ServiceNow-style request records.

The tool surface is grounded in four authoritative specs whose vocabularies are merged into one coherent workspace: SailPoint ISC Access Requests (requester/justification/`startDate`/`removeDate`/GRANT vs REVOKE semantics), Okta IGA Access Requests (request/request-type lifecycle, `requestStatus`, `approvals`, `actions`, `accessDuration`), Microsoft Entra entitlement management (`accessPackageAssignmentRequest` states, `approvalStage` decisions, resource-role-scope origins), and ServiceNow service-catalog tables (`sc_request`, `sc_req_item`, `sysapproval_approver`).

## 2. Overview

The workspace holds a **dated intake queue** of access-request tickets whose `needed_by` dates fall between **2026-07-01 and 2026-09-30** (workspace clock pinned to `2026-06-15T00:00:00Z`). Each ticket names a **requester contact**, the **contact the access is for**, a **hiring manager contact**, an owning **team** (assignment group), a **target system**, and a **requested role**.

The desk's core loop:

1. **Discover** — filter the queue by team and status, read the requesters/managers and target systems involved.
2. **Validate** — resolve the `(target_system, requested_role)` pair against the shipped **role templates**. A match makes the ticket *standard*; no match makes it *non-standard*.
3. **Route** — standard tickets proceed; non-standard tickets open an **approval decision** addressed to the hiring manager, who approves (ticket becomes plannable) or declines (ticket is denied).
4. **Plan** — bundle validated/approved tickets into a **provisioning plan**, whose line items are grouped by target system and carry the Okta-style fulfilment action (`ADD_USER_TO_GROUP` / `ASSIGN_APP_TO_USER` / `GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE`).
5. **Execute and verify** — run the plan, observe per-item `DELIVERED` / `DELIVERY_FAILED` outcomes, retry failures, or cancel tickets that are no longer needed.

Entities: `contact`, `target_system`, `role_template`, `access_request`, `approval_decision`, `provisioning_plan`, `plan_item`, `request_message`.

## 3. Entities

### 3.1 `contact` — requesters, access recipients, and hiring managers
Purpose: the identity records the queue references. Shape grounded in Entra `accessPackageSubject` plus Okta's user/manager attributes.
(Source: https://learn.microsoft.com/en-us/graph/api/resources/accesspackagesubject?view=graph-rest-1.0 — properties `displayName`, `email`, `id`, `objectId`, `principalName`, `subjectLifecycle`, `subjectType`; manager linkage per Okta Universal Directory user profile manager/managerId attributes, https://developer.okta.com/docs/concepts/universal-directory/)

| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^[a-fA-F\d]{24}$`, read-only | — | Okta-style 24-hex user id. |
| `display_name` | string | 1–200 | — | Display name of the subject. |
| `email` | string | RFC 5322 | — | Email address of the subject. |
| `principal_name` | string | 1–256 | `null` | Principal name (UPN), if known. |
| `object_id` | string | uuid, read-only, nullable | — | Directory object id; the stable handle. |
| `subject_type` | enum | `user`, `servicePrincipal` | `user` | Resource type of the subject. |
| `subject_lifecycle` | enum | `notDefined`, `notGoverned`, `governed` | `governed` | Lifecycle state of the subject / guest. |
| `status` | enum | `ACTIVE`, `SUSPENDED`, `DEPROVISIONED`, `LOCKED_OUT` | `ACTIVE` | Employment/account state. |
| `employee_id` | string | 1–32 | `null` | HR employee id. |
| `department` | string | 1–100 | — | Department. |
| `job_title` | string | 1–120 | `null` | Job title. |
| `team` | string | must exist in `teams` reference table | — | Owning team. |
| `manager_id` | ref `contact.id` | nullable; must not equal `id` | `null` | Hiring/line manager. NULL means "no manager on record". |
| `on_premises_security_identifier` | string | nullable | `null` | SID if known. |

### 3.2 `target_system` — the connected systems a role can live in
Purpose: the `originSystem`/`scope` side of a role assignment, and the grouping key for provisioning plans.
(Source: https://learn.microsoft.com/en-us/graph/api/resources/accesspackageresourcerolescope?view=graph-rest-1.0 — `scope.originSystem`, `scope.originId`, `scope.displayName`; SailPoint "source" with "directly connected" vs "not connected" provisioning behavior, https://documentation.sailpoint.com/saas/help/requests/index.html)

| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | slug, read-only | — | e.g. `active_directory`. |
| `name` | string | 1–100 | — | Human-readable system name. |
| `origin_system` | string | 1–64 | — | Native connector/system label used by the role catalogue. |
| `type` | enum | `DIRECTORY`, `APPLICATION`, `CLOUD`, `SAAS`, `DATABASE`, `HR` | — | System class. |
| `owner_team` | string | must exist in `teams` | — | Team that owns the connector after go-live. |
| `provisioning_connected` | boolean | — | `true` | If `false`, execution creates a manual removal/fulfilment task instead of auto-provisioning. |
| `status` | enum | `ACTIVE`, `MAINTENANCE`, `DISABLED` | `ACTIVE` | Connector health. |

### 3.3 `role_template` — the standard role catalogue
Purpose: the single source of truth for what counts as a *standard* request, what it grants, who approves it, and for how long.
(Source: Okta IGA request type create schema — `name` "user-defined unique key … can't be updated afterwards" 1–50 chars, `description` 1–2000, `ownerId` "ID of the team that administers this request type", `status` `DRAFT`/`ACTIVE`/`DISABLED`, `accessDuration` ISO-8601 single-unit duration with examples `P40D`, `PT65H`, `PT90M`, `approverType`; https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/request-types — plus SailPoint role "requestable" configuration, https://documentation.sailpoint.com/saas/help/requests/config_ap_roles.html)

| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^[a-fA-F\d]{24}$`, read-only | — | Template id. |
| `name` | string | 1–50, unique, immutable after create | — | Unique key, e.g. `snowflake-data-analyst-prod`. |
| `display_name` | string | 1–120 | — | Catalogue label shown to triagers. |
| `description` | string | 1–2000 | — | What the role grants and why it exists. |
| `target_system_id` | ref `target_system.id` | required | — | System the role is provisioned into. |
| `role_name` | string | 1–120 | — | Role as named in the target system. |
| `origin_id` | string | 1–120 | — | Native role/group/entitlement id in the origin system. |
| `scope_display_name` | string | 1–120 | — | Scope the role is granted at (e.g. `Production`). |
| `team` | string | must exist in `teams` | — | Team the request routes to. |
| `owner_id` | ref `contact.id` | required | — | Team administrator / resource owner. |
| `status` | enum | `DRAFT`, `ACTIVE`, `DISABLED` | `DRAFT` | Lifecycle. Only `ACTIVE` templates validate requests. |
| `requestable` | boolean | — | `true` | Whether the item may be requested at all. |
| `approval_required` | boolean | — | `false` | Whether a match still needs an explicit decision. |
| `approver_type` | enum | `NONE`, `MANAGER`, `RESOURCE_OWNER` | `NONE` | Who decides when approval is needed. |
| `access_duration` | string (ISO-8601 duration) | single unit only: `D`, `H`, `M` — mixes/`W`/`M`-month/`Y` rejected | `null` | Standing vs time-bound access, e.g. `P40D`. |
| `entitlement_bundle` | array[string] | 0–25 entries | `[]` | Entitlements conferred (SailPoint entitlements / Okta entitlement bundle). |
| `fulfillment_action` | enum | `ADD_USER_TO_GROUP`, `ASSIGN_APP_TO_USER`, `GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE` | derived | Action executed in the target system. |
| `created` / `last_updated` | datetime | ISO-8601 UTC, read-only | — | Audit fields. |

### 3.4 `access_request` — a submitted request ticket
Purpose: the queue record. Combines a ServiceNow-ish ticket (`number`, `requested_for`, `due_date`, `assignment group`) with Okta/SailPoint request semantics.
(Sources: Okta Request resource — `id` 24 chars, `subject` 1–250, `requesterUserIds`, `requestStatus` enum `OPEN`/`PENDING`/`RESOLVED`/`LOCKED`, `resolved` nullable date-time that "may transition from having a value to null if the request is reopened", `created`, `lastUpdated`, `createdBy`, `lastUpdatedBy`, https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/requests; SailPoint `justification`, `accessRequestType` GRANT_ACCESS/REVOKE_ACCESS, `startDate`/`removeDate` "must be a future date-time, in the UTC timezone", https://developer.sailpoint.com/docs/api/create-access-request-v-1; ServiceNow `sc_req_item.due_date` "auto populated with a date 30 days from creating the request", `sc_request.requested_for` → User reference, `sc_request.requested_date`, `sysapproval_approver.approver`, https://support.ucsd.edu/its?id=kb_article_view&sysparm_article=KB0034480)

| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^[a-fA-F\d]{24}$`, read-only | — | Request id. |
| `number` | string | `^RITM\d{7}$`, unique, read-only | — | Ticket number (ServiceNow RITM convention). |
| `subject` | string | 1–250 | — | Short request subject. |
| `request_type` | enum | `GRANT_ACCESS`, `REVOKE_ACCESS` | `GRANT_ACCESS` | Grant vs revoke. |
| `requester_id` | ref `contact.id` | required | — | Who submitted the ticket. |
| `requested_for_id` | ref `contact.id` | required | — | Who receives the access. |
| `hiring_manager_id` | ref `contact.id` | required for non-standard routing | derived from `requested_for.manager_id` | Approver of record. |
| `team` | string | must exist in `teams` | derived | Owning/assignment team. |
| `target_system_id` | ref `target_system.id` | required | — | Requested system. |
| `requested_role` | string | 1–120 | — | Role as the requester named it. |
| `needed_by` | date | `2026-07-01` … `2026-09-30` | `created + 30 days` | Business due date. |
| `justification` | string | 1–1000 | `null` | Requester's business justification. |
| `status` | enum | `SUBMITTED`, `VALIDATED`, `PENDING_APPROVAL`, `DENIED`, `PLANNED`, `PROVISIONING`, `PROVISIONED`, `PROVISIONING_FAILED`, `CANCELED` | `SUBMITTED` | Triage state. |
| `request_status` | enum | `OPEN`, `PENDING`, `RESOLVED`, `LOCKED` | derived | Coarse lifecycle mirror (Okta vocabulary). |
| `validation` | object | see 3.5, read-only | `null` | Template-match result. |
| `template_id` | ref `role_template.id` | nullable | `null` | Matched template once validated. |
| `remove_date` | datetime | future UTC, nullable | derived from `template.access_duration` | Sunset date-time on the assignment. |
| `start_date` | datetime | future UTC, nullable; GRANT only | `null` | Sunrise date-time; rejected on REVOKE. |
| `plan_id` | ref `provisioning_plan.id` | nullable | `null` | Plan the ticket was folded into. |
| `created` / `last_updated` / `resolved` | datetime | ISO-8601 UTC, read-only | `null` for `resolved` | Audit fields. |

### 3.5 Validation result (embedded object)
Per-request verdict produced by the validation tools.

| field | type | description |
|---|---|---|
| `result` | enum `STANDARD`, `NON_STANDARD`, `REJECTED` | Verdict. |
| `matched_template_id` | string/null | Matching `ACTIVE` + `requestable` template. |
| `issues` | array[enum] | Zero or more of `NO_MATCHING_TEMPLATE`, `TEMPLATE_NOT_ACTIVE`, `TEMPLATE_NOT_REQUESTABLE`, `TARGET_SYSTEM_DISABLED`, `SUBJECT_NOT_ACTIVE`, `SELF_REQUEST_FOR_OTHERS_DISALLOWED`, `DUPLICATE_REQUEST`, `REVOKE_OF_BIRTHRIGHT_ACCESS`, `REVOKE_NOT_MANAGER_OF_RECORD`, `START_DATE_ON_REVOKE`, `NEEDED_BY_IN_PAST`, `NEEDED_BY_OUT_OF_WINDOW`, `HIRING_MANAGER_MISSING`. |
| `requires_approval` | boolean | True when non-standard, or standard with `approval_required=true`. |
| `approver_type` | enum/null | `MANAGER` or `RESOURCE_OWNER`. |
| `validated_at` | datetime | ISO-8601 UTC. |

Issue reasons are grounded in the sources: `NO_MATCHING_TEMPLATE` (Okta request types define *which resources may be requested at all*, https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/request-types); `DUPLICATE_REQUEST` (SailPoint: "If you use this API to request access that an identity already has … the API will cancel the request as a duplicate", https://developer.sailpoint.com/docs/api/create-access-request-v-1); `REVOKE_OF_BIRTHRIGHT_ACCESS` and `REVOKE_NOT_MANAGER_OF_RECORD` (SailPoint: "You cannot use an access request to revoke access from an identity if that access has been granted by role membership or by birthright provisioning. … Only manager can request to revoke access for their directly managed employees."); `START_DATE_ON_REVOKE` ("You cannot specify a 'startDate' in a REVOKE_ACCESS request").

### 3.6 `approval_decision` — a decision owed on one ticket
Purpose: the routed-to-hiring-manager decision object.
(Source: Microsoft Graph `approvalStage` — `displayName`, `justification`, `reviewResult` `NotReviewed`/`Approved`/`Denied`, `reviewedBy`, `reviewedDateTime`, `status` `InProgress`/`Initializing`/`Completed`/`Expired`, `assignedToMe`, https://learn.microsoft.com/en-us/graph/api/resources/approvalstage?view=graph-rest-1.0; ServiceNow `sysapproval_approver.approver` / `due_date` / `expected_start` / `state`, https://support.ucsd.edu/its?id=kb_article_view&sysparm_article=KB0034480)

| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | read-only | — | Decision id. |
| `access_request_id` | ref `access_request.id` | required, one open decision per request | — | Ticket being decided. |
| `display_name` | string | 1–120 | e.g. `Hiring manager approval` | Stage label. |
| `stage_order` | integer | ≥ 1 | `1` | Serial order (Okta: approvals are serial, ≤ 5). |
| `approver_id` | ref `contact.id` | required | `request.hiring_manager_id` | Deciding contact. |
| `fallback_approver_id` | ref `contact.id` | nullable | template `owner_id` | Used when the manager has no record/never responds. |
| `status` | enum | `InProgress`, `Initializing`, `Completed`, `Expired` | `Initializing` | Stage status. |
| `review_result` | enum | `NotReviewed`, `Approved`, `Denied` | `NotReviewed` | Decision. |
| `justification` | string | 1–1000, required when `review_result != NotReviewed` | `null` | Manager's rationale. |
| `reviewed_by` | ref `contact.id` | nullable | `null` | Reviewer identity. |
| `reviewed_date_time` | datetime | nullable | `null` | Decision timestamp. |
| `due_date` | date | within SLA window | `created + 5 days` | Decision deadline. |
| `assigned_to_me` | boolean | read-only | — | True when the caller is the assigned approver. |

### 3.7 `provisioning_plan` and `plan_item`
Purpose: the grouped, executable outcome of triage.
(Source: Entra `accessPackageAssignmentRequest.state` enum `submitted`, `pendingApproval`, `delivering`, `delivered`, `deliveryFailed`, `denied`, `scheduled`, `canceled`, `partiallyDelivered`, https://learn.microsoft.com/en-us/graph/api/resources/accesspackageassignmentrequest?view=graph-rest-1.0; SailPoint approval-state vocabulary "Completed, Canceled, or Denied, as well as requests with Not All Items Provisioned or Provisioning Failed", https://documentation.sailpoint.com/saas/help/requests/approvals_admin.html; Okta request `actions[].action` enum, https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/requests)

`provisioning_plan`

| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | read-only | — | Plan id. |
| `name` | string | 1–120 | generated `PLAN-2026-W{nn}-{seq}` | Plan label. |
| `state` | enum | `DRAFT`, `EXECUTING`, `COMPLETED`, `PARTIAL`, `FAILED`, `CANCELED` | `DRAFT` | Plan lifecycle. |
| `created` | datetime | ISO-8601 UTC | now | Creation time. |
| `created_by` | ref `contact.id` | required | caller | Triager who built the plan. |
| `item_count` | integer | ≥ 1 | derived | Line items. |
| `systems` | array[string] | derived | — | Distinct target systems (grouping key). |
| `window_start` / `window_end` | date | within 2026-07-01…2026-09-30 | min/max of item `needed_by` | Coverage window. |

`plan_item`

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | read-only | Line item id. |
| `plan_id` | ref `provisioning_plan.id` | required | Parent plan. |
| `access_request_id` | ref `access_request.id` | required, unique across active plans | Source ticket. |
| `contact_id` | ref `contact.id` | required | Recipient. |
| `target_system_id` | ref `target_system.id` | required | Grouping key. |
| `template_id` | ref `role_template.id` | nullable | Matched standard template (null ⇒ manager-approved exception). |
| `role_name` | string | required | Role to grant/revoke. |
| `action` | enum | `ADD_USER_TO_GROUP`, `ASSIGN_APP_TO_USER`, `GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE` | Fulfilment action. |
| `status` | enum | `PENDING`, `DELIVERING`, `DELIVERED`, `DELIVERY_FAILED`, `SKIPPED` | Per-item outcome. |
| `needed_by` | date | required | Due date carried from the ticket. |
| `remove_date` | datetime | nullable | Sunset date-time. |
| `delivered_date_time` | datetime | nullable | Completion time. |
| `status_detail` | string | nullable | Failure text, e.g. `Delayed provisioning due to an existing provisioning request for creating an account on the same source with the same nativeId.` (SailPoint troubleshooting message, https://documentation.sailpoint.com/saas/help/requests/index.html). |

### 3.8 `request_message`
Purpose: audit-visible context added to a ticket (e.g. "escalating to hiring manager because role is non-standard").
(Source: Okta "Create a Message for a Request" — `message` 1–5000 chars, "Newline can be specified by characters `\n`. Message will be visible for all users who can view the request", authored as "Sent via API", https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/requests)

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | read-only | Message id. |
| `access_request_id` | ref `access_request.id` | required | Parent ticket. |
| `message` | string | 1–5000 | Body. |
| `author_id` | ref `contact.id` | required | Author. |
| `created` | datetime | ISO-8601 UTC | Timestamp. |

## 4. Tools

20 tools. Naming `snake_case`. Auth model: a single bearer token; every response carries `X-Rate-Limit-Limit`, `X-Rate-Limit-Remaining`, `X-Rate-Limit-Reset` headers and list responses carry a `Link` header with `self`/`next` (Okta list-request contract, https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/requests).

### Discovery

**1. `list_contacts`** — *find the requesters, recipients, and hiring managers referenced by the queue.*
Params: `team` (string, null), `manager_id` (string, null), `status` (enum, null), `subject_lifecycle` (enum, null), `limit` (int, default 20, 1–200), `after` (string, null), `order_by` (string, null, `%20asc`/`%20desc` suffix).
Behavior: filtered list of `contact`. `after` is the opaque cursor from a prior page.
Returns: `{ "data": [contact…], "_links": { "self": {...}, "next": {...} } }` (Okta list envelope).
Errors: 400 invalid filter, 401 unauthenticated, 429 rate-limited (`Retry-After`).

**2. `get_contact`** — *resolve one requester/manager before routing a decision.*
Params: `contact_id` (string, required).
Returns: single `contact`; includes `manager` expansion when resolvable. 404 when unknown.

**3. `list_target_systems`** — *discover valid target systems and whether they auto-provision.*
Params: `status` (enum, null), `type` (enum, null), `owner_team` (string, null).
Returns: `{ "data": [target_system…] }`. 400/401/429.

**4. `list_role_templates`** — *the standard-role catalogue; the reference used by validation.*
Params: `target_system_id` (string, null), `team` (string, null), `status` (enum, null), `requestable` (boolean, null), `applicable_to_needed_by` (date, null — only templates that were `ACTIVE` on that date), `limit` (int, 20), `after` (string, null).
Returns: `{ "data": [role_template…], "_links": {...} }`.
Errors: 400 invalid enum, 401, 429.

**5. `get_role_template`** — *inspect one template, including its approval rule and duration.*
Params: `template_id` (string, required).
Returns: single `role_template`. 404 when unknown or `DISABLED` (returned with `status` so the caller can explain the rejection).

### Queue

**6. `list_access_requests`** — *filter the July–September 2026 queue by team and status (the primary use case).*
Params: `team` (string, null), `status` (enum, null), `request_status` (enum, null), `target_system_id` (string, null), `requested_for_id` (string, null), `requester_id` (string, null), `needed_by_from` (date, null), `needed_by_to` (date, null), `limit` (int, 20, 1–200), `after` (string, null), `order_by` (string, null — `needed_by%20asc`, `created%20desc`, `lastUpdated%20desc`).
Behavior: returns the **sparse** ticket projection (subject, requesters, status, needed_by, team, target system, requested role) — mirroring Okta's abbreviated list representation which is intentionally smaller than the single-resource read.
Returns (Okta envelope, sparse items): `{ "data": [ { "id", "number", "subject", "requester_ids", "requested_for_id", "team", "target_system_id", "requested_role", "needed_by", "status", "request_status" }… ], "_links": { "self": {...}, "next": {...} } }`.
Errors: 400 (unparsable filter / unknown status), 401, 403, 429.

**7. `get_access_request`** — *full ticket, incl. validation result, approvals and actions.*
Params: `access_request_id` (string, required).
Returns: single `access_request` with embedded `validation`, `approvals[]`, `actions[]`, `messages[]`, `_links.requestType` and `_links.self` — the "full representation" that "returns more information than the abbreviated representation in a List all requests operation".
Errors: 404 unknown id, 401, 403.

**8. `summarize_queue`** — *verify a filter and size the work: counts by team × status over a date window.*
Params: `needed_by_from` (date, default `2026-07-01`), `needed_by_to` (date, default `2026-09-30`), `team` (string, null).
Returns: `{ "window": {"from","to"}, "total": int, "by_team": [ { "team", "total", "by_status": {"SUBMITTED": n, "VALIDATED": n, "PENDING_APPROVAL": n, "PLANNED": n, "PROVISIONED": n, "DENIED": n, "CANCELED": n} } ], "at_risk": int }`. `at_risk` counts tickets whose `needed_by` is within 3 days of the fixed clock.
Errors: 400 (window outside 2026-07-01…2026-09-30), 401, 403, 429.

### Validation

**9. `validate_access_request`** — *check one ticket's requested role against the role templates.*
Params: `access_request_id` (string, required).
Behavior: resolves `(target_system_id, requested_role)` against `ACTIVE` + `requestable` templates (name, `role_name`, or `origin_id` match, case-insensitive, trimmed). On match → `validation.result = STANDARD`, `template_id` set, `status → VALIDATED` unless the template demands approval, in which case `status → PENDING_APPROVAL` and an `approval_decision` is opened (approver = `MANAGER` → `hiring_manager_id`; `RESOURCE_OWNER` → template `owner_id`). On no match → `NON_STANDARD` + `NO_MATCHING_TEMPLATE` → `status → PENDING_APPROVAL` with `approver_id = hiring_manager_id`. Rejections (`REJECTED`) leave the ticket in `SUBMITTED` with `issues[]` populated.
Returns: `{ "access_request_id", "validation": validation_result, "status", "approval_decision": approval_decision|null, "request": sparse_access_request }`.
Errors: 400 (ticket not in `SUBMITTED`), 404, 409 (ticket already has an open approval decision), 422 (no hiring manager on record and no fallback — `HIRING_MANAGER_MISSING`), 401/403/429.

**10. `validate_access_requests`** — *validate a whole filtered slice of the queue in one pass.*
Params: `team` (string, null), `status` (enum, default `SUBMITTED`), `needed_by_from` (date, null), `needed_by_to` (date, null), `access_request_ids` (array[string], null — explicit ids instead of a filter), `dry_run` (boolean, default `false`).
Behavior: per-ticket validation exactly as tool 9; `dry_run=true` computes verdicts without mutating state. Tickets already `VALIDATED`/`PLANNED`/`PROVISIONED` are skipped and reported as `skipped`.
Returns: `{ "dry_run": bool, "processed": int, "results": [ {"access_request_id","number","requested_role","target_system_id","result","issues","status_after"} ], "skipped": [ {"access_request_id","reason"} ] }`.
Errors: 400 (neither filter nor ids supplied), 401, 403, 429.

### Approval routing

**11. `route_for_approval`** — *create the decision put in front of the hiring manager for a non-standard (or approval-required) role.*
Params: `access_request_id` (string, required), `approver_id` (string, default `null` → the ticket's `hiring_manager_id`), `fallback_approver_id` (string, default template `owner_id`), `display_name` (string, default `"Hiring manager approval"`), `stage_order` (int, default 1, 1–5), `due_date` (date, default `today + 5`).
Behavior: requires `status = SUBMITTED` with `validation.result ∈ {NON_STANDARD}` or STANDARD-with-approval; otherwise 409. Sets `status → PENDING_APPROVAL`, records the reason as a `request_message` when the role was non-standard, and refuses self-approval (`approver_id == requester_id` → 422, since "SailPoint does not normally permit a person to approve their own access request", https://www.solution2pass.com/Identity-Security-Administrator-questions.html).
Returns: `{ "approval_decision": approval_decision, "request_status": "PENDING" }`.
Errors: 400/404/409/422/429.

**12. `list_pending_approvals`** — *the hiring manager's inbox.*
Params: `approver_id` (string, null — defaults to the caller), `status` (enum, default `InProgress`), `due_before` (date, null), `limit` (int, 20), `after` (string, null).
Returns: `{ "data": [ { "approval_decision": {...}, "request": sparse_access_request, "requested_role", "target_system_id", "needed_by" }… ], "_links": {...} }`.
Errors: 400/401/403/429.

**13. `decide_approval`** — *approve or decline a routed non-standard role.*
Params: `approval_id` (string, required), `review_result` (enum `Approved` | `Denied`, required), `justification` (string, required, 1–1000).
Behavior: only valid while `status = InProgress` (state machine, below). `Approved` → stage `Completed`, `review_result=Approved`, ticket `status → VALIDATED`, and `template_id` stays `null` marking a manager-approved exception (the plan line will then carry `template_id: null`). `Denied` → stage `Completed`, ticket `status → DENIED`, `resolved = now`, `request_status → RESOLVED`; no plan item is created.
Returns: `{ "approval_decision": approval_decision, "access_request": sparse_access_request }`.
Errors: 400 (missing justification), 404, 409 (`status` is `Completed`/`Expired`), 422 (caller is not the assigned approver and not an admin), 401/403/429.

### Provisioning

**14. `create_provisioning_plan`** — *group validated/approved tickets into one executable plan.*
Params: `access_request_ids` (array[string], required, ≥ 1), `name` (string, default generated `PLAN-2026-W{nn}-{seq}`), `include_non_standard_approved` (boolean, default `false` — when `false`, tickets that were approved only as exceptions are rejected).
Behavior: only tickets with `status = VALIDATED` are eligible; each must have no other active `plan_id`. Line items inherit `target_system_id`, `role_name`, `needed_by`, `remove_date`, and `action` (from `template.fulfillment_action`, or `GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE` as the conservative default for a manager-approved exception). Items are grouped by `target_system_id` in the response. Ticket `status → PLANNED`.
Returns: `{ "plan": provisioning_plan, "items_by_system": { "<target_system_id>": [ plan_item… ] }, "warnings": [ {"access_request_id","code","message"} ] }`. Warning codes include `NEEDED_BY_AT_RISK` (needed_by inside 3 days) and `SYSTEM_NOT_CONNECTED` (manual fulfilment task will be created).
Errors: 400 (empty list / duplicate ids), 404 unknown id, 409 (a ticket is not `VALIDATED` or already planned), 401/403/429.

**15. `list_provisioning_plans`** — *track plans across the window.*
Params: `state` (enum, null), `created_from` (date, null), `created_to` (date, null), `limit` (int, 20), `after` (string, null).
Returns: `{ "data": [provisioning_plan…], "_links": {...} }`.

**16. `get_provisioning_plan`** — *inspect a plan and its per-system line items before or after execution.*
Params: `plan_id` (string, required), `group_by_system` (boolean, default `true`).
Returns: `{ "plan": provisioning_plan, "items": [plan_item…] | "items_by_system": {...}, "summary": { "PENDING": n, "DELIVERING": n, "DELIVERED": n, "DELIVERY_FAILED": n, "SKIPPED": n } }`.
Errors: 404/401/403.

**17. `execute_provisioning_plan`** — *push the plan; the effects verifier.*
Params: `plan_id` (string, required), `dry_run` (boolean, default `false`).
Behavior: requires `state = DRAFT`; refuses if any member ticket still has an open approval decision (409). Sequentially moves items `PENDING → DELIVERING → DELIVERED | DELIVERY_FAILED`; a `target_system.provisioning_connected = false` or `MAINTENANCE` system yields `DELIVERY_FAILED` with a manual-task `status_detail`. Tickets move `PLANNED → PROVISIONING → PROVISIONED | PROVISIONING_FAILED`; `resolved` and `request_status = RESOLVED` are set on full success. Plan state aggregates: all delivered ⇒ `COMPLETED`; some failed ⇒ `PARTIAL`; all failed ⇒ `FAILED`.
Returns: `{ "plan": provisioning_plan, "items": [plan_item…], "delivered": int, "failed": int, "manual_tasks_created": int }`.
Errors: 400 (plan not `DRAFT`), 404, 409 (open approval decision on a member ticket), 401/403/429.

**18. `retry_plan_item`** — *recovery: re-drive a failed line item.*
Params: `plan_id` (string, required), `plan_item_id` (string, required).
Behavior: only `DELIVERY_FAILED` items; on success the item becomes `DELIVERED`, the parent ticket `PROVISIONED`, and the plan recomputed (`PARTIAL → COMPLETED` when nothing is left failed). Mirrors Entra's "Reprocess: Automatically retry a user's request for access to an access package" (https://learn.microsoft.com/en-us/graph/api/resources/accesspackageassignmentrequest?view=graph-rest-1.0).
Returns: `{ "plan_item": plan_item, "plan": provisioning_plan }`.
Errors: 400 (item not `DELIVERY_FAILED`), 404, 409, 429.

**19. `cancel_access_request`** — *recovery: withdraw a ticket that is no longer needed.*
Params: `access_request_id` (string, required), `reason` (string, required, 1–500).
Behavior: permitted only while `status ∈ {SUBMITTED, VALIDATED, PENDING_APPROVAL}` and only while the ticket is not inside an `EXECUTING` plan; cancels any open `approval_decision` (`status → Expired`), sets `status → CANCELED`, `request_status → RESOLVED`, `resolved = now`. Canceling a `PROVISIONED` ticket is rejected (revoke path required) — grounded in the Okta request lifecycle that keeps requests actionable only in `OPEN`/`PENDING` (https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/requests) and Entra's requirement that a request be "in a cancelable state".
Returns: `{ "access_request": sparse_access_request, "canceled_approval_ids": [string…] }`.
Errors: 400 (non-cancelable state), 404, 409 (ticket is inside an executing plan), 401/403/429.

**20. `add_request_comment`** — *leave auditable context on a ticket (why it was escalated, when it was declined).*
Params: `access_request_id` (string, required), `message` (string, required, 1–5000; `\n` allowed).
Returns: `{ "request_message": request_message }` (201).
Errors: 400 (empty/oversize), 404, 401/403/429.

**Representative source operations deliberately excluded as redundant or peripheral:** Okta request-**type** create/update/publish/unpublish/delete and `request types` list (the catalogue is shipped as reference data, not mutated in this workspace); Okta `Retrieve a request`-adjacent link traversal and `preferences`; SailPoint role/access-profile/entitlement **CRUD** (`create-role`, `create-access-profile`), `update-public-identity-config`, accounts-selection API, Search API, `list-administrators-access-request-status`; Entra catalog/access-package/`accessPackageResourceRoleScope` CRUD, `accessPackageAssignment` delete, `filterByCurrentUser` aliases, `resume` (custom-extension callback), connected-organization management; ServiceNow generic Table API CRUD across `incident`/`problem`/`change_request`, `sc_task` internal plumbing, Order Guide/`order_now`, and the transfer fields (`u_transferred_from_incident` etc.).

## 5. State & Rules

**5.1 Ticket state machine** (`access_request.status`), with the coarse Okta `request_status` projection in brackets:

```
SUBMITTED            [OPEN]
 ├─ validate → VALIDATED            [OPEN]      (standard match, or approval already granted)
 ├─ validate → PENDING_APPROVAL     [PENDING]   (non-standard, or template demands approval)
 ├─ validate → SUBMITTED w/ issues  [OPEN]      (REJECTED — nothing mutated)
 └─ cancel   → CANCELED             [RESOLVED]
PENDING_APPROVAL     [PENDING]
 ├─ decide(Approved) → VALIDATED    [PENDING]
 ├─ decide(Denied)   → DENIED       [RESOLVED]
 └─ cancel           → CANCELED     [RESOLVED]
VALIDATED            [PENDING]
 ├─ add to plan      → PLANNED      [PENDING]
 └─ cancel           → CANCELED     [RESOLVED]
PLANNED              [PENDING]
 └─ execute plan     → PROVISIONING [PENDING]
PROVISIONING         [PENDING]
 ├─ item DELIVERED   → PROVISIONED          [RESOLVED]
 └─ item FAILED      → PROVISIONING_FAILED  [OPEN]
PROVISIONING_FAILED  [OPEN]
 └─ retry_plan_item → PROVISIONED           [RESOLVED]
```
Enforced invariants: no transition out of `DENIED`, `CANCELED`, or `PROVISIONED`; `resolved` is set exactly when entering `DENIED`, `CANCELED`, or `PROVISIONED`, and cleared on reopen (matching Okta's "property may transition from having a value to null if the request is reopened"); every mutation bumps `last_updated`.

**5.2 Validation rules.**
- A ticket is *standard* iff `(target_system_id, requested_role)` resolves to a template with `status = ACTIVE` and `requestable = true`. `DRAFT` ⇒ `TEMPLATE_NOT_ACTIVE`; `DISABLED` or mismatched system ⇒ `NO_MATCHING_TEMPLATE` (non-standard ⇒ manager approval).
- `target_system.status = DISABLED` ⇒ `TARGET_SYSTEM_DISABLED` ⇒ `REJECTED` (never routable).
- `requested_for.status ≠ ACTIVE` ⇒ `SUBJECT_NOT_ACTIVE` ⇒ `REJECTED`.
- Duplicate suppression: `(requested_for_id, target_system_id, requested_role)` already present in `SUBMITTED`/`VALIDATED`/`PENDING_APPROVAL`/`PLANNED` ⇒ `DUPLICATE_REQUEST` ⇒ `REJECTED`.
- `REVOKE_ACCESS`: `start_date` present ⇒ `START_DATE_ON_REVOKE`; revocation of a role granted by role membership/birthright ⇒ `REVOKE_OF_BIRTHRIGHT_ACCESS`; requester not the `requested_for` manager ⇒ `REVOKE_NOT_MANAGER_OF_RECORD`.
- Non-standard routing validity: `requested_for.manager_id` must be non-null and must equal `hiring_manager_id`; otherwise `HIRING_MANAGER_MISSING` and the decision is opened on `fallback_approver_id` (the template/system owner).

**5.3 Approval rules.**
- Serial stages only; approval is not actionable until the previous stage is `Completed`; a `Denied` terminates the request and makes later stages non-actionable (Okta: "An approval denial terminates the request and no subsequent approvals are actionable").
- Self-approval is forbidden (`requester_id == approver_id` ⇒ 422).
- A stage left `InProgress` past `due_date` escalates to `fallback_approver_id`; a stage still undecided after `approval_timeout_days` (default **90**, SailPoint's default auto-deny window, configurable down) becomes `Expired` and the ticket is `DENIED` — the workspace clock is 2026-06-15, so any decision created before 2026-03-17 and still open is pre-expired seed data.
- One open decision per ticket at a time.

**5.4 Plan rules & temporal rules.**
- Only `VALIDATED` tickets enter a plan; a ticket may belong to at most one non-terminal plan.
- Plan items are grouped by `target_system_id`; execution respects that grouping (one pass per system).
- Execution requires plan `state = DRAFT` and zero open approval decisions across member tickets.
- `needed_by` must fall in **2026-07-01 … 2026-09-30**; default when omitted is `created + 30 days` (the ServiceNow `sc_req_item.due_date` convention). `needed_by < clock` ⇒ `NEEDED_BY_IN_PAST` ⇒ rejected at validation; `needed_by` within 3 days of the clock ⇒ `NEEDED_BY_AT_RISK` warning at plan time.
- Time-bound access: when `template.access_duration` is set, `remove_date = delivered_date_time + duration` using ISO-8601 single-unit durations only (`P40D`, `PT65H`, `PT90M`); mixed or week/month/year units are invalid. `remove_date` and `start_date` must be future UTC instants.
- `target_system.provisioning_connected = false` ⇒ plan execution records `DELIVERY_FAILED` or a manual task rather than auto-provisioning (SailPoint's "manual task to remove this access is created and assigned to the source owner" behavior).

**5.5 Cross-entity rules.**
- `team` on a ticket must exist in `teams`; a non-standard ticket is routed to the team that owns the closest matching template if one exists, else the ticket's `team`; unresolved ⇒ escalation as if the role were absent.
- `hiring_manager_id` defaults to `requested_for.manager_id` at intake; changing `requested_for_id` re-derives it unless explicitly overridden.
- Deleting/deprovisioning a `contact` does not delete tickets; open tickets for a `DEPROVISIONED` contact are auto-canceled with reason `subject_deprovisioned`.
- A `role_template` that becomes `DISABLED` does not invalidate already-`VALIDATED` tickets or plan items (they keep their `template_id`), but a re-`validate` of a `SUBMITTED` ticket against it fails.
- Every state-changing tool emits a `request_message` audit entry.

## 6. Reference Data

### 6.1 `teams` (assignment groups) — 16 entries
| id | name | owns templates for |
|---|---|---|
| `iam_operations` | Identity & Access Management | Okta, AD privileged groups |
| `it_service_desk` | IT Service Desk | AD Tier-1 groups, Zoom |
| `finance_systems` | Finance Systems | Oracle Fusion, Coupa, SAP |
| `people_tech` | People Technology | Workday, Greenhouse |
| `data_platform` | Data Platform | Snowflake, Databricks |
| `platform_engineering` | Platform Engineering | GitHub Enterprise, AWS |
| `security_operations` | Security Operations | SIEM, PAM |
| `sales_operations` | Sales Operations | Salesforce, HubSpot |
| `marketing_ops` | Marketing Operations | Marketo, Adobe |
| `legal_systems` | Legal Systems | DocuSign, Box Legal |
| `supply_chain_it` | Supply Chain IT | SAP Ariba, Blue Yonder |
| `clinical_systems` | Clinical Systems | Epic, Cerner |
| `network_operations` | Network Operations | Cisco ISE, SolarWinds |
| `endpoint_engineering` | Endpoint Engineering | Jamf, Intune |
| `integrations` | Integrations & Middleware | MuleSoft, Kafka |
| `corporate_services` | Corporate Services | Confluence, ServiceNow |

### 6.2 `target_systems` — 15 entries
| id | name | origin_system | type | owner_team | provisioning_connected |
|---|---|---|---|---|---|
| `active_directory` | Active Directory | `ActiveDirectory` | DIRECTORY | `it_service_desk` | true |
| `okta` | Okta | `Okta` | CLOUD | `iam_operations` | true |
| `snowflake` | Snowflake | `Snowflake` | DATABASE | `data_platform` | true |
| `salesforce` | Salesforce | `Salesforce` | SAAS | `sales_operations` | true |
| `workday` | Workday | `Workday` | HR | `people_tech` | true |
| `servicenow` | ServiceNow | `ServiceNow` | SAAS | `corporate_services` | true |
| `github_enterprise` | GitHub Enterprise | `GitHub` | SAAS | `platform_engineering` | true |
| `aws_iam` | AWS IAM | `AWS` | CLOUD | `platform_engineering` | true |
| `azure_entra` | Microsoft Entra ID | `AzureAD` | DIRECTORY | `iam_operations` | true |
| `sharepoint_online` | SharePoint Online | `SharePoint` | SAAS | `corporate_services` | true |
| `oracle_fusion` | Oracle Fusion Cloud ERP | `OracleFusion` | APPLICATION | `finance_systems` | true |
| `sap_erp` | SAP S/4HANA | `SAP` | APPLICATION | `supply_chain_it` | false |
| `coupa` | Coupa Procurement | `Coupa` | SAAS | `finance_systems` | true |
| `jira_cloud` | Jira Cloud | `Jira` | SAAS | `integrations` | true |
| `epic_hip` | Epic Hyperspace | `Epic` | APPLICATION | `clinical_systems` | false |

### 6.3 `role_templates` — 18 seeded standard templates
Format: `name` | `display_name` | target system | `role_name` | team | `approval_required`/`approver_type` | `access_duration` | `fulfillment_action`
1. `ad-tier1-helpdesk` | AD Tier-1 Helpdesk Group | Active Directory | `GG-IT-Helpdesk-Tier1` | it_service_desk | false/NONE | null | ADD_USER_TO_GROUP
2. `ad-finance-share-readonly` | AD Finance Share Read-Only | Active Directory | `GG-FIN-Share-RO` | finance_systems | true/MANAGER | P40D | ADD_USER_TO_GROUP
3. `okta-group-admin-privileged` | Okta Group Admin (Privileged) | Okta | `APP_ADMIN` | iam_operations | true/RESOURCE_OWNER | PT65H | ASSIGN_APP_TO_USER
4. `entra-app-owner-tier2` | Entra App Owner (Tier 2) | Microsoft Entra ID | `Application Administrator` | iam_operations | true/RESOURCE_OWNER | P40D | ASSIGN_APP_TO_USER
5. `snowflake-data-analyst-prod` | Snowflake Data Analyst (Prod) | Snowflake | `ANALYST_PROD_RO` | data_platform | false/NONE | null | GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE
6. `snowflake-reader-dev` | Snowflake Reader (Dev) | Snowflake | `READER_DEV_RO` | data_platform | false/NONE | null | GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE
7. `salesforce-sales-ops-user` | Salesforce Sales Ops User | Salesforce | `Sales_Ops_Standard` | sales_operations | false/NONE | null | ASSIGN_APP_TO_USER
8. `salesforce-report-builder` | Salesforce Report Builder | Salesforce | `Report_Builder` | sales_operations | true/RESOURCE_OWNER | P40D | ASSIGN_APP_TO_USER
9. `workday-hr-partner` | Workday HR Partner | Workday | `HR_PARTNER_SECURITY_GROUP` | people_tech | true/MANAGER | null | GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE
10. `servicenow-itsm-agent` | ServiceNow ITSM Agent | ServiceNow | `itil` | corporate_services | false/NONE | null | ASSIGN_APP_TO_USER
11. `github-org-member` | GitHub Enterprise Org Member | GitHub Enterprise | `org-member` | platform_engineering | false/NONE | null | ADD_USER_TO_GROUP
12. `github-repo-admin` | GitHub Repo Admin | GitHub Enterprise | `repo-admin` | platform_engineering | true/RESOURCE_OWNER | P40D | ADD_USER_TO_GROUP
13. `aws-developer-readonly` | AWS Developer Read-Only | AWS IAM | `DeveloperReadOnlyAccess` | platform_engineering | false/NONE | PT65H | GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE
14. `sharepoint-project-site-member` | SharePoint Project Site Member | SharePoint Online | `Project-Site-Members` | corporate_services | false/NONE | null | ADD_USER_TO_GROUP
15. `oracle-fusion-ap-clerk` | Oracle Fusion AP Clerk | Oracle Fusion Cloud ERP | `AP_Clerk_Job_Role` | finance_systems | true/MANAGER | null | GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE
16. `coupa-procurement-requester` | Coupa Procurement Requester | Coupa | `Procurement_Requester` | finance_systems | false/NONE | null | ASSIGN_APP_TO_USER
17. `jira-project-admin` | Jira Project Admin | Jira Cloud | `project-admin` | integrations | true/RESOURCE_OWNER | P40D | ADD_USER_TO_GROUP
18. `epic-clinical-reader` | Epic Clinical Reader | Epic Hyperspace | `EPIC_READER` | clinical_systems | true/MANAGER | null | GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE

Design intent: the seeds deliberately include requests that are *almost* standard — e.g. `SAP AP Clerk` (role exists only for Oracle Fusion, no SAP AP template), `Snowflake Data Engineer` (only Analyst/Reader templates), `Okta Super Admin` (template exists but is `DRAFT`) — so triage produces a realistic mix of `STANDARD`, `NON_STANDARD → manager approval`, and `REJECTED`.

### 6.4 Enum reference — 14 entries
| enum | values | source |
|---|---|---|
| `access_request.status` | SUBMITTED, VALIDATED, PENDING_APPROVAL, DENIED, PLANNED, PROVISIONING, PROVISIONED, PROVISIONING_FAILED, CANCELED | synthesized from Okta `requestStatus` + Entra `accessPackageRequestState` |
| `access_request.request_status` | OPEN, PENDING, RESOLVED, LOCKED | Okta requestStatus |
| `access_request.request_type` | GRANT_ACCESS, REVOKE_ACCESS | SailPoint `accessRequestType` |
| `plan_item.action` | ADD_USER_TO_GROUP, ASSIGN_APP_TO_USER, GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE | Okta request `actions[].action` |
| `plan_item.status` | PENDING, DELIVERING, DELIVERED, DELIVERY_FAILED, SKIPPED | Entra `state` subset |
| `provisioning_plan.state` | DRAFT, EXECUTING, COMPLETED, PARTIAL, FAILED, CANCELED | Entra states + SailPoint "Not All Items Provisioned"/"Provisioning Failed" |
| `approval_decision.status` | InProgress, Initializing, Completed, Expired | Entra `approvalStage.status` |
| `approval_decision.review_result` | NotReviewed, Approved, Denied | Entra `approvalStage.reviewResult` |
| `role_template.status` | DRAFT, ACTIVE, DISABLED | Okta request-type status |
| `contact.subject_type` | user, servicePrincipal | Entra `accessPackageSubjectType` |
| `contact.subject_lifecycle` | notDefined, notGoverned, governed | Entra `accessPackageSubjectLifecycle` |
| `target_system.type` | DIRECTORY, APPLICATION, CLOUD, SAAS, DATABASE, HR | synthesized from Entra `originSystem` values observed in resource role scopes |
| `access_duration` | `P40D`, `PT65H`, `PT90M` (single-unit only) | Okta `accessDuration` examples/limits |
| `validation.issues` (14 codes) | NO_MATCHING_TEMPLATE, TEMPLATE_NOT_ACTIVE, TEMPLATE_NOT_REQUESTABLE, TARGET_SYSTEM_DISABLED, SUBJECT_NOT_ACTIVE, SELF_REQUEST_FOR_OTHERS_DISALLOWED, DUPLICATE_REQUEST, REVOKE_OF_BIRTHRIGHT_ACCESS, REVOKE_NOT_MANAGER_OF_RECORD, START_DATE_ON_REVOKE, NEEDED_BY_IN_PAST, NEEDED_BY_OUT_OF_WINDOW, HIRING_MANAGER_MISSING, AT_RISK | synthesized from Okta/SailPoint request constraints |

## 7. Response Examples

Shapes below are the workspace's contracts, each derived from a verbatim source snippet (quoted where verbatim).

**7.1 `list_access_requests` — queue page (Okta list envelope + sparse projection).** Okta's verbatim sparse example item is `[{"subject":"Can I have access to Salesforce?","requestTypeId":"05ab2db568c7c300079fefd0","requesterUserIds":["00ub0oNGTSWTBKOLGLNR"]}]` inside `{"data":[{…},{…}],"_links":{"self":{…},"next":{…}}}` (source: https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/requests).
```json
{
  "data": [
    {
      "id": "61eb06a3c462d20007f0236a",
      "number": "RITM0142203",
      "subject": "Access for new hire — Snowflake Data Analyst",
      "requester_ids": ["00ub0oNGTSWTBKOLGLNR"],
      "requested_for_id": "00u9xQUwvEXAMPLE912",
      "team": "data_platform",
      "target_system_id": "snowflake",
      "requested_role": "Snowflake Data Analyst",
      "needed_by": "2026-07-13",
      "status": "SUBMITTED",
      "request_status": "OPEN"
    },
    {
      "id": "61eb06a3c462d20007f02385",
      "number": "RITM0142204",
      "subject": "SAP AP Clerk for temporary contractor",
      "requester_ids": ["00ub0oNGTSWTBKOLGLNR"],
      "requested_for_id": "00u7TEMPcEXAMPLE001",
      "team": "finance_systems",
      "target_system_id": "sap_erp",
      "requested_role": "SAP AP Clerk",
      "needed_by": "2026-08-03",
      "status": "SUBMITTED",
      "request_status": "OPEN"
    }
  ],
  "_links": { "self": { "href": "/access-requests?team=finance_systems&status=SUBMITTED" }, "next": { "href": "/access-requests?after=61eb06a3c462d20007f02385&limit=20" } }
}
```

**7.2 `get_access_request` — full ticket (verbatim Okta get-request 200 body, extended with queue fields).** Source body: `{"id":"61eb06a3c462d20007f0235c","subject":"request-from-service-now-xsd23432","requestTypeId":"61eb2db568c7c300079fefd0","created":"2022-05-05T14:15:22Z","createdBy":"00ub0oNGTSWTBKOLGLNR","lastUpdated":"2022-05-05T14:15:22Z","lastUpdatedBy":"00ub0oNGTSWTBKOLGLNR","permalinkId":1,"resolved":"2022-05-05T14:15:22Z","requestStatus":"RESOLVED","requesterUserIds":["00ub0oNGTSWTBKOLGLNR"],"requesterFieldValues":[{…}],"approvals":[{…}],"actions":[{…}],"type":"ACCESS_REQUEST","_links":{"requestType":{…},"self":{…}}}` (https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/requests).
```json
{
  "id": "61eb06a3c462d20007f02385",
  "number": "RITM0142204",
  "subject": "SAP AP Clerk for temporary contractor",
  "request_type": "GRANT_ACCESS",
  "requester_id": "00ub0oNGTSWTBKOLGLNR",
  "requested_for_id": "00u7TEMPcEXAMPLE001",
  "hiring_manager_id": "00uMGRfinanceEXAMPLE7",
  "team": "finance_systems",
  "target_system_id": "sap_erp",
  "requested_role": "SAP AP Clerk",
  "needed_by": "2026-08-03",
  "justification": "Cover for AP posting during parental leave, Aug–Sep 2026.",
  "status": "PENDING_APPROVAL",
  "request_status": "PENDING",
  "created": "2026-06-04T14:15:22Z",
  "last_updated": "2026-06-05T09:02:11Z",
  "resolved": null,
  "template_id": null,
  "remove_date": null,
  "start_date": null,
  "validation": {
    "result": "NON_STANDARD",
    "matched_template_id": null,
    "issues": ["NO_MATCHING_TEMPLATE"],
    "requires_approval": true,
    "approver_type": "MANAGER",
    "validated_at": "2026-06-05T09:02:11Z"
  },
  "approvals": [
    {
      "id": "61eb2db568c7c300079fefd1",
      "display_name": "Hiring manager approval",
      "stage_order": 1,
      "approver_id": "00uMGRfinanceEXAMPLE7",
      "status": "InProgress",
      "review_result": "NotReviewed",
      "justification": null,
      "reviewed_by": null,
      "reviewed_date_time": null,
      "due_date": "2026-06-10",
      "assigned_to_me": true
    }
  ],
  "actions": [
    { "status": "PENDING", "action": "GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE", "actionId": "61eb3461c462d20007f023ab" }
  ],
  "messages": [
    { "id": "61eb3501c462d20007f023cd", "message": "Role 'SAP AP Clerk' is not in the standard catalogue for sap_erp; routed to hiring manager.", "author_id": "00uTRIAGEexample0001", "created": "2026-06-05T09:02:11Z" }
  ],
  "type": "ACCESS_REQUEST",
  "_links": { "requestType": { "href": "/role-templates?target_system_id=sap_erp" }, "self": { "href": "/access-requests/61eb06a3c462d20007f02385" } }
}
```

**7.3 `validate_access_request` — verdict (standard case).**
```json
{
  "access_request_id": "61eb06a3c462d20007f0236a",
  "status": "VALIDATED",
  "approval_decision": null,
  "validation": {
    "result": "STANDARD",
    "matched_template_id": "61eb5000c462d20007f09001",
    "issues": [],
    "requires_approval": false,
    "approver_type": null,
    "validated_at": "2026-06-15T10:04:00Z"
  },
  "request": { "id": "61eb06a3c462d20007f0236a", "number": "RITM0142203", "requested_role": "Snowflake Data Analyst", "target_system_id": "snowflake", "status": "VALIDATED", "request_status": "PENDING" }
}
```

**7.4 `validate_access_requests` — batch verdicts (dry run).**
```json
{
  "dry_run": true,
  "processed": 3,
  "results": [
    { "access_request_id": "61eb06a3c462d20007f0236a", "number": "RITM0142203", "requested_role": "Snowflake Data Analyst", "target_system_id": "snowflake", "result": "STANDARD", "issues": [], "status_after": "VALIDATED" },
    { "access_request_id": "61eb06a3c462d20007f02385", "number": "RITM0142204", "requested_role": "SAP AP Clerk", "target_system_id": "sap_erp", "result": "NON_STANDARD", "issues": ["NO_MATCHING_TEMPLATE"], "status_after": "PENDING_APPROVAL" },
    { "access_request_id": "61eb06a3c462d20007f02399", "number": "RITM0142209", "requested_role": "Okta Super Admin", "target_system_id": "okta", "result": "NON_STANDARD", "issues": ["TEMPLATE_NOT_ACTIVE"], "status_after": "PENDING_APPROVAL" }
  ],
  "skipped": [ { "access_request_id": "61eb06a3c462d20007f02100", "reason": "ALREADY_VALIDATED" } ]
}
```

**7.5 `list_pending_approvals` — the hiring manager inbox.**
```json
{
  "data": [
    {
      "approval_decision": { "id": "61eb2db568c7c300079fefd1", "stage_order": 1, "display_name": "Hiring manager approval", "status": "InProgress", "review_result": "NotReviewed", "due_date": "2026-06-10", "assigned_to_me": true },
      "request": { "id": "61eb06a3c462d20007f02385", "number": "RITM0142204", "subject": "SAP AP Clerk for temporary contractor", "status": "PENDING_APPROVAL", "request_status": "PENDING" },
      "requested_role": "SAP AP Clerk",
      "target_system_id": "sap_erp",
      "needed_by": "2026-08-03"
    }
  ],
  "_links": { "self": { "href": "/pending-approvals?approver_id=00uMGRfinanceEXAMPLE7&status=InProgress" } }
}
```

**7.6 `decide_approval` — decision recorded (Entra `approvalStage` JSON representation is the source of the decision shape): `{ "@odata.type": "#microsoft.graph.approvalStage", "assignedToMe": "Boolean", "displayName": "String", "id": "String (identifier)", "justification": "String", "reviewedBy": { "@odata.type": "microsoft.graph.identity" }, "reviewedDateTime": "String (timestamp)", "reviewResult": "String", "status": "String" }`** (https://learn.microsoft.com/en-us/graph/api/resources/approvalstage?view=graph-rest-1.0).
```json
{
  "approval_decision": {
    "id": "61eb2db568c7c300079fefd1",
    "access_request_id": "61eb06a3c462d20007f02385",
    "display_name": "Hiring manager approval",
    "stage_order": 1,
    "approver_id": "00uMGRfinanceEXAMPLE7",
    "status": "Completed",
    "review_result": "Approved",
    "justification": "Approved for the Aug–Sep cover period only. Contractor is a direct report.",
    "reviewed_by": "00uMGRfinanceEXAMPLE7",
    "reviewed_date_time": "2026-06-05T16:40:02Z",
    "due_date": "2026-06-10",
    "assigned_to_me": true
  },
  "access_request": { "id": "61eb06a3c462d20007f02385", "number": "RITM0142204", "status": "VALIDATED", "request_status": "PENDING", "template_id": null }
}
```

**7.7 `create_provisioning_plan` — grouped plan (line items grouped by target system; role/scope derived from Entra `accessPackageResourceRoleScope`, whose JSON representation is `{ "createdDateTime":"String (timestamp)", "id":"String (identifier)", "role":{ "id":"String (identifier)", "displayName":"String", "originSystem":"String", "originId":"String" }, "scope":{ "id":"String (identifier)", "displayName":"String", "description":"String", "originId":"String (identifier)", "originSystem":"String" } }`, https://learn.microsoft.com/en-us/graph/api/resources/accesspackageresourcerolescope?view=graph-rest-1.0).**
```json
{
  "plan": {
    "id": "61eb6000c462d20007f10a01",
    "name": "PLAN-2026-W25-001",
    "state": "DRAFT",
    "created": "2026-06-15T10:10:00Z",
    "created_by": "00uTRIAGEexample0001",
    "item_count": 3,
    "systems": ["snowflake", "sap_erp", "active_directory"],
    "window_start": "2026-07-06",
    "window_end": "2026-08-03"
  },
  "items_by_system": {
    "snowflake": [
      { "id": "item_sf_01", "plan_id": "61eb6000c462d20007f10a01", "access_request_id": "61eb06a3c462d20007f0236a", "contact_id": "00u9xQUwvEXAMPLE912", "target_system_id": "snowflake", "template_id": "61eb5000c462d20007f09001", "role_name": "ANALYST_PROD_RO", "action": "GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE", "status": "PENDING", "needed_by": "2026-07-06", "remove_date": null, "delivered_date_time": null, "status_detail": null }
    ],
    "sap_erp": [
      { "id": "item_sap_01", "plan_id": "61eb6000c462d20007f10a01", "access_request_id": "61eb06a3c462d20007f02385", "contact_id": "00u7TEMPcEXAMPLE001", "target_system_id": "sap_erp", "template_id": null, "role_name": "SAP AP Clerk", "action": "GRANT_ACCESS_TO_ENTITLEMENT_BUNDLE", "status": "PENDING", "needed_by": "2026-08-03", "remove_date": null, "delivered_date_time": null, "status_detail": null }
    ],
    "active_directory": [
      { "id": "item_ad_01", "plan_id": "61eb6000c462d20007f10a01", "access_request_id": "61eb06a3c462d20007f02370", "contact_id": "00u9xQUwvEXAMPLE912", "target_system_id": "active_directory", "template_id": "61eb5000c462d20007f09002", "role_name": "GG-FIN-Share-RO", "action": "ADD_USER_TO_GROUP", "status": "PENDING", "needed_by": "2026-07-13", "remove_date": "2026-08-22T00:00:00Z", "delivered_date_time": null, "status_detail": null }
    ]
  },
  "warnings": [ { "access_request_id": "61eb06a3c462d20007f02385", "code": "SYSTEM_NOT_CONNECTED", "message": "sap_erp is not directly connected; a manual fulfilment task will be created for the source owner." } ]
}
```

**7.8 `execute_provisioning_plan` — execution result (item states and plan state use Entra's `delivering`/`delivered`/`deliveryFailed`/`partiallyDelivered` semantics: `"state": { "submitted", "pendingApproval", "delivering", "delivered", "deliveryFailed", "denied", "scheduled", "canceled", "partiallyDelivered" }`, https://learn.microsoft.com/en-us/graph/api/resources/accesspackageassignmentrequest?view=graph-rest-1.0; SailPoint labels the same outcomes "Completed … Not All Items Provisioned or Provisioning Failed", https://documentation.sailpoint.com/saas/help/requests/approvals_admin.html).**
```json
{
  "plan": { "id": "61eb6000c462d20007f10a01", "state": "PARTIAL", "item_count": 3 },
  "items": [
    { "id": "item_sf_01", "status": "DELIVERED", "delivered_date_time": "2026-06-15T10:11:04Z", "status_detail": null },
    { "id": "item_sap_01", "status": "DELIVERY_FAILED", "delivered_date_time": null, "status_detail": "Target system sap_erp is not directly connected. Manual removal/fulfilment task created and assigned to the source owner." },
    { "id": "item_ad_01", "status": "DELIVERED", "delivered_date_time": "2026-06-15T10:11:19Z", "status_detail": null }
  ],
  "delivered": 2,
  "failed": 1,
  "manual_tasks_created": 1
}
```

**7.9 `summarize_queue` — team × status digest for the July–September 2026 window.**
```json
{
  "window": { "from": "2026-07-01", "to": "2026-09-30" },
  "total": 42,
  "by_team": [
    { "team": "finance_systems", "total": 9, "by_status": { "SUBMITTED": 3, "VALIDATED": 2, "PENDING_APPROVAL": 2, "PLANNED": 1, "PROVISIONED": 1, "DENIED": 0, "CANCELED": 0 } },
    { "team": "data_platform", "total": 7, "by_status": { "SUBMITTED": 1, "VALIDATED": 4, "PENDING_APPROVAL": 0, "PLANNED": 2, "PROVISIONED": 0, "DENIED": 0, "CANCELED": 0 } },
    { "team": "iam_operations", "total": 5, "by_status": { "SUBMITTED": 2, "VALIDATED": 0, "PENDING_APPROVAL": 3, "PLANNED": 0, "PROVISIONED": 0, "DENIED": 0, "CANCELED": 0 } }
  ],
  "at_risk": 4
}
```

**7.10 `get_contact` — requester/hiring-manager record (Entra `accessPackageSubject` JSON representation is the source shape: `{ "@odata.type": "#microsoft.graph.accessPackageSubject", "displayName": "String", "email": "String", "id": "String (identifier)", "objectId": "String", "onPremisesSecurityIdentifier": "String", "principalName": "String", "subjectLifecycle": "String", "subjectType": "String" }`, https://learn.microsoft.com/en-us/graph/api/resources/accesspackagesubject?view=graph-rest-1.0).**
```json
{
  "id": "00uMGRfinanceEXAMPLE7",
  "display_name": "Priya Raman",
  "email": "priya.raman@example.com",
  "principal_name": "priya.raman@example.com",
  "object_id": "7a1b0c9d-1f2e-4a3b-9c8d-5e6f70819abc",
  "subject_type": "user",
  "subject_lifecycle": "governed",
  "status": "ACTIVE",
  "employee_id": "E-104882",
  "department": "Finance",
  "job_title": "Senior Manager, Accounts Payable",
  "team": "finance_systems",
  "manager_id": "00uVPfinanceEXAMPLE02",
  "on_premises_security_identifier": "S-1-5-21-1004336348-1177EXAMPLE-1187099123-1412"
}
```

**7.11 `add_request_comment` — 201 with the Okta message contract (`message` 1–5000 chars, "Sent via API")** (https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v1-reference/requests).
```json
{ "request_message": { "id": "61eb3501c462d20007f023cd", "access_request_id": "61eb06a3c462d20007f02385", "message": "Declined by hiring manager: contractor start date moved to Q4.\nRe-submit with a 2026-10 needed_by date.", "author_id": "00uMGRfinanceEXAMPLE7", "created": "2026-06-06T08:20:44Z" } }
```

**7.12 Rate-limit + pagination headers** present on every response (Okta contract): `X-Rate-Limit-Limit: 60`, `X-Rate-Limit-Remaining: 59`, `X-Rate-Limit-Reset: 1609459200`; list responses add `Link: <…?after=…>; rel="next"`. Error bodies use the SailPoint status set — `400`, `401`, `403`, `429` ("Too Many Requests … The `Retry-After` header in the response includes how long to wait before trying again"), `500` (https://developer.sailpoint.com/docs/api/create-access-request-v-1).