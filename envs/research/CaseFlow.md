# CaseFlow — Salesforce Service Cloud Help-Desk Environment

## 1. Direction
**CaseFlow** fills the *sales → service* counterpart gap left by **DealFlow** (Salesforce Sales Cloud). DealFlow ends at the closed opportunity and order; CaseFlow is the post-sale support operation — the Salesforce **Service Cloud** side: cases, case comments, email messages, queues, entitlements, entitlement processes with SLA milestones, service contracts, business hours, and a knowledge base. No existing environment covers case management / SLA enforcement (HealthBridge is clinical FHIR; GlowDesk is a salon simulation), so this is a genuine gap.

## 2. Overview
CaseFlow reproduces the Salesforce Service Cloud REST/object model. The agent runs a **customer support desk over 14 simulated days** (1-hour ticks). Incoming cases arrive on a hidden schedule across three support tiers (Platinum, Gold, Standard); each case is tied to an **Account/Contact**, optionally an **Entitlement** (a purchased support tier), and — when the entitlement references an active **Entitlement Process** (SlaProcess) — automatically spawns **CaseMilestone** rows (First Response, Resolution, …) whose **TargetDate** is computed in **BusinessHours** (so SLA timers pause nights/weekends). The agent must triage cases (assign owners/queues), respond (publishing a comment or sending email completes First Response), resolve (close) before milestones violate, escalate High-priority work, respect per-incident entitlement caps, and consult **Knowledge articles** for fast resolution. Success requires ≥90% milestone compliance (≤2 violated milestones), ≥80% of cases closed, average CSAT ≥ 4.0, and zero unhandled escalations at the end of day 14. Hidden mechanics to discover: per-tier business-hours schedules, priority-dependent milestone targets, per-incident caps, auto-escalation thresholds, and the rule that First Response completes only on the first published comment / outbound email.

## 3. Entities
Entities mirror Salesforce Service Cloud objects. `Account`, `Contact`, `User`, `Product2`, `Pricebook2` are **reused/shared from DealFlow** (the two environments form one CRM family); the rest are new. All IDs follow the DealFlow convention (readable prefixes, e.g. `cas_`, `ent_`, `cm_`). Timestamps are ISO 8601. `created_at` on every record is immutable.

### 3.1 Case (source: Salesforce Object Reference — Case; Field Reference — Case; APIs.io JSON Structure)
The core ticket: *"Represents a case, which is a customer issue or problem."* (Object Reference)

| field | type | constraints / default | description |
|---|---|---|---|
| case_id | string | PK, prefix `cas_` | Unique record id. |
| case_number | string | read-only, auto `0000NNNN` | *"Assigned automatically when each case is inserted. It can't be set directly, and it can't be modified after the case is created."* (Object Reference: CaseNumber) |
| account_id | string | FK Account; nullable | "ID of the account associated with this case." (Object Reference: AccountId) |
| contact_id | string | FK Contact; nullable | "ID of the contact associated with this case." (Object Reference: ContactId) |
| owner_id | string | FK User or Queue; default unassigned queue | "ID of the user or queue that owns the case." (Object Reference: OwnerId) |
| entitlement_id | string | FK Entitlement; nullable; immutable once set | Lookup field (label "Entitlement Name") on Case (Admin's Guide: "Add the Entitlement Name lookup field to case … layouts"). |
| business_hours_id | string | FK BusinessHours; nullable | "ID of the business hours associated with this case." (Field Reference: BusinessHoursId) |
| subject | string | 1–255 chars | "Brief title of the issue." (APIs.io: Subject) |
| description | string | max 32,000 chars | "Detailed description of the customer issue." (Field Reference: Description) |
| status | string | picklist: `New` (default), `Working`, `Escalated`, `Closed` | "Current case resolution status." (APIs.io Case enum; Salesforce standard Case Status values) |
| priority | string | picklist: `High`, `Medium`, `Low`; default `Medium` | "Case urgency level." (APIs.io enum) |
| origin | string | picklist: `Web`, `Phone`, `Email`, `Chat`, `Social`, `In Person`; default `Web` | "Channel through which the case was submitted." (APIs.io Origin enum; Salesforce standard Origin values) |
| type | string | picklist: `Question`, `Problem`, `Feature Request`, `Other`; default `Question` | "Category of service request." (APIs.io Type; Salesforce standard Case Type values) |
| reason | string | nullable | "Reason the case was created." (Field Reference: Reason) |
| is_escalated | boolean | default false | "Whether the case has been escalated." (Field Reference: IsEscalated) |
| is_closed | boolean | read-only; derived from status | "Whether the case is in a closed status." (Field Reference: IsClosed) |
| sla_start_date | datetime | nullable; set when process starts | "SLA Start Date" — used by milestone timers (Admin's Guide auto-complete Apex samples reference `c.SlaStartDate`, `c.SlaExitDate`). |
| sla_exit_date | datetime | nullable; set when process exits | "SLA Exit Date." |
| stopped | boolean | default false | "Lets you stop an entitlement process on a record" (Admin's Guide, Customize Entitlement Process Fields). |
| stopped_since | datetime | nullable | "The date and time the entitlement process was stopped on the record." (Admin's Guide) |
| csat_score | integer | 1–5; nullable; set on close by survey event | Simulation-side CSAT collected when a case is closed. |
| created_at | datetime | immutable | "Created Date." (Field Reference: CreatedDate) |
| closed_at | datetime | nullable; set when first closed | "The date and time when the case was closed." (Field Reference: ClosedDate) |

### 3.2 CaseComment (source: Object Reference — CaseComment; CData schema)
*"Stores comments added by support agents or customers to case records."* (CData)

| field | type | constraints / default | description |
|---|---|---|---|
| case_comment_id | string | PK, prefix `ccm_` | Unique id. |
| parent_id | string | FK Case; required | "ID of the case the comment is associated with." (CData: ParentId) |
| comment_body | string | required | "Text content of the comment added to the case." (CData: CommentBody) |
| is_published | boolean | default false | "Indicates whether the comment is visible to customers via a self-service portal." (CData: IsPublished) — **the first published comment completes the First Response milestone** (Admin's Guide trigger: `if(cc.IsPublished == true) caseIds.add(cc.ParentId); … completeMilestone(caseIds, 'First Response', completionDate)`). |
| created_by_id | string | FK User; read-only | "ID of the user who created the comment." (CData: CreatedById) |
| created_at | datetime | immutable | (CData: CreatedDate) |

### 3.3 EmailMessage (source: CData schema; Object Reference — EmailMessage)
Email correspondence attached to a case; outbound email also completes First Response (Admin's Guide trigger on `EmailMessage` where `Incoming == false` and `ToAddress == Contact.Email`).

| field | type | constraints / default | description |
|---|---|---|---|
| email_message_id | string | PK, prefix `eml_` | Unique id. |
| parent_id | string | FK Case; required | "ID of the parent object in the hierarchy." (CData: ParentId) |
| subject | string | required | "Subject or title of the activity." (CData: Subject) |
| text_body | string | required | (CData: TextBody) |
| incoming | boolean | default false | "Indicates whether the email is inbound." (CData: Incoming) |
| from_address | string | email | (CData: FromAddress) |
| to_address | string | email | (CData: ToAddress) |
| message_date | datetime | default now | (CData: MessageDate) |
| created_at | datetime | immutable | (CData: CreatedDate) |

### 3.4 Queue (source: Salesforce Group object; CData Group schema)
Salesforce routes cases through **queues** (a Group record with `Type='Queue'`); `OwnerId` on Case may point at a queue.

| field | type | constraints / default | description |
|---|---|---|---|
| queue_id | string | PK, prefix `que_` | Unique id. |
| name | string | 1–80 chars; unique | "Display name of the group." (CData: Name) |
| developer_name | string | unique; e.g. `Triage_Queue` | "API name of the group used for development or integration purposes." (CData: DeveloperName) |
| type | string | `Queue` (fixed) | "Type of the group, such as 'Regular', 'Role', or 'Queue'." (CData: Type) |
| member_ids | list[string] | FK User[] | Queue membership (GroupMember). |
| created_at | datetime | immutable | |

### 3.5 BusinessHours (source: CData schema; Admin's Guide "How Business Hours Work")
*"Defines business hours used in case escalation rules, SLA calculations, and time-based workflows."* (CData) — drives when milestone countdowns run vs. pause.

| field | type | constraints / default | description |
|---|---|---|---|
| business_hours_id | string | PK, prefix `bh_` | Unique id. |
| name | string | required | (CData: Name) |
| is_active | boolean | default true | (CData: IsActive) |
| is_default | boolean | default false | "Indicates whether these are the default business hours for the organization." (CData: IsDefault) |
| time_zone_sid_key | string | e.g. `America/New_York` | (CData: TimeZoneSidKey) |
| monday_start / monday_end … sunday_start / sunday_end | string (HH:MM) | 14 fields, per-day open/close; `00:00–00:00` means closed that day | Per-day intervals (CData: MondayStartTime … SundayEndTime). |

### 3.6 MilestoneType (source: Object Reference/Field Reference — MilestoneType; CData schema)
*"Represents a milestone (required step in a customer support process)."* (Field Reference)

| field | type | constraints / default | description |
|---|---|---|---|
| milestone_type_id | string | PK, prefix `mty_` | Unique id. |
| name | string | 1–80 chars; unique | (Field Reference: Name, length 80) |
| description | string | max 255 chars | (Field Reference: Description, textarea 255) |
| recurrence_type | string | picklist: `None`, `Independent`, `Sequential`; default `None` | (Field Reference: RecurrenceType; Salesforce Ben guide). |

### 3.7 EntitlementProcess (a.k.a. SlaProcess) (source: CData SlaProcess schema; Admin's Guide "Set Up Entitlement Processes")
*"Entitlement processes are timelines that include all the steps (milestones) that support agents must complete to resolve cases or work orders."* (Admin's Guide) The env models `SlaProcess` directly (the API-visible object) plus its Milestones related list as `EntitlementProcessMilestone`.

| field | type | constraints / default | description |
|---|---|---|---|
| entitlement_process_id | string | PK, prefix `sla_` | Unique id (CData: Id). |
| name | string | required | (CData: Name) |
| description | string | max 32,000 | (CData: Description) |
| is_active | boolean | default false until activated | (CData: IsActive) |
| sobject_type | string | `Case` (fixed in this env; Work Order out of scope) | "Type classification for Sobject." (CData: SobjectType) |
| business_hours_id | string | FK BusinessHours | "ID of the business hours associated with this record." (CData: BusinessHoursId) — used to compute milestone TargetDates unless a milestone overrides. |
| entry_criteria | dict | hidden; e.g. `{"origin_in": ["Web","Email","Chat"]}` | "Choose the criteria for records to enter the entitlement process … Based on record created date." (Admin's Guide) |
| exit_criteria | dict | hidden; e.g. `{"status": "Closed"}` | "Choose the criteria for records to exit the process … Based on when record is closed." (Admin's Guide) |
| milestones | list[EntitlementProcessMilestone] | ordered | Milestones related list on the process (Admin's Guide "Add a Milestone to an Entitlement Process"). |
| created_at | datetime | immutable | (CData: CreatedDate) |

**EntitlementProcessMilestone** (related list row; Admin's Guide): `entitlement_process_milestone_id` (`epm_`), `milestone_type_id` (FK MilestoneType), `target_response_in_mins` (int; "In Time Trigger (Minutes), enter the number of minutes in which users must complete the milestone" — Admin's Guide), `start_time` (picklist: `Record Created` / `Entitlement Process Start`; Admin's Guide), `order` (int), `business_hours_id` (nullable; "If you don't specify business hours for the milestone, then the Entitlement Process business hours are used. If neither are specified, then the business hours on the case or work order are used." — Admin's Guide), `criteria` (dict; "Enter the criteria a record must match for the milestone to apply to it", e.g. `{"priority": "High"}` — Admin's Guide), `warning_trigger_mins` (int; milestone action: "notified one hour before the resolution time milestone expires" — YouTube example), `violation_trigger_mins` (int; default 0).

### 3.8 Entitlement (source: Object Reference — Entitlement; CData schema)
*"Represents the customer support an account or contact is eligible to receive."* (Object Reference)

| field | type | constraints / default | description |
|---|---|---|---|
| entitlement_id | string | PK, prefix `ent_` | Unique id. |
| name | string | required | (CData: Name) |
| account_id | string | FK Account; **required** | "ID of the Account associated with the entitlement." (Object Reference: AccountId; "Every entitlement must be associated with an account." — Admin's Guide Limitations) |
| service_contract_id | string | FK ServiceContract; nullable | (CData: ServiceContractId) |
| contract_line_item_id | string | FK ContractLineItem; nullable | (CData: ContractLineItemId) |
| asset_id | string | nullable | (CData: AssetId) |
| entitlement_process_id | string | FK EntitlementProcess; nullable | `SlaProcessId` — "ID of the SlaProcess associated with this record." (CData: SlaProcessId; Stack Exchange: `SELECT AccountId, Name FROM Entitlement WHERE SlaProcessId IN ...`) |
| business_hours_id | string | FK BusinessHours; nullable | (CData: BusinessHoursId) |
| type | string | nullable | "Type of account or classification." (CData: Type) |
| start_date | date | required | "Start date for the record or activity." (CData: StartDate) |
| end_date | date | required; must be ≥ start_date | "The last day the entitlement is in effect." (Object Reference: EndDate) |
| is_per_incident | boolean | default false | "Indicates whether the entitlement is limited to supporting a specific number of cases (true) or not (false)." (Object Reference: IsPerIncident) |
| cases_per_entitlement | integer | nullable; required if is_per_incident | "The total number of cases the entitlement supports. This field is only available if IsPerIncident is true." (Object Reference: CasesPerEntitlement) |
| remaining_cases | integer | read-only; computed | "Field containing RemainingCases information." (CData: RemainingCases) |
| status | string | read-only: `Active` / `Inactive` / `Expired` | "Status of the record." (CData: Status) — auto-computed from dates (mirrors ServiceContract Status auto-update; Stack Exchange). |
| created_at | datetime | immutable | (CData: CreatedDate) |

### 3.9 ServiceContract (source: CData schema; Salesforce Help "Contract Status Picklist Values")
*"A customer support agreement between you and your customers. Service contracts in Salesforce can represent warranties, subscriptions, SLAs, and other types of customer support."* (Admin's Guide)

| field | type | constraints / default | description |
|---|---|---|---|
| service_contract_id | string | PK, prefix `sco_` | Unique id. |
| contract_number | string | read-only, auto `SC-0001` | "Contract identification number." (CData: ContractNumber) |
| name | string | required | (CData: Name) |
| account_id | string | FK Account; required | (CData: AccountId) |
| status | string | picklist `Draft` (default), `In Approval Process`, `Activated`; after activation most fields locked | Standard Salesforce orgs include three contract status values: Draft, In Approval Process, and Activated (Salesforce Help). |
| start_date | date | required | (CData: StartDate) |
| end_date | date | required; ≥ start_date; set from term | (CData: EndDate) |
| term | integer | months; e.g. 12 | (CData: Term) |
| activation_date | datetime | nullable; set on activation | (CData: ActivationDate) |
| pricebook2_id | string | FK Pricebook2 (shared from DealFlow); nullable | (CData: Pricebook2Id) |
| special_terms | string | max 32,000 | (CData: SpecialTerms) |
| parent_service_contract_id | string | FK ServiceContract; nullable | (CData: ParentServiceContractId) |
| description | string | max 32,000 | (CData: Description) |
| created_at | datetime | immutable | (CData: CreatedDate) |

### 3.10 ContractLineItem (source: Admin's Guide "Add Contract Line Items to Service Contracts")
"Specific products covered by a service contract." Fields: `contract_line_item_id` (`cli_`), `service_contract_id` (FK), `product2_id` (FK Product2, shared from DealFlow), `quantity`, `unit_price`, `description`.

### 3.11 CaseMilestone (source: Object Reference — CaseMilestone; CData schema)
*"Represents a milestone (required step in a customer support process) on a Case."* (Object Reference) — the run-time SLA timer row.

| field | type | constraints / default | description |
|---|---|---|---|
| case_milestone_id | string | PK, prefix `cms_` | Unique id. |
| case_id | string | FK Case | "ID of the case." (Object Reference: CaseId) |
| milestone_type_id | string | FK MilestoneType | "The ID of the milestone on the case." (Object Reference: MilestoneTypeId) |
| start_date | datetime | **updateable** | "The date and time the milestone started on the case." (Object Reference: StartDate; only StartDate and CompletionDate are writable — Stack Exchange) |
| target_date | datetime | read-only | "The date and time the milestone must be completed." (Object Reference: TargetDate) |
| completion_date | datetime | **updateable**, nullable | "The date and time the milestone was completed." (Object Reference: CompletionDate) |
| is_completed | boolean | read-only; default false | "Indicates whether the milestone is completed (true) or not (false)." (Object Reference: IsCompleted) |
| is_violated | boolean | read-only; default false | "Indicates whether the milestone is violated (true) or not (false)." (Object Reference: IsViolated) |
| target_response_in_mins | integer | read-only | "The time to complete the milestone in minutes." (Object Reference: TargetResponseInMins) |
| time_remaining_in_mins | integer | read-only, recomputed on tick | "Time remaining to reach the milestone target, measured in minutes." (Object Reference: TimeRemainingInMins) |
| elapsed_time_in_mins | integer | read-only | "The time required to complete a milestone in minutes." (Object Reference: ElapsedTimeInMins) |
| business_hours_id | string | FK BusinessHours | (Object Reference: BusinessHoursId) |

### 3.12 KnowledgeArticle / KnowledgeArticleVersion (source: Salesforce Knowledge Developer Guide; Medium itsmemohit "Salesforce Knowledge Rest APIs")
*"Articles capture information about your company's products and services that you want to make available in your knowledge base."* (Knowledge Dev Guide). Publishing cycle: `Draft → Online → Archived → Draft` (Knowledge Dev Guide).

| field | type | constraints / default | description |
|---|---|---|---|
| knowledge_article_id | string | PK, prefix `ka_` (parent record) | KnowledgeArticle parent of all versions (Knowledge Dev Guide). |
| article_number | string | read-only auto `000000012` | "Articles are also auto-assigned an Article Number" (Knowledge Dev Guide). |
| title | string | required | (Medium example: "title") |
| summary | string | required | (Medium example: "summary") |
| url_name | string | required; unique slug | (Medium example: "urlName") |
| publish_status | string | `Draft` (default) → `Online` → `Archived` | (Knowledge Dev Guide) |
| language | string | default `en_US` | |
| version_number | integer | auto-increment per publish | "Every new draft article in Salesforce Knowledge has a version number." (Knowledge Dev Guide) |
| body | string | max 32,000 | Article content (Knowledge__kav rich text). |
| is_visible_in_agent_desk | boolean | derived: Online | Channel visibility (Knowledge Dev Guide: App/Pkb/Csp/Prm channels). |

### 3.13 Shared entities (from DealFlow)
`User` (`usr_`), `Account` (`acc_`), `Contact` (`con_`), `Product2` (`prd_`), `Pricebook2` (`pb_`) — reuse DealFlow's schemas verbatim (same Salesforce Sales Cloud source objects). CaseFlow seeds a support team of Users (agents + manager), Customer accounts/contacts, and a catalog of products used by ContractLineItems.

## 4. Tools
Every tool mirrors a Salesforce REST resource; simulation helpers (`advance_time`, `compute_sla_report`) are explicit additions. Shared behavior: all CRUD tools return the created/updated object (or the 201-style `{id, success, errors}` envelope where noted), and raise the errors listed.

### Case lifecycle
- **create_case(account_id?, contact_id?, entitlement_id?, business_hours_id?, subject, description?, status='New', priority='Medium', origin='Web', type='Question', reason?, owner_id?, is_published_comment?) → Case**
  POST `/services/data/vXX.X/sobjects/Case` (api-evangelist OpenAPI `createCase`). Preconditions: `contact_id` must belong to `account_id`; `entitlement_id`, if given, must be **Active** (`StartDate ≤ today ≤ EndDate`) and, if `IsPerIncident`, `RemainingCases > 0` (else error `NoEntitlementAvailable`). If the entitlement's process is active and the case matches `entry_criteria`, set `sla_start_date=now`, spawn CaseMilestones for matching process milestones (StartDate=now; TargetDate = start + target_response_in_mins counted in business hours), and decrement `remaining_cases`. Returns Case (201 `{"id","success","errors":[]}` — bergin.io). Errors: `InvalidAccountId`, `InvalidContactId`, `EntitlementInactive`, `NoEntitlementAvailable`, `NoCaseAccess` (Salesforce: "must have Create on cases and Read on entitlements" — Admin's Guide).
- **get_case(case_id, include_milestones=false) → Case** — GET `/sobjects/Case/{id}` (api-evangelist `getCaseById`). Includes computed `is_closed`, `is_escalated`, `remaining_cases` if entitlement, and (optionally) `case_milestones[]`.
- **update_case(case_id, subject?, description?, status?, priority?, origin?, type?, reason?, owner_id?, entitlement_id?, stopped?, stopped_since?, csat_score?) → Case** — PATCH `/sobjects/Case/{id}`. Status transitions enforced (§5.1). Setting `entitlement_id` on an existing case runs the same entitlement checks as create; clearing it frees a per-incident slot (increments `remaining_cases`). Setting `stopped=true` pauses milestone timers (`stopped_since` set) — Admin's Guide "Stopped"/"Stopped Since". Errors: `CaseNotFound`, `InvalidTransition`, `EntitlementInactive`, `NoEntitlementAvailable`, `RecordLocked` (closed cases locked except reopen path).
- **delete_case(case_id) → {success: true}** — DELETE `/sobjects/Case/{id}` (api-evangelist `deleteCase`). Precondition: case not Closed? (Salesforce allows delete from Recycle Bin only; the env allows deleting non-closed cases and frees per-incident slots). Errors: `CaseNotFound`, `CaseClosed` (must reopen first — mirror of Contract activated-lock behavior).
- **list_cases(page=1, per_page=20, status?, priority?, account_id?, owner_id?, entitlement_id?, is_escalated?, is_closed?, date_from?, date_to?) → paginated** — GET `/services/data/vXX.X/query?q=SELECT…` (Salesforce REST query resource; response shape `{totalSize, done, records}`).
- **search_cases(query, in_fields=['subject','case_number','description']) → list** — SOSL `FIND {query} IN CASE FIELDS` (Salesforce REST Search resource). Errors: `InvalidSearchQuery`.

### Case comments & email
- **create_case_comment(case_id, comment_body, is_published=false) → CaseComment** — POST `/sobjects/CaseComment`. If `is_published=true` and this is the **first published comment** on the case, auto-completes the case's `First Response` milestone at now (Admin's Guide trigger on CaseComment). Errors: `CaseNotFound`, `CaseClosed` (no comments on closed cases), `RequiredFieldMissing`.
- **list_case_comments(case_id, is_published?, page=1, per_page=20) → paginated** — query on CaseComment by ParentId (CData).
- **create_email_message(case_id, subject, text_body, incoming=false, from_address?, to_address?, message_date?) → EmailMessage** — POST `/sobjects/EmailMessage`. If `incoming=false` and `to_address == contact.email`, auto-completes `First Response` milestone (Admin's Guide trigger on EmailMessage). Errors: `CaseNotFound`, `ContactEmailMissing`.
- **list_email_messages(case_id, incoming?, page=1, per_page=20) → paginated** — query on EmailMessage by ParentId.

### Queues & assignment
- **create_queue(name, developer_name, member_ids=[]) → Queue** — based on Group with Type='Queue'. Errors: `DuplicateName`, `InvalidMemberId`.
- **list_queues() → list[Queue]**.
- *(Assigning a case to a queue/agent is `update_case(owner_id=…)`.)*

### SLA / entitlement configuration
- **create_business_hours(name, time_zone_sid_key='America/New_York', is_default=false, monday_start='09:00', monday_end='17:00', …, sunday_start=null, sunday_end=null) → BusinessHours** — POST `/sobjects/BusinessHours`. Errors: `InvalidTimeRange` (end ≤ start), `DuplicateName`.
- **list_business_hours(include_inactive=false) → list[BusinessHours]**.
- **create_milestone_type(name, description='', recurrence_type='None') → MilestoneType** — POST `/sobjects/MilestoneType`. Errors: `DuplicateName`.
- **list_milestone_types() → list[MilestoneType]**.
- **create_entitlement_process(name, description='', sobject_type='Case', business_hours_id=null, entry_criteria={}, exit_criteria={'status':'Closed'}) → EntitlementProcess** — creates SlaProcess in `Draft` (is_active=false; Admin's Guide: activate only after adding milestone actions). Errors: `DuplicateName`, `InvalidBusinessHoursId`.
- **add_milestone_to_process(entitlement_process_id, milestone_type_id, target_response_in_mins, start_time='Record Created', order, criteria={}, business_hours_id=null, warning_trigger_mins=null) → EntitlementProcessMilestone** — Admin's Guide "Add a Milestone to an Entitlement Process" (Time Trigger (Minutes), Start Time, Order, Criteria, Business Hours). Errors: `ProcessNotFound`, `MilestoneTypeNotFound`, `ProcessAlreadyActive` (mirrors "you can't delete its milestones or create milestone actions [after activation]" — Admin's Guide Milestone Limitations).
- **activate_entitlement_process(entitlement_process_id) → EntitlementProcess** — sets `is_active=true`; locks milestone config. Errors: `ProcessNotFound`, `NoMilestones` (an empty process is "just an empty framework" — YouTube guide), `AlreadyActive`.
- **list_entitlement_processes(include_inactive=true) → list**.
- **create_entitlement(name, account_id, entitlement_process_id=null, business_hours_id=null, start_date, end_date, is_per_incident=false, cases_per_entitlement=null, service_contract_id=null, contract_line_item_id=null, type=null) → Entitlement** — POST `/sobjects/Entitlement`. Preconditions: `account_id` required ("Every entitlement must be associated with an account" — Admin's Guide); if `is_per_incident`, `cases_per_entitlement` required; `service_contract_id` must be Activated; `contract_line_item_id` must belong to the service contract; process must be of type Case ("an entitlement process only runs on records that match its type" — Admin's Guide). Errors: `InvalidAccountId`, `InvalidProcessId`, `InvalidServiceContract`, `ContractNotActivated`, `ContractLineItemMismatch`, `InvalidDateRange`, `CasesPerEntitlementRequired`.
- **get_entitlement(entitlement_id) → Entitlement** (includes computed `remaining_cases`, `status`).
- **update_entitlement(entitlement_id, name?, end_date?, is_per_incident?, cases_per_entitlement?, type?) → Entitlement** — status/lifecycle fields read-only (CData Status read-only). Errors: `EntitlementNotFound`, `InvalidDateRange`, `StatusReadOnly`.
- **list_entitlements(account_id?, status?, service_contract_id?, page=1, per_page=20) → paginated**.

### Service contracts
- **create_service_contract(name, account_id, start_date, end_date?, term=12, pricebook2_id=null, special_terms='', description='') → ServiceContract** — status defaults `Draft`; `contract_number` auto `SC-0001…`; `end_date` computed from `start_date + term` if omitted. Errors: `InvalidAccountId`, `InvalidDateRange`, `DuplicateName`.
- **activate_service_contract(service_contract_id) → ServiceContract** — Draft → In Approval Process → Activated (Salesforce Help: "Draft, In Approval Process, and Activated"); sets `activation_date=now`, locks most fields. Errors: `ContractNotFound`, `InvalidTransition`, `ContractAlreadyActivated`.
- **get_service_contract(service_contract_id) → ServiceContract**.
- **list_service_contracts(account_id?, status?, page=1, per_page=20) → paginated**.
- **add_contract_line_item(service_contract_id, product2_id, quantity, unit_price) → ContractLineItem** — Admin's Guide "Add Contract Line Items"; requires activated? (Salesforce allows line items on Draft contracts; keep allowed until Activated). Errors: `ContractNotFound`, `ProductNotFound`, `ContractActivated` (line items locked after activation).

### Milestone runtime
- **list_case_milestones(case_id, is_completed?, is_violated?) → list[CaseMilestone]** — query on CaseMilestone by CaseId (Object Reference Supported Calls: query, retrieve, update).
- **complete_case_milestone(case_milestone_id, completion_date=null) → CaseMilestone** — `update()` on CaseMilestone setting `completion_date` (the only writable fields are StartDate and CompletionDate — Stack Exchange; Object Reference: CompletionDate Properties Update). Sets `is_completed=true`, `elapsed_time_in_mins = completion_date − start_date`. Errors: `MilestoneNotFound`, `AlreadyCompleted`, `CaseClosed`.
- **stop_entitlement_process(case_id, stopped=true) → Case** — convenience for `update_case(stopped=…)`; pauses timers, sets `stopped_since` (Admin's Guide). Errors: `CaseNotFound`, `NoEntitlement`.

### Escalation & reporting
- **escalate_case(case_id, reason='') → Case** — sets `status='Escalated'`, `is_escalated=true`; creates a published comment marker. Errors: `CaseNotFound`, `CaseClosed`.
- **compute_sla_report(period_start, period_end, entitlement_id?, queue_id?, group_by='milestone_type') → report** — simulation-only summary: for each case/milestone in window, counts `total`, `completed`, `violated`, `breach_rate`, plus overall compliance % and CSAT average. (Analogue of Salesforce SLA reports; no verbatim API — flagged as simulation tool.)
- **get_system_time() → {now: ISO8601, day: N, hour: HH:00}** — simulation clock.
- **advance_time(hours=1) → {now, new_cases: [Case], milestone_events: [...]}** — simulation clock. Processes: (a) arrival feed (§5.5) may create new cases; (b) milestone recompute (§5.3) — violations/warnings; (c) auto-escalation rules (§5.4); (d) entitlement/service-contract status transitions at midnight (Expired/Inactive); (e) returns the tick's events (new cases, milestone warnings, violations, escalations).

### Knowledge base
- **create_knowledge_article(title, summary, body, url_name, language='en_US') → KnowledgeArticle** — POST `/sobjects/Knowledge__kav`; articles are created only in `Draft` ("articles can only be created in draft status (default)" — Medium itsmemohit); response 201 `{"id","success","errors":[]}` (Medium). Errors: `DuplicateUrlName`, `RequiredFieldMissing`.
- **publish_knowledge_article(knowledge_article_id) → KnowledgeArticle** — POST `/actions/standard/publishKnowledgeArticles` with `pubAction=PUBLISH_ARTICLE` (Medium); `Draft → Online`, bumps `version_number`. Errors: `ArticleNotFound`, `NotDraft`.
- **archive_knowledge_article(knowledge_article_id) → KnowledgeArticle** — `Online → Archived`. Errors: `ArticleNotFound`, `NotOnline`.
- **search_knowledge_articles(query, channel='App', page=1, per_page=25) → list** — GET `/support/knowledgeArticles?q=…` (api-evangelist Knowledge OpenAPI); returns only `Online` articles by default. Errors: `InvalidSearchQuery`.
- **list_knowledge_articles(publish_status?, page=1, per_page=20) → paginated**.

## 5. State & Rules

### 5.1 Case status lifecycle (source: Object Reference — Case Status/IsClosed; APIs.io enum)
Picklist `New → Working → Escalated → Closed`; any open-status→open-status transition allowed; `Closed` is terminal except an explicit reopen (update_case with status `New`/`Working`), which clears `closed_at` and sets `is_closed=false` (mirrors Salesforce's ability to reopen closed cases — Field Reference IsClosed). `is_closed=true` iff status `Closed`; `closed_at` set on first close, immutable thereafter. Comments/email/milestone-completion blocked on closed cases; escalation blocked on closed cases.

### 5.2 Entitlement & per-incident cap (sources: Object Reference Entitlement; Admin's Guide)
- `status` auto-computed at each midnight tick: `Active` if `start_date ≤ today ≤ end_date`, else `Inactive` (before start) or `Expired` (after end) — mirrors ServiceContract status auto-update (Stack Exchange: "'Status' field is updated automatically with the statuses 'Inactive'/'Active'/'Expired' depending on the EndDate and StartDate").
- Only an `Active` entitlement can be attached to a case (create or update). If `is_per_incident=true`, `remaining_cases = cases_per_entitlement − count(non-deleted cases with this entitlement_id)`; attempts to attach with `remaining_cases = 0` fail with `NoEntitlementAvailable`.
- Deleting/clearing a case's entitlement increments `remaining_cases` again.

### 5.3 Milestone engine (sources: Object Reference CaseMilestone; Admin's Guide "How Business Hours Work"; Admin's Guide "Add a Milestone to an Entitlement Process")
- On case creation/entitlement-attach: if the entitlement's `entitlement_process` is active and the case satisfies the process `entry_criteria`, spawn one CaseMilestone per process milestone whose `criteria` the case matches (e.g. `{"priority":"High"}`), in `order`; `start_date=now`; `target_date = start + target_response_in_mins` **counted only inside the relevant BusinessHours** (milestone's own, else process's, else case's — Admin's Guide); `time_remaining_in_mins` initialized to full target.
- On every `advance_time` tick: recompute `time_remaining_in_mins`/`elapsed_time_in_mins` (business-hours aware — countdown "pauses" outside intervals, exactly the Friday 4:30 PM example from the Salesforce Admin article); when `now > target_date` and `completion_date is null` → `is_violated=true` (recorded once); when `time_remaining ≤ warning_trigger_mins` (e.g. 60) and not yet warned → emit a **warning event** in the tick's `milestone_events` (Milestone Actions: "Warning actions are triggered when a milestone is about to be violated" — Admin's Guide).
- Milestones auto-complete: `First Response` completes on the first **published** CaseComment or the first **outbound** EmailMessage (Admin's Guide triggers); `Resolution` completes when the case reaches a closed status (per case-close logic) — or explicitly via `complete_case_milestone`.
- Only `start_date` and `completion_date` are writable on CaseMilestone (Object Reference + Stack Exchange: "the only fields which allow update are Start Date and Complete Date").
- `stopped=true` pauses all case timers; `stopped_since` records pause start; resumed on `stopped=false` (Admin's Guide "Stopped"/"Stopped Since").

### 5.4 Auto-escalation rules (source: Admin's Guide / Salesforce Admin article — Escalation Rules)
Escalation Rules measure **total open time without action** ("if no one has touched this case in eight hours, reassign it" — Salesforce Admin article). Hidden rule per tier: High-priority cases with no activity (no comment, no email, no status change) for **8 business hours** auto-set `status='Escalated'`, `is_escalated=true`; an escalated case unresolved for **24 further business hours** spawns an extra `Escalation Response` CaseMilestone (visible only once spawned). `escalate_case` triggers the same state manually.

### 5.5 Arrival feed (simulation-only, hidden)
Incoming cases arrive each tick per a hidden Poisson-ish schedule: ~6–10 cases/day, ~15% High priority, 30% from Gold-tier accounts, 20% of cases are `Problem` type requiring a Knowledge article to resolve quickly (using the wrong/no article inflates handle time and risks Resolution violation). CSAT for each closed case is drawn per hidden tier range (Platinum 4–5, Gold 3–5, Standard 3–4) and stored on the case; average CSAT is the goal metric.

### 5.6 Contract lifecycle (sources: Salesforce Help; CData ServiceContract)
`Draft → In Approval Process → Activated` via `activate_service_contract` (single step in the env); after activation, fields are locked (mirrors "your client application can't change its status" after activation — Stack Exchange ContractStatus) and `contract_number`/`activation_date` are frozen; status auto-transitions to Expired at midnight after `end_date`. Entitlements may only reference Activated contracts.

### 5.7 Knowledge lifecycle (source: Knowledge Developer Guide)
`Draft → Online → Archived` and back to `Draft`; publishing increments `version_number`; `search_knowledge_articles` returns only `Online` articles; ArticleNumber is auto-assigned.

### 5.8 Temporal rules
Clock starts day 1, 09:00. `advance_time` moves in 1-hour ticks (14 days = 336 ticks). Midnight tick recomputes entitlement/contract statuses. Business-hours pauses apply only to milestone timers, not to the arrival feed or auto-escalation's total-age clock (Escalation Rules measure total age; Milestones measure business-hours age — Salesforce Admin article).

## 6. Reference Data
Seed the org with these lookup tables (all values trace to Salesforce sources or the documented example tiers).

**Case picklists** (APIs.io enum + Salesforce standard values):
- status: `New`, `Working`, `Escalated`, `Closed`
- priority: `High`, `Medium`, `Low`
- origin: `Web`, `Phone`, `Email`, `Chat`, `Social`, `In Person`
- type: `Question`, `Problem`, `Feature Request`, `Other`
- recurrence_type: `None`, `Independent`, `Sequential` (Field Reference MilestoneType)

**BusinessHours** (3 records; the Salesforce Admin article's tier examples):
| name | days / hours | timezone |
|---|---|---|
| 24x7 | every day 00:00–24:00 | America/New_York |
| Standard Business Hours | Mon–Fri 09:00–17:00 | America/New_York |
| Extended Support Hours | Mon–Sat 08:00–20:00 | America/New_York |

**MilestoneType** (4 records): `First Response` (None), `Resolution` (None), `Agent Assignment` (None), `Escalation Response` (None).

**EntitlementProcess** (3 records; targets from Salesforce Ben article "Platinum (first response in two hours, resolution in eight), Gold (four-hour first response, twenty-four-hour resolution), Standard (next-business-day response, five-day resolution)"):
| process | business_hours | milestones |
|---|---|---|
| Platinum Support Process | 24x7 | First Response 120m (all), Resolution 480m (all) |
| Gold Support Process | Standard Business Hours | First Response 240m (all), Resolution 1440m (all) |
| Standard Support Process | Standard Business Hours | First Response 480m (all), Resolution 7200m (all; ~5 business days) |
| (hidden extra rule) | | High priority uses 240m/960m Resolution variants — YouTube example "all the high priority cases must be closed within four business hours … medium and low priority cases … 16 business hours" |

**ServiceContract** (6 records): Acme Corp (Platinum, 12 mo), Globex (Gold, 12 mo), Initech (Gold, 24 mo), Umbrella Corp (Standard, 12 mo), Stark Industries (Platinum, 36 mo), Wayne Enterprises (Standard, 6 mo) — statuses Draft/In Approval Process/Activated mixed.

**Entitlement** (8 records): one Active + one Expired Platinum for Acme; Active Gold (per-incident `cases_per_entitlement=20`) + Active Standard for Globex; per-incident Gold for Initech (10); Standard for Umbrella; Platinum for Stark; Standard for Wayne. Statuses computed from dates.

**Queue** (4): `Triage` (members: all Tier-1 agents), `Tier-1 Support`, `Tier-2 Support`, `Escalations` (manager only).

**Knowledge articles** (12 seeded, 8 Online / 2 Draft / 2 Archived): e.g. "Reset Account Password", "Billing Discrepancy Resolution", "API Rate Limit Errors", "VPN Connectivity Troubleshooting", "Data Export Request Process", "License Activation Failure", "Duplicate Invoice Fix", "SSO Integration Setup", "Performance Tuning Checklist", "Hardware RMA Procedure", "Old Onboarding Guide (archived)", "Legacy Portal FAQ (archived)".

**Users** (8): `Support Manager` (manager_id null), 4 Tier-1 agents, 2 Tier-2 agents, 1 Knowledge Admin. **Accounts** (6, seeded from DealFlow convention) and **Contacts** (10) reusing DealFlow's Account/Contact schemas.

## 7. Response Examples

**POST /services/data/v59.0/sobjects/Case → 201 Created** (source: bergin.io "Salesforce Rest API — Create Case"; shape matches api-evangelist OpenAPI `CreateResponse`):
```json
{
  "id": "a002800000PA0AzAAL",
  "success": true,
  "errors": []
}
```

**GET /services/data/v59.0/sobjects/Case/{id} → 200** (sObject Rows resource; attributes envelope per Salesforce REST Guide "Get Field Values from a Standard Object Record"; fields per Case schema):
```json
{
  "attributes": {
    "type": "Case",
    "url": "/services/data/v59.0/sobjects/Case/5001x000003GYkJAAW"
  },
  "Id": "5001x000003GYkJAAW",
  "CaseNumber": "00001234",
  "Subject": "Cannot log in to account",
  "Status": "New",
  "Priority": "High",
  "Origin": "Web",
  "Type": "Problem",
  "AccountId": "001xx000003GYkJAAW",
  "ContactId": "003xx000003GYkJAAW",
  "OwnerId": "005xx000001gN1aAAE",
  "EntitlementId": "ent_0001",
  "IsEscalated": false,
  "IsClosed": false,
  "SlaStartDate": "2026-06-01T09:00:00.000Z",
  "CreatedDate": "2026-06-01T09:00:00.000Z",
  "ClosedDate": null
}
```

**Query (list_cases) → 200** (Salesforce REST query resource shape):
```json
{
  "totalSize": 2,
  "done": true,
  "records": [
    {
      "attributes": { "type": "Case", "url": "/services/data/v59.0/sobjects/Case/5001x000003GYkJAAW" },
      "Id": "5001x000003GYkJAAW",
      "CaseNumber": "00001234",
      "Status": "Working",
      "Priority": "High"
    }
  ]
}
```

**POST /services/data/v59.0/sobjects/CaseComment → 201** (same CreateResponse envelope; CData fields):
```json
{
  "id": "02p5e00000224tfAAA",
  "success": true,
  "errors": []
}
```

**CaseMilestone rows (list_case_milestones)** (Object Reference CaseMilestone fields; query form from Stack Exchange):
```json
[
  {
    "Id": "02e5e00000224tfAAA",
    "CaseId": "5001x000003GYkJAAW",
    "MilestoneTypeId": "mty_first_response",
    "MilestoneType": { "Name": "First Response" },
    "StartDate": "2026-06-01T09:00:00.000Z",
    "TargetDate": "2026-06-01T13:00:00.000Z",
    "CompletionDate": null,
    "IsCompleted": false,
    "IsViolated": false,
    "TargetResponseInMins": 240,
    "TimeRemainingInMins": 135,
    "ElapsedTimeInMins": 105
  }
]
```

**POST /services/data/v59.0/sobjects/Knowledge__kav → 201 Created** (source: Medium itsmemohit; article created Draft):
```json
{
  "id": "ka15e0000011oBdAAI",
  "success": true,
  "errors": []
}
```

**POST /services/data/v59.0/actions/standard/publishKnowledgeArticles → 200** (source: Medium itsmemohit):
```json
[
  {
    "actionName": "publishKnowledgeArticles",
    "errors": null,
    "isSuccess": true,
    "outputValues": {
      "ka15e0000011oBi": "Success"
    }
  }
]
```

**GET /services/data/v59.0/support/knowledgeArticles?q=password&channel=App → 200** (api-evangelist Knowledge OpenAPI search response; fields per KnowledgeArticleVersion):
```json
{
  "totalSize": 1,
  "done": true,
  "records": [
    {
      "attributes": { "type": "Knowledge__kav", "url": "/services/data/v59.0/sobjects/Knowledge__kav/ka15e0000011oBdAAI" },
      "Id": "ka15e0000011oBdAAI",
      "Title": "Reset Account Password",
      "Summary": "Steps to reset a forgotten password via self-service.",
      "ArticleNumber": "000001260",
      "PublishStatus": "Online",
      "Language": "en_US"
    }
  ]
}
```

**advance_time(hours=1) → tick result** (simulation tool; milestone events from §5.3):
```json
{
  "now": "2026-06-05T16:00:00.000Z",
  "day": 5,
  "new_cases": [
    { "Id": "5001x000003GYkZAAW", "CaseNumber": "00001299", "Priority": "High", "Status": "New", "Origin": "Phone" }
  ],
  "milestone_events": [
    { "type": "warning", "case_id": "5001x000003GYkJAAW", "milestone_type": "Resolution", "time_remaining_in_mins": 60 },
    { "type": "violation", "case_id": "5001x000003GYkYAAW", "milestone_type": "First Response" },
    { "type": "auto_escalation", "case_id": "5001x000003GYkXAAW", "reason": "no_activity_8h" }
  ]
}
```

**compute_sla_report(start, end) → summary** (simulation tool):
```json
{
  "period": { "start": "2026-06-01T00:00:00Z", "end": "2026-06-15T00:00:00Z" },
  "totals": { "milestones": 64, "completed": 58, "violated": 2, "open": 4 },
  "compliance_rate": 0.906,
  "by_type": [
    { "milestone_type": "First Response", "total": 32, "violated": 1 },
    { "milestone_type": "Resolution", "total": 28, "violated": 1 }
  ],
  "csat": { "cases_closed": 30, "average": 4.3 },
  "escalations": { "escalated": 3, "unresolved": 1 }
}
```