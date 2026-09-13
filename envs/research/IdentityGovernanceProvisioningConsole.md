# Identity Governance Provisioning Console (real-API reproduction)

## 1. Direction

Build an **identity & access management (IAM) provisioning and access-review console** for a mid-size enterprise: it holds user accounts, an approved role/permission-set catalog, an entitlement catalog (access packages), and **dated provisioning sessions and CAB change windows confined to August–September 2026**. The gap it fills: existing catalogs of tool-use environments cover CRUD over a single resource family; this one reproduces the *governance loop* that IAM consoles actually exercise — schedule a window → grant approved roles inside the window → run an access verification that reconciles live assignments against the approved plan → record the reviewer's decision and remediation result. Every resource, field, enum, and response body below is copied from Microsoft Graph (Entra user / PIM / access reviews / entitlement management), Okta Identity Governance, AWS IAM Identity Center, SCIM RFC 7643, and ServiceNow Change Management.

## 2. Overview

The console is the system of record for four interlocking concerns:

- **Accounts** (`account`) — workforce identities, modelled on the Microsoft Entra `user` resource ([Graph v1.0 user resource type](https://learn.microsoft.com/en-us/graph/api/resources/user?view=graph-rest-1.0)) and the SCIM 2.0 `User` schema ([RFC 7643 §4.1](https://datatracker.ietf.org/doc/html/rfc7643)).
- **Catalogs** (`catalog`, `role`, `entitlement`) — what access is *approved* to be granted. A catalog is a Microsoft Entra `accessPackageCatalog`; a role is an approved privileged/business role with a max duration and an approval flag (Entra `unifiedRoleDefinition` + PIM request rules; AWS `PermissionSet` with an ISO-8601 `SessionDuration`); an entitlement is a requestable access package (Entra `accessPackage`, Okta catalog entry).
- **Provisioning sessions and change windows** (`provisioning_session`, `change_window`) — when work may happen. A provisioning session is a dated batch run with scheduled/started/completed timestamps and task/user counters (Microsoft Graph `identityGovernance.run`); a change window is a CAB change request with a planned start/end and an ITIL state model (ServiceNow Change Management).
- **Assignments and verification** (`role_assignment`, `access_verification`, `verification_finding`) — what was actually granted, and the certified reconciliation of that against the plan (Microsoft Entra PIM `unifiedRoleAssignmentScheduleRequest`, Entra access reviews `accessReviewInstance` + `accessReviewInstanceDecisionItem`, Okta access-certification review `decision`/`remediationStatus`).

Flow: `create_change_window` → `update_change_window` (approve) → `create_provisioning_session` (dated inside the window) → `assign_role` / `revoke_role_assignment` (executed inside the window) → `run_access_verification` (reconcile assigned vs planned) → `record_verification_outcome` (certify or remediate).

## 3. Entities

### 3.1 `account`
Workforce user account. Source: Entra `user` resource ([Graph](https://learn.microsoft.com/en-us/graph/api/resources/user?view=graph-rest-1.0)); SCIM `User` core schema and common attributes ([RFC 7643 §3.1, §4.1](https://datatracker.ietf.org/doc/html/rfc7643)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | read-only, opaque, stable, non-reassignable (SCIM `id`) | generated UUID | Unique identifier across the console |
| external_id | string | optional, `\|\|<=255`, client-issued, case-exact (SCIM `externalId`) | null | IdP/HR identifier, used to locate the account without a local mapping |
| user_name | string | **required, unique, immutable**, email-shaped (SCIM `userName`, `uniqueness: server`; Graph `userPrincipalName`) | — | Login identifier |
| display_name | string | **required**, max 256, cannot be cleared (Graph `displayName`) | — | Displayed name |
| given_name / family_name | string | max 64 | null | Name parts (Graph `givenName`/`surname`) |
| mail | string | required on create, SMTP, no accent chars (Graph `mail`) | — | Primary SMTP address |
| account_enabled | boolean | required on create; sensitive action (Graph `accountEnabled`) | `true` | `false` = sign-in blocked |
| department | string | max 64 | null | Org unit used for session scoping |
| job_title | string | max 128 | null | Job title |
| employee_id | string | max 16 (Graph `employeeId`) | null | HR identifier |
| employee_type | enum `Employee`\|`Contractor`\|`Vendor`\|`Consultant` | (Graph `employeeType`) | `Employee` | Worker type; drives privileged-access rules |
| employee_hire_date | timestamp | ISO-8601 UTC | null | Graph `employeeHireDate` |
| employee_leave_date | timestamp | ISO-8601 UTC | null | Graph `employeeLeaveDateTime`; non-null in the past forces an offboarding session |
| manager_id | string | FK → `account.id` | null | Graph `manager` navigation property |
| office_location | string | max 128 | null | Graph `officeLocation` |
| status | enum `provisioning`\|`active`\|`disabled`\|`soft_deleted` | derived, read-only | `provisioning` | Lifecycle state |
| provisioning_state | enum `delivering`\|`partiallyDelivered`\|`delivered`\|`deliveryFailed` | (Entra `accessPackageAssignmentState`) | `delivering` | Target-system delivery state |
| source | enum `scim`\|`hr_import`\|`manual` | read-only | `manual` | How the account entered the directory |
| created_at / updated_at | timestamp | read-only (`meta.created`, `meta.lastModified`) | now | |
| deleted_at | timestamp | nullable; restore allowed for 30 days (Graph deleted items) | null | Soft-delete time |
| version | string | read-only, weak ETag (`W/"…"`, SCIM `meta.version`) | generated | Optimistic concurrency |

### 3.2 `catalog`
Container of approved packages. Source: Entra `accessPackageCatalog` ([entitlement management overview](https://learn.microsoft.com/en-us/graph/api/resources/entitlementmanagement-overview?view=graph-rest-1.0)).

- `id` (string, e.g. `cat-finance-001`) · `display_name` (string, required) · `description` (string) · `catalog_type` enum `userManaged`\|`serviceDefault`\|`governance` (default `userManaged`) · `state` enum `enabled`\|`disabled` (default `enabled`) · `is_externally_visible` (boolean, default `false`) · `owner_ids` (string[]) · `created_at` / `modified_at` (timestamp, read-only)

### 3.3 `role` (approved role)
Source: Entra `unifiedRoleDefinition` + PIM assignment rules ([unifiedRoleAssignmentScheduleRequest](https://learn.microsoft.com/en-us/graph/api/resources/unifiedroleassignmentschedulerequest?view=graph-rest-1.0)); AWS `PermissionSet` ([API_PermissionSet](https://docs.aws.amazon.com/singlesignon/latest/APIReference/API_PermissionSet.html)).

- `id` (string, e.g. `rol-priv-helpdesk`) · `display_name` (string, required, max 128) · `description` (string, max 700) · `role_type` enum `directory_role`\|`permission_set`\|`app_role` · `catalog_id` (FK → `catalog.id`, required) · `scope_type` enum `tenant`\|`administrative_unit`\|`aws_account` · `scope_id` (string; `/` for tenant-wide per PIM `directoryScopeId`; 12-digit account id for `aws_account` per AWS `TargetId` pattern `\d{12}`) · `session_duration` (string, ISO-8601 duration, AWS pattern `(-?)P(?=\d|T\d)…`, default `PT8H`) · `is_privileged` (boolean, default `false`) · `requires_approval` (boolean, default `false`; PIM approval) · `max_assignment_days` (integer, default `90`) · `risk_level` enum `low`\|`medium`\|`high`\|`critical` (default `low`) · `status` enum `approved`\|`deprecated`\|`retired` (default `approved`) · `created_at`

### 3.4 `entitlement`
Requestable access package / entitlement bundle. Source: Entra `accessPackage` ([Graph](https://learn.microsoft.com/en-us/graph/api/resources/accesspackage?view=graph-rest-1.0)); Okta IGA catalog entry ("A catalog entry represents a requestable resource for Access Requests… child entries for requestable entitlements").

- `id` (string) · `catalog_id` (FK, required) · `display_name` (string, required) · `description` (string) · `resource_type` enum `group`\|`application`\|`site`\|`aws_account` · `resource_id` (string) · `is_hidden` (boolean, default `false`, Graph `isHidden`) · `is_requestable` (boolean, default `true`) · `assignment_policy_id` (string, nullable) · `default_duration_days` (integer, default `90`) · `max_duration_days` (integer, default `365`) · `requires_justification` (boolean, default `false`) · `approval_required` (boolean, default `true`) · `incompatible_with` (string[] of entitlement ids; Graph `incompatibleAccessPackages` — separation-of-duties) · `owner_id` (FK → `account.id`) · `status` enum `enabled`\|`disabled` (default `enabled`)

### 3.5 `provisioning_session`
Dated batch of provisioning work. Source: Microsoft Graph `microsoft.graph.identityGovernance.run` ([run resource type](https://learn.microsoft.com/en-us/graph/api/resources/identitygovernance-run?view=graph-rest-1.0)).

- `id` (string, e.g. `ses-2026-08-onboard-wave1`) · `display_name` (string, required) · `session_type` enum `onboarding`\|`role_change`\|`offboarding`\|`bulk_sync` · `status` enum `scheduled`\|`queued`\|`inProgress`\|`completed`\|`completedWithErrors`\|`canceled`\|`failed` (values `queued`, `inProgress`, `completed`, `completedWithErrors`, `canceled`, `failed` from `lifecycleWorkflowProcessingStatus`; `scheduled` added for not-yet-queued sessions) · `workflow_execution_type` enum `scheduled`\|`onDemand`\|`activatedWithScope` (Graph `workflowExecutionType`) · `scheduled_start` / `scheduled_end` (timestamp, **must fall inside 2026-08-01T00:00:00Z – 2026-09-30T23:59:59Z and inside the linked window's `planned_start`/`planned_end`) · `started_at` / `completed_at` / `last_updated_at` (timestamp, read-only) · `change_window_id` (FK → `change_window.id`, required) · `scope_department` (string, nullable) · `scope_account_ids` (string[], max 200) · `connector` enum `scim`\|`hr_import` (default `scim`) · `total_accounts` / `successful_accounts` / `failed_accounts` (integer, read-only) · `total_operations` / `failed_operations` (integer, read-only) · `planned_assignments` (array of `planned_assignment`, below) · `errors` (array of `{code, message, occurred_date_time}`)

`planned_assignment`: `account_id` (FK) · `resource_kind` enum `role`\|`entitlement` · `resource_id` (FK → `role.id` or `entitlement.id`) · `action` enum `adminAssign`\|`adminRemove` (PIM `action`) · `planned_start` / `planned_end` (timestamp, inside session window) · `justification` (string)

### 3.6 `change_window`
CAB-approved window. Source: ServiceNow Change Management change request fields and ITIL state model — "Normal changes progress through all states: New, Assess, Authorize, Scheduled, Implement, Review, and Closed"; Standard changes are pre-authorized, so Assess is skipped ([ServiceNow: state progression for change models](https://www.servicenow.com/docs/r/it-service-management/change-management/normal-standard-emergency-states.html), [Change Management API](https://www.servicenow.com/docs/r/api-reference/rest-apis/change-management-api.html)).

- `id` (string) · `number` (string, `CHG` + 7 digits, read-only) · `short_description` (string, required) · `description` (string) · `change_type` enum `normal`\|`standard`\|`emergency` (required) · `state` enum `new`\|`assess`\|`authorize`\|`scheduled`\|`implement`\|`review`\|`closed`\|`canceled` (ServiceNow state values −5 New, −2 Scheduled rendered as names; default `new`) · `risk` enum `low`\|`moderate`\|`high`\|`critical` · `planned_start` / `planned_end` (timestamp, required together; must lie in the Aug–Sep 2026 envelope) · `work_start` / `work_end` (timestamp, actual, read-only) · `requested_by` (FK → `account.id`) · `assignment_group` (string, default `IAM Provisioning`) · `approval` enum `not_requested`\|`requested`\|`approved`\|`rejected` (default `not_requested`) · `approved_by` (FK, nullable) · `approval_dt` (timestamp, nullable) · `close_code` (string, nullable; required on `closed`) · `session_ids` (string[], derived) · `affected_entitlement_ids` (string[]) · `conflict_ids` (string[] of overlapping windows of type `normal`/`emergency` with `state` in `scheduled`/`implement`)

### 3.7 `role_assignment`
The grant record. Source: Entra PIM `unifiedRoleAssignmentScheduleRequest` and AWS `AccountAssignmentOperationStatus` ([AWS CreateAccountAssignment](https://docs.aws.amazon.com/singlesignon/latest/APIReference/API_CreateAccountAssignment.html)).

- `id` (string) · `account_id` (FK, required) · `resource_kind` enum `role`\|`entitlement` (required) · `role_id` / `entitlement_id` (FK, exactly one set) · `action` enum `adminAssign`\|`adminUpdate`\|`adminRemove`\|`adminExtend`\|`adminRenew`\|`selfActivate`\|`selfDeactivate` (required; PIM `action`) · `status` enum `pendingApproval`\|`granted`\|`denied`\|`revoked`\|`expired`\|`canceled`\|`failed` (default `pendingApproval` when the role requires approval, else `granted`) · `assignment_state` enum `active`\|`eligible` (default `active`; PIM `unifiedRoleAssignmentSchedule`) · `provisioning_status` enum `IN_PROGRESS`\|`SUCCEEDED`\|`FAILED` (AWS `Status`; default `SUCCEEDED` for in-console grants) · `failure_reason` (string, nullable; AWS `FailureReason`) · `request_id` (string, AWS `RequestId`) · `justification` (string, min 10 chars when privileged) · `ticket_info` (`{ticket_number, ticket_system}`, PIM `ticketInfo`) · `directory_scope_id` (string, default `/`) · `app_scope_id` (string, nullable) · `principal_type` enum `USER`\|`GROUP` (default `USER`; AWS) · `is_validation_only` (boolean, default `false`; PIM `isValidationOnly`) · `start_date_time` / `end_date_time` (timestamp, required on `adminAssign`) · `requested_by` / `approved_by` (FK, nullable) · `approval_id` (string, nullable; PIM `approvalId`) · `session_id` / `change_window_id` (FK, nullable for out-of-band grants) · `is_planned` (boolean, derived — true when a matching `planned_assignment` exists) · `created_at` / `completed_at` (timestamp; PIM `createdDateTime`/`completedDateTime`)

### 3.8 `access_verification`
One reconciliation run against the approved plan. Source: Entra `accessReviewInstance` ([Graph](https://learn.microsoft.com/en-us/graph/api/resources/accessreviewinstance?view=graph-rest-1.0)).

- `id` (string) · `session_id` (FK, required) · `change_window_id` (FK) · `scope` (`{account_ids[], department, entitlement_ids[], role_ids[]}`) · `status` enum `initializing`\|`notStarted`\|`starting`\|`inProgress`\|`completing`\|`completed`\|`autoReviewing`\|`autoReviewed` (status values verbatim from `accessReviewInstance.status`) · `start_date_time` / `end_date_time` (timestamp) · `reviewers` (array of `{id, query, user_id}` — `accessReviewReviewerScope`) · `planned_count` / `actual_count` / `findings_count` (integer) · `variance_counts` (`{in_plan, excess_access, missing_access, expired_assignment, out_of_window}`) · `errors` (array of `{code, message, occurred_date_time}`) · `created_at` / `applied_at` (timestamp)

### 3.9 `verification_finding`
One decision item = one principal's access to one resource. Source: Entra `accessReviewInstanceDecisionItem` and Okta IGA review `decision` / `remediationStatus`.

- `id` (string) · `verification_id` (FK) · `principal_id` (FK → `account.id`) · `principal_link` (string, e.g. `https://graph.microsoft.com/v1.0/users/{id}`) · `resource_kind` enum `role`\|`entitlement` · `resource_id` / `resource_display_name` / `resource_link` · `variance_type` enum `in_plan`\|`excess_access`\|`missing_access`\|`expired_assignment`\|`out_of_window` · `recommendation` enum `approve`\|`deny`\|`no_info_available` (Entra `recommendation` values) · `decision` enum `notReviewed`\|`approve`\|`deny`\|`dontKnow` (Entra values; Okta equivalents `UNREVIEWED`\|`APPROVE`\|`REVOKE` are mapped on output) · `justification` (string) · `reviewed_by` (FK → `account.id`) · `reviewed_date_time` (timestamp, nullable) · `decided_at` (timestamp, nullable — null while `notReviewed`, per Okta review semantics) · `apply_result` enum `new`\|`appliedSuccessfully`\|`appliedWithUnknownFailure`\|`appliedSuccessfullyButObjectNotFound`\|`applyNotSupported` (default `new`) · `apply_description` (string) · `remediation_status` enum `none`\|`open`\|`error`\|`success`\|`manual` (Okta `remediationStatus`, default mapped: `new`→`open`) · `remediation_assignment_id` (FK → `role_assignment.id`, nullable)

## 4. Tools

21 tools. Each is either the discovery path for a valid identifier/parameter, a state advance, an effect verifier, or a recovery path.

### Discovery

1. **`list_accounts`** — find accounts to verify or modify.
   Params: `department` (string) · `employee_type` (enum) · `status` (enum) · `account_enabled` (boolean) · `user_name_prefix` (string) · `top` (int, default 25, max 200) · `after` (cursor). Behaviour: case-insensitive filter; returns `{"@odata.count", "value": [account-summary…]}`. Errors: `400 invalidFilter`. Summary shape = `id, user_name, display_name, department, employee_type, account_enabled, status, provisioning_state`.
2. **`get_account`** — resolve one account and see its live assignments.
   Params: `account_id` (string) **or** `user_name` (string); `include_assignments` (boolean, default `true`). Returns the full account plus `assignments[]` (role/entitlement, status, end_date_time). Errors: `404 ResourceNotFound`.
3. **`create_account`** — onboard a workforce identity.
   Params: `user_name` (required, unique, immutable) · `display_name` (required) · `mail` (required) · `given_name` · `family_name` · `department` · `job_title` · `employee_id` · `employee_type` (default `Employee`) · `employee_hire_date` · `manager_id` · `office_location` · `account_enabled` (default `true`) · `external_id` · `source` (default `manual`). Behaviour: per Graph, `displayName`, `mailNickname`-equivalent and `accountEnabled` are required to create a user; `user_name` must be unique and is never updated afterwards (SCIM `uniqueness: server`, Graph immutable `userPrincipalName`). Sets `status=provisioning`, `provisioning_state=delivering`. Returns `201` + account. Errors: `400 ValidationException` (missing `display_name`/`mail`), `409 ConflictException` (`user_name` taken).
4. **`update_account`** — correct attributes, deactivate, or reactivate.
   Params: `account_id` · any of `display_name`, `given_name`, `family_name`, `mail`, `department`, `job_title`, `employee_type`, `employee_leave_date`, `manager_id`, `office_location`, `account_enabled`. Behaviour: `account_enabled=false` → `status=disabled` and an advisory list of assignments that must be revoked; `employee_leave_date` in the past without an existing `offboarding` session → `409` (mirrors Graph convention that `department`, `employeeHireDate`, `employeeLeaveDateTime` are automation inputs). `display_name` cannot be cleared. Returns updated account. Errors: `400`, `404`, `409 ConflictException`, `412 PreconditionFailed` (stale `version`).
5. **`list_catalogs`** — discover catalog ids used by `list_roles` / `list_entitlements`. Params: `state` (enum, default `enabled`) · `catalog_type` (enum). Returns `value: [catalog…]`.
6. **`list_roles`** — browse the approved role catalog. Params: `catalog_id` · `role_type` · `is_privileged` (boolean) · `status` (default `approved`) · `display_name_contains` · `top`/`after`. Returns verbose roles including `session_duration`, `requires_approval`, `max_assignment_days`, `risk_level`.
7. **`get_role`** — read one role's constraints before assigning (approval? max days? session duration? scope?). Params: `role_id`. Errors: `404`.
8. **`list_entitlements`** — browse requestable packages. Params: `catalog_id` · `resource_type` · `is_requestable` · `is_hidden` (default `false`) · `display_name_contains` · `top`/`after`.
9. **`get_entitlement`** — read one package including `incompatible_with`, `requires_justification`, `approval_required`, duration bounds. Params: `entitlement_id`. Errors: `404`.

### Scheduling (change windows & provisioning sessions)

10. **`create_change_window`** — request a CAB window inside Aug–Sep 2026.
    Params: `short_description` (required) · `change_type` (required, `normal`\|`standard`\|`emergency`) · `planned_start` (required) · `planned_end` (required) · `risk` (default `moderate`) · `description` · `requested_by` · `assignment_group` (default `IAM Provisioning`) · `affected_entitlement_ids` (string[]). Behaviour: `normal` → `state=new`, `approval=requested`; `standard` → **pre-authorized**: `state=scheduled`, `approval=approved`, `approval_dt=now`; `emergency` → `state=new`, `approval=requested`, `risk` forced to at least `high`. `planned_start` must be ≥ now and both bounds inside the envelope; `planned_end > planned_start`. Populates `conflict_ids` with overlapping `normal`/`emergency` windows already in `scheduled`/`implement`. Returns `201` + window. Errors: `400 ValidationException` (missing planned times — cf. ServiceNow "specified change request is missing the planned start and end times"), `409 ConflictException` (overlap with an approved window for the same `affected_entitlement_ids`).
11. **`update_change_window`** — advance the ITIL state machine, record approval, set actual work times, close.
    Params: `change_window_id` (required) · `target_state` (`new`\|`assess`\|`authorize`\|`scheduled`\|`implement`\|`review`\|`closed`\|`canceled`) · `approval` (`approved`\|`rejected`) · `approved_by` · `work_start` / `work_end` · `close_code` · `risk`. Behaviour: forward-only transitions; `normal`: new→assess→authorize→scheduled→implement→review→closed; `standard`: new→scheduled→implement→review→closed; `emergency`: new→authorize→implement→review→closed. Entering `implement` requires `approval=approved` and `now ≥ planned_start`; leaving `implement` sets `work_end`. `canceled` allowed only from `new`/`assess`/`authorize`/`scheduled`. Returns window. Errors: `400 InvalidStateTransition`, `409 ConflictException` (a linked session is `inProgress`), `404`.
12. **`create_provisioning_session`** — schedule a dated batch inside an approved window.
    Params: `display_name` (required) · `session_type` (required) · `change_window_id` (required) · `scheduled_start` / `scheduled_end` (required) · `connector` (default `scim`) · `scope_department` · `scope_account_ids` · `planned_assignments` (array of `planned_assignment`; each `account_id`, `resource_kind`, `resource_id`, `action`, `planned_start`, `planned_end`, `justification`). Behaviour: validates window `state ∈ {authorize, scheduled, implement}` for `normal`/`emergency` and any non-canceled state for `standard`; validates every `planned_start`/`planned_end` inside `scheduled_start..scheduled_end` and inside the envelope; validates each planned role is `status=approved` and each planned assignment respects `max_assignment_days`. Session starts at `status=scheduled`, counters zeroed. Returns `201` + session. Errors: `400 ValidationException` (window not open / date outside Aug–Sep 2026 / duration over role max), `404`, `409 ConflictException` (duplicate `display_name`).
13. **`get_provisioning_session`** — inspect a session, its plan, and its live reconciliation counters.
    Params: `session_id`; `include_planned_assignments` (default `true`); `include_actual_assignments` (default `true`). Returns session with `planned_assignments`, `actual_assignments`, and a computed `drift = {missing_access, excess_access}` count. Errors: `404`.
14. **`list_provisioning_sessions`** — find sessions covering a date range (e.g. all of August and September 2026).
    Params: `status` (enum or list) · `session_type` · `from` / `to` (timestamps, inclusive, filtered on `scheduled_start`) · `change_window_id` · `top`/`after`.

### Granting (state advance)

15. **`assign_role`** — assign an approved role or entitlement to an account.
    Params: `account_id` (required) · `resource_kind` (required) · `resource_id` (required) · `justification` (required when privileged/justification-mandated, min 10 chars) · `start_date_time` (required) · `end_date_time` (required) · `session_id` · `ticket_number` · `ticket_system` · `is_validation_only` (default `false`) · `requested_by`. Behaviour: (a) validates account is `active` and resource `status=approved`/`enabled`; (b) enforces the **change-window gate** — when `session_id` is supplied, the linked window must be in `scheduled` or `implement`, and `start_date_time` must fall inside `planned_start..planned_end`; (c) enforces `max_assignment_days` and entitlement `max_duration_days`; (d) enforces separation of duties against `incompatible_with`; (e) creates a `role_assignment` with `action=adminAssign`, PIM `directory_scope_id` from the role, `principal_type=USER`, `provisioning_status=SUCCEEDED` and a generated `request_id`; status `pendingApproval` when `requires_approval`, else `granted` with `assignment_state=active`. `is_validation_only=true` returns the validation verdict without persisting (PIM `isValidationOnly`). Returns `201` + assignment. Errors: `400 ValidationException`, `404 ResourceNotFound`, `409 ConflictException` (incompatible assignment / duplicate live grant / window not open — AWS `ConflictException` semantics), `422 ChangeWindowNotOpen`.
16. **`decide_role_assignment`** — recovery path for `pendingApproval`; approve or deny a grant.
    Params: `assignment_id` (required) · `decision` (`approve`\|`deny`, required) · `justification` · `approver_id`. Behaviour: only valid while `status=pendingApproval`; approve → `status=granted`, `assignment_state=active`, `approved_by`, `completed_at=now`; deny → `status=denied`, `failure_reason` set. Returns assignment. Errors: `409 ConflictException` (already decided), `404`.
17. **`revoke_role_assignment`** — remove access (PIM `adminRemove`).
    Params: `assignment_id` (required) · `justification` · `requested_by`. Behaviour: valid for `status ∈ {granted, pendingApproval}`; sets `action=adminRemove`, `status=revoked`, `completed_at=now`; if the assignment was `is_planned=true` the parent session's `failed_operations` is **not** incremented but a reconciliation drift will surface (missing assignment) at verification time. Returns assignment. Errors: `400 InvalidState`, `404`.
18. **`list_role_assignments`** — verify the effect of grants; the only place `provisioning_status` and `failure_reason` are exposed.
    Params: `account_id` · `role_id` · `entitlement_id` · `status` · `session_id` · `change_window_id` · `is_planned` (boolean) · `active_on` (timestamp — returns assignments whose `start_date_time ≤ active_on ≤ end_date_time` and `status=granted`) · `top`/`after`.

### Verification

19. **`run_access_verification`** — the access verification check against the approved plan.
    Params: `session_id` (required) · `scope` (`{department, account_ids[], role_ids[], entitlement_ids[]}`) · `reviewers` (array of `{id, user_id, query}`, at least one required) · `end_date_time` (default = session `scheduled_end`). Behaviour: (a) refuses unless session `status ∈ {inProgress, completed, completedWithErrors}`; (b) refuses if any verification for the session is `status=inProgress`; (c) builds one finding per (account, resource) pair: actual grant matching a plan entry → `in_plan` / `recommendation=approve`; live grant absent from the plan → `excess_access` / `recommendation=deny`; plan entry with no live grant → `missing_access` / `recommendation=approve`; grant whose `end_date_time < now` → `expired_assignment` / `recommendation=deny`; grant whose `start_date_time` falls outside any window → `out_of_window` / `recommendation=deny`; (d) initialises every finding with `decision=notReviewed`, `apply_result=new`, `remediation_status=open`, `decided_at=null`; (e) returns the verification in `status=completed` with all findings. Returns `201` + verification + findings. Errors: `409 VerificationAlreadyRunning`, `409 SessionNotVerifiable`, `400 ValidationException`.
20. **`get_access_verification`** — re-verify state and read findings, optionally filtered.
    Params: `verification_id` · `decision` (enum) · `variance_type` (enum) · `principal_id` · `apply_result` (enum) · `top`/`after`. Returns the verification, `variance_counts`, and `findings[]`. Errors: `404`.
21. **`record_verification_outcome`** — record the reviewer's decision and (optionally) apply the remediation.
    Params: `verification_id` (required) · `findings` (required: array of `{finding_id, decision (approve\|deny\|dontKnow\|notReviewed), justification, applied (boolean, default `true`)}`) · `reviewer_id` (required) · `notes` (string, max 300 — Okta reviewer note length). Behaviour: validates each finding belongs to the verification and is still `decision=notReviewed`; sets `decision`, `justification`, `reviewed_by`, `reviewed_date_time`, `decided_at`; on `applied=true` sets `apply_result=appliedSuccessfully` (or `applyNotSupported` when the resource type cannot be remediated in-console) and drives remediation: `deny` on `excess_access`/`expired_assignment`/`out_of_window` → creates an `adminRemove` assignment and sets `remediation_status=success`; `approve` on `missing_access` → creates an `adminAssign` request (which may be `pendingApproval`); `approve` on `in_plan` → `remediation_status=none`; `dontKnow` → `remediation_status=manual`. Batched semantics follow Entra `batchRecordDecisions`; returns per-finding results plus a summary `{eligibleReviewRecordCount, appliedCount, failedCount, status}` modelled on Okta's bulk-review job response (`ACCEPTED`/`IN_PROGRESS`/`COMPLETED`/`ERROR`). Errors: `400 ValidationException`, `404 ResourceNotFound`, `409 VerificationClosed` (all findings already decided), `409 ConflictException` (a remediation grant collides with an incompatible assignment).

### Excluded as redundant or peripheral
Graph `user` delete/restore-listing/delta/`$select` plumbing, license and mailbox management, `appRoleAssignment` CRUD, `retrieveServiceProvisioningErrors`; Entra `accessPackageCatalog`/`accessPackage`/`unifiedRoleDefinition` create-update-delete (catalogs are seeded reference data, and `entitlement management` request-creation is replaced by `assign_role`); `accessReviewScheduleDefinition` CRUD (verification runs are created by `run_access_verification`, not by schedule definitions); Okta `submitCampaignBulkDecisions` + `getCampaignBulkDecisionsJobStatus` polling (folded into one synchronous `record_verification_outcome`); AWS `CreatePermissionSet`/`ProvisionPermissionSet`/`DescribeAccountAssignmentCreationStatus` (catalog is seeded; async status is folded into `role_assignment.provisioning_status`); ServiceNow change *task* CRUD and template instantiation (folded into `create_change_window`); SCIM `/Bulk` and `/ServiceProviderConfig`.

## 5. State & Rules

**Clock.** The environment ships a fixed simulated clock starting at **2026-08-03T08:00:00Z**, advancing only through tool calls that mutate state (`create_*`, `update_change_window`, `assign_role`). Every `change_window.planned_start/planned_end` and `provisioning_session.scheduled_start/scheduled_end` must lie inside **2026-08-01T00:00:00Z – 2026-09-30T23:59:59Z**; anything outside → `400 ValidationException` with `details[].code = DateOutOfEnvelope`.

**Account lifecycle.** `provisioning` (just created, `provisioning_state=delivering`) → `active` (`delivered`) → `disabled` (`account_enabled=false`) → `soft_deleted` (`deleted_at` set, restorable for 30 days, cf. Graph deleted-items retention); `deliveryFailed` sets `status=provisioning` with an error entry. `user_name` is unique, immutable, case-insensitive; `external_id` uniqueness is client-scoped and case-exact (SCIM). Clearing `display_name` is rejected (Graph: "it can't be cleared during updates"). Creating or reactivating an account never grants access by itself — access only exists through `role_assignment` rows.

**Change-window state machine** (per ServiceNow change models):
`normal`: `new → assess → authorize → scheduled → implement → review → closed`
`standard`: pre-authorized, `new → scheduled → implement → review → closed` (Assess skipped; `approval=approved` set at creation)
`emergency`: `new → authorize → implement → review → closed` (Assess skipped)
`canceled` reachable from `new`, `assess`, `authorize`, `scheduled` only. No backward or skipping transitions (`400 InvalidStateTransition`). `implement` requires `approval=approved` and `now ≥ planned_start`. `closed` requires `close_code`.

**Provisioning-session lifecycle.** `scheduled` (created, plan fixed) → `queued` (window entered `authorize`/`scheduled` and `now ≥ scheduled_start`) → `inProgress` (window `implement`) → `completed` (all planned operations executed, `failed_operations=0`) or `completedWithErrors` (`failed_operations>0`) or `failed` (session-level connector failure) or `canceled` (window canceled). Counters are recomputed from the planned/actual assignment diff. Planned assignments are immutable once the session leaves `scheduled`.

**Assignment rules.** Grants require `account.status=active`. Window gate: a session-linked grant is only permitted while the window is `scheduled` or `implement`, and `start_date_time` must be within `planned_start..planned_end` at the moment of the call. `end_date_time − start_date_time ≤ role.max_assignment_days` (or `entitlement.max_duration_days`). `justification` ≥ 10 chars when `role.is_privileged` or `entitlement.requires_justification`. Separation of duties: if the account already holds a granted assignment to a resource listed in the target `incompatible_with`, fail with `409 ConflictException` and `details[].code=SeparationOfDuties`. Duplicate live grant of the same (account, resource) → `409 ConflictException` (AWS semantics) rather than silent duplication. Assignments auto-expire: a background rule evaluated at call time marks `status=expired` when `end_date_time < now` and `status=granted`.

**Verification rules.** A verification may only be raised on `inProgress`/`completed`/`completedWithErrors` sessions and only one at a time per session. Findings are generated deterministically from the diff (order: excess_access, missing_access, expired_assignment, out_of_window, in_plan). `notReviewed` findings must have `decided_at=null`. A finding can be decided once; re-deciding → `409 VerificationClosed`. `deny` triggers remediation only on `excess_access`, `expired_assignment`, `out_of_window`; `approve` triggers a grant only on `missing_access`. When a `missing_access` grant is created for an `is_privileged` role it inherits `pendingApproval`, so the agent must call `decide_role_assignment` — this is the intended multi-step recovery path.

**Cross-entity invariants.** (1) A session's window cannot be canceled while the session is `inProgress`. (2) An entitlement listed in `change_window.affected_entitlement_ids` may only be granted during that window's type-appropriate states. (3) `account.employee_leave_date < now` requires an `offboarding` session before the account may be `disabled`. (4) `role_assignment.session_id` must match the assignment's `change_window_id` session. (5) All timestamps are ISO-8601 UTC (`2014-01-01T00:00:00Z` form, per Graph).

**Error envelope.** Graph-style: `{"error": {"code": "...", "message": "...", "details": [{"code": "...", "message": "...", "target": "..."}]}}`; codes used: `ValidationException`, `ResourceNotFound`, `ConflictException`, `AccessDeniedException`, `InvalidStateTransition`, `ChangeWindowNotOpen`, `SessionNotVerifiable`, `VerificationAlreadyRunning`, `VerificationClosed`, `PreconditionFailed`. AWS-style exceptions are mapped onto the same names (`AccessDeniedException`, `ConflictException`, `ResourceNotFoundException`, `ValidationException`, `ThrottlingException`).

## 6. Reference Data

**Catalogs** (4): `cat-corp-workforce` (Corporate Workforce, `userManaged`) · `cat-privileged` (Privileged Access, `governance`, `is_externally_visible=false`) · `cat-finance` (Finance Applications, `userManaged`) · `cat-aws` (AWS Account Access, `serviceDefault`).

**Roles** (18) — `id`, `display_name`, `role_type`, `scope_type`, `session_duration`, `is_privileged`, `requires_approval`, `max_assignment_days`, `risk_level`:

| id | display_name | type | scope | session_duration | priv | approval | max_days | risk |
|---|---|---|---|---|---|---|---|---|
| rol-priv-global-reader | Global Reader | directory_role | tenant | PT8H | false | false | 180 | low |
| rol-priv-helpdesk-admin | Helpdesk Administrator | directory_role | tenant | PT8H | true | true | 90 | high |
| rol-priv-user-admin | User Administrator | directory_role | tenant | PT8H | true | true | 90 | high |
| rol-priv-app-admin | Application Administrator | directory_role | tenant | PT4H | true | true | 60 | high |
| rol-priv-role-admin | Privileged Role Administrator | directory_role | tenant | PT2H | true | true | 30 | critical |
| rol-priv-sec-reader | Security Reader | directory_role | tenant | PT8H | false | false | 180 | low |
| rol-priv-iga-admin | Identity Governance Administrator | directory_role | tenant | PT4H | true | true | 60 | critical |
| rol-fin-approver | Finance Approver | app_role | tenant | PT8H | false | true | 90 | medium |
| rol-fin-ap-clerk | Accounts Payable Clerk | app_role | tenant | PT8H | false | false | 120 | medium |
| rol-hr-ops | HR Operations Specialist | app_role | tenant | PT8H | false | true | 120 | medium |
| rol-it-servicedesk | Service Desk Agent | permission_set | aws_account | PT12H | false | false | 365 | low |
| rol-aws-readonly | AWS ReadOnlyAccess | permission_set | aws_account | PT8H | false | false | 365 | low |
| rol-aws-poweruser | AWS PowerUserAccess | permission_set | aws_account | PT4H | true | true | 30 | high |
| rol-aws-prod-deploy | ProductionDeployRole | permission_set | aws_account | PT2H | true | true | 21 | critical |
| rol-aws-dba | DatabaseAdministrator | permission_set | aws_account | PT4H | true | true | 30 | critical |
| rol-data-analyst | Snowflake Analyst | app_role | tenant | PT12H | false | false | 180 | medium |
| rol-contractor-base | ContractorBaseAccess | app_role | tenant | PT8H | false | false | 90 | low |
| rol-cloud-auditor | Cloud Security Auditor | permission_set | aws_account | PT8H | false | true | 180 | medium |

**Entitlements** (18):

| id | display_name | catalog | resource_type | duration_days | justification | approval | incompatible_with |
|---|---|---|---|---|---|---|---|
| ent-sfdc-full | Salesforce CRM Full License | cat-finance | application | 90 | true | true | ent-sfdc-readonly |
| ent-sfdc-readonly | Salesforce CRM Read-Only | cat-finance | application | 180 | false | false | ent-sfdc-full |
| ent-workday-hcm | Workday HCM – Employee Records | cat-corpo-workforce | application | 120 | true | true | — |
| ent-fin-shared-drive | Finance Shared Drive | cat-finance | group | 365 | false | true | — |
| ent-hr-confidential | HR Confidential Folder | cat-corp-workforce | group | 90 | true | true | — |
| ent-aws-prod | AWS Production Account Access | cat-aws | aws_account | 30 | true | true | ent-aws-sandbox |
| ent-aws-sandbox | AWS Sandbox Account Access | cat-aws | aws_account | 90 | false | false | ent-aws-prod |
| ent-github-org | GitHub Enterprise Org Member | cat-corp-workforce | application | 365 | false | false | — |
| ent-jira-admin | Jira Project Administrator | cat-corp-workforce | application | 120 | false | true | — |
| ent-snowflake-analyst | Snowflake Analyst | cat-finance | application | 180 | false | true | — |
| ent-snow-itsm | ServiceNow ITSM Agent | cat-corp-workforce | application | 365 | false | false | — |
| ent-sp-legal | SharePoint Legal Site – Contributor | cat-corp-workforce | site | 180 | false | true | — |
| ent-vpn-corp | VPN Corporate Access | cat-corp-workforce | application | 365 | false | false | — |
| ent-okta-admin | Okta Admin Console Access | cat-privileged | application | 30 | true | true | — |
| ent-datadog-oncall | Datadog On-Call | cat-corp-workforce | application | 180 | false | true | — |
| ent-sap-fin-viewer | SAP Finance Viewer | cat-finance | application | 120 | false | true | ent-sfdc-full |
| ent-cost-mgmt | Cloud Cost Management Console | cat-aws | application | 90 | false | false | — |
| ent-mfa-exempt | Legacy MFA Exemption | cat-privileged | application | 14 | true | true | — |

**Enumerations shipped as lookup tables.**
- `change_type`: normal, standard, emergency. `change_state`: new, assess, authorize, scheduled, implement, review, closed, canceled. `risk`: low, moderate, high, critical.
- `session_type`: onboarding, role_change, offboarding, bulk_sync. `session_status`: scheduled, queued, inProgress, completed, completedWithErrors, canceled, failed. `workflow_execution_type`: scheduled, onDemand, activatedWithScope, preview.
- `assignment_action`: adminAssign, adminUpdate, adminRemove, adminExtend, adminRenew, selfActivate, selfDeactivate.
- `assignment_status`: pendingApproval, granted, denied, revoked, expired, canceled, failed. `provisioning_status`: IN_PROGRESS, SUCCEEDED, FAILED.
- `variance_type`: in_plan, excess_access, missing_access, expired_assignment, out_of_window. `decision`: notReviewed, approve, deny, dontKnow (Okta equivalents UNREVIEWED / APPROVE / REVOKE). `apply_result`: new, appliedSuccessfully, appliedWithUnknownFailure, appliedSuccessfullyButObjectNotFound, applyNotSupported. `remediation_status`: none, open, error, success, manual. `verification_status`: initializing, notStarted, starting, inProgress, completing, completed, autoReviewing, autoReviewed.
- `department`: Finance, Human Resources, IT Operations, Security, Engineering, Sales, Legal, Data Platform. `employee_type`: Employee, Contractor, Vendor, Consultant.

**Seed data.** 40 accounts (mix of active/disabled/provisioning across the 8 departments, 3 contractors with `employee_leave_date` on 2026-09-30), 5 catalogs, 18 roles, 18 entitlements, **8 change windows** (CHG0041201–CHG0041208) spanning 2026-08-04 → 2026-09-29 in states `closed`, `implement`, `review`, `scheduled` and one `assess`, **10 provisioning sessions** (`ses-2026-08-onboard-wave1`, `ses-2026-08-rolechange-finance`, `ses-2026-08-bulk-sync-aws`, `ses-2026-08-offboard-contractors`, `ses-2026-09-onboard-wave2`, `ses-2026-09-rolechange-security`, `ses-2026-09-access-recert-q3`, `ses-2026-09-bulk-sync-hr`, `ses-2026-09-offboard-vendor`, `ses-2026-09-privileged-renewals`) covering both months with mixed statuses, 60 seeded `role_assignment` rows (≈15 deliberately drifting from plan), and 1 pre-existing `completed` verification with 12 findings, 5 still `notReviewed`.

## 7. Response Examples

**7.1 `create_account` / `get_account` response** (Graph `user` properties; `@odata.type` retained for fidelity):

```json
{
  "@odata.type": "#microsoft.graph.user",
  "id": "a6c7aecb-cbfd-4763-87ef-e91b4bd509d9",
  "externalId": "701984",
  "userPrincipalName": "bjensen@contoso.com",
  "displayName": "Ms. Barbara J Jensen, III",
  "givenName": "Barbara",
  "surname": "Jensen",
  "mail": "bjensen@contoso.com",
  "accountEnabled": true,
  "department": "Finance",
  "jobTitle": "Finance Approver",
  "employeeId": "701984",
  "employeeType": "Employee",
  "employeeHireDate": "2026-08-03T00:00:00Z",
  "employeeLeaveDateTime": null,
  "officeLocation": "Charlotte",
  "manager": { "id": "cb7f8e4a-2f5c-4d19-b2a6-6a1a2a9f7012" },
  "createdDateTime": "2026-08-03T09:12:44Z",
  "status": "active",
  "provisioningState": "delivered",
  "source": "scim",
  "meta": {
    "resourceType": "User",
    "created": "2026-08-03T09:12:44Z",
    "lastModified": "2026-08-03T09:12:44Z",
    "location": "https://iam.internal/v1/accounts/a6c7aecb-cbfd-4763-87ef-e91b4bd509d9",
    "version": "W/\"3694e05e9dff591\""
  },
  "assignments": [
    { "id": "ras-7781", "resourceKind": "role", "roleId": "rol-fin-approver",
      "status": "granted", "assignmentState": "active",
      "startDateTime": "2026-08-04T02:00:00Z", "endDateTime": "2026-11-02T02:00:00Z" }
  ]
}
```
(Field names and the `employeeHireDate` / `employeeLeaveDateTime` / `employeeType` / `accountEnabled` semantics per the [Graph user resource type](https://learn.microsoft.com/en-us/graph/api/resources/user?view=graph-rest-1.0); SCIM `meta` sub-attributes, `externalId` and the `version` weak-ETag form per [RFC 7643 §3.1](https://datatracker.ietf.org/doc/html/rfc7643).)

**7.2 `get_role` response** (AWS `PermissionSet` members verbatim: `CreatedDate`, `Description`, `Name`, `PermissionSetArn`, `RelayState`, `SessionDuration` — [API_PermissionSet](https://docs.aws.amazon.com/singlesignon/latest/APIReference/API_PermissionSet.html)):

```json
{
  "id": "rol-aws-prod-deploy",
  "displayName": "ProductionDeployRole",
  "description": "Deploy pipeline role for the production AWS account; JIT-eligible only.",
  "roleType": "permission_set",
  "catalogId": "cat-aws",
  "scopeType": "aws_account",
  "scopeId": "123456789012",
  "permissionSetArn": "arn:aws:sso:::permissionSet/ssoins-1234567890abcdef/ps-1234567890abcdef",
  "sessionDuration": "PT2H",
  "relayState": "https://us-east-1.signin.aws.amazon.com/platform/saml/acs/platform",
  "isPrivileged": true,
  "requiresApproval": true,
  "maxAssignmentDays": 21,
  "riskLevel": "critical",
  "status": "approved",
  "createdDate": "2026-05-11T14:22:08Z"
}
```

**7.3 `assign_role` / `decide_role_assignment` / `list_role_assignments` item** (Graph `unifiedRoleAssignmentScheduleRequest` JSON representation, verbatim property set, plus AWS status fields):

```json
{
  "@odata.type": "#microsoft.graph.unifiedRoleAssignmentScheduleRequest",
  "id": "ras-9f21c7ae-11b4-4a83-9b0e-6c2f0e8ad431",
  "status": "pendingApproval",
  "action": "adminAssign",
  "principalId": "a6c7aecb-cbfd-4763-87ef-e91b4bd509d9",
  "principalType": "USER",
  "roleDefinitionId": "rol-aws-prod-deploy",
  "directoryScopeId": "/",
  "appScopeId": null,
  "isValidationOnly": false,
  "targetScheduleId": null,
  "justification": "Emergency fix CHG0041207 – payment service hotfix, 2h window approved.",
  "approvalId": "apr-4471",
  "ticketInfo": { "ticketNumber": "CHG0041207", "ticketSystem": "ServiceNow" },
  "scheduleInfo": {
    "@odata.type": "microsoft.graph.requestSchedule",
    "startDateTime": "2026-08-18T02:00:00Z",
    "expiration": { "type": "afterDateTime", "endDateTime": "2026-08-18T04:00:00Z" }
  },
  "createdDateTime": "2026-08-17T16:41:02Z",
  "completedDateTime": null,
  "createdBy": { "user": { "id": "0f5c1b16-1a4e-4f52-9c1a-2f8e6a3b77c1", "displayName": "Ade Okonkwo" } },
  "sessionId": "ses-2026-08-rolechange-finance",
  "changeWindowId": "chg-0041207",
  "assignmentState": null,
  "provisioningStatus": "IN_PROGRESS",
  "failureReason": null,
  "requestId": "b3f5e0c1-9a7d-4cd2-8f1a-1c9d0e77a6b2",
  "isPlanned": true
}
```
(Property set from [unifiedRoleAssignmentScheduleRequest](https://learn.microsoft.com/en-us/graph/api/resources/unifiedroleassignmentschedulerequest?view=graph-rest-1.0); `Status`, `FailureReason` and `RequestId` from AWS `AccountAssignmentOperationStatus` in [CreateAccountAssignment](https://docs.singlestore/latest) → see [AWS CreateAccountAssignment](https://docs.aws.amazon.com/singlesignon/latest/APIReference/API_CreateAccountAssignment.html).)

**7.4 `create_change_window` response** (ServiceNow change request fields; state model from [ServiceNow: normal/standard/emergency states](https://www.servicenow.com/docs/r/it-service-management/change-management/normal-standard-emergency-states.html)):

```json
{
  "id": "chg-0041207",
  "number": "CHG0041207",
  "shortDescription": "IAM provisioning window – privileged AWS prod deploy grant",
  "description": "Grant ProductionDeployRole to payment-service on-call engineers.",
  "changeType": "emergency",
  "state": "authorize",
  "risk": "high",
  "plannedStart": "2026-08-18T02:00:00Z",
  "plannedEnd": "2026-08-18T04:00:00Z",
  "workStart": null,
  "workEnd": null,
  "requestedBy": "0f5c1b16-1a4e-4f52-9c1a-2f8e6a3b77c1",
  "assignmentGroup": "IAM Provisioning",
  "approval": "requested",
  "approvedBy": null,
  "approvalDt": null,
  "affectedEntitlementIds": ["ent-aws-prod"],
  "sessionIds": [],
  "conflictIds": [],
  "closeCode": null
}
```

**7.5 `create_provisioning_session` response** (Graph `identityGovernance.run` JSON representation, verbatim, plus `plannedAssignments`):

```json
{
  "@odata.type": "#microsoft.graph.identityGovernance.run",
  "id": "ses-2026-08-rolechange-finance",
  "displayName": "August role-change wave – Finance",
  "sessionType": "role_change",
  "connector": "scim",
  "changeWindowId": "chg-0041205",
  "status": "scheduled",
  "workflowExecutionType": "scheduled",
  "scheduledDateTime": "2026-08-18T02:00:00Z",
  "startedDateTime": null,
  "completedDateTime": null,
  "lastUpdatedDateTime": "2026-08-12T10:05:19Z",
  "totalUsersCount": 14,
  "successfulUsersCount": 0,
  "failedUsersCount": 0,
  "totalTasksCounts": 22,
  "failedTasksCount": 0,
  "totalUnprocessedTasksCount": 22,
  "scopeDepartment": "Finance",
  "plannedAssignments": [
    {
      "accountId": "a6c7aecb-cbfd-4763-87ef-e91b4bd509d9",
      "resourceKind": "role",
      "resourceId": "rol-fin-approver",
      "action": "adminAssign",
      "plannedStart": "2026-08-18T02:00:00Z",
      "plannedEnd": "2026-11-16T02:00:00Z",
      "justification": "Approved Q3 finance delegation of authority"
    }
  ],
  "errors": []
}
```
(Property names `scheduledDateTime`, `startedDateTime`, `completedDateTime`, `processingStatus`, `totalUsersCount`, `successfulUsersCount`, `failedUsersCount`, `totalTasksCounts`, `failedTasksCount`, `totalUnprocessedTasksCount`, `workflowExecutionType` from [run resource type](https://learn.microsoft.com/en-us/graph/api/resources/identitygovernance-run?view=graph-rest-1.0); session status vocabulary from [lifecycleWorkflowProcessingStatus](https://learn.microsoft.com/en-us/graph/api/resources/enums-identitygovernance-lifecycleworkflowprocessingstatus?view=graph-rest-1.0).)

**7.6 `run_access_verification` response** (Entra `accessReviewInstance` JSON representation, verbatim, plus computed counts):

```json
{
  "@odata.type": "#microsoft.graph.accessReviewInstance",
  "id": "av-2026-08-fin-01",
  "sessionId": "ses-2026-08-rolechange-finance",
  "changeWindowId": "chg-0041205",
  "status": "completed",
  "startDateTime": "2026-08-18T02:00:00Z",
  "endDateTime": "2026-08-31T23:59:59Z",
  "reviewers": [
    { "query": "/users/0f5c1b16-1a4e-4f52-9c1a-2f8e6a3b77c1", "id": null, "userId": "0f5c1b16-1a4e-4f52-9c1a-2f8e6a3b77c1" }
  ],
  "scope": { "department": "Finance", "entitlementIds": [], "roleIds": ["rol-fin-approver", "rol-sap-fin-viewer"] },
  "plannedCount": 12,
  "actualCount": 15,
  "findingsCount": 7,
  "varianceCounts": {
    "in_plan": 12, "excess_access": 2, "missing_access": 1,
    "expired_assignment": 2, "out_of_window": 0
  },
  "appliedAt": null,
  "errors": []
}
```
(`status` enum values and `startDateTime`/`endDateTime`/`reviewers`/`scope` are the verbatim `accessReviewInstance` schema from [Graph](https://learn.microsoft.com/en-us/graph/api/resources/accessreviewinstance?view=graph-rest-1.0).)

**7.7 Verification finding (before and after `record_verification_outcome`)** (Entra `accessReviewInstanceDecisionItem` JSON representation, verbatim, plus Okta decision/remediation vocabulary):

```json
{
  "@odata.type": "#microsoft.graph.accessReviewInstanceDecisionItem",
  "id": "fd-000431",
  "accessReviewId": "av-2026-08-fin-01",
  "principal": { "@odata.type": "microsoft.graph.userIdentity", "id": "bb19d5ac-3b41-4d92-8c77-9e1f0c5d2245", "displayName": "Marcus Feld" },
  "principalLink": "https://iam.internal/v1/accounts/bb19d5ac-3b41-4d92-8c77-9e1f0c5d2245",
  "resource": { "id": "ent-snowflake-analyst", "displayName": "Snowflake Analyst", "type": "entitlement" },
  "resourceLink": "https://iam.internal/v1/entitlements/ent-snowflake-analyst",
  "varianceType": "excess_access",
  "recommendation": "deny",
  "decision": "notReviewed",
  "justification": null,
  "reviewedBy": { "@odata.type": "microsoft.graph.userIdentity", "id": "00000000-0000-0000-0000-000000000000" },
  "reviewedDateTime": null,
  "decidedAt": null,
  "appliedBy": { "@odata.type": "microsoft.graph.userIdentity" },
  "appliedDateTime": "00000000-0000-0000-0000-000000000000",
  "applyResult": "new",
  "applyDescription": "",
  "remediationStatus": "open"
}
```
After recording `{"finding_id": "fd-000431", "decision": "deny", "justification": "Not in the approved Q3 plan; no access request on file.", "applied": true}`:

```json
{
  "id": "fd-000431",
  "decision": "deny",
  "justification": "Not in the approved Q3 plan; no access request on file.",
  "reviewedBy": { "id": "0f5c1b16-1a4e-4f52-9c1a-2f8e6a3b77c1", "displayName": "Ade Okonkwo" },
  "reviewedDateTime": "2026-08-21T13:07:44Z",
  "decidedAt": "2026-08-21T13:07:44Z",
  "applyResult": "appliedSuccessfully",
  "applyDescription": "Removed excess entitlement via adminRemove request ras-9f21c7ae-11b4-4a83-9b0e-6c2f0e8ad431.",
  "remediationStatus": "success",
  "remediationAssignmentId": "ras-9f21c7ae-11b4-4a83-9b0e-6c2f0e8ad431",
  "oktaEquivalent": { "decision": "REVOKE", "remediationStatus": "SUCCESS" }
}
```
(`decision` values `Approve`/`Deny`/`NotReviewed`/`DontKnow`, `applyResult`, `recommendation`, `appliedDateTime` sentinel and `applyDescription` are verbatim from [accessReviewInstanceDecisionItem](https://learn.microsoft.com/en-us/graph/api/resources/accessreviewinstancedecisionitem?view=graph-rest-1.0); the `APPROVE`/`REVOKE`/`UNREVIEWED` decision enum, null `decided` for unreviewed items, and `remediationStatus` `NONE|OPEN|ERROR|SUCCESS|MANUAL` are verbatim from [Okta Identity Governance – My Access Certification Reviews](https://developer.okta.com/docs/api/iga/openapi/governance-production-enduser-reference/my-access-certification-reviews).)

**7.8 `record_verification_outcome` batch summary** (mirrors Okta's bulk-review job response, verbatim fields `status`, `eligibleReviewRecordCount`, `jobId`):

```json
{
  "status": "COMPLETED",
  "eligibleReviewRecordCount": 7,
  "appliedCount": 7,
  "failedCount": 0,
  "jobId": "aae3l2XZ300xRq1rV0g3",
  "results": [
    { "findingId": "fd-000431", "decision": "deny",  "applyResult": "appliedSuccessfully", "remediationStatus": "success" },
    { "findingId": "fd-000432", "decision": "approve", "applyResult": "appliedSuccessfully", "remediationStatus": "success", "remediationAssignmentId": "ras-3d77c1a0-9b52-4f1e-a0d5-77c2e9b1a5f8" }
  ]
}
```

**7.9 Errors.**
```json
{ "error": { "code": "ChangeWindowNotOpen", "message": "Change window CHG0041206 is in state 'assess'; assignments may only be granted while it is 'scheduled' or 'implement'.", "details": [ { "code": "InvalidStateTransition", "message": "assess -> implement requires target_state 'authorize'.", "target": "state" } ] } }
```
```json
{ "error": { "code": "ConflictException", "message": "Separation of duties conflict: account a6c7aecb-cbfd-4763-87ef-e91b4bd509d9 already holds entitlement 'ent-sfdc-full', which is incompatible with 'ent-sfdc-readonly'.", "details": [ { "code": "SeparationOfDuties", "message": "incompatibleWith: ent-sfdc-full", "target": "ent-sfdc-readonly" } ] } }
```
```json
{ "error": { "code": "ValidationException", "message": "The specified change request is missing the planned start and end times.", "details": [ { "code": "MissingPlannedTimes", "message": "planned_start and planned_end are both required.", "target": "planned_start" } ] } }
```
(The missing-planned-times message is the ServiceNow Change Management API validation text; error codes follow the AWS `ValidationException`/`ConflictException`/`AccessDeniedException` family and Graph's nested `error.details` envelope.)