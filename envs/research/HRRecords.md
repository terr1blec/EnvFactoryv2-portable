## 1. Direction

**HRRecords** — an authoritative HR *system of record* (employee master data) API, modelled on the Personio Personnel Data API OpenAPI 3.0 specification, with BambooHR's employee field catalogue and effective-dated `employmentStatus` / `jobInfo` tables, Workday's Supervisory Organization model for teams, and Paylocity's standard employee-status code set for lifecycle transitions.

**Gap filled:** the existing catalogue has legal/ADR, academic publishing, and identity-governance consoles, but **no HR system of record** — the authoritative upstream that supplies `employee_id`, employment status, manager relationship and team to everything downstream (access requests, provisioning, payroll, notifications). Nothing in the catalogue owns "who works here, in what status, for whom, on which team".

It deliberately does **not** own access requests, approval decisions, or account grants — per the ecosystem brief, approvals are counterparty events, and HRRecords' only outbound obligation is to expose the authoritative `employee_id` + `manager_id` payload that the next phase consumes.

## 2. Overview

HRRecords is the employee master-data service for one company. The **Employee** is the aggregate root: `employee_id` is system-assigned, read-only and stable for the life of the record; identity attributes (name, email, gender), employment attributes (`hire_date`, `position`, `employment_type`, `weekly_working_hours`), lifecycle state (`status` ∈ `onboarding | active | leave | inactive`, plus termination metadata) and organisational placement (`supervisor_id`, `team_id`, `department`, `location`) all hang off it. **Team** is a first-class org unit with a department, an optional parent team and a location; employees are placed into exactly one team (or none). Every mutation to employment state or organisational placement appends an effective-dated, append-only history row (`EmploymentStatusHistory`, `JobHistory`) — the same table-row model BambooHR exposes for `employmentStatus` and `jobInfo` — so the record is auditable and correctable rather than silently overwritten. Counterparties (access-request systems, IdPs, payroll) read through `list_employees`, `list_employee_changes` and `get_employee_handoff`; they never write employee records.

## 3. Entities

### 3.1 Employee
The master record handed off downstream. Source of field names: Personio v1 employee attributes (`id`, `first_name`, `last_name`, `preferred_name`, `email`, `gender`, `status`, `position`, `supervisor`, `employment_type`, `weekly_working_hours`, `hire_date`, `termination_date`, `termination_type`, `termination_reason`, `last_modified_at`) — see the Personio OpenAPI spec, `personio-personnel-data-api-oa3.yaml` (`GET/POST/PATCH /company/employees`) — plus BambooHR's field catalogue for `originalHireDate`, `terminationRegrettable`, `terminationRehireId`, `employeeNumber`, `supervisorId` (https://documentation.bamboohr.com/docs/list-of-field-names).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `employee_id` | string | read-only, system-assigned, unique, pattern `^[0-9]{4,9}$` | generated | Authoritative employee identifier handed to every counterparty. Personio `id` ("The employee ID automatically assigned"), BambooHR `employeeNumber`. |
| `first_name` | string | required, 1–100 chars | — | Given name. |
| `last_name` | string | required, 1–100 chars | — | Family name. |
| `preferred_name` | string \| null | ≤100 chars | `null` | Display name; Personio `preferred_name`. |
| `email` | string | required, unique, valid email, **immutable after creation** | — | Work email; Personio: "The e-mail field is required for the employee creation. Updating of this field is not currently supported." |
| `gender` | string \| null | enum `male` \| `female` \| `diverse` | `null` | Personio form-urlencoded enum. |
| `status` | string | enum `onboarding` \| `active` \| `leave` \| `inactive` | derived from `hire_date` | Employment status. Personio: "If the employee's status is not provided, it will be set based on the `hire_date` value — if it is in the past, status will be `active`, otherwise `onboarding`." |
| `hire_date` | string (date) | required, `^\d{4}-\d{2}-\d{2}$` | — | Current hire date (reset on rehire). Personio `hire_date`. |
| `original_hire_date` | string (date) \| null | read-only | `hire_date` at first creation | BambooHR `originalHireDate`; preserved across rehire. |
| `termination_date` | string (date) \| null | required when `status = inactive`; ≥ `hire_date` | `null` | BambooHR `terminationDate`: "The date the employee was terminated." |
| `termination_type` | string \| null | enum `Death` \| `Resignation (Voluntary)` \| `Termination (Involuntary)` \| `End of Contract` \| `Retirement` | `null` | BambooHR `terminationTypeId` options verbatim. |
| `termination_reason` | string \| null | must be a key of reference table `termination_reasons` | `null` | BambooHR `terminationStatusId` ("Attendance", "End of Season", "Other employment", "Performance", "Relocation", …). |
| `termination_regrettable` | string \| null | enum `Regrettable` \| `Non-Regrettable`; only when `termination_type = Resignation (Voluntary)` | `null` | BambooHR `terminationRegrettable`. |
| `termination_rehire_eligible` | string \| null | enum `Yes` \| `No` \| `Upon review`; only when `status = inactive` | `null` | BambooHR `terminationRehireId`. |
| `position` | string \| null | ≤120 chars | `null` | Job title. Personio `position`. |
| `employment_type` | string \| null | key of `employment_types` reference table | `null` | Personio `employment_type`; see reference data. |
| `weekly_working_hours` | number | 0–60 | `40` | Personio `weekly_working_hours` (example value `40`). |
| `team_id` | string \| null | FK → Team, must exist | `null` | Personio employee attribute `team` (`{id, name}`). |
| `department` | string \| null | must be a predefined department name | `null` | Personio: "Should be predefined in Personio. Otherwise will be ignored with showing meta error in the response." |
| `location` | string \| null | must be a predefined office name | `null` | Personio employee attribute `office` (label "Workplace", e.g. `Munich`, `Madrid`). |
| `supervisor_id` | string \| null | FK → Employee; ≠ self; no reporting cycle | `null` | Manager. BambooHR `supervisorId` = "the 'employeeNumber' of the employee's current supervisor"; Personio `supervisor`. **This is the `manager_id` handed off downstream.** |
| `created_at` | string (date-time) | read-only | now | Personio `created_at` (`2017-05-23T09:49:03+02:00`). |
| `last_modified_at` | string (date-time) | read-only | now | Personio `last_modified_at`; bumped on every successful write. |

### 3.2 Team
Org unit owned by HRRecords. Sourced from Personio's `team` attribute (`{id, name}`, example `{"id": 59026, "name": "T_X"}`) and Personio `department`/`office` attributes, with the manager-of-org semantics from Workday's Supervisory Organization resource ("The Supervisory Organizations resource represents the supervisory organizations in Workday", carrying `name`, `workers`, `manager{descriptor,id,href}` — https://developer.workday.com/documentation/dan1370797989680/ReferenceSupervisoryOrganizations).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `team_id` | string | read-only, unique, pattern `^[0-9]{4,8}$` | generated | Team identifier. |
| `name` | string | required, ≤120 chars, unique within `department` | — | Team name. |
| `department` | string | required, must be predefined | — | Owning department (Personio `department`). |
| `parent_team_id` | string \| null | FK → Team, ≠ self, no cycle | `null` | Parent team; enables org hierarchy (Workday supervisory-org nesting). |
| `location` | string \| null | key of `locations` reference table | `null` | Primary workplace. |
| `cost_center` | string \| null | key of `cost_centers` reference table | `null` | Personio `cost_centers` / BambooHR `costCenter`. |
| `member_count` | integer | read-only, derived | 0 | Number of employees with `team_id` = this team. |
| `created_at` / `last_modified_at` | string (date-time) | read-only | now | Audit timestamps. |

### 3.3 EmploymentStatusHistory (append-only)
BambooHR `employmentStatus` table: "The history of an employee's employment status with the company. Fields: `date`, `employmentStatus`, `comment`, `terminationReasonId`, `terminationTypeId`, `terminationRehireId`, `terminationRegrettableId`" (https://documentation.bamboohr.com/docs/table-name-fields).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `row_id` | string | read-only | generated | Table-row identifier (BambooHR row model). |
| `employee_id` | string | required, FK → Employee | — | Owner. |
| `date` | string (date) | required, effective date | — | "the date that an employee gained a new status". |
| `employment_status` | string | required, enum as `Employee.status` | — | New status. |
| `termination_type` / `termination_reason` / `termination_rehire_eligible` / `termination_regrettable` | string \| null | as on Employee | `null` | Termination metadata captured on the transition. |
| `comment` | string \| null | ≤500 chars | `null` | Free-text note. |
| `recorded_at` | string (date-time) | read-only | now | When the row was written (distinct from effective `date`). |

### 3.4 JobHistory (append-only)
BambooHR `jobInfo` table: "The history of an employee's role within a company. Fields: `date`, `location`, `department`, `division`, `jobTitle`, `reportsTo`" (same source).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `row_id` | string | read-only | generated | Table-row identifier. |
| `employee_id` | string | required, FK → Employee | — | Owner. |
| `date` | string (date) | required, effective date | — | Effective date of the change. |
| `position` | string \| null | as on Employee | carried forward | Job title at this date. |
| `team_id` | string \| null | FK → Team | carried forward | Team at this date. |
| `department` / `location` | string \| null | reference keys | carried forward | Placement at this date. |
| `supervisor_id` | string \| null | FK → Employee (BambooHR `reportsTo`) | carried forward | Manager at this date. |
| `employment_type` / `weekly_working_hours` | string/number \| null | as on Employee | carried forward | Contract facts at this date. |
| `comment` | string \| null | ≤500 chars | `null` | Free-text note. |
| `recorded_at` | string (date-time) | read-only | now | Write timestamp. |

## 4. Tools

All read/write payloads use the Personio v1 envelope verbatim: `{"success": true, "metadata": {...}, "offset": n, "limit": n, "data": [{"type": "Employee", "attributes": {<field>: {"label","value","type","universal_id"}}}]}` for collections and `{"success": true, "data": {"type": "Employee", "attributes": {...}}}` for single resources; errors are `{"success": false, "error": {"code": <int>, "message": <str>}}` (Personio spec, section 7.5).

**1. `get_reference_data`** — serves: discover valid inputs (departments, employment types, termination codes, status codes, gender, EEO categories, cost centers, locations). Params: `resource` (string, required; one of `departments|locations|employment_types|employee_statuses|termination_types|termination_reasons|termination_rehire_eligibility|termination_regrettable|genders|eeo_categories|cost_centers`). Behavior: returns `{"success": true, "data": [{key, label, ...}]}`. Errors: `422 unknown resource`. (Personio's attribute-options model: `GET /company/employees/attributes` returns `{key,label,type,universal_id,options[]}`.)

**2. `list_employees`** — serves: enumerate the directory; find an employee by email. Params: `limit` (int, default 10, max 200), `offset` (int, default 0), `email` (string \| null) — "Find an employee with the given email address. The response is still a list"; `status` (enum \| null), `team_id` (string \| null), `department` (string \| null), `attributes` (string[] \| null) — projection of returned fields. Behavior: `metadata.total_elements`/`current_page`/`total_pages` reflect the unfiltered/ filtered set per Personio examples. Errors: `400` invalid pagination.

**3. `get_employee`** — serves: read one authoritative record. Params: `employee_id` (string, required). Returns the single-resource envelope. Errors: `404 {success:false, error:{code:404, message}}`.

**4. `list_employee_changes`** — serves: incremental sync for counterparties ("what changed since T"). Params: `updated_since` (string, ISO 8601 `2022-12-24T08:15:30` or `YYYY-MM-DD`, required), `attributes` (string[] \| null, selection filter — Personio: "the filter will select only the employees that have had any of the provided `attributes[]` updated since `updated_since`"). Returns employees changed after the timestamp plus `changed_fields[]`. Note: "when using the `updated_since` filter, the `email`, `limit`, and `offset` parameters are ignored." (Personio `GET /company/employees`; BambooHR `Get Changed Employee Table Data`.)

**5. `list_direct_reports`** — serves: who reports to this manager. Params: `employee_id` (string), `include_indirect` (bool, default false). Returns collection envelope. Errors: `404`. (BambooHR `reportsTo` / Workday `supervisoryOrganizations/{id}/workers`.)

**6. `get_reporting_chain`** — serves: validate a manager_id and detect cycles before `set_supervisor`. Params: `employee_id` (string), `direction` (enum `up` \| `down`, default `up`). Returns ordered chain `[{employee_id, full_name, position, depth}]` from the employee to the top-level manager (or the full subtree). Errors: `404`; `409 reporting_cycle_detected` if the stored graph contains a loop.

**7. `list_teams`** — serves: discover a `team_id`. Params: `department` (string \| null), `parent_team_id` (string \| null). Returns `data[].type = "Team"`.

**8. `get_team`** — serves: team detail + membership. Params: `team_id`. Returns team attributes plus `members[]` (lightweight employee refs). Errors: `404`.

**9. `create_team`** — serves: stand up a new org unit. Params: `name` (required), `department` (required, predefined), `parent_team_id` (nullable), `location` (nullable), `cost_center` (nullable). Returns `{"success": true, "data": {"team_id": "...", "message": "success"}}`. Errors: `422` department not predefined ("will be ignored with showing meta error"), `422` parent team not found, `409` duplicate name in department. (Personio team attribute semantics; Workday supervisory-org creation.)

**10. `update_team`** — serves: rename/reparent a team; recovery from a wrong org structure. Params: `team_id`, plus any of `name`, `department`, `parent_team_id`, `location`, `cost_center`. Errors: `422` reparent creates a cycle; `404`.

**11. `create_employee`** — serves: **hire** — the authoritative creation of `employee_id`. Params: `first_name` (required), `last_name` (required), `email` (required, unique), `hire_date` (required, `yyyy-mm-dd`), `status` (optional; else derived from `hire_date`), `supervisor_id` (optional), `team_id`, `department`, `location`, `position`, `employment_type`, `weekly_working_hours` (default 40), `gender`, `preferred_name`. Behavior: writes Employee + initial `EmploymentStatusHistory` row + initial `JobHistory` row; sets `original_hire_date`. Returns `{"success": true, "data": {"employee_id": "81723", "message": "success"}}`. Errors: `422` missing required field; `422 {success:false,error:{code:422,message:"Supervisor with ID 1 not found"}}`; `422` department/office not predefined; `409` email already used (Personio PATCH: email not updatable).

**12. `update_employee`** — serves: correct identity/contract attributes. Params: `employee_id` (required) + optional `first_name`, `last_name`, `preferred_name`, `gender`, `position`, `employment_type`, `weekly_working_hours`, `hire_date`, `department`, `location`. Behavior: partial update; omits untouched fields ("Only the fields that are listed in the body example are updatable. Attributes that are not part of the sample request body but are present inside the request are ignored"); any change to `position`, `employment_type`, `weekly_working_hours`, `department` or `location` appends a JobHistory row dated today, and updates `last_modified_at`. **`email` is not updatable** → `422`. Errors: `404`, `422`.

**13. `set_supervisor`** — serves: the manager handoff ("HR supplies the authoritative employee_id and manager_id"). Params: `employee_id` (required), `supervisor_id` (string \| null, required — `null` unsets), `effective_date` (date, default today), `comment` (optional). Behavior: validates the supervisor exists ("It needs to belong to a current existing employee"), is not the employee itself ("and not the same as the one of the employee being updated, otherwise an error will be returned"), and introduces no cycle; appends a JobHistory row; if the supervisor is not `active`, still records but returns a `warnings[]` entry. Errors: `422 Supervisor with ID {id} not found`, `422 supervisor cannot be self`, `422 reporting cycle`, `404`.

**14. `assign_team`** — serves: move an employee between teams / onboard to a team. Params: `employee_id` (required), `team_id` (string \| null, required), `department` (string \| null, defaults from the team), `location` (string \| null), `effective_date` (date, default today). Behavior: appends JobHistory row; `team_id = null` removes from team and clears department. Errors: `404` employee/team, `422` department mismatch.

**15. `change_employment_status`** — serves: the lifecycle transition that drives every downstream provisioning/deprovisioning action. Params: `employee_id` (required), `status` (required, enum), `effective_date` (date, required), `termination_type`, `termination_reason`, `termination_regrettable`, `termination_rehire_eligible`, `comment`. Behavior: enforces the transition matrix in §5, writes an EmploymentStatusHistory row, updates `Employee.status`, and on `inactive` requires and sets `termination_date` = `effective_date`; on return from `inactive` (rehire) preserves `original_hire_date` and requires a new `hire_date`. Returns `{"success": true, "data": {"employee_id": "...", "status": "inactive", "message": "success"}}`. Errors: `422 status transition not allowed`, `422 termination_date required`, `422 termination_regrettable only valid for Resignation (Voluntary)`, `422 open direct reports must be reassigned first`, `404`.

**16. `list_employment_history`** — serves: verify the effect of a status change / audit. Params: `employee_id`, `from_date` (date \| null), `to_date` (date \| null). Returns rows ordered by `date` desc. Errors: `404`.

**17. `list_job_history`** — serves: verify manager/team/title changes over time (e.g. "who was manager_id on the request date"). Params: `employee_id`, `from_date`, `to_date`. Errors: `404`.

**18. `update_employment_history_row`** — serves: **recovery** — retroactive correction of a mis-recorded status row. Params: `employee_id`, `row_id`, plus optional `date`, `employment_status`, `termination_type`, `termination_reason`, `comment`. Behavior: mirrors BambooHR's `Update Table Row (v1.1)` ("Update an existing row in the specified employee table… Submit the field changes in JSON or XML"); after the fix, `Employee.status` is recomputed from the latest row by effective date. Errors: `404 row not found`, `422`, and `409 stale_row` if `last_modified_at` conflicts. (BambooHR, `Update Table Row (v1.1)`.)

**19. `get_employee_handoff`** — serves: produce the authoritative cross-system payload that the next phase consumes (the ecosystem's explicit `employee_id` + `request_id`-style handoff, here `employee_id` + `manager_id`). Params: `employee_id` (required), `as_of` (date, default today — resolved against history rows). Returns the handoff object in §7.9. Errors: `409 employee_not_active` (status ≠ `active`), `409 manager_missing` (`supervisor_id` null), `404`.

**Representative source operations deliberately excluded as redundant or peripheral:** `POST /company/employees` form-urlencoded alias (duplicate of JSON create), `GET /company/employees/attributes` and `custom-attributes` (custom-attribute CRUD — not required by the core HR-record use cases; folded into `get_reference_data`), `GET /company/employees/{id}/profile-picture/{width}` (binary asset), absences/attendance/absence-balance and documents endpoints, recruiting endpoints (`personio-recruiting-api.yaml`), compensation and payroll endpoints (`Gusto`-style compensation/termination-payroll routes), BambooHR `reports`/`List Fields` admin reads, Workday `supervisoryOrganizations/{id}/workers` as a separate route (folded into `list_direct_reports`), and `/auth` (Personio `personio-auth-api.yaml`).

## 5. State & Rules

**Lifecycle state machine** (states and transition semantics: Personio `status` enum `onboarding | active | leave | inactive`; Paylocity standard status codes and test-case scenarios — https://developer.paylocity.com/integrations/docs/employee-status):

| from → to | allowed | notes |
|---|---|---|
| `onboarding` → `active` | yes | Start date reached / hire confirmed. |
| `active` → `leave` | yes | Paylocity `A → L`: "The employee is being put on Leave of Absence (LOA), common reasons can include Bereavement, Jury Duty, Medical Leave, Military Leave, Family Leave, Eligible for FMLA…" |
| `leave` → `active` | yes | Paylocity `L → A`: "The employee is returning from Leave and is being made Active again." |
| `active` → `inactive` | yes | Paylocity `A → T`; requires `termination_date` + `termination_type`. |
| `leave` → `inactive` | yes | Paylocity `L → T`: "The employee is being terminated during or after a period of being on Leave of Absence / FMLA." |
| `inactive` → `active` | yes | Paylocity `T → A`: "The employee is being rehired within the same Company ID." Preserve `original_hire_date`; require new `hire_date`. |
| `inactive` → `leave` | no (fringe) | Paylocity marks `T → L` as "Fringe-case that usually indicates admin-error" → reject with `422`, route through `update_employment_history_row`. |
| `onboarding` → `inactive` | yes | Cancelled hire. |
| any status self-transition | no | Reject with `422 status transition not allowed`. |

**Status derivation on create:** if `status` is omitted, `active` when `hire_date` is today or in the past, else `onboarding` (Personio spec, verbatim).

**Termination metadata gating:** `termination_reason`/`termination_type`/`termination_rehire_eligible` are only meaningful when the new status is `inactive`, and `termination_regrettable` only when `termination_type = Resignation (Voluntary)` — BambooHR: "This is only relevant if an employee's termination is being updated to 'Resignation'" and "'This is only relevant if an employee's employment status is being updated to Terminated'". Violations → `422`; the same gating applies to the two legacy read-only aliases.

**Manager relationship rules:** `supervisor_id` must reference an existing employee (Personio: "It needs to belong to a current existing employee, otherwise an error will be returned"); must not equal the employee itself ("and not the same as the one of the employee being updated, otherwise an error will be returned"); passing `null` unsets the supervisor ("If sent as null, will unset the employee's supervisor"). Added environment rules (marked as such, consistent with the ecosystem brief that HR supplies a valid `manager_id`): the graph must remain acyclic — validated via `get_reporting_chain` — and a manager whose `status` ≠ `active` raises a warning on assignment. When an employee transitions to `inactive`, `change_employment_status` fails with `422 open direct reports must be reassigned first` while any direct report still points at them.

**Referential integrity for org attributes:** `department`, `location` and `employment_type` must be predefined values; Personio: an unrecognised value "will be ignored with showing meta error in the response" — implemented here as `422` with the unrecognised value echoed in `meta.errors[]`.

**Team rules:** `parent_team_id` must exist, must not be the team itself, and reparenting must not create an ancestor cycle (`422`). A team with `member_count > 0` cannot be deleted (no delete tool shipped — deactivation is out of scope for this environment's responsibilities).

**Immutability & audit:** `employee_id`, `created_at`, `original_hire_date` (after first write) are read-only; `email` is immutable after create (Personio: "Updating of this field is not currently supported"). `last_modified_at` is bumped on every successful write and is the cursor basis for `list_employee_changes`.

**Effective dating / temporal rules:** history rows carry both an effective `date` and a `recorded_at`; all dates are ISO 8601 / RFC 3339 (`2022-12-24T08:15:30`) with date-only fields as `YYYY-MM-DD`; `change_employment_status` accepts retroactive `effective_date` values (`date` < today) for backdated corrections, but `get_employee_handoff(as_of=…)` resolves the *then-current* status, manager and team from history rather than from the mutable head record. EmploymentStatusHistory rows are append-only; only `update_employment_history_row` may modify one, and after such a correction `Employee.status` is recomputed from the row with the greatest effective `date`.

**Identifier handoff contract:** HRRecords is the sole authority for `employee_id` and `manager_id`; it never accepts or stores `request_id`, approval decisions, or grants. `get_employee_handoff` is the only sanctioned bridge, and it refuses while the employee is not `active` or has no manager — so that the downstream access-request system receives identifiers that already exist and are valid.

## 6. Reference Data

**`employee_statuses`** — keys/labels from Personio's `status` enum; `type` and `paylocity_code` mapped from Paylocity's standard code table (codes A/T/D/R/L/XT):

| key | label | type | paylocity_code |
|---|---|---|---|
| `onboarding` | Onboarding | active | — |
| `active` | Active | active | A |
| `leave` | Leave of absence | leave | L |
| `inactive` | Inactive / Terminated | terminated | T |
| — | Deceased | terminated | D |
| — | Retired | terminated | R |
| — | Transferred (between company IDs) | terminated | XT |

**`termination_types`** (BambooHR `terminationTypeId` options verbatim, plus Personio's `termination_type` attribute): `Death`, `Resignation (Voluntary)`, `Termination (Involuntary)`, `End of Contract`, `Retirement`. (BambooHR: "Options are: 'Death', 'Resignation (Voluntary)', 'Termination (Involuntary)'.")

**`termination_reasons`** (BambooHR `terminationStatusId` examples plus common HR-practice reasons; 16 entries): `Attendance`, `End of Season`, `Other employment`, `Performance`, `Relocation`, `Voluntary resignation`, `Better opportunity`, `Career change`, `Personal reasons`, `Health reasons`, `Retirement`, `Contract ended`, `Redundancy / Layoff`, `Misconduct`, `Mutual agreement`, `Death`. (BambooHR: "The reason for the employee's termination. ie: 'Attendance', 'End of Season', 'Other employment', 'Performance', 'Relocation'.")

**`termination_regrettable`**: `Regrettable`, `Non-Regrettable` (BambooHR verbatim). **`termination_rehire_eligibility`**: `Yes`, `No`, `Upon review` (BambooHR verbatim).

**`employment_types`** (Personio `employment_type`, Cross-checked against BambooHR ACA status categories: `contractor`, `full-time`, `intern-eligible`, `intern-ineligible`, `part-time-eligible`, `part-time-ineligible`, `seasonal`): `permanent`, `fixed-term`, `intern`, `working_student`, `temporary`, `seasonal`, `contractor`, `external`. (Personio spec example shows `employment_type: "external"`.)

**`genders`** (Personio form-urlencoded enum): `male`, `female`, `diverse`.

**`departments`** (must be predefined, Personio; 15 entries with ids in Personio's numeric style): `281521 Customer Support`, `281522 Engineering`, `281523 Product`, `281524 Design`, `281525 Data & Analytics`, `281526 Sales`, `281527 Marketing`, `281528 People & Workplace`, `281529 Recruiting`, `281530 Finance`, `281531 Legal`, `281532 IT`, `281533 Security`, `281534 Operations`, `281535 Executive`.

**`locations`** (Personio `office` attribute — "Workplace", examples `Munich`, `Madrid`; 12 entries): `Munich`, `Berlin`, `London`, `Dublin`, `Madrid`, `Barcelona`, `Lisbon`, `Amsterdam`, `New York`, `Austin`, `San Francisco`, `Remote (US)`.

**`cost_centers`** (Personio `cost_centers`, BambooHR `costCenter`; 12 entries): `CC-1001 People & Workplace`, `CC-1002 Recruiting`, `CC-2001 Engineering — Platform`, `CC-2002 Engineering — Product`, `CC-2003 Data & Analytics`, `CC-3001 Product`, `CC-3002 Design`, `CC-4001 Sales`, `CC-4002 Marketing`, `CC-5001 Finance`, `CC-5002 Legal`, `CC-5003 IT & Security`.

**`eeo_categories`** (the ten EEO-1 job categories, EEOC; BambooHR `eeo` field: "The employee's EEO job category. These are defined by the U.S. Equal Employment Opportunity Commission."):

| code | label |
|---|---|
| `1.1` | Executive/Senior Level Officials and Managers |
| `1.2` | First/Mid Level Officials and Managers |
| `2` | Professionals |
| `3` | Technicians |
| `4` | Sales Workers |
| `5` | Administrative Support Workers |
| `6` | Craft Workers |
| `7` | Operatives |
| `8` | Laborers and Helpers |
| `9` | Service Workers |

(EEO-1 categories 1.1/1.2 + 2–9: "There were nine EEO job categories, but the first one has been separated into two distinct groups – making ten in total." — HR Daily Advisor, summarising EEOC's EEO-1 Component 1 Job Classification Guide.)

**`timezones`** (IANA names, format `DateTimeWithTimezone` from Personio `common-components-v2.json` — `"Europe/Berlin"`, `"Date + timestamp has no offset from UTC"`): `Europe/Berlin`, `Europe/Dublin`, `Europe/London`, `Europe/Madrid`, `Europe/Amsterdam`, `Europe/Lisbon`, `America/New_York`, `America/Chicago`, `America/Los_Angeles`.

## 7. Response Examples

**7.1 `list_employees` — 200 (verbatim Personio example, `GET /company/employees`).** Note the `...` truncation markers present in the source example itself.

```json
{
  "success": true,
  "metadata": { "total_elements": 2, "current_page": 0, "total_pages": 3 },
  "offset": 0,
  "limit": 20,
  "data": [
    {
      "type": "Employee",
      "attributes": {
        "id": { "label": "ID", "value": 1, "type": "integer", "universal_id": "id" },
        "first_name": { "label": "First name", "value": "Alexander", "type": "standard", "universal_id": "first_name" },
        "last_name": { "label": "Last name", "value": "Bergmann", "type": "standard", "universal_id": "last_name" },
        "preferred_name": { "label": "Name (preferred)", "value": "Alexander Bergmann", "type": "standard", "universal_id": "preferred_name" },
        "email": { "label": "Email", "value": "alexander.bergmann@demo.email", "type": "standard", "universal_id": "email" },
        "gender": { "label": "Gender", "value": "male", "type": "standard", "universal_id": "gender" },
        "status": { "label": "Status", "value": "active", "type": "standard", "universal_id": "status" },
        "position": { "label": "Position", "value": "CTO", "type": "standard", "universal_id": "position" },
        "supervisor": {
          "label": "Supervisor",
          "value": { "type": "Employee", "attributes": { "id": { "label": "ID", "value": 2, "type": "integer", "universal_id": "id" } } },
          "type": "standard",
          "universal_id": "supervisor"
        },
        "employment_type": { "label": "Employment type", "value": "external", "type": "standard", "universal_id": "employment_type" },
        "weekly_working_hours": { "label": "Weekly hours", "value": "40", "type": "standard", "universal_id": "weekly_working_hours" },
        "hire_date": { "label": "Hire date", "value": "2014-11-09T00:00:00+01:00", "type": "date", "universal_id": "hire_date" },
        "termination_date": { "label": "Termination date", "value": null, "type": "date", "universal_id": "termination_date" },
        "termination_type": { "label": "Termination type", "value": null, "type": "standard", "universal_id": "termination_type" },
        "termination_reason": { "label": "Termination reason", "value": null, "type": "standard", "universal_id": "termination_reason" },
        "created_at": { "label": "created_at", "value": "2017-05-23T09:49:03+02:00", "type": "date", "universal_id": "created_at" },
        "last_modified_at": { "label": "Last modified", "value": "2020-11-18T17:33:55+01:00", "type": "date", "universal_id": "last_modified_at" },
        "department": { "label": "Department", "value": { "type": "Department", "attributes": { "id": 281521, "name": "Customer Support" } }, "type": "standard", "universal_id": "department" },
        "office": { "label": "Workplace", "value": { "type": "Office", "attributes": { "id": 131014, "name": "Munich" } }, "type": "standard", "universal_id": "office" },
        "team": { "label": "Team", "value": { "type": "Team", "attributes": { "id": 59026, "name": "T_X" } }, "type": "standard", "universal_id": "team" },
        "cost_centers": {
          "label": "Cost center",
          "value": [{ "type": "CostCenter", "attributes": { "id": 82957, "name": "Cost center 1", "percentage": 100 } }],
          "type": "standard", "universal_id": "cost_centers"
        }
      }
    }
  ]
}
```
*(Personio `personio-personnel-data-api-oa3.yaml`, `GET /company/employees`.)*

**7.2 `get_employee` — 404 (verbatim Personio example).**

```json
{ "success": false, "error": { "code": 404, "message": "Es ist ein Problem aufgetreten " } }
```

**7.3 `create_employee` — 200 (verbatim Personio example).**

```json
{ "success": true, "data": { "id": 81723, "message": "success" } }
```
*(HRRecords renames the key to `employee_id` while keeping `message`.)*

**7.4 `create_employee` — 422 (verbatim Personio example, `POST /company/employees`).**

```json
{ "success": false, "error": { "code": 422, "message": "Supervisor with ID 1 not found" } }
```

**7.5 Error object shape for newer routes — verbatim Personio v2 `ErrorResponse` (`common-components-v2.json`).**

```json
{
  "personio_trace_id": "aswo3f-a202lfso-312123sld-1230ddd",
  "timestamp": "2021-05-28T11:17:30+00:00",
  "errors": [
    {
      "title": "Resource not found",
      "detail": "The requested resource was not found. The resource could have been deleted or never existed in our system.",
      "type": "https://developer.personio.de/reference/errors#common.requested_resource_not_found"
    }
  ]
}
```

**7.6 Team / org-unit shape — verbatim Workday Supervisory Organizations example.**

```json
{
  "descriptor": "Benefits Department",
  "id": "1223ba8478644aa4bd3df3a749792fcf",
  "href": "https://{Workday REST API Endpoint}/supervisoryOrganizations/1223ba8478644aa4bd3df3a749792fcf",
  "name": "Benefits",
  "workers": "https://{Workday REST API Endpoint}/supervisoryOrganizations/1223ba8478644aa4bd3df3a749792fcf/workers",
  "manager": {
    "descriptor": "Maria Cardoza",
    "id": "cc7fb31eecd544e9ae8e03653c63bfab",
    "href": "https://{Workday REST API Endpoint}/workers/cc7fb31eecd544e9ae8e03653c63bfab"
  }
}
```
Collection form: `{"total": 81, "data": [ … ]}` (page with `limit` default 20 / max 100, `offset` default 0). *(Workday Reference: Supervisory Organizations.)*

**7.7 Counterparty identity shape for the manager handoff — verbatim SCIM enterprise-user example (RFC 7643 extension).**

```json
{
  "schemas": [
    "urn:ietf:params:scim:schemas:core:2.0:User",
    "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
  ],
  "id": "2819c223-7f76-453a-919d-413861904646",
  "userName": "dschrute",
  "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User": {
    "employeeNumber": "701984",
    "department": "Sales",
    "manager": { "value": "26118915-6090-4610-87e4-49d8ca9f808d", "displayName": "Michael Scott" }
  }
}
```
*(https://scim.cloud/schema/ — "A schema extension for common enterprise attributes: `employeeNumber`, `costCenter`, `organization`, `division`, `department`, and `manager`.")*

**7.8 Employee status reference table — verbatim Paylocity standard codes.**

| Status Code | Status Description | Status Type |
|---|---|---|
| A | Active | Active |
| T | Terminated | Terminated |
| D | Deceased | Terminated |
| R | Retired | Terminated |
| L | Leave of Absence | Leave |
| XT | Transferred | Terminated |

*(https://developer.paylocity.com/integrations/docs/employee-status.)*

**7.9 `get_employee_handoff` — 200 (constructed for this environment from the two verbatim shapes above: SCIM enterprise extension carries `employeeNumber` + `manager`, and the ecosystem brief requires an explicit `employee_id` + `manager_id` handoff as a discrete event rather than implied synchronisation).**

```json
{
  "success": true,
  "data": {
    "source_system": "HRRecords",
    "employee_id": "701984",
    "manager_id": "700112",
    "work_email": "d.schrute@demo.email",
    "full_name": "Dwight K Schrute",
    "status": "active",
    "employment_type": "permanent",
    "department": "Sales",
    "team_id": "59026",
    "hire_date": "2026-08-03",
    "effective_date": "2026-08-03",
    "status_effective_date": "2026-08-03",
    "recorded_at": "2026-08-01T09:49:03+02:00"
  }
}
```

**7.10 `get_employee_handoff` — 409 (constructed; refusal is required so the downstream system only ever receives identifiers that already exist and are valid).**

```json
{
  "success": false,
  "error": {
    "code": 409,
    "message": "Employee 701984 is not active and cannot be handed off",
    "detail": "status=onboarding; manager_id=null"
  }
}
```