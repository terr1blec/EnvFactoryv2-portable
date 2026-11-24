1. **Direction**
InquiryDesk: the intake coordinator's lead-qualification console at Northlight Studio (Providence, Rhode Island), which logs a local-business inquiry, verifies the contact and self-reported project facts, and issues the inquiry reference plus a versioned qualified summary that ProposalDesk keys its proposal to.

2. **Overview**
One operator — the studio's intake coordinator — works a single connected workflow: a web/phone inquiry arrives from a local business, is logged as a lead record with the business, contact, project type, USD budget band and desired launch date, is contacted and either **qualified** (producing the qualified summary the account manager carries into ProposalDesk) or **declined** with a coded reason. Corrections, reopening, voiding for duplicates and an append-only event trail keep mistaken entries inspectable without deleting them. Pricing, design assets, envelopes, scheduling and invoicing are explicitly out of scope; InquiryDesk never records a fee, only a budget **band**.

Verified source basis: the Salesforce Sales Cloud **Lead** object and REST API (Salesforce Object Reference: Lead; REST API Developer Guide: sObject Create/Update/Query, version not pinned because the field semantics relied on are stable across recent releases). Salesforce's standard Lead.Status, LeadSource, required-field and create/update/query response shapes are used as the wire-level reference. Salesforce models qualification through **conversion**, not a standalone status, so the local `qualified` status is an adaptation; HubSpot's `salesqualifiedlead` lifecycle value is corroborating business evidence that CRMs do represent qualification as a lifecycle value, but no HubSpot shape is used. Project type, budget band, desired launch date, contact checks and decline reasons have **no** standard Salesforce field and are simulator-local extensions (in a real org they would be `__c` custom fields or custom objects); they are labelled as adaptations, not vendor facts. No lead conversion to Account/Contact/Opportunity is performed here.

3. **Entities**

- **Inquiry** (source analog: `Lead`). The one business record the operator maintains. Fields:
  - `inquiry_reference` — local, human-quoted key, format `INQ-<year>-<4 digits>`, allocated on logging, never reused, never derived from the business name (Salesforce `Id` is an 18-char opaque id; the readable reference is a studio convention).
  - `business_name` (source `Company`, **required**), `contact_first_name` (`FirstName`), `contact_last_name` (`LastName`, **required**), `contact_email` (`Email`), `contact_phone` (`Phone`), optional `website` (`Website`).
  - `source_channel` (source `LeadSource`; standard values include `Web`, `Phone Inquiry`, `Partner Referral`, `Purchased List`, `Other`; orgs may customize).
  - `project_type_code`, `budget_band_code`, `desired_launch_date` (date only, no time; studio local America/New_York) — local extensions.
  - `received_at` (when the inquiry actually arrived; may be outside studio hours) and `logged_at` (server time of logging) — distinct instants, both UTC-stored, displayed in America/New_York.
  - `notes` (source `Description`).
  - `status` — local catalog `new` | `qualified` | `declined` | `voided`; mapping: `new` ≈ standard `Open - Not Contacted`, `declined` ≈ standard `Closed - Not Converted`; `qualified` and `voided` are local.
  - `qualified_at`, `qualified_by`, `summary_version`, `decline_reason_code`, `decline_note`, `void_reason_code`, `void_note`, `created_at`, `updated_at`.
- **ContactCheck** (source analog: a completed `Task`/activity record with subtype Call/Email). Evidence that the coordinator reached the business: `check_id`, `inquiry_reference`, `method` (`phone` | `email` | `in_person`), `outcome` (`reached` | `no_answer` | `left_message` | `bounced`), `checked_at`, `contact_snapshot` (the email/phone actually used), `note`, `recorded_by`. Immutable once recorded.
- **QualifiedSummary** (local; no single Salesforce endpoint). The handoff artifact: `inquiry_reference`, `summary_version` (integer, starts at 1, increments on every re-qualification or post-qualification correction), `business_name`, contact block, `project_type_code`, `budget_band_code` **and** its resolved `min_amount_usd`/`max_amount_usd` (range, never a single price), `desired_launch_date`, `qualification_basis` (free text), `qualified_at` (local time), `qualified_by`, `supersedes_version` (nullable), `state` (`current` | `superseded`).
- **InquiryEvent** — append-only audit: `event_id`, `inquiry_reference`, `event_type` (logged, contact_checked, qualified, declined, corrected, reopened, voided, summary_superseded), `occurred_at`, `actor`, `detail` (prior→new values for corrections, reason codes for declines/voids). Never deleted.
- **Draft** (unsent inquiry) — exists only for the signed-in coordinator before logging; carries the same input fields, has no reference, and is absent from lists and from the qualified-summary readback.

4. **Tools**
Source endpoints are named where a real analog exists; local names, defaults and envelopes are left to Draft.

- **save_inquiry_draft / update_inquiry_draft / discard_inquiry_draft** — stage and revise an unlogged inquiry; discard removes it entirely (nothing has been issued yet). No source endpoint; local draft convention.
- **log_inquiry** (source: `POST /services/data/vXX.X/sobjects/Lead/`). Inputs: business_name, contact_last_name (both required, as in the source), optional first name/email/phone/website, source_channel, project_type_code, budget_band_code, desired_launch_date, received_at, notes. Effect: allocates the inquiry reference, sets `status=new`, records the `logged` event. Refusals: missing Company/LastName (`REQUIRED_FIELD_MISSING`); unknown picklist code (`INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST`); `received_at` in the future. Duplicate rule (local): if the same normalized email or phone already exists on a non-voided inquiry, the call returns candidate references and refuses unless the coordinator explicitly confirms it is a separate inquiry.
- **get_inquiry** — read one inquiry by reference, including current status, contact block, self-reported facts, latest summary version and whether the last contact check is still valid for the current contact values.
- **list_inquiries** — filtered list by status, project type, source channel and received-date range; excludes drafts; pagination contract left to Draft (source analog: `GET /services/data/vXX.X/query?q=SELECT … FROM Lead WHERE …`, response `totalSize`/`done`/`records`/`nextRecordsUrl`).
- **correct_inquiry** (source: `PATCH /services/data/vXX.X/sobjects/Lead/{id}`, documented as 204 No Content). Inputs: reason plus the corrected business name, contact fields, project type, budget band, launch date or received time. Effects: prior values preserved in the event detail; a `corrected` event. If status is `qualified`, a new summary version is issued and the previous one becomes `superseded`; if contact email/phone changed, prior `reached` contact checks become stale. Refused for `declined`/`voided` (reopen first) and for an empty correction.
- **record_contact_check** — records one immutable contact attempt with method, outcome, checked_at (not in the future) and the contact values used. Needed because qualification must rest on evidence that the named business was actually reached (local evidence rule; Salesforce would model this as a completed Task).
- **qualify_inquiry** — transitions `new`→`qualified`. Preconditions: business name, contact last name and at least one of email/phone present; valid project type, budget band and launch date; launch date not before today; and a `reached` contact check recorded against the **current** contact values after the last correction. Inputs: qualification_basis, optional note. Effect: issues summary version (1, or the next integer after prior versions), sets `qualified_at`/`qualified_by`, records `qualified` and `summary_superseded` events. Refusals name the failing precondition (missing contact evidence, stale contact evidence, invalid band, past launch date).
- **decline_inquiry** — transitions `new` or `qualified`→`declined`; requires a code from the decline-reason catalog and an optional note; a qualified inquiry's summary becomes `superseded` so no current summary is readable.
- **reopen_inquiry** — `declined`→`new` with a required reason; prior decline and summary history stay readable; the next qualification uses the next version number.
- **void_inquiry** — `new` (or `declined`)→`voided` for duplicate, spam or created-in-error, with a required code and note. The record and its events remain readable and are excluded from default lists; a voided inquiry cannot be qualified. Corrections, not voids, are the path for a wrong business/contact on a genuine inquiry.
- **get_qualified_summary** — the downstream readback: returns the current QualifiedSummary for an inquiry reference (business, contact, project type, budget band with its USD range, desired launch date, version, qualified_at in America/New_York, qualified_by). Refuses with a stated reason when the inquiry is not currently qualified or its summary is superseded.
- **list_inquiry_events** — chronological audit for one inquiry.
- **get_reference_data** — returns the closed catalogs below.

Excluded on purpose: lead conversion (`/services/data/vXX.X/actions/standard/convertLead`), owner reassignment, campaign/marketing endpoints, email sending, opportunity/account/contact creation, and every downstream proposal, export, envelope, schedule and invoice operation.

5. **State & Rules**
- **Status machine**: `new → qualified → declined`; `new|qualified → declined`; `declined → new` (reopen); `new|declined → voided`. `voided` is terminal for that reference. No other transitions.
- **Reference allocation**: sequential per calendar year at logging time, unique across voided records, never recycled; drafts have no reference.
- **Time**: current time is the shared instant (2026-07-20T14:00:00Z = 10:00 EDT). `received_at` may precede the current time and may fall outside 09:00–17:30 studio hours (inquiries arrive overnight via web form); `logged_at`, `checked_at`, `qualified_at` are server/actor times and cannot be in the future. Studio hours are not enforced as a write window by this member.
- **Budget band is a range**: qualification records only a catalog band and its USD min/max. No tool accepts or emits a single quoted fee; a fee first appears in ProposalDesk. Bands are USD; no currency conversion exists here.
- **Qualification evidence and staleness**: a `reached` contact check authorizes qualification only for the contact values it used; correcting the email or phone, or changing the contact person, invalidates it and blocks qualification until a fresh `reached` check is recorded. This is a simulator-local rule (Salesforce has no such gate).
- **Summary versioning and downstream staleness**: every post-qualification correction or re-qualification increments `summary_version` and supersedes the prior summary. A declined or voided inquiry has no current summary. Consumers must read the current version; an earlier version is stale. The shared contract fixes only the reference and summary content — local version metadata stays out of the wire payload.
- **Corrections vs voids**: wrong business, contact, project type, band or launch date on a real inquiry is corrected with a reason and full prior-value history; voiding is reserved for duplicates/spam/created-in-error. Nothing logged is deleted; drafts are the only discarding path.
- **Duplicates**: same normalized email or phone on a non-voided inquiry produces candidate references at logging; the coordinator must confirm a deliberate separate inquiry.
- **Launch date**: date-only, stored as a studio-local date; it may not precede the current local date at qualification; a launch date inside the studio's near-term capacity is recorded as-is (no invented lead-time refusal) — flagging is left to the producer.
- Unknowns/adaptations: no vendor field exists for project type, budget band, launch date, decline reason, summary version or contact-check gating; all are local and marked as such.

6. **Reference Data**
- **ProjectType** (needed by logging and qualification): `brand_identity` (Brand identity), `website` (Website design & build), `packaging` (Packaging), `campaign` (Marketing campaign), `print_collateral` (Print collateral), `motion` (Motion & video).
- **BudgetBand** (needed to qualify; ranges in USD, `max_amount_usd` null = open-ended): `b1` 0–4,999; `b2` 5,000–9,999; `b3` 10,000–24,999; `b4` 25,000–49,999; `b5` 50,000+.
- **SourceChannel** (needed at logging; standard LeadSource values plus studio channels): `Web`, `Phone Inquiry`, `Partner Referral`, `Social`, `Walk-in`, `Repeat Client`.
- **DeclineReason**: `budget_below_minimum`, `out_of_scope`, `timeline_infeasible`, `no_response`, `not_a_fit`, `client_withdrew`, `duplicate_inquiry`.
- **VoidReason**: `duplicate`, `spam`, `created_in_error`.
- **InquiryStatus**: `new`, `qualified`, `declined`, `voided`.
- **Opening fixture (proposed, aligned to the shared instant)**: one logged, unqualified inquiry `INQ-2026-0001` — Point Street Coffee Roasters, contact Marisol Vega, marisol@pointstreetcoffee.example, +1 401 555 0142, source `Web`, project type `brand_identity`, budget band `b3` ($10,000–$24,999), desired launch date 2026-10-05, `received_at` 2026-07-20T13:12:00Z, `status=new`, no contact check, no summary. This is a local scenario choice, not a shared-fact value.

7. **Response Examples**
Verified Salesforce REST shapes (Lead sObject; version placeholder `vXX.X`). These illustrate source create/query/error semantics only; local inquiry/readback JSON, list envelopes and pagination are left to Draft.

Create — `POST /services/data/vXX.X/sobjects/Lead/` → 201:
```json
{"id":"00Q5g00000AbCdEAAV","success":true,"errors":[]}
```
Validation failure → 400, a bare JSON array (no `success`/`id`):
```json
[{"message":"Required fields are missing: [Company]","errorCode":"REQUIRED_FIELD_MISSING","fields":["Company"]}]
```
Update — `PATCH /services/data/vXX.X/sobjects/Lead/00Q5g00000AbCdEAAV` → 204 No Content, empty body.
Query — `GET /services/data/vXX.X/query?q=SELECT+Id,Name,Company,Status,LeadSource,IsConverted+FROM+Lead+WHERE+Status='Open - Not Contacted'` → 200:
```json
{"totalSize":1,"done":true,"records":[{"attributes":{"type":"Lead","url":"/services/data/vXX.X/sobjects/Lead/00Q5g00000AbCdEAAV"},"Id":"00Q5g00000AbCdEAAV","Name":"Marisol Vega","Company":"Point Street Coffee Roasters","Status":"Open - Not Contacted","LeadSource":"Web","IsConverted":false}]}
```
Consequential source facts to preserve: `IsConverted` is boolean and `ConvertedDate`/`ConvertedAccountId`/`ConvertedContactId`/`ConvertedOpportunityId` are null until conversion; `Status` is a picklist whose standard values are `Open - Not Contacted`, `Working - Contacted`, `Closed - Converted`, `Closed - Not Converted`; `LeadSource` and `Rating` (Hot/Warm/Cold) are picklists and are customisable per org. InquiryDesk does not convert leads and does not use `Rating`; no verified response exists for project type, budget band, launch date, contact checks, decline reasons or summary versions, so those shapes remain simulator-local.