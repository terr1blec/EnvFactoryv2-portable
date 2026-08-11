# Burbank Fiscal Sponsor Scout — Environment Specification

## 1. Direction
A fiscal-sponsorship vetting and securing environment for a charitable **project** that must find, verify, and sign a **Burbank-based 501(c)(3) fiscal sponsor** (e.g., Boys & Girls Club of Burbank & Greater East Valley, Burbank Arts & Education Foundation). It fills the gap of an applicant-side ("sponsee") workflow — candidate discovery from a real Burbank nonprofit directory, IRS/California eligibility checks, templated outreach, and a signed-MOU tracker — grounded in IRS TEOS/Pub 78, the California Attorney General Registry of Charitable Trusts, and standard fiscal sponsorship agreement terms.

## 2. Overview
Fiscal sponsorship is a contractual arrangement in which an existing 501(c)(3) public charity (the "Sponsor") extends its tax-exempt status to a "Project" that is not itself recognized as exempt, so the Project can receive tax-deductible donations and grants; the Sponsor retains complete discretion and control over funds and charges an administrative fee, typically 5–10% (Candid Learning, https://learning.candid.org/fiscal-sponsorship/278305; National Council of Nonprofits, https://www.councilofnonprofits.org/running-nonprofit/administration-and-financial-management/fiscal-sponsorship-nonprofits; Fractured Atlas charges 8%, https://fracturedatlas.zendesk.com/hc/en-us/articles/115001290913-Administrative-Fees).

The environment models the full applicant pipeline: (1) **Project** — the user's charitable initiative; (2) **NonprofitOrganization** — real Burbank 501(c)(3) candidates seeded from public records and the Burbank Cares directory (https://www.burbankcares.org/); (3) **EligibilityCheck** — verification against IRS Pub 78/auto-revocation data, CA AG Registry status, FTB status, and Form 990 filing currency; (4) **OutreachTemplate** and **OutreachMessage** — proposal emails based on Candid's guidance for approaching sponsors; (5) **MOU** — the written fiscal sponsorship agreement tracker (draft → countersigned → active → terminated), with the terms required by funders and IRS practice (NDCA fiscal sponsorship agreement requirements, https://www.arts.nd.gov/sites/www/files/documents/grants/FiscalSponsorshipNDCA.pdf; Indiana Arts Commission MOU sample, https://www.in.gov/arts/files/iac-2021-mou-examples.pdf).

## 3. Entities

### 3.1 Project
The charitable initiative seeking a fiscal sponsor. Mirrors the application content sponsors require: mission, activities, staffing, budget (Candid Learning; Fractured Atlas application best practices, https://blog.fracturedatlas.org/fiscal-sponsorship-application-tips).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | string | auto | Unique ID. |
| name | string | required, ≤120 chars | Project name (e.g., "Burbank Youth Media Lab"). |
| mission | string | required | Charitable mission statement (sponsor must find it mission-aligned). |
| description | string | required | What the project does: goals, objectives, method, evaluation (per Candid's proposal guidance). |
| category | enum | required; one of the 24 Service Categories (see 6.3) | Fiscal Sponsor Directory service category used for matching. |
| start_date / end_date | date | required; end ≥ start | Project window; short-lived projects are the canonical fiscal sponsorship use case (LegalClarity, https://legalclarity.org/how-does-fiscal-sponsorship-work/). |
| total_budget | number | required, > 0 | Budget in USD. |
| funding_goal | number | default = total_budget | Amount to raise through the sponsor. |
| legal_entity_type | enum | `individual`, `sole_proprietor`, `llc`, `corporation`, `partnership`, `informal_group_with_ein` | Sponsor will treat this as the grantee's legal identity (Fractured Atlas Requirements, https://fracturedatlas.zendesk.com/hc/en-us/articles/115001324734-Requirements). |
| tax_id_type | enum | `ssn` or `ein` | US tax ID used for sponsor-side tax reporting (ibid.). |
| lead_name, lead_email | string | required | Primary contact. |
| status | enum | default `active` | `active` only; reserved for lifecycle extension. |

### 3.2 NonprofitOrganization
A Burbank-area nonprofit that is a candidate fiscal sponsor. Field names follow the IRS Exempt Organizations Business Master File data dictionary (EIN, NAME, ICO, STREET, CITY, STATE, ZIP, SUBSECTION, CLASSIFICATION, RULING, DEDUCTIBILITY, FOUNDATION, FILING_REQ_CD, NTEE_CD, etc. — Nonprofit-Open-Data-Collective / IRS EO BMF, https://github.com/Nonprofit-Open-Data-Collective/irs-exempt-org-business-master-file) plus CA AG registry fields from Candid's Charity Check API (https://developer.candid.org/reference/state-level-charity-check-california) and Form 990 summary fields from ProPublica Nonprofit Explorer (https://projects.propublica.org/nonprofits/).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | string | auto | Unique ID. |
| name | string | required | Legal name as on file with IRS (Pub 78 lists legal name only, no DBAs — IRS TEOS). |
| dba | string | optional | "Doing business as" (e.g., Burbank Temporary Aid Center → Home Again LA). |
| ein | string | required, format `XX-XXXXXXX` | Employer Identification Number. |
| ico | string | optional | "In Care Of" name (BMF field). |
| street, city, state, zip | string | required | Mailing address (city/state/zip used for the auto-revocation list check). |
| website | string | optional | |
| mission | string | required | From 990 Part I or public profile. |
| irs_subsection | enum | `501(c)(3)`, `501(c)(4)`, `501(c)(6)`, … | Only 501(c)(3) public charities can be fiscal sponsors. |
| classification | string | e.g., "Charitable Organization; Educational Organization" | BMF CLASSIFICATION codes. |
| ruling_date | date (YYYY-MM) | required | Date IRS recognized exemption ("Tax-exempt since …" on Nonprofit Explorer). |
| deductibility | enum | `contributions_deductible` / `not_deductible` | Mirrors BMF DEDUCTIBILITY and Pub 78 deductibility status. |
| pub78_status | enum | `listed` / `not_listed` | Whether the org appears in Pub 78 data (eligible to receive deductible contributions) — the authoritative safe-harbor list (IRS TEOS; Rev. Proc. 2011-33 safe harbor). |
| foundation_code | string | e.g., `170(b)(1)(A)(vi)` | Public charity vs. private foundation classification. |
| ntee_code | string | required | NTEE code (e.g., `O23`, `P20`, `B82`). |
| ntee_category | string | derived from NTEE major group | e.g., "Youth Development / Boys and Girls Clubs". |
| filing_req_cd | enum | `990`, `990EZ`, `990N` | BMF FILING_REQ_CD; 990-N means < $50k gross receipts (IRS, https://www.irs.gov/charities-non-profits/annual-filing-and-forms). |
| last_990_filed_year | int | required | Used for "Form 990 currency" check. |
| revenue_amt, expense_amt, net_assets | number | from latest 990 | ProPublica-extracted financials. |
| ag_may_operate_or_solicit_in_ca | enum | `Yes`, `No`, `Not Operating/Dissolved`, `Undetermined` | Candid Charity Check field. |
| ag_registry_status | enum | see 6.5 | CA AG Registry of Charitable Trusts status (Candid; CA AG, https://oag.ca.gov/charities). |
| ag_state_charity_reg_num | string | optional | CT registration number. |
| ag_last_renewal_date | date | optional | RRF-1 renewal date. |
| ftb_revocation_status | boolean | default false | CA Franchise Tax Board revocation flag. |
| on_auto_revocation_list | boolean | default false | IRS Auto-Revocation List (3 consecutive years of non-filing) (IRS TEOS). |
| service_categories | string[] | subset of 24 categories (6.3) | Fiscal Sponsor Directory-style service categories. |
| fiscal_sponsorship_offered | boolean | required | Whether the org runs a fiscal sponsorship program. |
| admin_fee_pct | number | 5–15; null if not offered | Typical admin fee range per ABA/Nolo 5–15% (ABA, https://www.americanbar.org/groups/business_law/resources/business-law-today/2015-may/fiscal-sponsorship-what-you-should-know/; Nolo, https://www.nolo.com/legal-encyclopedia/the-pros-cons-fiscal-sponsor-nonprofits.html). |
| services_provided | string[] | e.g., payroll, 990 reporting, segregated account, donor receipts | What sponsors offer (Wikipedia Fiscal sponsorship; Fiscal Sponsor Directory). |
| models_offered | enum[] | `Model A` (Direct/Comprehensive), `Model C` (Pre-approved Grant) | Colvin's two most common models (LegalClarity; Wikipedia). |
| eligibility_notes | string | optional | Notes on intake criteria. |
| contact_name, contact_title, contact_email, contact_phone | string | required for outreach | Real ED/contact when known (e.g., Shanna Warren, ED, BGC Burbank; Jennifer Lorigo, ED, BAEF — GuideStar/ProPublica/LinkedIn). |
| region | string | default `Burbank` | Some seeds may be `Burbank-area` (e.g., Pasadena-based Convalescent Aid Society serving Burbank). |

### 3.3 EligibilityCheck
One verification event against a real public registry. Each check type maps to a documented data source.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | string | auto | |
| organization_id | string | FK → NonprofitOrganization | |
| project_id | string | optional; FK → Project | Present when mission alignment is scored. |
| check_type | enum | `irs_pub78`, `irs_auto_revocation`, `ca_ag_registry`, `ca_ftb`, `form990_currency`, `fiscal_sponsorship_program`, `mission_alignment` | Each maps to a source in 6.4. |
| status | enum | `pending`, `running`, `pass`, `warn`, `fail` | Warn = eligible but cautionary (e.g., no fiscal sponsorship program but 501(c)(3) in good standing). |
| source | string | e.g., "IRS TEOS — Pub 78 Data", "Candid Charity Check API (CA)", "ProPublica Nonprofit Explorer" | Which registry the check simulates. |
| evidence | object | JSON of the underlying record (see 7.2) | Verbatim-shaped registry record. |
| ran_at | datetime | auto | Timestamped audit trail (best practice per Crowded/Rev. Proc. 2011-33). |
| notes | string | optional | |

### 3.4 OutreachTemplate
Reference-data email templates for approaching a prospective fiscal sponsor. Content follows Candid's guidance that the proposal must explain the project, how it advances the nonprofit's mission, and other ways the nonprofit benefits (Candid Learning), and standard sponsorship-request letter structure (Cvent, https://www.cvent.com/en/blog/events/sponsorship-request).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | string | auto | |
| name | string | required | e.g., "Initial inquiry". |
| stage | enum | `initial`, `follow_up`, `proposal`, `thank_you`, `decline` | Where in the pipeline it is used. |
| subject_template | string | required, `{{placeholder}}` allowed | |
| body_template | string | required, `{{placeholder}}` allowed | |
| placeholders | string[] | required | Must be a subset of the canonical placeholder set (6.6). |
| notes | string | optional | Usage guidance. |

### 3.5 OutreachMessage
A rendered, sent/tracked email to one organization.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | string | auto | |
| organization_id | string | FK | |
| project_id | string | FK | |
| template_id | string | FK → OutreachTemplate | |
| subject | string | rendered, required | |
| body | string | rendered, required | |
| status | enum | `draft`, `sent`, `replied`, `meeting_scheduled`, `declined`, `no_response` | Lifecycle in 5.2. |
| sent_at | datetime | null until sent | |
| follow_up_due_at | date | auto = sent_at + 7 days | First follow-up cadence. |
| response_summary | string | optional | Notes from the reply. |
| last_activity_at | datetime | auto | |

### 3.6 MOU (Memorandum of Understanding / Fiscal Sponsorship Agreement)
The signed agreement tracker. Required clauses are those funders and IRS guidance require: sponsor retains complete discretion/control over funds; segregated designated account; disbursement on written request; project operates consistent with sponsor's tax-exempt status; no material changes without written permission; term; termination and asset disposition; administrative fee; signatures of both parties (NDCA; IAC sample; Fractured Atlas Fiscal Sponsorship Grant Agreement, https://5178372.fs1.hubspotusercontent-na1.net/hubfs/5178372/2024-1-26%20Fiscal%20Sponsorship%20Agreement%20Sample.pdf; NYC Arts Business Collaborative agreement).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | string | auto | |
| organization_id | string | FK → NonprofitOrganization (Sponsor) | |
| project_id | string | FK → Project (Project/Sponsored Organization) | |
| status | enum | `draft`, `sent_for_signature`, `signed`, `active`, `terminated`, `expired`, `cancelled` | Lifecycle in 5.3. |
| model | enum | `Model A` / `Model C` | Relationship structure (see 5.4). |
| project_description | string | required | Schedule A-style project scope. |
| effective_date | date | required | Term commencement. |
| end_date | date | required; > effective_date | Default 1-year term (IAC sample uses 1-year). |
| admin_fee_pct | number | required; must be 5–15 | Administrative fee; outside range → validation error (sources above). |
| sponsor_duties | string | required | Segregated designated account; receive donations; disburse on written request; fiscal/legal responsibility; complete discretion and control over funds (IRS requirement — National Council of Nonprofits). |
| project_duties | string | required | Implement project; use funds solely for project; operate consistent with Sponsor's tax-exempt status; no material changes without prior written permission; submit written disbursement requests and reports (IAC sample). |
| termination_provisions | string | required | Grounds (e.g., acts jeopardizing Sponsor's tax-exempt status), notice, asset/fund disposition on termination (IAC sample; NDCA). |
| asset_ownership | string | required | Who owns work product/assets; disposition on spin-off (Nolo). |
| lobbying_restriction | string | required | No electioneering / substantial lobbying (501(c)(3) rules; NEO Law Group due diligence). |
| insurance_requirement | string | required | E.g., project covered under Sponsor's liability coverage or obtains its own. |
| sponsor_signatory | string | null until signed | Authorized officer of Sponsor (Fractured Atlas requires board approval + countersignature). |
| project_signatory | string | null until signed | Project lead. |
| sponsor_signed_at / project_signed_at | datetime | null until signed | |
| signed_at | datetime | set when both signatures present | |
| terminated_at | datetime | null | |
| termination_reason | string | null | Required to terminate. |
| renewal_required | boolean | default true | Re-execute or amend annually (multi-year grants require re-verification before each disbursement — Rev. Proc. 2011-33). |
| created_at | datetime | auto | |

### 3.7 ActivityLog (supporting)
| Field | Type | Description |
|---|---|---|
| id | string | auto |
| entity_type, entity_id | string | e.g., `mou`, `outreach_message` |
| event | string | e.g., `eligibility_report_completed`, `outreach_sent`, `mou_signed` |
| at | datetime | auto |
| detail | string | optional |

## 4. Tools

### 4.1 `create_project(name, mission, description, category, start_date, end_date, total_budget, funding_goal, legal_entity_type, tax_id_type, lead_name, lead_email)`
- **Behavior**: Creates the Project record; validates dates/budget.
- **Returns**: `{ project: {id, name, category, status: "active", ...} }`
- **Errors**: `ValidationError` (end < start, budget ≤ 0, missing mission).

### 4.2 `discover_candidates(city="Burbank", category=None, keyword=None, offers_fiscal_sponsorship_only=False)`
- **Behavior**: Searches the seeded NonprofitOrganization directory (modeled on Burbank Cares' 43-org directory and the Fiscal Sponsor Directory's search-by-state/service-category model).
- **Returns**: `{ results: [ {id, name, ein, city, ntee_category, service_categories, fiscal_sponsorship_offered, admin_fee_pct} ] }`
- **Errors**: `InvalidCategoryError` (category not in 6.3).

### 4.3 `get_organization(organization_id)`
- **Behavior**: Full profile, including financials and CA AG fields.
- **Returns**: `{ organization: {...all NonprofitOrganization fields} }`
- **Errors**: `NotFoundError`.

### 4.4 `run_eligibility_checks(organization_id, project_id=None, checks=["irs_pub78","irs_auto_revocation","ca_ag_registry","ca_ftb","form990_currency","fiscal_sponsorship_program","mission_alignment"])`
- **Behavior**: Runs each requested check against the seeded registry data; each produces a `pass`/`warn`/`fail` with the underlying record as `evidence` (shapes modeled verbatim on IRS Pub 78/BMF and Candid Charity Check CA — see 7.2). Computes an **overall_verdict**: `eligible` (no fail, ≥1 required pass), `conditional` (any warn and no fail), `ineligible` (any fail).
- **Returns**: `EligibilityReport` — `{ organization_id, checks: [...], overall_verdict, summary, generated_at }`.
- **Errors**: `NotFoundError`; `InvalidCheckError`.

### 4.5 `assess_mission_alignment(organization_id, project_id)`
- **Behavior**: Scores alignment `strong | partial | weak` by overlapping the Project's category with the org's `service_categories`/NTEE major group, plus mission-keyword overlap; returns a human-readable rationale (mission fit is the "most important criterion" for sponsorship — NDCA guide).
- **Returns**: `{ score, rationale }`; persists a `mission_alignment` EligibilityCheck.
- **Errors**: `NotFoundError`.

### 4.6 `render_outreach(template_id, organization_id, project_id)`
- **Behavior**: Substitutes `{{placeholders}}` from the canonical set (6.6); creates a draft OutreachMessage.
- **Returns**: `{ message: {id, status: "draft", subject, body} }`
- **Errors**: `UnknownPlaceholderError` (placeholder in template not in 6.6); `MissingValueError`; `NotFoundError`.

### 4.7 `send_outreach(message_id, send_at=None)`
- **Behavior**: Sets `status="sent"`, `sent_at`, and `follow_up_due_at = sent_at + 7 days`.
- **Returns**: `{ message: {...} }`
- **Errors**: `InvalidStateError` (not draft); `NotFoundError`.

### 4.8 `log_outreach_response(message_id, response_type, response_summary="")`
- **Behavior**: `response_type ∈ {replied, meeting_scheduled, declined, no_response}` → sets status, clears follow-up, logs activity.
- **Returns**: `{ message: {...} }`
- **Errors**: `InvalidStateError` (not sent); `InvalidArgumentError`.

### 4.9 `schedule_follow_up(message_id, due_at)`
- **Behavior**: Sets `follow_up_due_at` (must be future).
- **Returns**: `{ message: {...} }`
- **Errors**: `PastDateError`.

### 4.10 `create_mou(organization_id, project_id, model, project_description, effective_date, end_date, admin_fee_pct, sponsor_duties, project_duties, termination_provisions, asset_ownership, lobbying_restriction, insurance_requirement)`
- **Behavior**: Guard: refuses if a **fail** exists on the org's latest EligibilityReport for any of `irs_pub78`, `irs_auto_revocation`, `ca_ag_registry`, `ca_ftb`, `form990_currency` (an org must be in good standing to sponsor — IRS rules; CCT cheat sheet says due diligence is required on both sponsor and sponsee, https://www.cct.org/wp-content/uploads/2022/05/Fiscal-Sponsor-Cheat-Sheet.pdf). Guard: refuses duplicate **active/signed** MOU for same org+project. Validates `5 ≤ admin_fee_pct ≤ 15`. Creates MOU `status="draft"`.
- **Returns**: `{ mou: {...} }`
- **Errors**: `IneligibleOrganizationError` (with failing checks); `DuplicateMouError`; `FeeRangeError`; `ValidationError` (end ≤ effective).

### 4.11 `sign_mou(mou_id, party)`
- **Behavior**: `party ∈ {"sponsor","project"}`; records signatory + timestamp. When both signatures present → `status="signed"`, `signed_at=now`.
- **Returns**: `{ mou: {...} }`
- **Errors**: `InvalidStateError` (not `sent_for_signature`); `DuplicateSignatureError`; `NotFoundError`.

### 4.12 `activate_mou(mou_id)`
- **Behavior**: Requires `status="signed"` and `effective_date ≤ today`. Sets `status="active"`. (Mirrors Fractured Atlas: the agreement is effective only when the Sponsor's board approves and returns a countersigned copy — Fractured Atlas agreement.)
- **Returns**: `{ mou: {...} }`
- **Errors**: `InvalidStateError`; `FutureEffectiveDateError`.

### 4.13 `terminate_mou(mou_id, termination_reason, effective_date)`
- **Behavior**: Requires `status ∈ {signed, active}`; sets `terminated`, `termination_reason`, `terminated_at`.
- **Returns**: `{ mou: {...} }`
- **Errors**: `InvalidStateError` (draft/sent must be `cancelled` instead); `MissingReasonError`.

### 4.14 `list_mous(status=None, organization_id=None, project_id=None)`
- **Behavior**: MOU tracker table; auto-computes `expired` for `active` MOUs whose `end_date < today`.
- **Returns**: `{ mous: [ {id, organization_name, project_name, model, status, effective_date, end_date, admin_fee_pct, days_remaining} ] }`

## 5. State & Rules

### 5.1 Eligibility lifecycle
Each EligibilityCheck: `pending → running → pass|warn|fail`. `run_eligibility_checks` persists all checks for one org at once. **Overall verdict rule**: any `fail` ⇒ `ineligible`; else any `warn` ⇒ `conditional`; else `eligible`. Required no-fail set for MOU creation: `irs_pub78`, `irs_auto_revocation`, `ca_ag_registry`, `ca_ftb`, `form990_currency`. `fiscal_sponsorship_program` = `warn` when the org is in good standing but `fiscal_sponsorship_offered=false` (do not hard-block; some orgs sponsor ad hoc if mission-aligned — Candid notes some sponsors "reserve the right to decline" and most have intake processes).

### 5.2 Outreach lifecycle
`draft → sent → replied | meeting_scheduled | declined | no_response`. Rules: only `sent` messages can receive a response; `follow_up_due_at` set automatically to +7 days on send (standard cadence used by sponsorship outreach guidance, e.g., LegalZoom/Cvent templates); if `today ≥ follow_up_due_at` and status is still `sent`, the tracker flags `follow_up_due=true`.

### 5.3 MOU lifecycle
```
draft → sent_for_signature → signed (both parties) → active → terminated | expired
  └────────── cancelled (from draft or sent_for_signature)
```
Rules: `sign_mou` requires `sent_for_signature`; `activate_mou` requires `signed` and `effective_date ≤ today`; `expired` is derived for `active` MOUs past `end_date` (default term = 1 year, IAC sample); termination requires a reason; assets/funds disposition and termination provisions are mandatory MOU fields (NDCA; IAC).

### 5.4 Model semantics (Model A vs Model C)
- **Model A (Direct/Comprehensive)**: project becomes an internal program of the sponsor; sponsor owns assets, employs staff, is fully liable; funds reported on sponsor's 990 (Colvin via LegalClarity; Wikipedia table; ABA article).
- **Model C (Pre-approved Grant)**: project stays a separate legal entity; sponsor accepts donations and re-grants after fee; sponsor retains discretion and control over funds (LegalClarity; Social Impact Commons Model C template, https://pittsburghfoundation.org/sites/default/files/Model%2BC%2BFiscal%2BSponsorship%2BAgreement%2BTemplate%2B-%2BSocial%2BImpact%2BCommons%20(1).pdf).
The environment records the model on the MOU and the seeded org's `models_offered`; no structural simulation beyond that.

### 5.5 Temporal rules
- **Form 990 currency**: `pass` if `last_990_filed_year ≥ current_year − 2`; else `fail` (annual filing required; auto-revocation after 3 consecutive years of non-filing — IRS TEOS).
- **Pub 78**: monthly-updated list (second Tuesday); the check records `ran_at` and is only valid at time of check — re-run before disbursement (Rev. Proc. 2011-33 practice).
- **Auto-revocation**: effective on the due date of the third consecutive unfiled return (IRS TEOS).
- **Follow-up**: +7 days after send; second reminder suggested at +14; mark `no_response` at +30 (recommendation flags, not hard rules).
- **MOU**: activation blocked until `effective_date`; auto-expiry when `end_date < today` for `active` MOUs.

## 6. Reference Data

### 6.1 NonprofitOrganization seeds (14; real orgs, real EINs, real addresses/ruling dates/financials from IRS-backed sources)
| Name | EIN | Address / City | 501(c) | Ruling | NTEE | FY revenue/expenses/net assets | FS offered? |
|---|---|---|---|---|---|---|---|
| Boys & Girls Club of Burbank and Greater East Valley Inc | 95-4485745 | 300 E Angeleno Ave, Burbank 91502 | 501(c)(3) | 1994-08 | O23 Youth/Boys & Girls Clubs | $7,650,830 / $6,319,727 / $8,942,140 (FY2024) | No (warn) |
| Burbank Arts & Education Foundation | 20-5128863 | Burbank, CA | 501(c)(3) | 2006-09 | B (Fund Raising & Fund Distribution) | $206,043 / $196,820 / $841,048 (FY2024) | **Yes** — 10%, Model A & C |
| Burbank Temporary Aid Center Inc (dba Home Again LA) | 95-3309130 | 1304 W Burbank Blvd, Burbank 91506 | 501(c)(3) | — | K/P (Food & Aid) | — | No |
| Burbank Community YMCA (Young Men's Christian Association of Burbank) | 95-1664139 | 321 E Magnolia Blvd, Burbank 91502 | 501(c)(3) | 1947-02 | P20 Human Services / YMCA | $7,213,417 / $8,400,052 / $3,568,463 (2023) | **Yes** — 8%, Model A |
| Family Service Agency of Burbank | 95-6118623 | 2721 W Burbank Blvd, Burbank 91505 | 501(c)(3) | 1958-09 | P46 Human Services / Family Counseling | $1,719,745 / $1,594,764 / $2,291,218 (FY2024) | **Yes** — 10%, Model C |
| Burbank Housing Corporation | 95-2627136 | 1819 Grismer Ave, Burbank 91504 | 501(c)(3) | 1998-12 | L80 Housing Support | assets $49.4M (2024) | No |
| Convalescent Aid Society (serves Burbank; HQ Pasadena) | 95-1782304 | 3255 E Foothill Blvd, Pasadena 91107 | 501(c)(3) | 1959-03 | E Health / Convalescent | $2,113,789 / $1,835,354 / $9,588,832 (FY2025) | No |
| Kids' Community Dental Clinic (Kids Community Clinic of Burbank) | 95-4791296 | — | 501(c)(3) | 2001-04 | E (Health) | $959,464 / $1,045,350 / $1,481,477 (2024) | No |
| Burbank Y Service Club Inc | 77-0104228 | Burbank, CA | 501(c)(3) | — | B82 | revenue $79,217 (2024) | No |
| Clubfoot Community Advocacy Resource & Support Inc | 82-0830147 | 635 N Beachwood Dr, Burbank 91506 | 501(c)(3) | 2018-02 | E60 | < $25k, files 990-N | No |
| Burbank B2V | 82-3900862 | 1227 N Beachwood Dr, Burbank 91506 | 501(c)(3) | 2018-06 | T (Fund Raising) | $0, files 990-N | No (warn: too small) |
| Friends of the Burbank Public Library | (seed placeholder) | Burbank | 501(c)(3) | — | B70 | — | No |
| Burbank Chamber of Commerce | 95-0583680 | 200 W Magnolia Blvd, Burbank 91502 | **501(c)(6)** | 1942-03 | S41 | $497,315 / $479,057 / $200,933 (2024) | **N/A — ineligible** |
| Burbank Hospitality Association | 45-4808327 | Burbank | **501(c)(6)** | 2014-05 | S41 | $1,321,697 / $1,386,910 / $1,172,542 (2024) | **N/A — ineligible** |

Sources: ProPublica Nonprofit Explorer org pages (205128863, 954485745, 953309130, 956118623, 952627136, 951782304, 954791296, 454808327, 2044031 examples); CauseIQ (Burbank Community YMCA 95-1664139; Burbank Chamber 95-0583680); GuideStar profiles; Charity Navigator (BTAC 95-3309130); NonProfitFacts (Burbank Chamber — "Contributions are not deductible", Foundation "All organizations except 501(c)(3)"); Burbank Cares directory for membership of the Burbank nonprofit community. Note: `fiscal_sponsorship_offered` / `admin_fee_pct` are modeled postures (most Burbank nonprofits do not publicly advertise fiscal sponsorship programs); the two 501(c)(6) seeds demonstrate the eligibility gate. Implementers may adjust seed flags to current public data.

### 6.2 OutreachTemplate seeds (5)
1. **Initial inquiry** (`initial`): introduces the Project, states mission alignment, requests a call. Placeholders: `{{project.name}}`, `{{organization.name}}`, `{{project.mission}}`, `{{project.category}}`, `{{contact.first_name}}`, `{{lead.name}}`, `{{lead.email}}`.
2. **Follow-up** (`follow_up`): polite nudge after 7 days. Placeholders: `{{project.name}}`, `{{organization.name}}`, `{{contact.first_name}}`, `{{lead.name}}`.
3. **Sponsorship proposal** (`proposal`): the full pitch — project need, goals, objectives, method, evaluation, staffing, budget; how it advances the org's mission; other benefits (Candid guidance). Placeholders: `{{project.name}}`, `{{organization.name}}`, `{{project.description}}`, `{{project.total_budget}}`, `{{project.funding_goal}}`, `{{project.start_date}}`, `{{project.end_date}}`, `{{project.lead_name}}`, `{{organization.mission}}`, `{{lead.name}}`.
4. **Thank-you / next steps** (`thank_you`): after a meeting or a yes; mentions MOU draft.
5. **Decline follow-through** (`decline`): gracious close, keeps the door open.

### 6.3 Service categories (24) — Fiscal Sponsor Directory search taxonomy (https://www.fiscalsponsordirectory.org/): Animals, Arts & Culture, Children Youth & Families, Disaster Relief, Drug Treatment, Economic Development, Education, Environment/Sustainable Growth, Faith Based/Religious, Festivals & Events, Food Insecurity, Health/Nutrition, Homelessness, Housing, International Development, LGBTQ, Mental Health, Open Space/Parks, People of Color/Minorities, Political Advocacy/Social Justice, Social Services, Transportation, Veterans, Women, Youth Development.

### 6.4 Check types → sources
| check_type | Source | Pass condition |
|---|---|---|
| `irs_pub78` | IRS TEOS Pub 78 data | `pub78_status == listed` AND `deductibility == contributions_deductible` |
| `irs_auto_revocation` | IRS TEOS Auto-Revocation List | `on_auto_revocation_list == false` |
| `ca_ag_registry` | CA AG Registry via Candid Charity Check CA | `ag_may_operate_or_solicit_in_ca == "Yes"` AND `ag_registry_status` starts with `Current` or `Exempt` |
| `ca_ftb` | Candid Charity Check CA (`franchise_tax_board`) | `ftb_revocation_status == false` |
| `form990_currency` | IRS 990 series via ProPublica | `last_990_filed_year ≥ year−2` |
| `fiscal_sponsorship_program` | Self-reported (Fiscal Sponsor Directory model) | `fiscal_sponsorship_offered == true` (else warn) |
| `mission_alignment` | Project category × org categories/NTEE | strong/partial → pass; weak → warn |

### 6.5 CA AG registry status vocabulary (Candid table): `Current`, `Current - Awaiting Reporting`, `Current - In Process`, `Current - Probationary Registration`, `Current - Reporting Incomplete`, `Delinquent`, `Delinquent - Late Fees Due`, `Revoked`, `Suspended`, `Dissolved`, `Exempt`, `Exempt - Religious`, `Never Registered`, `Enforcement Action Pending`, etc.; `ag_may_operate_or_solicit_in_ca ∈ {Yes, No, Not Operating/Dissolved, Undetermined}`.

### 6.6 Canonical template placeholders: `project.name`, `project.mission`, `project.description`, `project.category`, `project.total_budget`, `project.funding_goal`, `project.start_date`, `project.end_date`, `project.lead_name`, `project.lead_email`, `organization.name`, `organization.mission`, `organization.category`, `organization.contact_first_name`, `lead.name`, `lead.email`.

### 6.7 Pub 78 deductibility codes (for `evidence` fields): `PC` (public charity), `PF` (private foundation), `POF`, `SO`, `SONFI`, `SOUNK`, `GROUP`, `LODGE`, `UNKWN`, `EO`, `FORGN` (NCCS Pub78 data dictionary, https://urbaninstitute.github.io/nccs/datasets/pub78).

## 7. Response Examples

### 7.1 `discover_candidates(category="Arts & Culture", offers_fiscal_sponsorship_only=True)`
```json
{
  "results": [
    {
      "id": "org_burbank_arts_ed",
      "name": "Burbank Arts & Education Foundation",
      "ein": "20-5128863",
      "city": "Burbank",
      "state": "CA",
      "ntee_category": "Education / Fund Raising & Fund Distribution",
      "service_categories": ["Arts & Culture", "Education", "Children Youth & Families"],
      "fiscal_sponsorship_offered": true,
      "admin_fee_pct": 10
    }
  ]
}
```

### 7.2 `run_eligibility_checks("org_bgc_burbank", project_id="proj_youth_media")` — PASS case (Boys & Girls Club of Burbank)
Evidence objects reproduce the real registry shapes verbatim: Pub 78/EO-BMF fields (EIN, NAME, ICO, STREET, CITY, STATE, ZIP, SUBSECTION, CLASSIFICATION, RULING, DEDUCTIBILITY, FOUNDATION, FILING_REQ_CD, NTEE_CD — BMF data dictionary) and the Candid Charity Check CA response (attorney_general + franchise_tax_board) verbatim.
```json
{
  "organization_id": "org_bgc_burbank",
  "overall_verdict": "eligible",
  "summary": "In good standing with IRS and California. No fiscal sponsorship program; mission alignment partial.",
  "checks": [
    {
      "check_type": "irs_pub78",
      "status": "pass",
      "source": "IRS TEOS — Pub 78 Data",
      "evidence": {
        "ein": "95-4485745",
        "name": "THE BOYS & GIRLS CLUB OF BURBANK AND GREATER EAST VALLEY INC",
        "street": "300 E ANGELENO AVE",
        "city": "BURBANK", "state": "CA", "zip": "91502-1311", "country": "United States",
        "subsection": "501(c)(3)", "classification": "Charitable Organization; Educational Organization",
        "ruling_date": "1994-08", "deductibility": "PC",
        "foundation": "Organization which receives a substantial part of its support from a governmental unit or the general public 170(b)(1)(A)(vi)",
        "filing_req_cd": "990", "ntee_cd": "O23"
      }
    },
    {
      "check_type": "irs_auto_revocation",
      "status": "pass",
      "source": "IRS TEOS — Auto-Revocation List",
      "evidence": { "ein": "95-4485745", "listed": false }
    },
    {
      "check_type": "ca_ag_registry",
      "status": "pass",
      "source": "Candid Charity Check API (CA)",
      "evidence": {
        "ein": "95-4485745", "organization_name": "BOYS & GIRLS CLUB OF BURBANK AND GREATER EAST VALLEY INC",
        "attorney_general": {
          "ag_may_operate_or_solicit_in_ca": "Yes",
          "ag_registry_status": "Current",
          "ag_state_charity_reg_num": "CT0058345",
          "ag_last_renewal_date": "1/15/2026 12:00:00 AM",
          "ag_as_of_date": "1/20/2026 12:00:00 AM"
        }
      }
    },
    {
      "check_type": "ca_ftb",
      "status": "pass",
      "source": "Candid Charity Check API (CA)",
      "evidence": { "franchise_tax_board": { "ftb_revocation_status": false } }
    },
    {
      "check_type": "form990_currency",
      "status": "pass",
      "source": "ProPublica Nonprofit Explorer (IRS Form 990)",
      "evidence": { "ein": "95-4485745", "last_990_filed_year": 2024, "revenue_amt": 7650830, "expense_amt": 6319727, "net_assets": 8942140 }
    },
    {
      "check_type": "fiscal_sponsorship_program",
      "status": "warn",
      "source": "Self-reported (Fiscal Sponsor Directory model)",
      "evidence": { "fiscal_sponsorship_offered": false, "note": "Org is in good standing but does not advertise a fiscal sponsorship program; outreach may be declined." }
    },
    {
      "check_type": "mission_alignment",
      "status": "pass",
      "source": "Project category × org categories",
      "evidence": { "project_category": "Arts & Culture", "org_categories": ["Children Youth & Families", "Youth Development", "Education"], "score": "partial" }
    }
  ],
  "generated_at": "2026-07-20T14:03:00Z"
}
```
(Shape and registry fields from: Candid Charity Check California example response — `{"code":200,"data":{"ein":"33-0841281","organization_name":"PANCREATIC CANCER ACTION NETWORK INC.","attorney_general":{"ag_may_operate_or_solicit_in_ca":"Yes","ag_registry_status":"Current","ag_state_charity_reg_num":"114088", ...},"franchise_tax_board":{"ftb_revocation_status":false, ...}}}` — https://developer.candid.org/reference/state-level-charity-check-california; Pub 78/BMF fields from https://github.com/Nonprofit-Open-Data-Collective/irs-exempt-org-business-master-file.)

### 7.3 `run_eligibility_checks("org_burbank_chamber")` — FAIL case (Burbank Chamber of Commerce, 501(c)(6))
```json
{
  "organization_id": "org_burbank_chamber",
  "overall_verdict": "ineligible",
  "summary": "Not a 501(c)(3); contributions are not deductible; not listed in Pub 78 data. Chambers of commerce are 501(c)(6) business leagues (26 C.F.R. §1.501(c)(6)-1) and cannot serve as fiscal sponsors.",
  "checks": [
    {
      "check_type": "irs_pub78",
      "status": "fail",
      "source": "IRS TEOS — Pub 78 Data",
      "evidence": {
        "ein": "95-0583680",
        "name": "BURBANK CHAMBER OF COMMERCE",
        "city": "BURBANK", "state": "CA", "zip": "91502-1724",
        "subsection": "501(c)(6)", "classification": "Chamber of Commerce",
        "ruling_date": "1942-03", "deductibility": "Contributions are not deductible",
        "foundation": "All organizations except 501(c)(3)",
        "filing_req_cd": "990"
      }
    },
    { "check_type": "irs_auto_revocation", "status": "pass", "source": "IRS TEOS — Auto-Revocation List", "evidence": { "ein": "95-0583680", "listed": false } },
    { "check_type": "ca_ag_registry", "status": "warn", "source": "Candid Charity Check API (CA)", "evidence": { "attorney_general": { "ag_may_operate_or_solicit_in_ca": "Yes", "ag_registry_status": "Current", "ag_state_charity_reg_num": "CT0048532" } } }
  ]
}
```
(501(c)(6)/non-deductible facts for Burbank Chamber of Commerce from NonProfitFacts and CauseIQ; chamber classification per 26 C.F.R. §1.501(c)(6)-1.)

### 7.4 `render_outreach("tpl_initial", "org_burbank_arts_ed", "proj_youth_media")`
```
Subject: Fiscal sponsorship inquiry — Burbank Youth Media Lab x Burbank Arts & Education Foundation

Dear {{organization.contact_first_name}},

My name is {{lead.name}} and I lead {{project.name}}, a {{project.category}} project whose
mission is: {{project.mission}}.

We are seeking a Burbank-based 501(c)(3) fiscal sponsor, and we believe {{organization.name}}
is a natural partner: your mission — {{organization.mission}} — closely aligns with our work,
and sponsorship would let us accept tax-deductible donations and grants to serve Burbank
students this year.

Could we schedule 20 minutes in the coming weeks to explore whether a fiscal sponsorship
relationship would fit both our goals?

Warmly,
{{lead.name}} — {{lead.email}}
```

### 7.5 `create_mou(...)` then `sign_mou(..., "sponsor")` and `sign_mou(..., "project")` → `list_mous()`
```json
{
  "mous": [
    {
      "id": "mou_0001",
      "organization_name": "Burbank Arts & Education Foundation",
      "project_name": "Burbank Youth Media Lab",
      "model": "Model C",
      "status": "signed",
      "effective_date": "2026-08-01",
      "end_date": "2027-07-31",
      "admin_fee_pct": 10,
      "sponsor_signatory": "Jennifer Lorigo",
      "project_signatory": "A. Rivera",
      "signed_at": "2026-07-18T17:22:00Z",
      "days_remaining": 376
    }
  ]
}
```
(`sign_mou` records each party's signature; status becomes `signed` only after both signatures — mirroring Fractured Atlas's "effective only if and when Sponsor's Board approves and returns a countersigned copy" (Fractured Atlas Fiscal Sponsorship Grant Agreement).)