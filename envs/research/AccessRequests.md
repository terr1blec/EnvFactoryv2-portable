# Environment: AccessRequests — Enterprise Access-Request & Approval Ledger

## 1. Direction

Build **AccessRequests**, the *request-and-approval system of record* that sits between the HR master record and the identity provisioning console: it owns submitted access requests, their line items, approval decisions, and the `request_id`, and it publishes a CloudEvents-style **approval event** that a downstream provisioning console consumes through its own inspectable intake.

It fills the gap that the request/approval half of identity governance is missing from the catalogue: `IdentityGovernanceProvisioningConsole` owns accounts, role assignments, change windows and verification — it has no request object, no approver inbox, no decision state machine, and no event outbox. AccessRequests owns exactly that, and *deliberately owns no grants*, so an approved request is never mistaken for provisioned access.

## 2. Overview

AccessRequests is a request-centric identity-governance API modelled on the request/approval surfaces of **Okta Identity Governance (Access Requests V2)**, **SailPoint Identity Security Cloud (Access Requests + Access Request Approvals v1)**, **Microsoft Entra entitlement management (`accessPackageAssignmentRequest`)** and **ServiceNow Service Catalog approvals**.

An **Employee** projection (synced read-only from the HR system, fields from the SCIM 2.0 enterprise-user extension) identifies who access is for and who approves it (`employee_id`, `manager_id`). A **RequestableRole** catalogue entry — scoped to the requester by **RequestSegment** membership — is the only thing that may be requested. **`submit_request`** creates an **AccessRequest** (`request_id` = the handoff key) with one **RequestItem** per requested role and one **ApprovalTask** per item per approval level, routed to the line manager and, for privileged/deprecated-approval entries, the entry owner in sequence. Approvers act in their inbox via **`list_approvals` / `decide_approval`**; a request resolves to `APPROVED`, `PARTIALLY_APPROVED`, `DENIED`, `CANCELED`, `EXPIRED` or is `REJECTED` at submission. On resolution with at least one approved role, an **`ApprovalEvent`** (CloudEvents 1.0 envelope) is emitted into the outbox and delivered — idempotently — to the registered target `identity-console-access-approval-intake`, returning a **delivery receipt** that proves only *transfer of the approved decision*, never the creation of a grant.

The three handoff facts the ecosystem requires are therefore first-class and inspectable: `employee_id`, `request_id`, and the explicit list of **approved roles** — carried out of this system as an event, with a delivery ledger, and with no implicit synchronisation in either direction.

## 3. Entities

### 3.1 Employee *(read-only HR projection — AccessRequests does not own it)*
Purpose: authoritative source of valid `employee_id` and `manager_id`, used for approval routing and segmentation. Field names follow the SCIM 2.0 Core/Enterprise User schema (`urn:ietf:params:scim:schemas:extension:enterprise:2.0:User`, RFC 7643 §4.1.2: `employeeNumber`, `costCenter`, `organization`, `division`, `department`, `manager.managerId`/`value`), which is how Okta, SailPoint and Entra receive HR data. Visibility: direct, read-only. Lifecycle: seeded; refreshed by an out-of-band HR sync (`synced_at`); never created or mutated by these tools.

| field | type | constraints / default | description |
|---|---|---|---|
| `employee_id` | string | required, unique, immutable, 6-digit numeric string (e.g. `701984`) — RFC 7643 §4.1.2 `employeeNumber` | The cross-system identity key this environment references and never re-defines. |
| `user_name` | string | required, unique | Login identifier (e.g. `bjensen@acme.example`). |
| `display_name` | string | required, max 256 | Display name. |
| `given_name` / `family_name` | string | max 64 | Name parts. |
| `work_email` | string | required, SMTP-shaped | Primary address. |
| `department` | string | one of `department` reference table | Org unit, drives segment membership. |
| `job_title` | string | max 128 | Job title. |
| `cost_center` | string | max 16 | RFC 7643 §4.1.2 `costCenter`. |
| `division` / `organization` | string | max 64 | RFC 7643 §4.1.2 `division` / `organization`. |
| `management_level` | integer | default 1 | `1` IC, `2` manager, `3` director, `4` VP+; drives escalation depth. |
| `manager_id` | string | FK to `employee_id`, nullable only for the top of the org | Approval routing target, taken from HR. |
| `manager_display_name` | string | derived | Convenience echo. |
| `employment_status` | string | `active` \| `leave` \| `terminated`, default `active` | Gates whether a grant may be requested for this employee. |
| `hire_date` | string | ISO-8601 UTC | Start date. |
| `termination_date` | string | ISO-8601 UTC, nullable | Set when HR offboards. |
| `source_system` | string | always `hr-records` | Provenance; makes the boundary explicit. |
| `synced_at` | string | ISO-8601 UTC | Last HR sync. |

### 3.2 RequestableRole *(catalogue entry)*
Purpose: the requestable item — SailPoint's requestable role/access profile plus Okta's *request condition* + *catalog entry* + `accessDuration` in one record. Visibility: direct. Lifecycle: seeded reference data; `status` moves `enabled` → `deprecated` → `retired`; a deprecated entry is still resolvable but is always rejected at submission with `ROLE_DEPRECATED`.

| field | type | constraints / default | description |
|---|---|---|---|
| `entry_id` | string | unique, 20 chars, `cen` + 17 alnum (Okta `catalog-entry-id`) | Catalogue entry identifier used by `submit_request`. |
| `role_id` | string | required | Role identifier **in the downstream identity system** (e.g. `rol-fin-approver`); referenced, never dereferenced here. |
| `display_name` | string | required, max 128 | Requestable name. |
| `description` | string | max 1000 | What the role grants. |
| `application` | string | one of `application` table | Target application. |
| `resource_type` | string | `ROLE` \| `ACCESS_PROFILE` \| `ENTITLEMENT` (SailPoint `requestedItems.type`) | Item kind. |
| `risk_level` | string | `low` \| `medium` \| `high` \| `critical`, default `low` | Drives justification and approval depth. |
| `is_privileged` | boolean | default false | Privileged entries require a justification of ≥10 chars. |
| `requires_approval` | boolean | default true | `false` ⇒ the item auto-approves at submission. |
| `approver_type` | string | `manager` \| `role_owner` \| `manager_then_role_owner`, default `manager` | Approval routing (Okta approval sequence / Entra approval policy). |
| `owner_employee_id` | string | FK `employee_id`, required when `approver_type` ≠ `manager` | Second-level approver. |
| `default_duration_days` | integer | 1–730, default 90 | Applied when the item omits `duration_days`. |
| `max_duration_days` | integer | 1–730, ≥ default | Hard ceiling on requested duration. |
| `requires_justification` | boolean | default false | Forces a per-item justification. |
| `form_id` | string | nullable, max 32 | SailPoint form definition required for this line item; echoed as `form_instance_id`. |
| `segment_ids` | list[string] | ≥1, FK `RequestSegment.segment_id` | Who may request this entry. |
| `status` | string | `enabled` \| `deprecated` \| `retired`, default `enabled` | Only `enabled` may resolve as approved. |
| `created_at` / `modified_at` | string | ISO-8601 UTC | Bookkeeping. |

### 3.3 RequestSegment *(catalogue scope)*
Purpose: SailPoint **Access Request Segments** — the rule that decides which entries a given requester can even see, resolved against the HR projection. Visibility: direct (reference data).

| field | type | constraints / default | description |
|---|---|---|---|
| `segment_id` | string | `seg-` + slug, unique | Segment key, e.g. `seg-finance-managers`. |
| `display_name` | string | required | Segment name. |
| `description` | string | max 500 | Purpose. |
| `membership_criteria` | dict | `{departments:[...], job_title_contains:[...], management_level_min:int, employment_statuses:[...]}` | AND across keys, OR inside lists. All keys optional; an empty dict matches everyone. |
| `is_default` | boolean | default false | The catch-all segment (`seg-all-employees`). |
| `created_at` | string | ISO-8601 UTC | Bookkeeping. |

### 3.4 AccessRequest *(owned aggregate root)*
Purpose: the submitted request and its resolution. Visibility: direct. Lifecycle: created `SUBMITTED`; immediately becomes `PENDING_APPROVAL` (≥1 item needs approval), or resolves at submission to `APPROVED` (no approval needed) / `REJECTED` (policy refusal) / `CANCELED` (duplicate); advances to `APPROVED`, `PARTIALLY_APPROVED`, `DENIED`, `EXPIRED` or `CANCELED` (withdrawal). All terminal states are final. **The schema contains no grant, assignment, delivery-to-application or "provisioned" field by design.**

| field | type | constraints / default | description |
|---|---|---|---|
| `request_id` | string | primary key, immutable, 20 chars, `req` + 17 alnum (Okta `rcar-request-id`) | **The handoff key** transferred to the identity console intake. |
| `number` | string | read-only, unique, `REQ` + 7 digits (ServiceNow `sc_request.number` convention) | Human-facing request number. |
| `request_type` | string | `GRANT_ACCESS` \| `REVOKE_ACCESS` \| `MODIFY_ACCESS`, default `GRANT_ACCESS` (SailPoint v1 `create access request` semantics) | Request intent. A request is single-type. |
| `status` | string | `SUBMITTED` \| `PENDING_APPROVAL` \| `APPROVED` \| `PARTIALLY_APPROVED` \| `DENIED` \| `REJECTED` \| `CANCELED` \| `EXPIRED`, default `SUBMITTED` | Okta request statuses `SUBMITTED/PENDING/APPROVED/DENIED/CANCELED/EXPIRED/REJECTED` mapped onto this lifecycle. |
| `requested_for_employee_id` | string | FK `employee_id`, required | The `employee_id` carried in the approval event. |
| `requested_for_name` | string | derived | Echo of the HR display name. |
| `requested_by_employee_id` | string | FK `employee_id`, required | Who submitted (self, manager or admin). |
| `requested_by_type` | string | `SELF` \| `MANAGER` \| `ADMIN` \| `SERVICE`, default `SELF` | SailPoint request-on-behalf-of authorization. |
| `justification` | string | required, 10–2000 chars | Request-level business justification. |
| `ticket_number` | string | nullable, max 40 | Change/ticket reference carried into the event. |
| `urgency` | string | `LOW` \| `NORMAL` \| `HIGH`, default `NORMAL` | Shortens `approval_due_at` to 2 days when `HIGH`. |
| `created` | string | ISO-8601 UTC, set at creation | Okta `created`. |
| `last_updated` | string | ISO-8601 UTC | Okta `lastUpdated`. |
| `last_updated_by` | string | FK `employee_id` | Okta `lastUpdatedBy`. |
| `approval_due_at` | string | derived: `created` + 7 days (2 when `urgency=HIGH`) | Earliest pending approval due date; drives escalation. |
| `expires_at` | string | derived: `created` + 14 days | Request-level approval window; drives `EXPIRED`. |
| `resolved` | string | ISO-8601 UTC, nullable | Okta `resolved`; set on first terminal transition, cleared never. |
| `resolution_reason` | string | nullable, one of `reason_code` table | Why it resolved (`ALL_ITEMS_APPROVED`, `ITEMS_DENIED`, `PARTIAL_APPROVAL`, `REQUEST_WITHDRAWN`, `APPROVAL_WINDOW_EXPIRED`, `DUPLICATE_OPEN_REQUEST`, `NO_APPROVER_FOUND`, `REQUEST_ON_BEHALF_NOT_ALLOWED`). |
| `requested_item_count` | integer | read-only | Convenience counter. |
| `approved_item_count` / `denied_item_count` | integer | read-only | Convenience counters. |
| `items` | list[RequestItem] | embedded | Line items. |
| `approvals` | list[ApprovalTask] | embedded | Approval tasks. |
| `handoff` | dict | read-only, nullable | `{event_id, delivery_status, delivered_at, target, intake_reference}`; null until an event is emitted. |
| `idempotency_key` | string | optional, max 64, unique per `requested_for_employee_id` when supplied | Makes client retries of `submit_request` return the original request instead of a duplicate (SailPoint warns duplicate submissions are otherwise accepted silently). |

### 3.5 RequestItem
Purpose: one requested role line — the unit that is approved or denied, and the unit copied into the approval event as an approved role. Visibility: direct.

| field | type | constraints / default | description |
|---|---|---|---|
| `item_id` | string | `itm-` + 6 digits, unique | Line identifier. |
| `number` | string | read-only, `RITM` + 7 digits (ServiceNow `sc_req_item`) | Human-facing item number. |
| `request_id` | string | FK, required | Parent request. |
| `entry_id` | string | FK `RequestableRole.entry_id`, required | Requested catalogue entry. |
| `role_id` | string | copied from the entry | Role id in the downstream identity system; carried in the event. |
| `role_display_name` | string | copied from the entry | Event payload readability. |
| `application` | string | copied | Event payload readability. |
| `access_type` | string | `GRANT` \| `REVOKE` \| `MODIFY`, default `GRANT` | Per-item action. |
| `status` | string | `PENDING` \| `APPROVED` \| `DENIED` \| `CANCELED` \| `EXPIRED` \| `REJECTED`, default `PENDING` | Item lifecycle. |
| `duration_days` | integer | 1–`max_duration_days`, default entry default | Requested access duration. |
| `start_date` | string | ISO-8601 UTC, must be in the future for `GRANT` (SailPoint `startDate` sunrise rule) | Intended access start. |
| `end_date` | string | ISO-8601 UTC, > `start_date`, ≤ `start_date` + `max_duration_days` | Intended sunset. |
| `justification` | string | 10–2000 chars, required when the entry requires it or is privileged | Item-level justification. |
| `form_instance_id` | string | required iff `entry.form_id` is set (SailPoint forms rule; missing ⇒ 400) | Completed form reference. |
| `duplicate_of_item_id` | string | nullable, FK `item_id` | Set when the item was auto-canceled as a duplicate of an open request's item. |

### 3.6 ApprovalTask
Purpose: the approver's inbox item — SailPoint `access-request-approvals` / ServiceNow `sysapproval_approver`. Visibility: direct.

| field | type | constraints / default | description |
|---|---|---|---|
| `approval_id` | string | `apr-` + UUID v4, unique | Approval identifier. |
| `request_id` / `item_id` | string | FK, required | What is being approved. |
| `approver_employee_id` | string | FK `employee_id`, required | Resolved from `entry.approver_type` + HR manager chain. |
| `approver_display_name` | string | derived | Inbox rendering. |
| `approver_type` | string | `manager` \| `manager_delegate` \| `role_owner` \| `escalation` \| `admin` | Why this person owns the task. |
| `sequence` | integer | 1 or 2 | 1 = first level, 2 = `manager_then_role_owner` second step. |
| `status` | string | `PENDING` \| `WAITING` \| `APPROVED` \| `DENIED` \| `REASSIGNED` \| `CANCELED` \| `EXPIRED`, default `PENDING` | ServiceNow approval values (`Not Yet Requested` → `WAITING`, `Requested` → `PENDING`) mapped. |
| `created` | string | ISO-8601 UTC | Task creation. |
| `activated_at` | string | ISO-8601 UTC, nullable | Null while `sequence=2` and step 1 is undecided. |
| `due_at` | string | derived: `activated_at` + 7 days | Escalation trigger. |
| `escalation_level` | integer | 0–1, default 0 | Exactly one escalation is permitted. |
| `escalated_from_employee_id` | string | FK, nullable | Set when auto-escalated to the manager's manager. |
| `reassigned_from_employee_id` | string | FK, nullable | Set by delegation (ServiceNow delegate approvals). |
| `decided_at` | string | ISO-8601 UTC, nullable | Decision time. |
| `decided_by_employee_id` | string | FK, nullable | Decision actor (may differ from `approver_employee_id` after delegation or admin override). |
| `decision_comment` | string | nullable, 10–1000 chars, required on reject | Approval comment (SailPoint approve/reject `comment`). |

### 3.7 ApprovalEvent *(outbox — CloudEvents 1.0)*
Purpose: the **only** outbound channel of this system; the inspectable evidence that a request was approved and which roles were approved. Visibility: direct. Lifecycle: created automatically (`PENDING`) when a request resolves with ≥1 approved item; delivered by `deliver_approval_event`; retryable while `FAILED`.

| field | type | constraints / default | description |
|---|---|---|---|
| `event_id` | string | `evt-` + UUID v4; CloudEvents `id` | Immutable event identity. |
| `specversion` | string | always `1.0` | CloudEvents required attribute. |
| `type` | string | `com.acme.iga.access-request.approved.v1` | CloudEvents `type`; versioned contract. |
| `source` | string | `https://access-requests.acme.example` | CloudEvents `source` (URI-reference identifying the producer). |
| `subject` | string | always the `request_id` | CloudEvents `subject`. |
| `time` | string | ISO-8601 UTC, equals `resolved` | CloudEvents `time`. |
| `datacontenttype` | string | `application/json` | CloudEvents `datacontenttype`. |
| `data.request_id` | string | equals `subject` | Redundant on purpose: the intake stores `request_id` verbatim. |
| `data.number` | string | request number | Human reference. |
| `data.employee_id` | string | FK `employee_id` | **The HR identity key transferred to the console.** |
| `data.manager_id` | string | FK `employee_id` | Approver of record. |
| `data.decision` | string | `APPROVED` \| `PARTIALLY_APPROVED` | Decision scope. |
| `data.approved_roles` | list[dict] | ≥1; `{entry_id, role_id, role_display_name, application, access_type, duration_days, start_date, end_date}` | **The approved roles the console may provision.** |
| `data.denied_roles` | list[dict] | `{entry_id, role_id, reason}` | Denied items, for completeness. |
| `data.decided_at` | string | ISO-8601 UTC | Resolution time. |
| `data.approved_by` | list[string] | employee ids | Everyone who approved. |
| `data.ticket_number` | string | nullable | Correlates with the ticketing system. |
| `data.schema_version` | string | `1.0` | Payload contract version. |
| `data.idempotency_key` | string | equals `request_id` | Stable dedupe key for at-least-once delivery. |
| `delivery_status` | string | `PENDING` \| `DELIVERED` \| `FAILED`, default `PENDING` | Outbox state. |
| `delivery_target` | string | must exist in the `delivery_target` table and be `enabled`, default `identity-console-access-approval-intake` | Named target, never a URL supplied by the caller. |
| `delivery_attempts` | list[dict] | `{attempt, attempted_at, outcome, http_status?, error_code?}` | Audit of every attempt. |
| `delivered_at` | string | nullable | Success time. |
| `receipt` | dict | nullable | See 3.8. |

### 3.8 DeliveryReceipt
Purpose: proof of transfer *and* of the boundary — it records what the downstream intake accepted, and states explicitly that no provisioning happened. Visibility: direct (embedded in the event).

| field | type | description |
|---|---|---|
| `receipt_id` | string | `rcpt-` + 12 hex, ids target-side acknowledgement. |
| `intake_reference` | string | `intake-` + 8 hex — the console intake's own record id. |
| `target` | string | `identity-console-access-approval-intake`. |
| `received_at` | string | ISO-8601 UTC. |
| `stored_request_id` | string | Echo of `request_id` as stored by the intake, so the learner can confirm the key was preserved. |
| `stored_employee_id` | string | Echo of `employee_id`. |
| `stored_approved_role_ids` | list[string] | Echo of the approved `role_id` values. |
| `intake_status` | string | `RECEIVED` \| `REJECTED_ALREADY_PRESENT`. |
| `provisioning_effect` | string | Always `none` — the intake stores evidence; grants are owned by the identity console. |
| `replayed` | boolean | true when an idempotent re-delivery returned the original receipt. |

### 3.9 AuditEntry *(append-only)*
| field | type | description |
|---|---|---|
| `audit_id` | string | `aud-` + UUID v4. |
| `request_id` | string | FK. |
| `event_type` | string | `REQUEST_SUBMITTED`, `ITEM_ADDED`, `ITEM_REJECTED`, `APPROVAL_CREATED`, `APPROVAL_ACTIVATED`, `APPROVAL_DECIDED`, `APPROVAL_ESCALATED`, `APPROVAL_REASSIGNED`, `REQUEST_RESOLVED`, `EVENT_EMITTED`, `EVENT_DELIVERY_FAILED`, `EVENT_DELIVERED`, `REQUEST_CANCELED`, `REQUEST_EXPIRED`. |
| `actor_employee_id` | string | FK or `system`. |
| `occurred_at` | string | ISO-8601 UTC. |
| `detail` | dict | Small, typed payload per event type. |

## 4. Tools

Base path `/v1`. Errors use the Okta error envelope (see §7.2). All list operations support `top` (default 25, max 200) and `after` (opaque cursor); all timestamps are ISO-8601 UTC.

**Discovery**

1. **`list_employees`** — *Use case: find the authoritative `employee_id` (and its manager) before raising a request.*
   Params: `department?` (string), `employment_status?` (default `active`), `manager_id?` (string), `name_contains?` (string), `top?`=25, `after?`.
   Behaviour: conjunctive, case-insensitive filters over the HR projection; ordered by `display_name`. Returns employee summaries (`employee_id`, `display_name`, `user_name`, `work_email`, `department`, `job_title`, `manager_id`, `manager_display_name`, `employment_status`, `hire_date`) + `next_cursor`.
   Errors: `400 invalid_filter` (unknown department or status).
   *Excluded as peripheral:* HR-side employee create/update/terminate (owned by the HR system; `create_account`/`update_account` already exist in the provisioning console).

2. **`get_employee`** — *Use case: read one employee's full HR attributes and manager chain for routing and eligibility.*
   Params: `employee_id` (required), `include_manager_chain?` (default false).
   Behaviour: returns the full Employee record; with `include_manager_chain=true` appends `manager_chain: [{employee_id, display_name, management_level}]` upward to the top of the org, which is what escalation walks.
   Errors: `404 EMPLOYEE_NOT_FOUND`.

3. **`list_requestable_roles`** — *Use case: discover `entry_id` values this employee is actually allowed to request, and the eligibility verdict per entry.*
   Params: `employee_id?` (string), `application?`, `resource_type?`, `risk_level?`, `is_privileged?` (boolean), `status?` (default `enabled`), `name_contains?`, `include_ineligible?` (default false), `top?`=25, `after?`.
   Behaviour: when `employee_id` is supplied, evaluates `RequestSegment.membership_criteria` against the HR projection and returns `matched_segment_id` plus `eligible`/`ineligible_reason` per entry (SailPoint access-request segments scope the requestable catalogue). `include_ineligible=true` returns ineligible entries too, flagged. Without `employee_id` it returns the unscoped catalogue.
   Returns: entry summaries including `approver_type`, duration bounds, `requires_justification`, `is_privileged`, `matched_segment_id`, `eligible`.
   Errors: `400 invalid_filter`; `404 EMPLOYEE_NOT_FOUND`.

4. **`get_requestable_role`** — *Use case: read one entry's constraints and preview who will have to approve it.*
   Params: `entry_id` (required), `employee_id?` (string).
   Behaviour: full entry record; with `employee_id` adds `resolved_approval_levels: [{sequence, approver_employee_id, approver_display_name, approver_type}]` — the routing `submit_request` will actually create.
   Errors: `404 ENTRY_NOT_FOUND`.

5. **`validate_request`** — *Use case: dry-run eligibility before submitting, so failures are explained rather than discovered post-approval.* (SailPoint's create-and-validate flow; Okta's `riskAssessment` on request creation.)
   Params: `requested_for_employee_id` (required), `items` (required list of `{entry_id, access_type?, duration_days?, start_date?, end_date?, justification?}`), `requested_by_employee_id?`, `request_type?`=GRANT_ACCESS.
   Behaviour: **no state change.** Runs the same rules as submission and returns per-item verdicts.
   Returns: `{overall: ELIGIBLE|PARTIALLY_ELIGIBLE|INELIGIBLE, items:[{entry_id, verdict, reasons:[{code,message}], resolved_approval_levels:[…], effective_start_date, effective_end_date, effective_duration_days}], conflicts:[{type:"DUPLICATE_OPEN_REQUEST", request_id, item_id}], form_instances_required:[entry_id]}`.
   Errors: `400 MALFORMED_ITEMS`, `404 EMPLOYEE_NOT_FOUND`.

**Submission and lifecycle**

6. **`submit_request`** — *Use case: raise the request that becomes the approved-decision handoff.*
   Params: `requested_for_employee_id` (required), `items` (required, ≥1, max 25 entries per SailPoint entitlement limit), `justification` (required, ≥10 chars), `request_type?`=GRANT_ACCESS, `requested_by_employee_id?` (default = `requested_for_employee_id`), `ticket_number?`, `urgency?`=`NORMAL`, `idempotency_key?`.
   Behaviour: creates `request_id`/`number`, one RequestItem per entry, and one ApprovalTask per item per resolved level (level 2 starts `WAITING` when `approver_type=manager_then_role_owner`). Sets `created`, `approval_due_at`, `expires_at`; writes audit entries. Then resolves immediately when possible: all items auto-approved (`requires_approval=false` and eligible) ⇒ `APPROVED` + event emitted; policy refusal (employee `terminated`, `requested_by` not permitted, no approver on record) ⇒ `REJECTED` per item; item colliding with an item of an open request for the same employee ⇒ item `CANCELED` with `duplicate_of_item_id` set (SailPoint cancels duplicate requests). Emits the `ApprovalEvent` on any resolution with ≥1 approved item.
   Returns: `202 Accepted` with the full AccessRequest (items, approvals, `handoff`).
   Errors: `400 VALIDATION_FAILED` (missing justification, duration over max, `start_date` in the past, missing `form_instance_id`), `404 EMPLOYEE_NOT_FOUND`/`ENTRY_NOT_FOUND`, `409 REQUEST_ALREADY_OPEN` (same `idempotency_key` for a different body).

7. **`list_requests`** — *Use case: find requests by status, subject or date to triage and to verify outcomes.*
   Params: `status?` (single value or list), `requested_for_employee_id?`, `requested_by_employee_id?`, `request_type?`, `access_type?`, `created_from?`/`created_to?`, `resolved_only?` (boolean), `order_by?`= `created desc`, `top?`=25, `after?`.
   Returns: sparse request list (`request_id`, `number`, `status`, `requested_for_employee_id`, `request_type`, `created`, `resolved`, `requested_item_count`, `approved_item_count`) + cursor.
   Errors: `400 invalid_filter`; `400 INVALID_RANGE` when `created_from` > `created_to`.

8. **`get_request`** — *Use case: read the whole request record — items, approvals and handoff state — in one call.*
   Params: `request_id` (required), `include_items?`=true, `include_approvals?`=true, `include_handoff?`=true.
   Returns: the full AccessRequest; `handoff` shows `event_id`, `delivery_status`, `delivered_at`, `target`, `intake_reference`. The response never contains a grant or assignment field.
   Errors: `404 REQUEST_NOT_FOUND`.

9. **`cancel_request`** — *Use case: withdrawal recovery path for a request the requester no longer wants.* (SailPoint `POST /access-requests/v1/cancel`: cancels only if it has not passed the approval step; the original submitter or an admin may cancel.)
   Params: `request_id` (required), `canceled_by_employee_id` (required), `reason?` (max 500).
   Behaviour: allowed while `status=PENDING_APPROVAL` and no item is decided; sets `status=CANCELED`, `resolution_reason=REQUEST_WITHDRAWN`, cancels all `PENDING`/`WAITING` items and tasks, and **emits no event**.
   Errors: `409 CANNOT_CANCEL` (already past a decision, or already terminal), `403 NOT_REQUESTER_OR_ADMIN`, `404 REQUEST_NOT_FOUND`.

**Approval**

10. **`list_approvals`** — *Use case: the approver inbox — what is waiting on me, and what is about to expire.* (SailPoint pending access request approvals, authorised by `owner-id`.)
    Params: `approver_employee_id?`, `status?` (default `PENDING`; accepts list), `request_id?`, `item_id?`, `escalation_level?`, `due_before?`, `top?`=25, `after?`.
    Returns: approval summaries (`approval_id`, `request_id`, `item_id`, `approver_employee_id`, `approver_type`, `sequence`, `status`, `due_at`, `escalation_level`) + cursor; ordered by `due_at asc`.
    Errors: `400 invalid_filter`.

11. **`get_approval`** — *Use case: read one approval task together with the item and request context needed to decide it.*
    Params: `approval_id` (required).
    Returns: the ApprovalTask plus `item` (entry, access type, duration, dates, justification) and `request` summary (`number`, `request_type`, `requested_for_employee_id`, `requested_by_type`, `justification`, `ticket_number`, `expires_at`) and `prior_decisions`.
    Errors: `404 APPROVAL_NOT_FOUND`.

12. **`decide_approval`** — *Use case: record the manager's (and owner's) approval decision, which is the state change that resolves the request and emits the handoff event.* (SailPoint `POST /access-request-approvals/v1/:approvalId/approve|reject`; only the approval owner or an admin may act.)
    Params: `approval_ids` (required list, 1–50), `decision` (required: `approve`|`reject`), `comment` (required ≥10 chars when rejecting, else ≤1000), `decided_by_employee_id` (required), `admin_override?` (default false).
    Behaviour: each task must be `PENDING` and owned by `decided_by_employee_id` (or `admin_override=true` with an `ADMIN` actor). `approve` sets task `APPROVED`, item `APPROVED`, `decided_at`; a `sequence=2` task for the same item activates (`WAITING` → `PENDING`, `activated_at=now`, `due_at=activated_at+7d`) — unless the item has no higher sequence, in which case the item is final. `reject` sets task `DENIED`, item `DENIED`, and cancels any higher-sequence `WAITING` task for that item. When no item remains `PENDING`/`WAITING` the request resolves: all approved ⇒ `APPROVED`; some approved ⇒ `PARTIALLY_APPROVED`; none ⇒ `DENIED`. On `APPROVED`/`PARTIALLY_APPROVED` an `ApprovalEvent` is emitted with only the approved items and `handoff.delivery_status=PENDING`.
    Returns: `{decisions:[{approval_id, status, item_id, item_status, decided_at}], request:{request_id, status, resolved, resolution_reason, approved_item_count, denied_item_count}, event:{event_id, delivery_status}|null}`.
    Errors: `403 NOT_APPROVAL_OWNER`, `409 ALREADY_DECIDED`, `409 INVALID_APPROVAL_STATE` (task is `WAITING`, `CANCELED` or `EXPIRED`), `422 COMMENT_REQUIRED_ON_REJECT`, `404 APPROVAL_NOT_FOUND`.

13. **`reassign_approval`** — *Use case: recovery when the approver is unavailable, so the request does not simply expire.* (ServiceNow delegate approvals — "Delegate approvals and tasks to another user".)
    Params: `approval_id` (required), `reassign_to_employee_id` (required), `reassigned_by_employee_id` (required), `reason` (required, ≥10 chars).
    Behaviour: task must be `PENDING`; the delegate must be `active`, must have `management_level ≥ 2` when acting as a `manager_delegate`, and must not be the requester. Sets `approver_employee_id` to the delegate, `approver_type=manager_delegate`, `reassigned_from_employee_id` to the original approver, and rebases `due_at = now + 7 days`. `reassigned_by` must be the current approver or their manager (or an admin).
    Returns: the updated ApprovalTask + `request` status summary.
    Errors: `403 NOT_ALLOWED_TO_REASSIGN`, `409 ALREADY_DECIDED`, `422 INVALID_DELEGATE`, `404 APPROVAL_NOT_FOUND`.

**Handoff (outbox)**

14. **`list_approval_events`** — *Use case: see which approved decisions have actually been transferred to the console.*
    Params: `request_id?`, `delivery_status?`, `delivery_target?`, `time_from?`/`time_to?`, `top?`=25, `after?`.
    Returns: event summaries (`event_id`, `subject`, `time`, `data.employee_id`, `data.decision`, `data.approved_roles[].role_id`, `delivery_status`, `delivered_at`, `delivery_target`, `attempt_count`) + cursor.
    Errors: `400 invalid_filter`.

15. **`get_approval_event`** — *Use case: read the full event envelope and its receipt; this is the evidence the learner reads before provisioning.*
    Params: `event_id` (required).
    Returns: the complete CloudEvents envelope, the `data` payload, `delivery_attempts[]`, and `receipt` (null while undelivered).
    Errors: `404 EVENT_NOT_FOUND`.

16. **`deliver_approval_event`** — *Use case: transfer the approved decision into the console's inspectable intake, idempotently, and verify that the `request_id`/`employee_id`/approved roles were preserved.*
    Params: `event_id` (required), `delivery_target?` (must exist in the `delivery_target` table and be `enabled`; default `identity-console-access-approval-intake`), `idempotency_key?` (defaults to `data.idempotency_key` = the `request_id`).
    Behaviour: refuses events whose request is not `APPROVED`/`PARTIALLY_APPROVED` or whose `data.approved_roles` is empty. Otherwise POSTs the envelope, appends a `delivery_attempts` entry, and on success sets `delivery_status=DELIVERED`, `delivered_at=now`, and stores the receipt. **Replay is idempotent**: a second call for the same `event_id` + target returns `200` with the original receipt and `replayed=true`, creating no second intake record — the console intake stores evidence keyed by `request_id`. On target failure the attempt is recorded as `FAILED` with `error_code=TARGET_UNAVAILABLE`; the event stays retryable up to 5 attempts.
    Returns: `{event_id, delivery_status, delivered_at, target, receipt:{…}}`.
    Errors: `409 EVENT_NOT_DELIVERABLE`, `422 UNKNOWN_OR_DISABLED_TARGET`, `502 TARGET_UNAVAILABLE` (retryable), `409 DELIVERY_ATTEMPTS_EXHAUSTED`, `404 EVENT_NOT_FOUND`.

**Verification and reference data**

17. **`get_request_audit_trail`** — *Use case: verify the whole lifecycle of a request, including escalation, delivery failure and delivery.*
    Params: `request_id` (required), `event_type?`, `from?`/`to?`, `top?`=100, `after?`.
    Returns: ordered append-only AuditEntry list.
    Errors: `404 REQUEST_NOT_FOUND`.

18. **`get_reference_data`** — *Use case: resolve every enum, reason code and lookup table the API can return.*
    Params: `table?` (one of `department`, `application`, `request_status`, `item_status`, `approval_status`, `request_type`, `access_type`, `reason_code`, `event_type`, `delivery_target`, `approval_window_config`; omitted ⇒ all).
    Returns: the requested lookup tables with code/label/description.
    Errors: `400 UNKNOWN_TABLE`.

**Representative source operations deliberately excluded as redundant or peripheral:** access-request configuration get/update (v1 and v2), request-condition / request-sequence / request-setting admin CRUD (Okta IGA), catalogue admin CRUD, machine-identity access requests, SailPoint forms CRUD, approval count metrics and Access Request Identity Metrics, the search API, Entra `reprocess` / `resume` / `delete assignmentRequest`, and every ServiceNow table-CRUD endpoint (`sysapproval_approver`, `sc_req_item` writes). Each is admin plumbing or a thin getter that no selected use case needs.

## 5. State & Rules

**Request state machine**

```
SUBMITTED ──(any item needs approval)──► PENDING_APPROVAL
    │                                          │
    ├─(all items require_approval=false and    ├─ all items APPROVED ──────► APPROVED           (terminal, event)
    │  eligible) ─────────────────────────────►├─ mixed approved/denied ────► PARTIALLY_APPROVED (terminal, event)
    │                                          ├─ all items DENIED ─────────► DENIED             (terminal, no event)
    ├─(policy refusal per item) ──────────────►└─ cancel_request ───────────► CANCELED           (terminal, no event)
    │  REJECTED (terminal, no event)            └─ now > expires_at ─────────► EXPIRED            (terminal, no event)
    └─(all items duplicate of an open request) ► CANCELED, reason DUPLICATE_OPEN_REQUEST
```

- **Terminal states are immutable.** No tool reopens, re-decides or mutates a resolved request; a fresh request must be submitted.
- **Approval ≠ provisioning (boundary invariant).** No entity in this environment carries a grant, assignment or provisioning status; the only downstream artefact is `ApprovalEvent` + `DeliveryReceipt`, and `receipt.provisioning_effect` is always `"none"`. An `APPROVED` request proves only that the decision exists, and `handoff.delivery_status` proves only that the decision was transferred.
- **One event per resolved request**, emitted only for `APPROVED`/`PARTIALLY_APPROVED` with ≥1 approved item; `data.approved_roles` contains only `APPROVED` items (denied items appear under `data.denied_roles`) — this is how "approved roles" travels to the console rather than a claim of approval in general.

**Item rules**
- `start_date` must be strictly future for `GRANT`; `end_date` must be after `start_date` and no more than `entry.max_duration_days` beyond it; `duration_days` defaults to `entry.default_duration_days` when neither date is supplied.
- `REVOKE` items must not carry `start_date`; `MODIFY` items must carry `start_date` and/or `end_date` (SailPoint per-request-type constraints).
- Justification: an item requires a ≥10-character justification when `entry.requires_justification` or `entry.is_privileged`; the request-level justification is always required, 10–2000 chars.
- `form_instance_id` is required for every `GRANT` item whose entry sets `form_id`; a missing value is a `400` at submission (SailPoint forms rule).
- An item whose entry `status` is not `enabled` is refused: `deprecated` ⇒ reason `ROLE_DEPRECATED`, `retired` ⇒ `ROLE_NOT_REQUESTABLE`.
- Duplicate detection uses **only this system's ledger**: an item is `CANCELED` when the same `requested_for_employee_id` has a non-terminal request with an item for the same `entry_id` and the same `access_type`; `duplicate_of_item_id` records the earlier item. AccessRequests never asks the downstream system whether the identity already holds the role.

**Approval routing and temporal rules**
- Level 1 approver = `employee.manager_id` taken from the HR projection; `approver_type=role_owner` routes to `entry.owner_employee_id`; `manager_then_role_owner` creates both, with the owner task `WAITING` until the manager approves. A `WAITING` task is not decidable (`409 INVALID_APPROVAL_STATE`).
- No resolvable approver (no `manager_id`, or `terminated` manager) ⇒ the item is `REJECTED` with `NO_APPROVER_FOUND`; if every item so fails, the request is `REJECTED`.
- `approval_due_at = created + 7 days` (2 days when `urgency=HIGH`). When `now > task.due_at` and `escalation_level = 0`, the task is reassigned to the approver's manager (`manager_chain` step 1), `approver_type=escalation`, `escalation_level=1`, `escalated_from_employee_id` set, `due_at` rebased to `now + 7 days`. **At most one escalation per task**; a second breach does not re-escalate.
- `expires_at = created + 14 days` (evaluated lazily on any read/decision call against the environment clock, exactly like the provisioning console's derived expiry). On expiry: pending items → `EXPIRED`, pending/waiting tasks → `EXPIRED`, request → `EXPIRED`, `resolution_reason=APPROVAL_WINDOW_EXPIRED`, no event. An expired task can no longer be decided.
- Decisions are final: a decided task or item cannot be re-decided (`409 ALREADY_DECIDED`).

**Who may ask for what (request-on-behalf-of)**
- `requested_by_employee_id` must be the employee themselves (`SELF`), their `manager_id` (`MANAGER`), or an admin (`ADMIN`); anything else is refused with `REQUEST_ON_BEHALF_NOT_ALLOWED` (Okta requires `requestOnBehalfOfSettings` to be enabled for on-behalf requests; SailPoint restricts the same).
- `employment_status=terminated` ⇒ all `GRANT`/`MODIFY` items refused (`EMPLOYEE_TERMINATED`); `leave` ⇒ `GRANT` refused (`EMPLOYEE_NOT_ACTIVE`), `REVOKE` permitted (mirrors the console's offboarding-only rule and keeps the two systems consistent).
- Catalogue visibility: an entry is requestable by an employee only if one of `entry.segment_ids` matches that employee under `RequestSegment.membership_criteria`. SailPoint's "roles and access profiles are requestable only for identities in scope" behaviour is the source of this rule.

**Event and delivery rules**
- Envelope is CloudEvents 1.0 (`specversion`, `id`, `source`, `type`, `subject`, `time`, `datacontenttype`, `data`); `source` is this system and `subject` is the `request_id`.
- Delivery is **at-least-once with idempotent consumption**: `data.idempotency_key = request_id`, so replaying `deliver_approval_event` returns the stored receipt with `replayed=true` and never produces a second intake record.
- Only registered `delivery_target` rows may be targeted; the caller cannot supply a URL. A disabled or unknown target is `422`, not a silent drop.
- Failures are observable: each attempt is appended with `outcome` (`SUCCESS`/`FAILED`) and an `error_code`; after 5 failed attempts the event is frozen as `FAILED` with `409 DELIVERY_ATTEMPTS_EXHAUSTED` until an operator re-enables the target.

**Clock and seeded data window.** The environment clock and all seeded records fall inside **2026-08-03T00:00:00Z → 2026-09-30T23:59:59Z**, the same August–September 2026 envelope used by the provisioning console, so the two systems share one timeline. Seeded content: ~18 employees (two management levels, one `leave`, one `terminated`), ~16 requestable roles, 12 segments, and requests in `APPROVED`, `PARTIALLY_APPROVED`, `DENIED`, `PENDING_APPROVAL`, `EXPIRED`, `CANCELED` states — including one `APPROVED` request whose event is still `PENDING` (undelivered) and one whose delivery `FAILED`, so the handoff path can be exercised end to end.

## 6. Reference Data

`department` (12): `Finance`, `Human Resources`, `IT Operations`, `Security`, `Engineering`, `Sales`, `Legal`, `Data Platform`, `Customer Support`, `Marketing`, `Procurement`, `Facilities`.

`application` (12): `Okta`, `AWS`, `Salesforce`, `SAP`, `Snowflake`, `ServiceNow`, `Workday`, `GitHub`, `Jira`, `Confluence`, `NetSuite`, `Tableau`.

`request_status` (8): `SUBMITTED`, `PENDING_APPROVAL`, `APPROVED`, `PARTIALLY_APPROVED`, `DENIED`, `REJECTED`, `CANCELED`, `EXPIRED`. *(Okta IGA request statuses `SUBMITTED/REJECTED/PENDING/APPROVED/DENIED/CANCELED/EXPIRED` plus `PARTIALLY_APPROVED` for item-level outcomes.)*

`item_status` (6): `PENDING`, `WAITING`, `APPROVED`, `DENIED`, `CANCELED`, `EXPIRED`, `REJECTED`.

`approval_status` (7): `PENDING`, `WAITING`, `APPROVED`, `DENIED`, `REASSIGNED`, `CANCELED`, `EXPIRED`. *(ServiceNow approval values `Not Yet Requested → WAITING`, `Requested → PENDING`, `Approved`, `Rejected`.)*

`request_type` (3): `GRANT_ACCESS`, `REVOKE_ACCESS`, `MODIFY_ACCESS`. `access_type` (3): `GRANT`, `REVOKE`, `MODIFY`.

`reason_code` (16): `ALL_ITEMS_APPROVED`, `PARTIAL_APPROVAL`, `ITEMS_DENIED`, `REQUEST_WITHDRAWN`, `APPROVAL_WINDOW_EXPIRED`, `DUPLICATE_OPEN_REQUEST`, `NOT_IN_SEGMENT`, `ROLE_NOT_REQUESTABLE`, `ROLE_DEPRECATED`, `EMPLOYEE_NOT_ACTIVE`, `EMPLOYEE_TERMINATED`, `REQUEST_ON_BEHALF_NOT_ALLOWED`, `DURATION_EXCEEDS_MAX`, `JUSTIFICATION_REQUIRED`, `FORM_INSTANCE_REQUIRED`, `NO_APPROVER_FOUND`.

`event_type` (14 — audit trail): `REQUEST_SUBMITTED`, `ITEM_ADDED`, `ITEM_REJECTED`, `APPROVAL_CREATED`, `APPROVAL_ACTIVATED`, `APPROVAL_DECIDED`, `APPROVAL_ESCALATED`, `APPROVAL_REASSIGNED`, `REQUEST_RESOLVED`, `EVENT_EMITTED`, `EVENT_DELIVERY_FAILED`, `EVENT_DELIVERED`, `REQUEST_CANCELED`, `REQUEST_EXPIRED`.

`delivery_target` (4): `identity-console-access-approval-intake` *(enabled)*, `itsm-ticket-comment` *(disabled)*, `siem-audit-stream` *(enabled, informational only)*, `hr-record-of-change` *(disabled)*.

`approval_window_config`: `approval_due_days=7`, `approval_due_days_high_urgency=2`, `request_expiry_days=14`, `max_escalations=1`, `max_delivery_attempts=5`, `max_items_per_request=25`.

`RequestSegment` (12): `seg-all-employees` (default, empty criteria), `seg-finance`, `seg-finance-managers` (`management_level_min: 2`), `seg-hr`, `seg-it-operations`, `seg-security-privileged` (`departments:[Security]`), `seg-engineering`, `seg-engineering-managers`, `seg-sales`, `seg-legal`, `seg-data-platform`, `seg-procurement`.

Requestable roles (16, seeded): `Finance Approver` (`rol-fin-approver`, SAP, medium, manager), `Salesforce CRM Full License` (`rol-sfdc-full`, Salesforce, medium, manager, 90d), `Salesforce CRM Read-Only` (`rol-sfdc-readonly`, Salesforce, low, auto-approve), `Production Deploy` (`rol-aws-prod-deploy`, AWS, critical, manager_then_role_owner, max 21d), `Snowflake Analyst` (`rol-snowflake-analyst`, Snowflake, high, manager), `ServiceNow Admin` (`rol-snow-admin`, ServiceNow, high, manager_then_role_owner), `Workday HR Reports` (`rol-wd-reports`, Workday, high, manager), `GitHub Org Owner` (`rol-gh-org-owner`, GitHub, critical, manager_then_role_owner, max 14d), `Jira Project Admin` (`rol-jira-admin`, Jira, low, auto-approve), `Jira Project Member` (`rol-jira-member`, Jira, low, auto-approve), `Okta App Admin` (`rol-okta-app-admin`, Okta, critical, manager_then_role_owner), `Contract Repository Editor` (`rol-legal-contracts`, NetSuite, medium, manager), `Procurement Buyer` (`rol-proc-buyer`, NetSuite, high, manager), `Data Platform Read-Only` (`rol-dp-readonly`, Snowflake, low, auto-approve), `Marketing Analytics Viewer` (`rol-mkt-analytics`, Tableau, low, auto-approve), `Support Console Agent` (`rol-cs-console`, ServiceNow, medium, manager).

`Employee` (18, seeded; `employee_id` → manager): `701984` Barbara Jensen (Finance, mgr `701990`), `701985` Marcus Hill (Engineering, mgr `701991`), `701986` Priya Raman (Security, mgr `701991`), `701987` Tom Okafor (Sales, mgr `701992`), `701988` Elena Duarte (HR, mgr `701992`), `701989` Sam Whitfield (IT Operations, mgr `701991`, `employment_status=leave`), `701990` Nisha Kapoor (Finance director, mgr `701993`, level 3), `701991` David Lindqvist (Engineering director, mgr `701993`, level 3), `701992` Aiko Tanaka (Sales director, mgr `701993`, level 3), `701993` Robert Owusu (VP Operations, no manager, level 4), `701994` Chen Wu (Data Platform, mgr `701991`), `701995` Laura Mendes (Legal, mgr `701993`), `701996` Yusuf Demir (Procurement, mgr `701990`), `701997` Hana Suzuki (Customer Support, mgr `701987`), `701998` Peter Novak (Engineering, mgr `701991`), `701999` Grace Adeyemi (Security, mgr `701986`), `702000` Liam O'Connell (Marketing, mgr `701992`, `employment_status=terminated`, `termination_date=2026-08-14T00:00:00Z`), `702001` Sofia Rossi (Jira/GitHub platform owner in Engineering, mgr `701991`).

## 7. Response Examples

### 7.1 `submit_request` → 202 Accepted (async semantics per SailPoint `POST /access-requests/v1`)

```json
{
  "request_id": "reqp1pmpjhVdGEcVK1d5",
  "number": "REQ0010248",
  "request_type": "GRANT_ACCESS",
  "status": "PENDING_APPROVAL",
  "requested_for_employee_id": "701984",
  "requested_for_name": "Barbara Jensen",
  "requested_by_employee_id": "701984",
  "requested_by_type": "SELF",
  "justification": "Q3 delegation of authority for Finance invoice approvals",
  "ticket_number": "CHG0041207",
  "urgency": "NORMAL",
  "created": "2026-08-17T16:41:02Z",
  "last_updated": "2026-08-17T16:41:02Z",
  "last_updated_by": "701984",
  "approval_due_at": "2026-08-24T16:41:02Z",
  "expires_at": "2026-08-31T16:41:02Z",
  "resolved": null,
  "resolution_reason": null,
  "requested_item_count": 2,
  "approved_item_count": 0,
  "denied_item_count": 0,
  "items": [
    {
      "item_id": "itm-001204",
      "number": "RITM0010248",
      "request_id": "reqp1pmpjhVdGEcVK1d5",
      "entry_id": "cenb0oADRXTBKOLGLNR",
      "role_id": "rol-fin-approver",
      "role_display_name": "Finance Approver",
      "application": "SAP",
      "access_type": "GRANT",
      "status": "PENDING",
      "duration_days": 90,
      "start_date": "2026-08-24T00:00:00Z",
      "end_date": "2026-11-22T00:00:00Z",
      "justification": "Approve invoices up to 250k during Q3 close",
      "form_instance_id": null,
      "duplicate_of_item_id": null
    },
    {
      "item_id": "itm-001205",
      "number": "RITM0010249",
      "request_id": "reqp1pmpjhVdGEcVK1d5",
      "entry_id": "cen9xQ2mLpTrVuWb31a7",
      "role_id": "rol-aws-prod-deploy",
      "role_display_name": "Production Deploy",
      "application": "AWS",
      "access_type": "GRANT",
      "status": "PENDING",
      "duration_days": 21,
      "start_date": "2026-08-24T00:00:00Z",
      "end_date": "2026-09-14T00:00:00Z",
      "justification": "Release-train on-call rotation for payment service",
      "form_instance_id": "frm-2b71c9",
      "duplicate_of_item_id": null
    }
  ],
  "approvals": [
    {
      "approval_id": "apr-3d77c1a0-9b52-4f1e-a0d5-77c2e9b1a5f8",
      "request_id": "reqp1pmpjhVdGEcVK1d5",
      "item_id": "itm-001204",
      "approver_employee_id": "701990",
      "approver_display_name": "Nisha Kapoor",
      "approver_type": "manager",
      "sequence": 1,
      "status": "PENDING",
      "created": "2026-08-17T16:41:02Z",
      "activated_at": "2026-08-17T16:41:02Z",
      "due_at": "2026-08-24T16:41:02Z",
      "escalation_level": 0,
      "escalated_from_employee_id": null,
      "reassigned_from_employee_id": null,
      "decided_at": null,
      "decided_by_employee_id": null,
      "decision_comment": null
    },
    {
      "approval_id": "aprc8f21a4e-11b4-4a83-9b0e-6c2f0e8ad431",
      "request_id": "reqp1pmpjhVdGEcVK1d5",
      "item_id": "itm-001205",
      "approver_employee_id": "701990",
      "approver_display_name": "Nisha Kapoor",
      "approver_type": "manager",
      "sequence": 1,
      "status": "PENDING",
      "created": "2026-08-17T16:41:02Z",
      "activated_at": "2026-08-17T16:41:02Z",
      "due_at": "2026-08-24T16:41:02Z",
      "escalation_level": 0,
      "escalated_from_employee_id": null,
      "reassigned_from_employee_id": null,
      "decided_at": null,
      "decided_by_employee_id": null,
      "decision_comment": null
    },
    {
      "approval_id": "apr7a19e0c2-4d90-4a1c-9f37-5b1c8e2d44aa",
      "request_id": "reqp1pmpjhVdGEcVK1d5",
      "item_id": "itm-001205",
      "approver_employee_id": "702001",
      "approver_display_name": "Sofia Rossi",
      "approver_type": "role_owner",
      "sequence": 2,
      "status": "WAITING",
      "created": "2026-08-17T16:41:02Z",
      "activated_at": null,
      "due_at": null,
      "escalation_level": 0,
      "escalated_from_employee_id": null,
      "reassigned_from_employee_id": null,
      "decided_at": null,
      "decided_by_employee_id": null,
      "decision_comment": null
    }
  ],
  "handoff": null
}
```

*(Response field names follow Okta IGA `POST /governance/api/v2/requests` — `id`, `created`, `createdBy`, `lastUpdated`, `lastUpdatedBy`, `status`, `requestedBy`/`requestedFor` principals — and SailPoint `requestedItems[]` with `type`/`id`/`comment`; `status: SUBMITTED` is the same initial status Okta returns. Okta returns `202`; SailPoint returns `202` and warns the request is only queued. Request status values are Okta's `SUBMITTED/REJECTED/PENDING/APPROVED/DENIED/CANCELED/EXPIRED`, plus `PARTIALLY_APPROVED`.)*

### 7.2 Error envelope (Okta error shape; used for every 4xx/5xx)

```json
{
  "errorCode": "E0000010",
  "errorSummary": "Approval apr-3d77c1a0-9b52-4f1e-a0d5-77c2e9b1a5f8 was already decided.",
  "errorLink": "https://access-requests.acme.example/v1/errors/E0000010",
  "errorId": "oae2GqvX2R2Jq2pRk5wF4yZ5Q",
  "errorCauses": [
    { "errorSummary": "Only approvals in status PENDING can be decided." }
  ]
}
```

### 7.3 `get_request` after a partial approval (`handoff` still undelivered)

```json
{
  "request_id": "reqp1pmpjhVdGEcVK1d5",
  "number": "REQ0010248",
  "status": "PARTIALLY_APPROVED",
  "resolved": "2026-08-19T09:12:44Z",
  "resolution_reason": "PARTIAL_APPROVAL",
  "requested_item_count": 2,
  "approved_item_count": 1,
  "denied_item_count": 1,
  "items": [
    { "item_id": "itm-001204", "role_id": "rol-fin-approver", "status": "APPROVED", "duration_days": 90, "start_date": "2026-08-24T00:00:00Z", "end_date": "2026-11-22T00:00:00Z" },
    { "item_id": "itm-001205", "role_id": "rol-aws-prod-deploy", "status": "DENIED", "duration_days": 21, "duplicate_of_item_id": null }
  ],
  "handoff": {
    "event_id": "evt-6c2f0e8a-d431-4a83-9b0e-11b49b0e6c2f",
    "delivery_status": "PENDING",
    "delivered_at": null,
    "target": "identity-console-access-approval-intake",
    "intake_reference": null
  }
}
```

### 7.4 `decide_approval` (batch, mixed outcome — manager approves one item, rejects the other)

```json
{
  "decisions": [
    {
      "approval_id": "apr-3d77c1a0-9b52-4f1e-a0d5-77c2e9b1a5f8",
      "status": "APPROVED",
      "item_id": "itm-001204",
      "item_status": "APPROVED",
      "decided_at": "2026-08-19T09:12:44Z"
    },
    {
      "approval_id": "aprc8f21a4e-11b4-4a83-9b0e-6c2f0e8ad431",
      "status": "DENIED",
      "item_id": "itm-001205",
      "item_status": "DENIED",
      "decided_at": "2026-08-19T09:12:44Z"
    }
  ],
  "request": {
    "request_id": "reqp1pmpjhVdGEcVK1d5",
    "status": "PARTIALLY_APPROVED",
    "resolved": "2026-08-19T09:12:44Z",
    "resolution_reason": "PARTIAL_APPROVAL",
    "approved_item_count": 1,
    "denied_item_count": 1
  },
  "event": {
    "event_id": "evt-6c2f0e8a-d431-4a83-9b0e-11b49b0e6c2f",
    "delivery_status": "PENDING"
  }
}
```

*(SailPoint `POST /access-request-approvals/v1/:approvalId/approve` and `/reject` both return `202 Accepted`; the approval owner or an ORG_ADMIN may act. SailPoint models one approval record per pending item, which is why this API exposes `approval_id` per line item and supports a batch of ids per call.)*

### 7.5 `get_approval_event` — CloudEvents 1.0 envelope + data payload + receipt

```json
{
  "event_id": "evt-6c2f0e8a-d431-4a83-9b0e-11b49b0e6c2f",
  "specversion": "1.0",
  "type": "com.acme.iga.access-request.approved.v1",
  "source": "https://access-requests.acme.example",
  "subject": "reqp1pmpjhVdGEcVK1d5",
  "time": "2026-08-19T09:12:44Z",
  "datacontenttype": "application/json",
  "data": {
    "schema_version": "1.0",
    "request_id": "reqp1pmpjhVdGEcVK1d5",
    "number": "REQ0010248",
    "employee_id": "701984",
    "manager_id": "701990",
    "decision": "PARTIALLY_APPROVED",
    "approved_roles": [
      {
        "entry_id": "cenb0oADRXTBKOLGLNR",
        "role_id": "rol-fin-approver",
        "role_display_name": "Finance Approver",
        "application": "SAP",
        "access_type": "GRANT",
        "duration_days": 90,
        "start_date": "2026-08-24T00:00:00Z",
        "end_date": "2026-11-22T00:00:00Z"
      }
    ],
    "denied_roles": [
      { "entry_id": "cen9xQ2mLpTrVuWb31a7", "role_id": "rol-aws-prod-deploy", "reason": "ITEMS_DENIED" }
    ],
    "decided_at": "2026-08-19T09:12:44Z",
    "approved_by": ["701990"],
    "ticket_number": "CHG0041207",
    "idempotency_key": "reqp1pmpjhVdGEcVK1d5"
  },
  "delivery_status": "PENDING",
  "delivery_target": "identity-console-access-approval-intake",
  "delivery_attempts": [],
  "delivered_at": null,
  "receipt": null
}
```

*(Envelope attributes `specversion`, `id`, `source`, `type`, `subject`, `time`, `datacontenttype`, `data` are the CloudEvents 1.0 core attributes; `source` is a URI-reference identifying the producer and `subject` describes the event's subject. Okta's request payload also carries `requested`, `accessDuration` and `resourceType`/`accessScopeType` — the same information this envelope re-expresses as `approved_roles`.)*

### 7.6 `deliver_approval_event` → 200 with receipt (and the idempotent replay)

```json
{
  "event_id": "evt-6c2f0e8a-d431-4a83-9b0e-11b49b0e6c2f",
  "delivery_status": "DELIVERED",
  "delivered_at": "2026-08-19T09:20:03Z",
  "target": "identity-console-access-approval-intake",
  "receipt": {
    "receipt_id": "rcpt-9f2b41c7aa03",
    "intake_reference": "intake-3f9d2c81",
    "target": "identity-console-access-approval-intake",
    "received_at": "2026-08-19T09:20:03Z",
    "stored_request_id": "reqp1pmpjhVdGEcVK1d5",
    "stored_employee_id": "701984",
    "stored_approved_role_ids": ["rol-fin-approver"],
    "intake_status": "RECEIVED",
    "provisioning_effect": "none",
    "replayed": false
  }
}
```

Replay of the same call:

```json
{
  "event_id": "evt-6c2f0e8a-d431-4a83-9b0e-11b49b0e6c2f",
  "delivery_status": "DELIVERED",
  "delivered_at": "2026-08-19T09:20:03Z",
  "target": "identity-console-access-approval-intake",
  "receipt": {
    "receipt_id": "rcpt-9f2b41c7aa03",
    "intake_reference": "intake-3f9d2c81",
    "stored_request_id": "reqp1pmpjhVdGEcVK1d5",
    "stored_employee_id": "701984",
    "stored_approved_role_ids": ["rol-fin-approver"],
    "intake_status": "RECEIVED",
    "provisioning_effect": "none",
    "replayed": true
  }
}
```

*(The intake model mirrors Okta's `requestedFor.externalId` + `requested.entryId` pair and SailPoint's `requestedFor` + `requestedItems` payload: the console stores the transferred identifiers rather than resolving them, which is why `provisioning_effect` is always `none` and the console's own approval intake — not this system — is what provisioning consults.)*

### 7.7 `validate_request` (dry run, no state change)

```json
{
  "overall": "PARTIALLY_ELIGIBLE",
  "items": [
    {
      "entry_id": "cenb0oADRXTBKOLGLNR",
      "verdict": "ELIGIBLE",
      "reasons": [],
      "resolved_approval_levels": [
        { "sequence": 1, "approver_employee_id": "701990", "approver_display_name": "Nisha Kapoor", "approver_type": "manager" }
      ],
      "effective_start_date": "2026-08-24T00:00:00Z",
      "effective_end_date": "2026-11-22T00:00:00Z",
      "effective_duration_days": 90
    },
    {
      "entry_id": "cen9xQ2mLpTrVuWb31a7",
      "verdict": "INELIGIBLE",
      "reasons": [
        { "code": "NOT_IN_SEGMENT", "message": "Production Deploy is requestable only by seg-engineering and seg-security-privileged." },
        { "code": "DURATION_EXCEEDS_MAX", "message": "Requested 60 days exceeds max_duration_days 21." }
      ],
      "resolved_approval_levels": [],
      "effective_start_date": null,
      "effective_end_date": null,
      "effective_duration_days": null
    }
  ],
  "conflicts": [
    { "type": "DUPLICATE_OPEN_REQUEST", "request_id": "reqk9Gf3xQv2Lm8Tb1wZ", "item_id": "itm-001188" }
  ],
  "form_instances_required": ["cen9xQ2mLpTrVuWb31a7"]
}
```

### 7.8 `list_approvals` (approver inbox)

```json
{
  "value": [
    {
      "approval_id": "apr-3d77c1a0-9b52-4f1e-a0d5-77c2e9b1a5f8",
      "request_id": "reqp1pmpjhVdGEcVK1d5",
      "number": "REQ0010248",
      "item_id": "itm-001204",
      "role_display_name": "Finance Approver",
      "requested_for_employee_id": "701984",
      "requested_for_name": "Barbara Jensen",
      "requested_by_type": "SELF",
      "approver_employee_id": "701990",
      "approver_type": "manager",
      "sequence": 1,
      "status": "PENDING",
      "created": "2026-08-17T16:41:02Z",
      "due_at": "2026-08-24T16:41:02Z",
      "escalation_level": 0
    }
  ],
  "next_cursor": null
}
```

*(SailPoint's pending approvals endpoint is authorised by the `owner-id` query parameter — the approver's identity — and is the documented way to find work awaiting a decision; it is also the endpoint SailPoint tells integrators to use to detect duplicate/already-in-flight requests.)*

### 7.9 `cancel_request` → 200 (SailPoint `POST /access-requests/v1/cancel` semantics)

```json
{
  "request_id": "reqc4b7e1d92a6f3e0b7c1a",
  "number": "REQ0010231",
  "status": "CANCELED",
  "resolution_reason": "REQUEST_WITHDRAWN",
  "resolved": "2026-08-18T11:02:17Z",
  "comment": "Withdrawn: manager and I agreed to revisit after the Q3 close."
}
```

Refusal when the approval step has already been passed:

```json
{
  "errorCode": "E0000021",
  "errorSummary": "Access request reqc4b7e1d92a6f3e0b7c1a can no longer be canceled.",
  "errorLink": "https://access-requests.acme.example/v1/errors/E0000021",
  "errorId": "oae2GqvX2R2Jq2pRk5wF4yZ5Q",
  "errorCauses": [
    { "errorSummary": "A request can be canceled only if it has not passed the approval step." }
  ]
}
```

### 7.10 `get_request_audit_trail`

```json
{
  "value": [
    { "audit_id": "aud-1a7c…", "event_type": "REQUEST_SUBMITTED", "actor_employee_id": "701984", "occurred_at": "2026-08-17T16:41:02Z", "detail": { "item_count": 2, "request_type": "GRANT_ACCESS" } },
    { "audit_id": "aud-2b8d…", "event_type": "APPROVAL_CREATED", "actor_employee_id": "system", "occurred_at": "2026-08-17T16:41:02Z", "detail": { "approval_id": "apr-3d77c1a0-9b52-4f1e-a0d5-77c2e9b1a5f8", "approver_employee_id": "701990", "sequence": 1 } },
    { "audit_id": "aud-3c9e…", "event_type": "APPROVAL_DECIDED", "actor_employee_id": "701990", "occurred_at": "2026-08-19T09:12:44Z", "detail": { "approval_id": "apr-3d77c1a0-9b52-4f1e-a0d5-77c2e9b1a5f8", "decision": "approve" } },
    { "audit_id": "aud-4d0f…", "event_type": "REQUEST_RESOLVED", "actor_employee_id": "system", "occurred_at": "2026-08-19T09:12:44Z", "detail": { "status": "PARTIALLY_APPROVED", "resolution_reason": "PARTIAL_APPROVAL" } },
    { "audit_id": "aud-5e10…", "event_type": "EVENT_EMITTED", "actor_employee_id": "system", "occurred_at": "2026-08-19T09:12:44Z", "detail": { "event_id": "evt-6c2f0e8a-d431-4a83-9b0e-11b49b0e6c2f" } },
    { "audit_id": "aud-6f21…", "event_type": "EVENT_DELIVERY_FAILED", "actor_employee_id": "system", "occurred_at": "2026-08-19T09:14:00Z", "detail": { "attempt": 1, "target": "identity-console-access-approval-intake", "http_status": 502, "error_code": "TARGET_UNAVAILABLE" } },
    { "audit_id": "aud-7032…", "event_type": "EVENT_DELIVERED", "actor_employee_id": "system", "occurred_at": "2026-08-19T09:20:03Z", "detail": { "attempt": 2, "receipt_id": "rcpt-9f2b41c7aa03", "intake_reference": "intake-3f9d2c81" } }
  ],
  "next_cursor": null
}
```

### 7.11 `get_reference_data` (excerpt)

```json
{
  "request_status": [
    { "code": "SUBMITTED", "label": "Submitted" },
    { "code": "PENDING_APPROVAL", "label": "Pending approval" },
    { "code": "APPROVED", "label": "Approved" },
    { "code": "PARTIALLY_APPROVED", "label": "Partially approved" },
    { "code": "DENIED", "label": "Denied" },
    { "code": "REJECTED", "label": "Rejected at submission" },
    { "code": "CANCELED", "label": "Canceled" },
    { "code": "EXPIRED", "label": "Expired" }
  ],
  "reason_code": [
    { "code": "DUPLICATE_OPEN_REQUEST", "label": "Duplicate of an open request", "description": "Another non-terminal request from this employee already covers the same entry and access type." },
    { "code": "NO_APPROVER_FOUND", "label": "No approver could be resolved", "description": "The HR management chain yielded no active approver for this employee." },
    { "code": "FORM_INSTANCE_REQUIRED", "label": "Required form not completed", "description": "The catalogue entry defines a form and no form_instance_id was supplied." }
  ],
  "delivery_target": [
    { "code": "identity-console-access-approval-intake", "label": "Identity console approval intake", "enabled": true },
    { "code": "itsm-ticket-comment", "label": "ITSM ticket comment", "enabled": false }
  ],
  "approval_window_config": {
    "approval_due_days": 7,
    "approval_due_days_high_urgency": 2,
    "request_expiry_days": 14,
    "max_escalations": 1,
    "max_delivery_attempts": 5,
    "max_items_per_request": 25
  }
}
```

### 7.12 `list_approval_events` (sparse outbox view)

```json
{
  "value": [
    {
      "event_id": "evt-6c2f0e8a-d431-4a83-9b0e-11b49b0e6c2f",
      "subject": "reqp1pmpjhVdGEcVK1d5",
      "time": "2026-08-19T09:12:44Z",
      "data": { "employee_id": "701984", "decision": "PARTIALLY_APPROVED", "approved_roles": [{ "role_id": "rol-fin-approver" }] },
      "delivery_status": "DELIVERED",
      "delivered_at": "2026-08-19T09:20:03Z",
      "delivery_target": "identity-console-access-approval-intake",
      "attempt_count": 2
    },
    {
      "event_id": "evt-7d30f19b-e542-4b94-a10f-22c50f9d7e30",
      "subject": "reqm8Ht4yRw3Mn9Uc2xA",
      "time": "2026-08-21T13:05:10Z",
      "data": { "employee_id": "701986", "decision": "APPROVED", "approved_roles": [{ "role_id": "rol-snowflake-analyst" }] },
      "delivery_status": "PENDING",
      "delivered_at": null,
      "delivery_target": "identity-console-access-approval-intake",
      "attempt_count": 0
    }
  ],
  "next_cursor": null
}
```

## Sources

- Okta Identity Governance — Access Requests V2, Requests API: request object (`id`, `created`, `createdBy`, `lastUpdated`, `lastUpdatedBy`, `status` enum `SUBMITTED/REJECTED/PENDING/APPROVED/DENIED/CANCELED/EXPIRED`, `requestedBy`/`requestedFor` principals, `requested.entryId`, `accessDuration`, `requesterFieldValues`, `riskAssessment`), SCIM `filter` on `status`/`requestedFor`/`lastUpdated`, `201/202` create semantics, `after`/`limit`/`orderBy`, rate-limit headers, on-behalf-of settings — https://developer.okta.com/docs/api/iga/openapi/governance-production-requests-admin-v2-reference/requests · product flow: https://help.okta.com/oie/en-us/content/topics/identity-governance/access-requests/ar-overview.htm
- SailPoint Identity Security Cloud V3 / v1 API — Submit access request `POST /access-requests/v1` (202, asynchronous, GRANT_ACCESS / REVOKE_ACCESS / MODIFY_ACCESS, `requestedFor` + `requestedItems` with `type` ROLE|ACCESS_PROFILE|ENTITLEMENT, `startDate` sunrise / `removeDate` sunset in future UTC, duplicate handling, request-on-behalf-of restrictions, entitlement/identity limits, forms via `formDefinitionId`/`formInstanceId`) — https://developer.sailpoint.com/docs/api/create-access-request-v-1 · Cancel access request `POST /access-requests/v1/cancel` (cancelable only before the approval step; submitter or ORG_ADMIN) — https://developer.sailpoint.com/docs/api/cancel-access-request-v-1/ · Approve access request approval `POST /access-request-approvals/v1/:approvalId/approve` and reject counterpart (202; approval owner or ORG_ADMIN only) — https://developer.sailpoint.com/docs/api/approve-access-request-v-1/ · Pending access request approvals (`owner-id` authorization) and approval-escalation policy API — https://developer.sailpoint.com/redoc/sailpoint-api-v3-light.html
- Microsoft Graph / Entra entitlement management — `accessPackageAssignmentRequest` (`id`, `requestType` `userAdd|userUpdate|userRemove|adminAdd|adminUpdate|adminRemove|systemAdd|systemUpdate|systemRemove`, `state` `submitted|pendingApproval|delivering|delivered|deliveryFailed|denied|scheduled|canceled|partiallyDelivered`, `status`, `justification`, `schedule`, `answers`, `completedDateTime`, `createdDateTime`, cancel/reprocess/resume methods) — https://learn.microsoft.com/en-us/graph/api/resources/accesspackageassignmentrequest?view=graph-rest-1.0 · approval & escalation approver policy — https://learn.microsoft.com/en-us/entra/id-governance/entitlement-management-access-package-approval-policy
- ServiceNow — approval field value semantics (`Not Yet Requested` → `Requested` → `Approved`/`Rejected`) and `sc_request`/`sc_req_item`/`sysapproval_approver` model — https://jace.pro/blog/the-approval-field-and-why-it-works-the-way-it-does/ and https://support.ucsd.edu/its?id=kb_article_view&sysparm_article=KB0034480 · delegate approvals (`sys_user_delegate`) — https://www.servicenow.com/docs/r/servicenow-platform/self-service/t_DelegateApprovalsTasks.html
- RFC 7643 (SCIM 2.0 Core Schema) §4.1.2 Enterprise User extension — `employeeNumber`, `costCenter`, `organization`, `division`, `department`, `manager` (`managerId`, `value`, `displayName`) — https://datatracker.ietf.org/doc/html/rfc7643 · schema URI registry: https://www.iana.org/assignments/scim
- CloudEvents 1.0 — required core attributes `specversion`/`id`/`source`/`type`, optional `subject`/`time`/`datacontenttype`/`dataschema`, JSON format — https://cloudevents.io/ and https://github.com/cloudevents/spec/blob/main/cloudevents/spec.md
- Ecosystem brief (user-provided) — AccessRequests owns submitted access requests, requested roles, approval decisions and `request_id`; references `employee_id`; approval must not imply an account grant; the approval event transfers `request_id`, `employee_id` and the approved roles into the identity console's inspectable intake.