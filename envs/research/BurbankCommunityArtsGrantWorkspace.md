# Burbank Community Arts Grant Workspace — Research Specification

## 1. Direction

A grant-writing and submission workspace for the **City of Burbank Community Arts Grant Program** — with program-narrative, line-item budget, and evaluation-plan templates, a supporting-document checklist with upload and finalize capabilities, and a confirmation tracker for the **December 12 (5:00 PM PST) deadline** with the **Burbank Cultural Arts Commission**. This fills the gap for a first environment that models a real municipal arts-grant application lifecycle end to end (draft → narrative → budget → documents → finalize → confirmation).

*Note on the deadline:* the published cycles used Oct 17 2025 / Nov 19 2024 / Dec 5 2023 deadlines (burbankca.gov program page, myburbank.com, burbankarts.com). Per the provided scenario, this environment's cycle deadline is **Friday, December 12 at 5:00 PM PST**, with the same "due no later than 5pm PST" rule and the same Burbank Cultural Arts Commission review structure.

## 2. Overview

The City of Burbank Parks and Recreation Department, in collaboration with the **Burbank Cultural Arts Commission**, awards **$1,000–$5,000** grants to individual professional artists and nonprofit arts organizations for visual and performing arts projects completed in Burbank that directly serve Burbank residents, businesses, and visitors. Applications are submitted via an online form (Jotform in the real program; the workspace reproduces the form's structure) with required uploads. Staff screen for eligibility, then a diverse peer-review panel scores proposals on **Artistic Quality and Merit (40 pts), Community Access and Impact (30 pts), Project Viability/Managerial and Fiscal Competence (20 pts), Cultural Equity & Inclusion (10 pts)**, plus an automatic **Burbank Residency Credit (5 pts)**. The workspace models the application as an aggregate of `applicant` + `project` + narrative sections + line-item budget + evaluation plan + supporting documents, with a finalize step that issues a confirmation and a tracker that counts down to the December 12 deadline.

Core resources and relationships:
- **grant_cycle** → contains **applicant**, **project**, **application**
- **application** → owns **narrative_section**s, **budget** (→ **budget_line_item**s), **evaluation_plan**, **supporting_document**s, and produces a **submission** confirmation on finalize
- **review_criterion** and **timeline_milestone** are read-only reference tables used by validation and the tracker.

## 3. Entities

### grant_cycle
Purpose: the single active funding cycle the workspace operates in; carries the deadline and program parameters.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | e.g. `"CAG-2026"` | Cycle identifier |
| `name` | string | `"Community Arts Grant Program"` | Program name |
| `opens_on` | datetime | scenario: early September | "Grant Opportunity Opens" (source: program page Important Dates) |
| `workshop_on` | datetime | scenario | "Application Workshop 4:00pm – 5:00pm via Zoom" |
| `office_hours_on` | datetime | scenario | "Office Hours Workshop/Q&A 11:00am" |
| `deadline` | datetime | **Friday Dec 12, 5:00 PM PST (scenario)** | "Applications Due no later than 5pm PST" (source: program page) |
| `panel_review_start` / `panel_review_end` | date | Nov – Dec | "Panel Review" (source: program page) |
| `notification_date` | date | mid-January | "Grant Recipient Notification" (source: program page) |
| `project_period_start` / `project_period_end` | date | `March 1` / `February 28` | "Project Period" (source: program page) |
| `min_grant` / `max_grant` | number | `1000` / `5000` | "Grants from $1,000 - $5,000" (source: program page) |
| `status` | enum | `open \| panel_review \| notification \| closed` | Lifecycle state |

### applicant
Purpose: the person or organization who "will enter into a contract with the City of Burbank and receive" funding (source: 2024 sample application).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `applicant_type` | enum | `individual_artist \| nonprofit_arts_organization` | Two form tracks (source: sample templates) |
| `legal_name` | string | required | "This is the organization or artist who will enter into a contract with the City of Burbank" |
| `doing_business_as` | string | optional | |
| `email` / `phone` | string | required | Contact info |
| `mailing_address` | string | required | Used for residency credit: "located in Burbank as evidenced by mailing address for office, residence, or studio space" (source: program page) |
| `city` | string | must be in LA County | "Applicants must be based in Los Angeles County" (source: program page) |
| `website` | string | optional | |
| `tax_id` | string | org: EIN; individual: SSN/ITIN | "provide a Social Security Number (SSN) or Individual Taxpayer Identification Number (ITIN) if awarded a grant" (source: 2024 cycle eligibility, fundsforngos) |
| `is_burbank_resident` | bool | computed from mailing_address | Auto-awards the 5-pt residency credit |
| `years_practicing` | int | individual; min 2 | "working as a practicing artist for a minimum of two years" (source: program page) |
| `age` | int | individual; min 21 | "21 years of age or older at the time of application submission" (source: program page) |
| `is_501c3` | bool | org; must be true | "established as a 501c3 non-profit with arts and culture as a primary mission" (source: program page) |
| `years_public_programming` | int | org; min 2 | "at least two years of public programming experience" (source: program page) |
| `prior_city_funding` | string | optional | "Have you received funding from the City of Burbank in the past?" + "If Yes, please include the amount of funding and project. I.E. utility box beautification program, art in public places, community arts grant etc." (source: 2024 sample) |

### project
Purpose: the proposed arts project (who/what/when/where) completed in Burbank.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `title` | string | required | e.g. `"The Sound of Burbank - 85th Anniversary Concert"` (source: 2025 grantee list) |
| `discipline` | enum | `theatre, dance, music, visual_arts, multi_disciplinary, film, literary_arts, other` | "working in the visual arts and performing arts"; "Eligible projects may take many artistic forms including original film…" (sources: program page, FAQs) |
| `start_date` / `end_date` | date | must fall within `project_period` | "project completed between the dates of March 1 … February 28" (source: program page) |
| `venue` | string | from venues reference | e.g. `"The Colony Theatre"` (source: venue list) |
| `venue_address` | string | required | venue must be "open to the public during normal business hours and ADA-compliant" (source: application page) |
| `public_benefit_type` | enum | `interactive_component \| culminating_performance \| exhibition \| event` | "Community Arts Project Grants require a public benefit via an interactive component or culminating performance, exhibition, or event that is open to the general public" (source: 2024 sample) |
| `target_audience` | string | required | |
| `estimated_attendance` | int | optional | |

### application
Purpose: the submission record tying applicant + project to narrative, budget, documents, and confirmation.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `cycle_id` | FK → grant_cycle | | |
| `applicant_id` | FK → applicant | | |
| `project_id` | FK → project | one application per project per cycle | "Only one application per project will be accepted" (source: program page) |
| `status` | enum | `draft \| finalized \| submitted \| withdrawn` | Lifecycle |
| `grant_request_amount` | number | `1000 ≤ x ≤ 5000` | "Grant Request (City of Burbank Community Arts Grant) * Max request $5,000" (source: sample) |
| `created_at` / `updated_at` | datetime | | |
| `finalized_at` / `submitted_at` | datetime | set by finalize | |
| `confirmation_id` | string | e.g. `CAG-2026-000123` | Issued on finalize |

### narrative_section
Purpose: one prompt + answer block in the online form (the "program narrative").
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `application_id` | FK → application | | |
| `section_key` | enum | `project_description, project_narrative, artistic_statement, community_access_impact, project_viability, cultural_equity_inclusion` | Sections map to review criteria (sources: sample template structure + criteria) |
| `prompt` | string | immutable, from real form | Official prompt text (see Response Examples) |
| `content` | text | required before finalize | |
| `word_limit` | int | optional | e.g. 1-2 sentences for project_description |
| `is_required` | bool | true for all except artistic_statement (orgs) | |

### budget
Purpose: the official "City of Burbank Community Arts Grant Project Budget" workbook (source: Budget Template PDF).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `application_id` | FK → application | | |
| `grand_total_income` | number | computed | = earned + contributed subtotals |
| `grand_total_expenses` | number | computed | = personnel + operating subtotals |
| `is_balanced` | bool | computed | "GRAND TOTAL INCOME (A+B) … Equals GRAND TOTAL EXPENSES" |

### budget_line_item
Purpose: one row of the budget workbook.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `budget_id` | FK → budget | | |
| `side` | enum | `income \| expense` | |
| `group` | enum | `earned \| contributed` (income) / `personnel \| operating` (expense) | Sections A/B in template |
| `category` | enum | from Reference Data §4 | Must exist in the official template |
| `amount` | number | ≥ 0 | income: full amount; expense: total of funded_by_city + funded_by_other |
| `funded_by_city` | number | ≥ 0; **0 for ineligible (greyed) categories** | "Do not enter expenses in greyed out fields - they are not eligible for City of Burbank funds" |
| `funded_by_other` | number | ≥ 0 | "Separate expenses funded by the City of Burbank vs Other Sources" |
| `in_kind` | bool | false | "*In-kind: include value of ALL donated goods & services. Must match in-kind expense." |
| `notes` | string | optional | "Include a brief description for any line that will help explain the proposed expenses" |

### evaluation_plan
Purpose: goals, outcomes, and evaluation method scored under Project Viability ("realistic project budget, timeline, goals, and evaluation plan").
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `application_id` | FK → application | | |
| `goals` | text | required | "What end result are we trying to achieve…" (NEA/MAC convention; criterion wording in program page) |
| `outcomes` | text | required | measurable results |
| `metrics` | text | required | "How will you know that you have accomplished your goals?" (standard arts-council evaluation framing, cf. Mississippi Arts Commission) |
| `evaluation_method` | text | required | surveys, counts, documentation |
| `evaluation_timeline` | text | required | when evidence is collected |

### supporting_document
Purpose: required uploads per applicant type (source: program page upload lists).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `application_id` | FK → application | | |
| `document_type` | enum | individual: `proof_of_residency, artist_resume_cv, venue_letter_of_intent, work_sample_1, work_sample_2, support_material_1, support_material_2`; org: `proof_of_nonprofit_501c3, board_of_directors_list, organizational_financial_statement, ca_sos_active_status, venue_letter_of_intent, work_sample_1, work_sample_2, support_material_1, support_material_2` | (source: program page) |
| `file_name` | string | required | |
| `file_url` | string | simulated upload target | real program uses Jotform/Dropbox |
| `notes` | string | optional | |
| `uploaded_at` | datetime | | |
| `is_required` | bool | support_material_* are optional; max 2 | "Support Materials (optional – max 2 articles, reviews, marketing materials, etc)" |

### submission (confirmation)
Purpose: output of finalize; powers the confirmation tracker.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | uuid | |
| `application_id` | FK → application | | |
| `confirmation_id` | string | `CAG-{YYYY}-{6-digit}` | |
| `submitted_at` | datetime | ≤ deadline | |
| `deadline_met` | bool | submitted_at ≤ Dec 12 5:00 PM PST | |
| `method` | string | `"online_form"` | real program: "Complete and submit an application form, including required uploads, via Jotform" |

## 4. Tools

All tools operate on the workspace state; each returns structured JSON.

1. **`create_application(applicant_type, applicant: dict, project: dict, grant_request_amount: number)`**
   - Behavior: validates applicant eligibility, creates `applicant`, `project`, `application` (draft), seeds `narrative_section` rows with official prompts, empty `budget`, empty `evaluation_plan`.
   - Returns: `application` object with `id`, `status: "draft"`, seeded sections.
   - Errors: `INVALID_APPLICANT_TYPE`; `GRANT_REQUEST_OUT_OF_RANGE` (must be $1,000–$5,000); `DUPLICATE_PROJECT` (only one application per project — program page); `CYCLE_NOT_OPEN`; `INELIGIBLE` (list of failed eligibility bullets, e.g., under 21, <2 yrs practicing, not 501(c)(3), outside LA County — program page).

2. **`set_project_details(application_id, **project_fields)`**
   - Behavior: updates title, discipline, dates, venue, public_benefit_type, target_audience.
   - Errors: `NOT_FOUND`; `FINALIZED` (locked); `PROJECT_DATE_OUTSIDE_PERIOD` (must be Mar 1–Feb 28 — program page); `MISSING_PUBLIC_BENEFIT`.

3. **`get_narrative_prompt(section_key)`** → returns the official prompt text verbatim (see Response Examples). No errors besides `INVALID_SECTION`.

4. **`write_narrative(application_id, section_key, content)`**
   - Behavior: sets `content`; enforces word/sentence limits where the form specifies (e.g., project_description "1-2 sentences").
   - Returns: updated `narrative_section`.
   - Errors: `INVALID_SECTION`; `FINALIZED`; `LIMIT_EXCEEDED`.

5. **`get_budget_template()`** → returns the official budget workbook: income groups/categories, expense groups/categories, and column rules (funded_by_city / funded_by_other / notes; in-kind matching; greyed-field warning). Source: Budget Template PDF.

6. **`set_budget_line(application_id, side, group, category, amount, funded_by_city=0, funded_by_other=0, in_kind=false, notes="")`**
   - Behavior: upserts a `budget_line_item`; recomputes subtotals and `is_balanced`.
   - Errors: `INVALID_CATEGORY`; `INELIGIBLE_CITY_FUNDING` (category greyed out — cannot be funded by City of Burbank); `NEGATIVE_AMOUNT`; `FINALIZED`.

7. **`remove_budget_line(application_id, line_item_id)`** → deletes a line and recomputes totals. Errors: `NOT_FOUND`; `FINALIZED`.

8. **`validate_budget(application_id)`**
   - Behavior: returns computed `earned_subtotal`, `contributed_subtotal`, `grand_total_income`, `personnel_subtotal`, `operating_subtotal`, `grand_total_expenses`, and flags: `balanced` (income = expenses), `request_within_range`, `in_kind_matched` ("Must match in-kind expense"), `city_funded_ineligible_categories` (must be empty), plus warnings like `no_other_funding` (applicants encouraged to present matching funds ≥ request — 2024 sample: "Applicants are encouraged to present projects where the City of Burbank is not the sole funder and with matching funds that are equal to, or greater than, their [request]").

9. **`get_evaluation_plan_template()`** → returns the evaluation-plan template (goals, outcomes, metrics, method, timeline) tied to the Project Viability criterion.

10. **`write_evaluation_plan(application_id, goals, outcomes, metrics, evaluation_method, evaluation_timeline)`** → saves the plan; errors `NOT_FOUND`, `FINALIZED`.

11. **`upload_document(application_id, document_type, file_name, notes="")`**
    - Behavior: validates `document_type` against the applicant type's checklist; enforces the max-2 support-materials rule ("Support Materials (optional – max 2…)"); sets `is_required` accordingly.
    - Returns: `supporting_document`.
    - Errors: `INVALID_DOCUMENT_TYPE_FOR_APPLICANT`; `SUPPORT_MATERIAL_LIMIT` (max 2); `FINALIZED`.

12. **`remove_document(application_id, document_id)`** → removes an upload. Errors: `NOT_FOUND`; `FINALIZED`.

13. **`get_document_checklist(application_id)`** → returns the full required-upload checklist for the applicant type with `uploaded`/`missing` status (source: program page upload lists).

14. **`get_completeness_report(application_id)`** → returns per-section status (narrative, budget, evaluation plan, documents), eligibility flags, `ready_to_finalize` bool, and a list of blocking issues (mirrors "Incomplete applications will [be deemed ineligible]" — 2024 sample / guidelines).

15. **`finalize_application(application_id)`**
    - Behavior: runs `get_completeness_report` and `validate_budget`; refuses if not ready or if now > deadline ("Applications are due no later than 5pm PST" — program page; "Deadlines will not be extended"; "After the deadline, applications are not able to be amended" — FAQ-style rule). On success: sets `status=submitted`, locks all content, issues `confirmation_id` (`CAG-YYYY-NNNNNN`), records `submitted_at`, creates `submission`.
    - Returns: full confirmation object (see Response Examples).
    - Errors: `INCOMPLETE_APPLICATION` (with reasons), `BUDGET_UNBALANCED`, `PAST_DEADLINE`.

16. **`get_deadline_status()`** → returns `now`, `deadline` (Dec 12, 5:00 PM PST), `days_remaining`, `hours_remaining`, `cycle_status`. Powers the confirmation tracker.

17. **`get_confirmation(application_id)`** → returns the `submission` record: confirmation_id, submitted_at, deadline_met, and the tracker milestone statuses (application created, narrative complete, budget balanced, documents uploaded, finalized & confirmed). Errors: `NOT_SUBMITTED`.

18. **`withdraw_application(application_id)`** → allowed only while the cycle is open and before deadline; sets `status=withdrawn`, voids the confirmation. Errors: `PAST_DEADLINE`.

## 5. State & Rules

**Cycle lifecycle (source: program page Important Dates):**
`open (Sept) → workshop → office hours → deadline (Dec 12, 5:00 PM PST) → panel_review (Nov–Dec) → notification (week of mid-Jan) → project_period (Mar 1 – Feb 28) → closed`.

**Application lifecycle:** `draft → (finalize) → submitted → (later) awarded | not_awarded`, or `draft → withdrawn`. After `finalize`, all content is immutable — "After the deadline, applications are not able to be amended" (program FAQ/guidelines; also "no exceptions for late submittals" pattern from City Clerk processes).

**Deadline rule:** `finalize_application` and `withdraw_application` are blocked after Friday Dec 12, 5:00 PM PST. The tracker shows countdown; after the deadline it reports `cycle_status: "closed"`.

**Eligibility rules (source: program page; must all pass to create/finalize):**
- Applicant based in Los Angeles County.
- Project completed in the City of Burbank, directly serving Burbank residents, businesses, and visitors.
- Individual artist: 21+ at submission; ≥2 years as a practicing artist; SSN/ITIN if awarded.
- Organization: 501(c)(3) with arts and culture as primary mission; ≥2 years public programming.
- Project must provide public benefit via an interactive component or culminating performance/exhibition/event open to the general public.
- One application per project.
- City of Burbank elected/appointed officials, employees, and immediate family are not eligible.

**Budget rules (source: Budget Template PDF):**
- Income only project-specific; do not enter the organization's annual budget figures.
- Expense/in-kind income must match in-kind expense ("Must match in-kind expense").
- Greyed-out categories are not eligible for City of Burbank funds.
- Grand total income must equal grand total expenses.
- Grant request ≥ $1,000 and ≤ $5,000.
- Applicants encouraged to show matching funds ≥ the request (2024 sample).

**Review scoring (source: program page):**
- Artistic Quality and Merit — 40 pts
- Community Access and Impact — 30 pts
- Project Viability/Managerial and Fiscal Competence — 20 pts
- Cultural Equity & Inclusion — 10 pts
- Burbank Residency Credit — 5 pts (automatic if mailing address for office/residence/studio is in Burbank).
- "Award levels are determined by scores, the amount of available funds, request amounts, and the number of qualified applicants."

**Document rules (source: program page):**
- Individual: Proof of Residency (only if claiming Burbank credit), Artist Resume/CV, Venue Letter of Intent, Two work samples, Support Materials (optional, max 2).
- Organization: IRS 501(c)(3) letter, Board of Directors List (officers, professional affiliation, years on board), most recent fiscal-year financial statement, CA Secretary of State active-nonprofit screenshot, Venue Letter of Intent, Two work samples, Support Materials (optional, max 2).

## 6. Reference Data

### 6.1 Review criteria (source: burbankca.gov program page)
| key | name | points |
|---|---|---|
| `artistic_quality_and_merit` | Artistic Quality and Merit | 40 |
| `community_access_and_impact` | Community Access and Impact | 30 |
| `project_viability` | Project Viability/Managerial and Fiscal Competence | 20 |
| `cultural_equity_inclusion` | Cultural Equity & Inclusion | 10 |
| `burbank_residency_credit` | Burbank Residency Credit (automatic) | 5 |

### 6.2 Budget income categories (source: Budget Template PDF)
Earned: Ticket Sales; Merchandise/Concession Sales; Parking; Dues/Subscriptions; Contracted Services/Fees; Rental Income; Advertising Income; Sponsorship Income; Other.
Contributed: City of Burbank Grant Request (max $5,000); Individual/Board Contributions; Corporate Contributions; Foundation Contributions; Government – Other; Special Events/Fundraisers; Other; In-kind*.

### 6.3 Budget expense categories (source: Budget Template PDF)
Personnel — Salaries & Fringe Benefits: Artists/Performers – Salaries; Technical Staff – Salaries; Fundraising Staff – Salaries; General/Administrative Staff – Salaries; Fringe Benefits.
Operating Expenses: Accounting; Advertising, Marketing & PR; Artist/Performer Fees (Non-Salaried); Catering/Hospitality; Cost of Sales; Equipment Rental; Fundraising; Honoraria; Insurance; Internet/Website; Lodging/Meals; Permits; Postage/Shipping; Printing; Production/Exhibition Costs; Space Rental Fees; Supplies; Telephone; Travel; Utilities; Other; In-kind*.
(Greyed/ineligible-for-City-funds set is implementation-seeded per template; e.g., Fundraising, Catering/Hospitality, Cost of Sales, Lodging/Meals are commonly in the greyed group in the source workbook.)

### 6.4 Burbank venues used by grantees (source: application page)
Boys & Girls Club of Burbank and the Greater East Valley; The Colony Theatre; First Christian Church; First Presbyterian Church; LA Connection Comedy Theatre; Lincoln Beer Company; Salit Conservatory of Music; Stough Canyon Park; Stu Space; The Victory Theatre Center.

### 6.5 Disciplines (source: 2026 recipient list + FAQ)
Theatre; Dance; Music; Visual Arts; Multi-Disciplinary; Film; Literary Arts; other.

### 6.6 Timeline milestones (source: program page table; dates shifted to the Dec 12 scenario)
| milestone_key | label |
|---|---|
| `opens` | Grant Opportunity Opens |
| `workshop` | Application Workshop 4:00pm – 5:00pm (Zoom) |
| `office_hours` | Office Hours Workshop/Q&A 11:00am |
| `deadline` | Applications Due no later than 5pm PST — **Friday, December 12** |
| `panel_review` | Panel Review |
| `notification` | Grant Recipient Notification |
| `project_period` | Project Period (Mar 1 – Feb 28) |

### 6.7 Document checklist (source: program page)
Individual: `proof_of_residency` (only if claiming credit), `artist_resume_cv`, `venue_letter_of_intent`, `work_sample_1`, `work_sample_2`, `support_material_1/2` (optional, max 2).
Organization: `proof_of_nonprofit_501c3`, `board_of_directors_list`, `organizational_financial_statement`, `ca_sos_active_status`, `venue_letter_of_intent`, `work_sample_1`, `work_sample_2`, `support_material_1/2` (optional, max 2).

### 6.8 Sample prior recipients (source: 2026 awards news release) — for realistic seed projects
The Colony Theatre Company "Scripts & Sips"; Heidi Duckler Dance "¡ORDENA!"; Burbank Philharmonic Orchestra "Spring Concerto Concert"; Salit Foundation "Encore Concert Series"; Conundrum Theatre "New Works Festival"; Pacific Ballet Dance Theatre "Carmen"; Yozmit Kwon "Burbank Diamond Walk"; Brett Long "The Animation Station: 26 lowercase letters"; Helix Collective "The Music of PBS"; Rose Doylemason "ACBC Concert Series"; Dante Michael Luna "The Studio Lot Cantata"; Burbank Community Band "The Golden America Concert"; Lane Michael Stanley "Quentin Blue"; The Actors' Gang "Shakespeare in Burbank for Families"; Kaelyn Ong "child's play"; Melonie Grasty/En Compas Flamenco "World Flamenco"; Bairton W. Brown "Afrofuturist Art Fair"; C3LA "Movie. Music. Magic."

## 7. Response Examples

### 7.1 Narrative prompt (verbatim from 2024 sample application) — `get_narrative_prompt("project_description")`
```json
{
  "section_key": "project_description",
  "prompt": "1-2 sentences. This description will be used to describe the project in any public listings. Complete this sentence: Funding from the City of Burbank will support….",
  "is_required": true,
  "word_limit": "1-2 sentences"
}
```
Other verbatim prompts to seed:
- `project_narrative`: "This section consists of questions that highlight the details of your proposed project (who, what, when, where…)" + "IMPORTANT: Community Arts Project Grants require a public benefit via an interactive component or culminating performance, exhibition, or event that is open to the general public."
- `artistic_statement` (individual only): "This section consists of questions for individual artist applicants only." + artistic statement referenced in the Artistic Quality criterion ("artistic statement (individual artists)").
- `community_access_impact`: "Project includes a high level of community engagement and outreach that will make a positive impact for Burbank residents, businesses, and visitors." (criterion text)
- `project_viability`: "The applicant submits a thorough application with realistic project budget, timeline, goals, and evaluation plan."
- `cultural_equity_inclusion`: "Applicants and projects demonstrate values, policies, and practices that all people are represented and included."

### 7.2 Budget validation (modeled on the official sample workbook) — `validate_budget`
```json
{
  "application_id": "app_01",
  "earned_subtotal": 0,
  "contributed_subtotal": 2500,
  "grand_total_income": 2500,
  "personnel_subtotal": 0,
  "operating_subtotal": 2500,
  "grand_total_expenses": 2500,
  "flags": {
    "balanced": true,
    "request_within_range": true,
    "in_kind_matched": true,
    "city_funded_ineligible_categories": [],
    "warnings": ["Applicants are encouraged to present matching funds equal to or greater than the request."]
  },
  "lines": [
    {"side": "income", "group": "contributed", "category": "City of Burbank Grant Request", "amount": 2500, "notes": "Maximum request $5,000"},
    {"side": "expense", "group": "operating", "category": "Artist/Performer Fees (Non-Salaried)", "funded_by_city": 500, "funded_by_other": 0, "total": 500, "notes": "Artist fee to Allison Artist"},
    {"side": "expense", "group": "operating", "category": "Equipment Rental", "funded_by_city": 350, "funded_by_other": 0, "total": 350, "notes": "display rental"},
    {"side": "expense", "group": "operating", "category": "Internet/Website", "funded_by_city": 100, "funded_by_other": 0, "total": 100, "notes": "website updates 2 hrs x $50"},
    {"side": "expense", "group": "operating", "category": "Production/Exhibition Costs", "funded_by_city": 300, "funded_by_other": 0, "total": 300, "notes": "Gallery attendant 15 hrs x $20"},
    {"side": "expense", "group": "operating", "category": "Space Rental Fees", "funded_by_city": 1000, "funded_by_other": 0, "total": 1000, "notes": "weekly rate $1000 x 1 week"},
    {"side": "expense", "group": "operating", "category": "Supplies", "funded_by_city": 250, "funded_by_other": 0, "total": 250, "notes": ""}
  ]
}
```
(Line items and notes mirror the official "City of Burbank Community Arts Grant Project Budget" sample: e.g., "Artist fee to Allison Artist", "display rental", "website updates 2 hrs x $50", "Gallery attendant 15 hrs x $20", "weekly rate $1000 x 1 week".)

### 7.3 Completeness report — `get_completeness_report`
```json
{
  "application_id": "app_01",
  "status": "draft",
  "sections": {
    "project_description": {"complete": true, "content_preview": "Funding from the City of Burbank will support a free community jazz concert series at Stough Canyon Park…"},
    "project_narrative": {"complete": false},
    "artistic_statement": {"complete": true},
    "community_access_impact": {"complete": false},
    "project_viability": {"complete": false},
    "cultural_equity_inclusion": {"complete": false}
  },
  "budget": {"balanced": true, "request_amount": 2500},
  "evaluation_plan": {"complete": false},
  "documents": {
    "uploaded": ["artist_resume_cv", "venue_letter_of_intent", "work_sample_1", "work_sample_2"],
    "missing": ["proof_of_residency"]
  },
  "eligibility": {
    "la_county_based": true, "burbank_project": true, "public_benefit": true,
    "individual_21_and_2_years": true, "single_application_per_project": true
  },
  "ready_to_finalize": false,
  "blocking_issues": [
    "Narrative sections incomplete: project_narrative, community_access_impact, project_viability, cultural_equity_inclusion",
    "Evaluation plan missing",
    "Missing required document: proof_of_residency"
  ]
}
```

### 7.4 Finalize confirmation — `finalize_application`
```json
{
  "application_id": "app_01",
  "status": "submitted",
  "confirmation_id": "CAG-2026-000123",
  "submitted_at": "2026-12-11T15:42:00-08:00",
  "deadline": "2026-12-12T17:00:00-08:00",
  "deadline_met": true,
  "method": "online_form",
  "tracker": {
    "application_created": {"confirmed_at": "2026-11-02T09:10:00-08:00"},
    "narrative_complete": {"confirmed_at": "2026-12-05T14:20:00-08:00"},
    "budget_balanced": {"confirmed_at": "2026-12-09T10:05:00-08:00"},
    "documents_uploaded": {"confirmed_at": "2026-12-10T16:30:00-08:00"},
    "finalized_submitted": {"confirmed_at": "2026-12-11T15:42:00-08:00"}
  }
}
```

### 7.5 Deadline tracker — `get_deadline_status`
```json
{
  "cycle_id": "CAG-2026",
  "cycle_status": "open",
  "now": "2026-12-10T09:00:00-08:00",
  "deadline": "2026-12-12T17:00:00-08:00",
  "days_remaining": 2,
  "hours_remaining": 56,
  "next_milestones": [
    {"milestone": "Application Workshop 4:00pm – 5:00pm (Zoom)", "date": "2026-11-18"},
    {"milestone": "Office Hours Workshop/Q&A 11:00am", "date": "2026-12-02"},
    {"milestone": "Applications Due no later than 5pm PST", "date": "2026-12-12"}
  ],
  "commission_note": "Reviewed by the Burbank Cultural Arts Commission and Parks and Recreation staff; panel review follows the deadline."
}
```

### 7.6 Error example — past-deadline finalize
```json
{
  "error": "PAST_DEADLINE",
  "message": "Applications are due no later than 5pm PST. The December 12 deadline has passed; no late submittals are accepted."
}
```