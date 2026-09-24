# GrantDesk — California ASES / Expanded Learning Grant Application (ASSIST-style)

## 1. Direction

**GrantDesk** reproduces the California Department of Education (CDE) **After School Education and Safety (ASES) Universal Grant** application, modeled on the **After School Support and Information System (ASSIST)** online application workflow and the ASES **Request for Applications (RFA)**. It fills the gap of a *grant-application/compliance* environment (composition + deadline + hidden statutory rules) in a catalogue rich in operations simulators (CRM, kitchens, factories) but with no faithful reproduction of a real government grant system (the closest analogues, ClaimCraft/FinePrint/RemitDesk, are about adversarial review, not building a compliant submission under a statutory rule set).

The agent plays an LEA grant writer who must compose the program narrative, build the ASSIST budget, attach letters of support/MOUs, track the 1/3 local-match requirement, and submit a complete packet by the RFA deadline — while discovering hidden rules (Intent-to-Apply gate, facilities-match cap, blue-ink assurances, 85/15 fiscal ratio, FRPM funding priority) that determine whether the application is **disqualified**, **complete**, or **awarded**.

## 2. Overview

The ASES Program is the result of the 2002 voter-approved Proposition 49; it funds local after-school education and enrichment programs at California elementary and middle/junior high schools (EC 8482 et seq.) [CDE ASES Description](https://www.cde.ca.gov/ls/ex/asesdescrp.asp). Applications are submitted through **ASSIST**, the CDE's online grant application and reporting system, which contains the RFA Checklist: **Cover Page → Grant Requests Page → Budget-Core → Download/Print/Sign → Mail/Email**, plus a separately-attached **Program Narrative** and signed **Certified Assurances** [ASSIST Application Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp), [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).

Core resources and their relations:

- **FundingCycle (the RFA)** — fixed statutory parameters (rates, caps, deadlines) the agent reads from the RFA document.
- **Application** — one ASSIST application; the system assigns an **Application Identification Number (AIN)** printed at the top of the forms; it aggregates **Contacts**, **SiteRequests**, a **Budget**, a **MatchPlan**, a **Program Narrative**, and **SupportingDocuments**; each ASSIST item tracks **Unsubmitted → Submitted** status.
- **SiteRequests** — schools added by 14-digit **CDS code**; ASSIST derives school type from grades and computes the award request as *days × proposed daily attendance × $10.18*.
- **Budget** — the ASSIST Budget-Core with state object-series line items (1000–5000) plus an auto-calculated indirect-cost line capped at 5%.
- **MatchPlan** — the statutory local match (≥1/3 of grant; facilities ≤25% of the match) tracked per site with documentation evidence.
- **Program Narrative / SupportingDocuments** — the narrative (12 Quality-Standard sections) and attachments (letters of support, MOUs, signed Certified Assurances in blue ink).
- **ReviewOutcome** — the CDE's post-submission completeness and funding determination.

## 3. Entities

### 3.1 FundingCycle
*The RFA itself — immutable reference data the agent can read (like a spec sheet).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `cycle_id` | string | e.g. `ASES-2026-27`, immutable | RFA identifier. |
| `program_name` | string | `After School Education and Safety (ASES) Universal Grant` | Program name per CDE funding profile. |
| `fy` | string | `2026-27` | Fiscal year funded (award funding begins July 1 of the FY) [Funding Profile 6513](https://www.cde.ca.gov/fg/fo/profile.asp?id=6513). |
| `date_available` | date | `2026-01-14` | RFA release date (ASES Universal FY 26-27 RFA released Jan 14, 2026) [AfterSchool Network](https://www.afterschoolnetwork.org/post/fy-2026-27-ases-universal-rfa-open). |
| `intent_to_apply_due` | date | seeded e.g. `2026-02-06` | Deadline for the Intent to Apply (RFA lists "Intent to Apply — Instructions for submitting an Intent to Apply") [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp). Hidden-gate date; configurable. |
| `application_due` | datetime | `2026-02-24 16:00` | Electronic application due date (FY 26-27: email by Feb 24, 2026, 4:00 P.M.) [AfterSchool Network](https://www.afterschoolnetwork.org/post/fy-2026-27-ases-universal-rfa-open). |
| `forms_disabled_at` | datetime | `application_due + 30 min` (16:30) | ASSIST RFA forms disabled at 4:30 PM on the due date [AfterSchool Network 24-25](https://www.afterschoolnetwork.org/post/ases-universal-rfa-fy-24-25-available). |
| `notification_date` | date | `2026-05-15` | Expected award announcement date [Funding Profile 6326](https://www.cde.ca.gov/fg/fo/profile.asp?id=6326). |
| `total_available` | float | `$540,034,000` (FY 25-26) | Total state funding available [Funding Profile 6326](https://www.cde.ca.gov/fg/fo/profile.asp?id=6326). |
| `daily_rate` | float | `10.18` | Allocation formula: $10.18 per student per day [Funding Profile 6513](https://www.cde.ca.gov/fg/fo/profile.asp?id=6513). |
| `elementary_max` | float | `152612.13` | Maximum grant per elementary site [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `middle_max` | float | `203482.84` | Maximum grant per middle school site [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `min_site_grant` | float | `29484.00` | Minimum base after-school grant per site per school year (EC 8483(4)) [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf). |
| `large_school_threshold_elem` | int | `600` | Elementary schools >600 students qualify for large-school adjustment [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf). |
| `large_school_threshold_mid` | int | `900` | Middle schools >900 students qualify [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf). |
| `large_school_per_pupil` | float | `113.00` | Additional $113 × pupils above threshold for large schools [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf). |
| `match_fraction` | float | `1/3` | Local match must be no less than one-third of grant amount (EC 8483.7(a)(5), 8483.75(a)(4)) [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp). |
| `facilities_share_of_match` | float | `0.25` | Facilities/space may fulfill no more than 25% of the required local contribution [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp). |
| `indirect_cap` | float | `0.05` | Indirect costs capped at CDE-approved rate or 5%, whichever less (EC 8483.9(a)) [ASES FAQ](https://www.fontanaca.gov/DocumentCenter/View/11045/CDE-ASES-Frequently-Asked-Questions?bidId=). |
| `admin_cap` | float | `0.15` | Administrative costs (incl. indirect) ≤15% of grant (EC 8483.9(b)); direct services ≥85% (EC 8483.9(c)) [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf). |
| `frpm_priority_threshold` | float | `0.50` | Funding priority to schools where ≥50% of pupils are FRPM-eligible (EC 8482.5(a)) [ASES FAQ](https://www.fontanaca.gov/DocumentCenter/View/11045/CDE-ASES-Frequently-Asked-Questions?bidId=). |
| `sacs_resource_code` | string | `6010 / 8590` | State accounting resource/revenue codes for ASES [Funding Profile 6513](https://www.cde.ca.gov/fg/fo/profile.asp?id=6513). |

### 3.2 ApplicantAgency
*The LEA (or co-applicant) applying for funds; the fiscal agent must be an LEA, including a direct-funded charter school (EC 8482.3(f)(4)) per the RFA errata [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `agency_id` | string | prefix `lea_`, immutable | Internal ID. |
| `name` | string | required | e.g. `San Benito Valley Unified School District`. |
| `agency_type` | enum | `school_district` \| `county_office` \| `direct_funded_charter` \| `government_agency` \| `nonprofit` | LEA types use a 7-digit County-District code; non-LEAs register via Non-LEA Registration [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp). |
| `cd_code` | string | 7 digits for LEA | County-District code; LEA applicants do not enter an Authorized Agent — Superintendent auto-appears on the Cover Page [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `fein` | string | 9 digits | Federal Employer Identification Number; duplicate FEIN causes registration error [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `calpads_verified` | boolean | hidden | LEAs must have verifiable data in CALPADS to be considered in the Funding Determination process [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp). |
| `approved_indirect_rate` | float | hidden per agency, ≤ 0.05 | The CDE-approved indirect cost rate used in the budget's auto-calc (capped at 5%) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `is_non_lea` | boolean | derived | Drives Authorized-Agent requirement and fiscal-agent rules. |

### 3.3 Application
*The ASSIST application; the AIN is printed at the top of every form and must be used in the submission email subject [AfterSchool Network FY 26-27](https://www.afterschoolnetwork.org/post/fy-2026-27-ases-universal-rfa-open), [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `app_id` | string | AIN format `CC-DDDDD-SSSS-EZ` (e.g. `19-64527-6013304-26`), auto-assigned by ASSIST | Application Identification Number; appears at the top of each page for grouping multiple applications [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp); Grant Identification Number format from real example `33-23939-6723-EZ` [Program Plan Guide example](https://www.romoland.net/uploaded/ASES_Program_Plan_Guide_(24_25)_updated_on_3_25_25_.pdf). |
| `cycle_id` | string | FK | The FundingCycle. |
| `agency_id` | string | FK | The ApplicantAgency. |
| `rfa_label` | string | `RFA: ASES (252)—(Universal)` | ASSIST RFA link label for the FY 25-26 cycle [ASES Universal ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist25instruc.asp). |
| `status` | enum | `draft` → `in_progress` → `assist_submitted` → `packet_submitted` → `under_review` → `complete` \| `disqualified` \| `awarded` | Lifecycle; see State & Rules. |
| `created_at`, `submitted_at` | datetime | auto | Timestamps; `submitted_at` stamped when all ASSIST items are Save-as-Final. |
| `intent_to_apply_submitted` | boolean | false | Whether the Intent to Apply was submitted before its deadline (hidden gate). |
| `training_completed` | boolean | false | All applicants/co-applicants must complete six training videos and an assessment [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp). |
| `current_day` | date | `date_available` | Simulation clock date. |
| `total_calls` | int | 0 | Cumulative tool calls; `call_limit` default 200. |
| `is_active` | boolean | true | False when awarded, disqualified, or call limit reached. |
| `review` | FK | nullable | Set when submitted; links to ReviewOutcome. |

### 3.4 Contact
*ASSIST Cover Page contacts; contact Types: Authorized Agent, Fiscal, Program, Co-Applicant, Superintendent, Other, Sub-contractor. Only ONE person per Type for Authorized Agent, Fiscal, Program. Non-LEAs must include an Authorized Agent; LEA Superintendent auto-appears. **Funding priority is given to applicants with a designated Co-applicant** [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `contact_id` | string | prefix `ctc_`, immutable | Internal ID. |
| `app_id` | string | FK | Parent application. |
| `contact_type` | enum | `authorized_agent` \| `fiscal` \| `program` \| `co_applicant` \| `superintendent` \| `other` \| `sub_contractor` | ASSIST contact Type drop-down [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `name`, `title` | string | required | Full name and title; addresses must not be abbreviated ("Rd.", "St.") [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp). |
| `phone`, `email`, `address` | string | required, current | Contact info. |
| `is_final` | boolean | false | Whether Cover Page was "Save as Final" (stamps Date Submitted) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |

### 3.5 Partner
*Community partners backing the program — providers of letters of support, MOUs, in-kind match, or co-applicant status (the RFA requires the application to document each partner's commitments; EC 8482.3(f)(3)) [Program Plan Guide §9 Collaborative Partnerships](https://www.romoland.net/uploaded/ASES_Program_Plan_Guide_(24_25)_updated_on_3_25_25_.pdf).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `partner_id` | string | prefix `prt_`, immutable | Internal ID. |
| `name` | string | required | e.g. `City of San Benito Parks & Recreation`. |
| `partner_type` | enum | `city_agency` \| `nonprofit` \| `county_office` \| `private` \| `school` | Type of organization. |
| `role` | enum | `co_applicant` \| `subcontractor` \| `in_kind_provider` \| `supporter` | Partnership role. |
| `letter_of_support` | FK | nullable | SupportingDocument; required to document the commitment (match guidance: cash donations require an official letter from the donor) [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp). |
| `mou` | FK | nullable | Optional MOU attachment. |
| `committed_in_kind` | float | ≥0 | Dollar value of services the partner commits (usable in MatchPlan). |

### 3.6 SiteRequest
*Schools added on the Grant Requests Page by 14-digit CDS code; ASSIST determines school type from grades served (only elementary/middle accepted for ASES); funding type is **After School Base only** for the ASES application [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `site_id` | string | prefix `sit_`, immutable | Internal ID. |
| `app_id` | string | FK | Parent application. |
| `cds_code` | string | exactly 14 digits, must exist in school catalog | County-District-School code (2-digit county + 5-digit district + 7-digit school) [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp). |
| `school_name` | string | derived from catalog | Name of the school site. |
| `school_type` | enum | `elementary` \| `middle` | Determined by ASSIST from grades served; non-elementary/middle rejected [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `grades_served` | string | derived | e.g. `TK-5`, `6-8`; 9th grade only fundable as part of a middle/junior high [ASES FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf). |
| `frpm_percent` | float | hidden on catalog, revealed by site info | Free/reduced-price meal %; drives funding priority (≥50%) (EC 8482.5(a)) [ASES FAQ](https://www.fontanaca.gov/DocumentCenter/View/11045/CDE-ASES-Frequently-Asked-Questions?bidId=). |
| `enrollment` | int | hidden | Total enrollment; >600 elementary / >900 middle enables large-school adjustment [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf). |
| `proposed_days` | int | default 180; must be ≥ 1 | Number of days the program will operate each year (After School Base operates every regular school day, including minimum days) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `proposed_daily_attendance` | int | ≥ 1 | Students proposed to be served daily. |
| `requested_amount` | float | computed = days × daily × `daily_rate` | Award Calculator output; over-cap requests trigger ASSIST error [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `large_school_adjustment` | float | computed = max(0, enrollment − threshold) × 113 | Extra funding for large schools (up to cap) [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf). |
| `status` | enum | `draft` \| `final` | `Save All Grant Requests as Final` submits the Award Calculator [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `funding_type` | enum | `after_school_base` (only option for ASES) | Funding types offered for the ASES application [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |

### 3.7 Budget / BudgetLineItem
*ASSIST Budget-Core: input by line item for the total Core request, each with a Description; Indirect Cost auto-calculated on the subtotal of Object Series 1000–5000 (excluding 5100); ASSIST auto-calculates the total and rejects over-cap budgets [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `budget_id` | string | prefix `bdg_`, immutable | Internal ID. |
| `app_id` | string | FK | Parent application. |
| `total_requested` | float | computed = sum of site requests; must equal sum of line items | Core total. |
| `is_final` | boolean | false | "Save as Final" submits the budget. |
| **BudgetLineItem** | | | |
| `line_id` | string | prefix `bli_`, immutable | Internal ID. |
| `object_series` | enum | `1000` \| `2000` \| `3000` \| `4000` \| `5000` \| `5100` \| `7300` | California object series: 1000 Certificated Salaries, 2000 Classified Salaries, 3000 Employee Benefits, 4000 Books & Supplies, 5000 Services & Other Operating Expenditures (5100 excluded from indirect base), 7300 Indirect Cost (auto) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `amount` | float | ≥ 0 | Budgeted amount for the line. |
| `description` | string | required (non-empty) | Description for each budgeted line item [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `indirect_amount` | float | computed | Auto-calculated = (subtotal 1000–5000 excl. 5100) × min(approved rate, 5%) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). |
| `is_auto` | boolean | false | True for the 7300 indirect line. |

### 3.8 MatchPlan / MatchItem
*Tracks the local match (EC 8483.7(a)(5), 8483.75(a)(4)): each ASES program must provide cash or in-kind local funds ≥ 1/3 of the grant; facilities/space ≤ 25% of that; match must be documented per item and applied to each individual site [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `match_plan_id` | string | prefix `mch_`, immutable | Internal ID. |
| `app_id` | string | FK | Parent application. |
| `grant_amount` | float | computed | Sum of site requested amounts. |
| `required_match` | float | computed = grant_amount / 3 | 1/3 of the grant amount. |
| `facilities_max` | float | computed = required_match × 0.25 | Facilities/space may fulfill no more than 25% of the required match. |
| **MatchItem** | | | |
| `item_id` | string | prefix `mit_`, immutable | Internal ID. |
| `site_id` | string | FK (match is site-specific) | The site the item supports; common issue: "grantee has not applied the match requirement to each individual site" [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp). |
| `category` | enum | `cash_donation` \| `in_kind_staff_time` \| `usda_snack_supper` \| `volunteer_time` \| `lcap_funds` \| `elop_funds` \| `facilities_space` \| `donated_materials` | Allowable match categories per CDE guidance [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp), [ELOP FAQ](https://www.cde.ca.gov/ls/ex/elofaq.asp). |
| `amount` | float | ≥ 0 | Dollar value of the contribution. |
| `is_facilities` | boolean | derived (category = facilities_space) | Counts against facilities_max. |
| `source` | string | required | Who provides it (LEA, partner, USDA, etc.). |
| `documentation_status` | enum | `no_evidence` \| `evidence_provided` | Each item needs a spreadsheet/description showing how the value was derived [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp). |
| `evidence` | string | required if evidence_provided | Description of how the amount was derived (e.g., "USDA snack $1.21 × 84 students × 180 days"). |

### 3.9 NarrativeSection
*The Program Narrative is a required component of the ASES application and must document a thoughtful and collaborative planning process [ASES 2025-26 RFA DOCX](https://www.cde.ca.gov/fg/fo/r27/documents/ases26rfa.docx). Section prompts follow the CDE Program Plan Guide / 12 Quality Standards for Expanded Learning in California [Program Plan Guide](https://www.romoland.net/uploaded/ASES_Program_Plan_Guide_(24_25)_updated_on_3_25_25_.pdf).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `section_id` | string | `narr_01` … `narr_12` | Standard number. |
| `standard_number` | int | 1–12 | Quality Standard number. |
| `title` | string | e.g. `Safe and Supportive Environment` | Standard title. |
| `prompt_text` | string | immutable | The RFA/Program Plan Guide prompt(s) for the section (see Reference Data 6.3). |
| `response` | string | optional | Agent's written response. |
| `word_count` | int | computed | Response length; page limits apply (narrative page limits are in the RFA). |
| `status` | enum | `incomplete` \| `draft` \| `final` | Completeness for checklist purposes. |
| `quality_score` | float | hidden 0–100 per section | Internal reviewer score; sections below threshold → "Not Recommended". |

### 3.10 SupportingDocument
*Attachments: letters of support, MOUs, Certified Assurances, signatures, intent to apply, designee/off-site forms.*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `doc_id` | string | prefix `doc_`, immutable | Internal ID. |
| `app_id` | string | FK | Parent application. |
| `doc_type` | enum | `intent_to_apply` \| `certified_assurances` \| `letter_of_support` \| `mou` \| `co_applicant_signature` \| `signatures_approvals` \| `award_calculator` \| `designee_offsite` \| `budget_narrative` \| `checklist` | Forms in the ASSIST packet [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp). |
| `source_partner_id` | string | FK nullable | Partner providing a letter of support/MOU. |
| `signed` | boolean | false | Whether signed. |
| `signature_ink` | enum | `none` \| `blue` \| `black` | Certified Assurances require an original "wet" signature with **blue ink** [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp). |
| `attached` | boolean | false | Whether uploaded into the packet. |
| `required` | boolean | derived | Which docs are mandatory for completeness. |

### 3.11 ChecklistItem
*The ASSIST RFA Checklist — every application item with an Unsubmitted/Submitted Status and Date Submitted stamp [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `item_id` | string | prefix `itm_`, immutable | Internal ID. |
| `app_id` | string | FK | Parent application. |
| `label` | enum | `Cover Page` \| `Grant Requests Page` \| `Budget-Core` \| `Program Narrative` \| `Certified Assurances` \| `Intent to Apply` \| `Letters of Support / MOU` \| `Signatures and Approvals` \| `Checklist` | Required application items include Cover Page, Grant Requests Page, and applicable Budgets; narrative + assurances are packet components [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp). |
| `status` | enum | `unsubmitted` \| `submitted` \| `not_applicable` | Status column on the RFA Checklist. |
| `date_submitted` | datetime | nullable | Date and time stamp shown after Save as Final. |

### 3.12 ReviewOutcome
*CDE post-submission review: completeness screening (disqualification) then Funding Determination.*
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `review_id` | string | prefix `rev_`, immutable | Internal ID. |
| `app_id` | string | FK | Parent application. |
| `stage` | enum | `in_review` \| `completeness` \| `funding_determination` \| `final` | Review pipeline stage. |
| `result` | enum | `pending` \| `disqualified` \| `complete` \| `not_recommended` \| `awarded` | Final outcome. |
| `disqualification_reasons` | list[string] | e.g. `missing_intent_to_apply`, `over_facilities_match`, `budget_over_cap`, `assurances_black_ink`, `missing_authorized_agent`, `late_submission` | Deterministic reasons. |
| `funding_notes` | list[string] | e.g. `site_frpm_below_50`, `co_applicant_priority`, `narrative_below_threshold` | Funding-determination notes. |
| `decided_on` | date | nullable | `notification_date` when final. |

### 3.13 SimulationState
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `current_day` | date | `date_available` | Clock advanced by `advance_time`. |
| `total_calls` | int | 0 | Call budget (limit 200). |
| `is_active` | boolean | true | Episode active flag. |

## 4. Tools

All tools are modeled on ASSIST navigation ("RFA Checklist → Enter Data → Save as Final") plus the RFA submission process.

### 4.1 `view_rfa`
Returns the RFA document contents: program overview, eligibility (LEA fiscal agent; nonprofits with co-applicant; FRPM priority), funding table (rate, caps, match requirement), important dates, and the complete application-requirements checklist. No side effects.
- Parameters: none.
- Errors: none.

### 4.2 `start_application`
Begins the ASSIST application for the agency on the RFA (`RFA: ASES (252)—(Universal)`); ASSIST assigns the **Application Identification Number** printed at the top of the forms. Precondition: agency registered (LEA with valid CDS code, or Non-LEA Registration with unique FEIN). Effect: creates Application (status `draft`), initializes ChecklistItems, sets `current_day = date_available`. Return: `app_id` (AIN), checklist summary.
- Errors: `InvalidCdsCode` (LEA without valid CDS code cannot apply via ASSIST and must use paper forms — treated as failure) [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp).

### 4.3 `submit_intent_to_apply`
Submits the Intent to Apply (documented on the RFA page) [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp). Effect: sets `intent_to_apply_submitted = true`; if called after `intent_to_apply_due`, sets it but flags `late` — the CDE will not consider the application (disqualification at review). Return: confirmation with date.
- Errors: none (deadline violations surface at review).

### 4.4 `update_cover_page`
Edits the Cover Page: answers the Yes/No **Questions** section and adds/edits **Contacts** by Type. Enforces: one person per Type for Authorized Agent, Fiscal, Program; non-LEA must include an Authorized Agent; LEA Superintendent auto-appears. "Save as Final" stamps `date_submitted` and flips the ChecklistItem Cover Page to Submitted. Return: Cover Page summary; error `DuplicateContactType`, `MissingAuthorizedAgent`, `InvalidContactType`.
- Parameters: `questions` (dict of yes/no), `contacts` (list of {contact_type, name, title, phone, email, address}), `save_as_final` (bool, default false).

### 4.5 `add_school_site`
Adds a school on the Grant Requests Page by 14-digit CDS code; ASSIST derives school type from grades (elementary/middle only); selects funding type **Core: After School Base**. Success returns confirmation **"School programs saved"**; unknown code returns the red error **"You have entered an invalid CDS code. Please check the number and try again."** [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).
- Parameters: `cds_code` (14 digits).
- Errors: `InvalidCdsCode`, `SchoolTypeNotEligible` (e.g., high school site).

### 4.6 `request_site_funds`
The **Request Funds** flow: enter days (e.g., 180) and daily students (e.g., 85); **Calculate** shows the Award Calculator amount = days × daily × $10.18; **Calculate and Save** stores it; over-cap requests (elementary > $152,612.13, middle > $203,482.84) trigger an ASSIST error and must be reduced [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). Return: computed request with line breakdown (`requested_amount`, `days`, `daily_attendance`, `rate`, `large_school_adjustment`).
- Errors: `RequestOverCap` (message from instructions: budget must be reduced to the maximum allowable), `InvalidSite`.

### 4.7 `finalize_grant_requests`
**Save All Grant Requests as Final** submits the Award Calculator to the CDE. Flips Grant Requests Page ChecklistItem to Submitted (date-stamped). After finalize, site requests are locked unless updated before the due date (ASSIST allows changes until the due date) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).
- Errors: none (idempotent).

### 4.8 `update_budget`
Inputs Budget-Core line items (1000/2000/3000/4000/5000, with 5100 excluded) with required descriptions; ASSIST auto-calculates the 7300 Indirect Cost line = subtotal(1000–5000 excl. 5100) × min(approved rate, 5%), auto-calculates the total, and rejects totals over the legislative caps (including large-school adjustments) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). `save_as_final=true` submits. Return: budget table incl. computed indirect and total; errors `BudgetOverCap`, `MissingDescription`, `TotalMismatch` (budget total ≠ sum of site requests).
- Parameters: `lines` (list of {object_series, amount, description}), `save_as_final` (bool, default false).

### 4.9 `write_narrative_section`
Writes a Program Narrative section response for a given Quality Standard; enforces the word limit; status → draft/final. The Narrative is a required component documenting a collaborative planning process [ASES RFA DOCX](https://www.cde.ca.gov/fg/fo/r27/documents/ases26rfa.docx). Return: section status, word_count, and (after finalize) the hidden quality score is NOT returned — but a `reviewer_hint` may appear if the section is dangerously thin.
- Parameters: `section_id`, `response`, `final` (bool, default false).
- Errors: `SectionNotFound`, `WordLimitExceeded`.

### 4.10 `add_match_item`
Adds a MatchItem to the MatchPlan (site, category, amount, source, evidence). The environment computes running totals: `required_match` (1/3 of grant), `facilities_used`, `facilities_max`. Evidence text is validated loosely (must describe how the value was derived); cash donations require a linked `letter_of_support` document. Return: updated MatchPlan summary with compliance flags.
- Errors: `NegativeAmount`, `EvidenceRequired` (allowed only when evidence provided), `SiteNotFound`.

### 4.11 `upload_document`
Attaches a SupportingDocument (letter of support, MOU, signed Certified Assurances, etc.). For `certified_assurances`, the signer records ink color; blue ink is required ("Submit an original 'wet' signature with blue ink") [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp). Return: doc status; errors `DocumentTypeRequired`, `PartnerRequired` (letter of support needs a source partner), `WrongInk` (non-blue assurances flagged as deficient at review).

### 4.12 `complete_training`
Completes the six training videos and the assessment required of all applicants and co-applicants [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp). Sets `training_completed`. Without it, `submit_application` fails.

### 4.13 `view_checklist`
The **RFA Checklist**: returns each ChecklistItem with Status (`Unsubmitted`/`Submitted`) and Date Submitted stamp; verifies the Cover Page status updated from Unsubmitted to Submitted [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp). No side effects. This is the primary progress/discovery tool.

### 4.14 `generate_packet`
**Download, Print, and Sign**: selects forms (Cover Page, Co-Applicant Signatures, Signatures and Approvals, Award Calculator, Certified Assurances, Designee and Off-site, Checklist) and produces the packet; must not overwrite pre-populated data; flags any item still Unsubmitted [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp). Return: packet manifest with per-form status and a `packet_ready` flag.

### 4.15 `submit_application`
Final step: emails the packet to the Expanded Learning Division (ExpandedLearning@cde.ca.gov) with agency name, **ASSIST-generated identification number**, and subject **"ASES Universal FY 26-27 Funding Application"** by the due date/time [AfterSchool Network FY 26-27](https://www.afterschoolnetwork.org/post/fy-2026-27-ases-universal-rfa-open). Preconditions: `training_completed`, all required ChecklistItems Submitted, `generate_packet` succeeded, current time ≤ `application_due`. Effect: status → `packet_submitted` → `under_review`; triggers ReviewOutcome pipeline. Errors: `TrainingNotCompleted`, `IncompleteChecklist` (lists missing items), `PacketNotGenerated`, `LateSubmission` (after due → disqualified).
- Parameters: none (uses current application state).

### 4.16 `advance_time`
Advances the simulation clock by days (1–60). Enforces temporal rules: after `intent_to_apply_due`, Intent to Apply submissions are late; after `forms_disabled_at` (4:30 PM on due date), ASSIST edits are disabled (update_* tools refuse); after `application_due`, `submit_application` fails as late. Return: new date and any deadline alerts.
- Errors: `OutOfRange` (days not in 1–60).

### 4.17 `check_application_status`
Returns full application status: AIN, status, current_day, total_calls, checklist statuses, budget summary, match compliance flags, narrative completion, and (once under review) the ReviewOutcome stage/result and disqualification reasons. No side effects. This is the "did I win" inspection tool.

### 4.18 `query_cde`
Ask the Expanded Learning Division (technical assistance) a free-text question. Answers are drawn from the RFA/FAQ corpus (e.g., match requirement, indirect cap, blue ink, priority). Well-formed questions can reveal hidden rules; trivial/off-topic questions cost nothing but return boilerplate. Return: `{response, revealed_rule?}`.

### 4.19 `status`
Alias snapshot of SimulationState + Application (like `check_application_status` but pre-submission focused). No side effects.

## 5. State & Rules

### 5.1 Application lifecycle
```
draft → in_progress → assist_submitted → packet_submitted → under_review → complete | awarded
                                                     └→ disqualified
```
- `assist_submitted`: all ASSIST ChecklistItems (Cover Page, Grant Requests Page, Budget-Core) are Submitted (Save as Final) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).
- `packet_submitted`: `submit_application` email sent on time.
- `under_review` → ReviewOutcome: completeness screening first, then funding determination (result set at `notification_date`).
- Terminal states: `awarded` (win), `disqualified`, `complete` but `not_recommended` (partial). Reaching `disqualified` or `not_recommended` without remediation is a loss; the agent can keep editing until `forms_disabled_at` (ASSIST accepts changes up to the due date) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).

### 5.2 Temporal rules
- **Intent to Apply gate**: Applications whose Intent to Apply was not submitted by `intent_to_apply_due` are **not considered** in the Funding Determination (RFA lists Intent to Apply as a required step) [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp). Hidden until review.
- **Forms disablement**: ASSIST RFA forms are disabled at **4:30 PM** on the due date; after that, no edits [AfterSchool Network 24-25](https://www.afterschoolnetwork.org/post/ases-universal-rfa-fy-24-25-available).
- **Submission cutoff**: FY 26-27 application due **February 24, 2026, 4:00 P.M.** by email; late submissions are disqualified [AfterSchool Network FY 26-27](https://www.afterschoolnetwork.org/post/fy-2026-27-ases-universal-rfa-open).
- **Funding period**: awards begin July 1 of the funded FY; grants are three-year renewable, allocated annually (EC 8482.4, 8483.5) [ASES FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf).

### 5.3 Statutory rules the environment must enforce (mostly hidden; discovered via `query_cde`, errors, and review)
1. **Local match (EC 8483.7(a)(5), 8483.75(a)(4))**: cash or in-kind local funds ≥ 1/3 of grant per program; **facilities/space ≤ 25% of the required match**; match must be **applied per site**, not just in aggregate; every match item needs **documentation/evidence** (common issues #1–#4) [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp).
2. **Allowable match items**: LEA/subcontractor services paid with non-ASES funds; USDA snack/supper reimbursements; volunteer time (Independent Sector rate); teacher/staff time; LCAP funds; **ELOP funds** (EC 46120(a)(1) — ELOP may be used as ASES local match) [ELOP FAQ](https://www.cde.ca.gov/ls/ex/elofaq.asp); facilities; cash donations (need official letter from donor); donated materials [Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp).
3. **Budget caps**: elementary max $152,612.13, middle max $203,482.84 per site; ASSIST rejects over-cap budgets (e.g., 180 days × 84 students × $10.18 = $153,921.60 must be reduced) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).
4. **85/15 fiscal ratio**: ≥85% direct services; admin + indirect ≤15% (EC 8483.9(b)(c)) — the top Federal Program Monitoring finding [Attendly](https://attendly.com/blog/afterschool-programs/compliance-reporting/ases-attendance-reporting-requirements-explained).
5. **Indirect cap**: ≤ CDE-approved rate or 5%, whichever less (EC 8483.9(a)); auto-calculated on 1000–5000 (excl. 5100) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).
6. **Certified Assurances**: required; original **wet signature in blue ink**; one set per applicant and co-applicant; black ink → deficient [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp).
7. **FRPM priority (EC 8482.5(a))**: funding priority to schools with ≥50% FRPM; sites below threshold may not be funded [ASES FAQ](https://www.fontanaca.gov/DocumentCenter/View/11045/CDE-ASES-Frequently-Asked-Questions?bidId=).
8. **Co-applicant priority**: funding priority given to applicants with a designated Co-applicant [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).
9. **CALPADS verification**: LEAs need verifiable prior-FY data in CALPADS to be considered [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp).
10. **Large-school adjustment**: elementary >600 / middle >900 → +$113 × pupils above threshold (up to cap) [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf).
11. **Training**: six training videos + assessment required of all applicants/co-applicants; blocks submission [RFA 25-26 page](https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp).
12. **Narrative completeness**: Program Narrative required; weak sections (missing CQI, no student voice, no partner collaboration) hurt the funding recommendation [ASES RFA DOCX](https://www.cde.ca.gov/fg/fo/r27/documents/ases26rfa.docx), [Program Plan Guide](https://www.romoland.net/uploaded/ASES_Program_Plan_Guide_(24_25)_updated_on_3_25_25_.pdf).

### 5.4 Cross-entity rules
- Budget total must equal the sum of site requested amounts (Core budget covers the total Core request) [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).
- Award Calculator request = days × daily attendance × $10.18; per-site cap enforced at request and budget time [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).
- MatchPlan.grant_amount is derived from SiteRequests; facilities items (category = facilities_space) count against facilities_max; per-site match requirement: each site must have its own ≥1/3 contribution.
- Letters of support must exist for cash-donation match items and for each Collaborative-Partnership narrative claim (program plan §9) [Program Plan Guide](https://www.romoland.net/uploaded/ASES_Program_Plan_Guide_(24_25)_updated_on_3_25_25_.pdf).

### 5.5 Win condition
`check_application_status` after `notification_date` returns `result = awarded`, requiring: (a) complete, on-time submission; (b) intent to apply on time; (c) match compliant (≥1/3 total, facilities ≤25% of match, per-site, documented); (d) budget within caps with ≥85% direct services; (e) assurances signed in blue ink; (f) all selected sites at FRPM ≥50% (or enough FRPM sites funded to constitute the award); (g) narrative sections all above hidden quality thresholds; (h) training completed.

## 6. Reference Data

### 6.1 School site catalog (fictional district, format-correct 14-digit CDS codes)
Fictional LEA: **San Benito Valley Unified School District** (county code 27, district code 64527 → CD code `2764527`; sites get 7-digit school codes).

| cds_code (14) | School | Type | Grades | FRPM % | Enrollment |
|---|---|---|---|---|---|
| 27645276010231 | Mission Valley Elementary | elementary | TK–5 | 78% | 520 |
| 27645276010249 | Adobe Hills Elementary | elementary | TK–5 | 64% | 610 |
| 27645276010256 | Riverbend Elementary | elementary | K–5 | 45% | 480 |
| 27645276010264 | Cottonwood Elementary | elementary | TK–5 | 82% | 700 |
| 27645276010272 | Los Robles Elementary | elementary | K–5 | 55% | 380 |
| 27645276010280 | Sunrise Elementary | elementary | TK–5 | 41% | 640 |
| 27645276010298 | Pinnacle Elementary | elementary | TK–5 | 88% | 460 |
| 27645276010306 | Granite Elementary | elementary | K–5 | 72% | 590 |
| 27645276010314 | Valley Vista Elementary | elementary | TK–5 | 37% | 610 |
| 27645276010322 | San Benito Middle | middle | 6–8 | 76% | 950 |
| 27645276010330 | Crestview Middle | middle | 6–8 | 52% | 880 |
| 27645276010348 | Frontier Middle | middle | 6–8 | 43% | 1010 |
| 27645276010355 | Mesa Verde Middle | middle | 6–8 | 69% | 720 |
| 27645276010363 | Sierra Madre High | high | 9–12 | 60% | 1300 |

(School type, grades, FRPM, and enrollment are derived from the CDE school directory / CALPADS in the real system [ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp). High-school site is present to exercise the "school type not eligible" error.)

### 6.2 Partner catalog
| partner_id | Name | Type | Role | Committed contribution |
|---|---|---|---|---|
| prt_01 | City of San Benito Parks & Recreation | city_agency | co_applicant | In-kind staff time ($18,000/yr) + letter |
| prt_02 | Boys & Girls Club of San Benito County | nonprofit | subcontractor | Program services contract ($25,000) |
| prt_03 | San Benito County Office of Education | county_office | supporter | TA + CQI coaching (in-kind $6,000) |
| prt_04 | Healthy Families Coalition | nonprofit | in_kind_provider | USDA snack program administration |
| prt_05 | Community Food Bank | nonprofit | in_kind_provider | Donated materials ($3,200) |
| prt_06 | San Benito Youth Sports League | private | supporter | Facilities weekends + coaching (in-kind $9,000) |
| prt_07 | Local Rotary Club | nonprofit | supporter | Cash donation ($2,500) + letter |
| prt_08 | Learning Bridges Tutoring | private | subcontractor | Tutoring services ($14,000) |

### 6.3 Program Narrative sections (12 Quality Standards — real prompts condensed)
1. **Safe and Supportive Environment** — safety procedures aligned with the instructional day; off-site travel safety; SEL support.
2. **Active and Engaged Learning** — evidence-based practices; positive youth development; hands-on project-based learning.
3. **Skill Building** — how literacy/enrichment improve academic achievement; needs-based activity planning.
4. **Youth Voice and Leadership** — student feedback, student advisory groups, service learning, grade-appropriate choice.
5. **Healthy Choices and Behaviors** — alignment with school wellness plan; daily physical activity; 3–5 nutritious snack examples meeting California Nutritional Guidelines.
6. **Diversity, Access, and Equity** — cultural celebration; outreach to students with disabilities, English learners, and barrier-affected students.
7. **Quality Staff** — staff meet instructional-aide minimum requirements (EC 8483.4); recruitment/hiring; professional development; subcontractor services; org chart.
8. **Clear Vision, Mission, and Purpose** — needs assessment data; 3–5 program goals; stakeholder engagement.
9. **Collaborative Partnerships** — 3–5 partners with duties/responsibilities; MOUs/in-kind; potential future partners.
10. **Continuous Quality Improvement** — data-driven CQI process with timelines, roles, and how results refine the program.
11. **Program Management** — funding alignment with mission; organizational structure; review process; fiscal accounting, local match, attendance tracking, early-release policy.
12. **Sustainability** — partnerships and funding sources; schedule for revisiting the plan; responsible staff.

([Program Plan Guide, Jan 2025, CDE EXLD](https://www.romoland.net/uploaded/ASES_Program_Plan_Guide_(24_25)_updated_on_3_25_25_.pdf); mirror example [Pico Rivera REACH Program Plan](https://www.pico-rivera.org/wp-content/uploads/2025/04/REACH-Program-Plan.pdf))

### 6.4 Match categories with realistic per-item derivation examples
| Category | Example derivation (evidence text) |
|---|---|
| usda_snack_supper | "USDA snack $1.21 × 84 students × 180 days = $18,295.20; supper $4.73 × 84 × 180 = $71,517.60" |
| facilities_space | "Portable room lease $3.30/hr × 19.5 hrs/wk × 4 wks × 10 months = $10,296.00/site" |
| in_kind_staff_time | "Custodian $21.82/hr × 0.5 hrs/day × 180 days = $2,085.30" |
| volunteer_time | "Volunteer hours × Independent Sector value of volunteer time" |
| cash_donation | "Rotary Club cash donation $2,500 (official letter on file)" |
| lcap_funds | "LCAP funds dedicated to support the ASES program" |
| elop_funds | "ELO-P funds used as local match per EC 46120(a)(1)" |
| donated_materials | "Food bank / materials donation spreadsheet with dates and values" |

([Match Guidance](https://www.cde.ca.gov/ls/ex/matchreqguidance.asp); worked example from [Romoland Program Plan](https://www.romoland.net/uploaded/ASES_Program_Plan_Guide_(24_25)_updated_on_3_25_25_.pdf))

### 6.5 Budget object series (state object codes)
| Object series | Title | Notes |
|---|---|---|
| 1000 | Certificated Salaries | e.g., credentialed site supervisor |
| 2000 | Classified Salaries | e.g., instructional aides, site leads |
| 3000 | Employee Benefits | Fringe benefits on 1000/2000 |
| 4000 | Books & Supplies | Supplies, curriculum materials |
| 5000 | Services & Other Operating Expenditures | Contracted services, travel (5100 excluded from indirect base) |
| 7300 | Indirect Cost | **Auto-calculated** = subtotal(1000–5000 excl. 5100) × min(approved rate, 5%) |

([ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp))

## 7. Response Examples

### 7.1 `view_rfa` (abridged, verbatim-style from CDE sources)
```json
{
  "rfa_id": "ASES-2026-27",
  "program": "After School Education and Safety (ASES) Universal Grant",
  "description": "The ASES Program is the result of the 2002 voter-approved initiative, Proposition 49. These programs are created through partnerships between schools and local community resources to provide literacy, academic enrichment and safe, constructive alternatives for students in kindergarten through ninth grade.",
  "eligibility": {
    "fiscal_agent": "The fiscal agent is an LEA, including a direct-funded charter school, and will administer the grant funds (Education Code Section 8482.3[f][4]).",
    "nonprofit": "Nonprofit organizations are eligible, but with a co-applicant from a local educational agency or public agency that must agree to act as the fiscal agent of the grant.",
    "frpm_priority": "Priority given to schools where a minimum of 50 percent of pupils are eligible for free or reduced-cost meals (EC 8482.5[a])."
  },
  "funding": {
    "allocation_formula": "$10.18 per student, per day.",
    "elementary_max": 152612.13,
    "middle_max": 203482.84,
    "min_site_grant": 29484.00,
    "match_requirement": "Cash or in-kind local funds totaling no less than one-third of the grant amount. Facilities or space usage may fulfill no more than 25 percent of the required local contribution (EC 8483.7[a][5] and 8483.75[a][4]).",
    "sacs_resource_revenue": "6010 / 8590"
  },
  "important_dates": {
    "date_available": "2026-01-14",
    "intent_to_apply_due": "2026-02-06",
    "application_due": "2026-02-24T16:00:00",
    "forms_disabled_at": "2026-02-24T16:30:00",
    "notification_date": "2026-05-15"
  },
  "application_requirements": [
    "Intent to Apply",
    "ASSIST Online Application (Cover Page, Grant Requests Page, Budget-Core)",
    "Program Narrative (required component; document a thoughtful and collaborative planning process)",
    "Certified Assurances (original 'wet' signature with blue ink)",
    "Letters of Support / Memoranda of Understanding documenting partner commitments",
    "Six training videos and an assessment for all applicants and co-applicants"
  ]
}
```

### 7.2 `start_application`
```json
{
  "app_id": "27-64527-6010231-26",
  "rfa_label": "RFA: ASES (252)—(Universal)",
  "status": "draft",
  "current_day": "2026-01-14",
  "checklist": [
    {"item": "Cover Page", "status": "unsubmitted"},
    {"item": "Grant Requests Page", "status": "unsubmitted"},
    {"item": "Budget-Core", "status": "unsubmitted"},
    {"item": "Intent to Apply", "status": "unsubmitted"},
    {"item": "Program Narrative", "status": "unsubmitted"},
    {"item": "Certified Assurances", "status": "unsubmitted"},
    {"item": "Letters of Support / MOU", "status": "unsubmitted"}
  ],
  "note": "Application Identification Number printed at the top of the forms; use it when emailing the packet."
}
```

### 7.3 `add_school_site`
```json
// success
{ "message": "School programs saved", "site": { "cds_code": "27645276010231", "school_name": "Mission Valley Elementary", "school_type": "elementary", "funding_type": "after_school_base", "requested_amount": 0 } }

// failure
{ "error": "InvalidCdsCode", "message": "You have entered an invalid CDS code. Please check the number and try again." }
```
(Verbatim messages from [ASES ASSIST Instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).)

### 7.4 `request_site_funds`
```json
{
  "site_id": "sit_01",
  "school_name": "Mission Valley Elementary",
  "proposed_days": 180,
  "proposed_daily_attendance": 84,
  "rate": 10.18,
  "requested_amount": 153921.60,
  "error": {
    "type": "RequestOverCap",
    "message": "The budget will be set at a maximum per school site: Elementary, $152,612.13, and Middle, $203,482.84. If the applicant requested over the maximum allowed per site (ex. $153,921.60), the budget will need to be reduced to the maximum allowable ($152,612.13)."
  }
}
```
(The example $153,921.60 = 180 × 84 × $10.18 is the literal example used in the [ASSIST instructions](https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp).)

### 7.5 `update_budget` (auto indirect calc)
```json
{
  "budget_id": "bdg_01",
  "lines": [
    {"object_series": 1000, "amount": 45000.00, "description": "Site Supervisor salaries (85% time at site)"},
    {"object_series": 2000, "amount": 82000.00, "description": "Instructional aides and site leads"},
    {"object_series": 3000, "amount": 16000.00, "description": "Employee benefits on salaries"},
    {"object_series": 4000, "amount": 6500.00, "description": "Supplies and curriculum materials"},
    {"object_series": 5000, "amount": 2500.00, "description": "Field trip transportation"}
  ],
  "indirect": {"object_series": 7300, "amount": 7610.00, "basis": "5% of 1000-5000 excluding 5100"},
  "total": 159610.00,
  "is_final": false,
  "note": "ASSIST will not allow the budgeting of amounts that exceed the legislative caps, including large school adjustments."
}
```

### 7.6 MatchPlan summary (`add_match_item` / `view_checklist` detail)
```json
{
  "grant_amount": 152612.13,
  "required_match": 50870.71,
  "facilities_max": 12717.68,
  "match_items": [
    {"site_id": "sit_01", "category": "usda_snack_supper", "amount": 89760.00, "is_facilities": false, "documentation_status": "evidence_provided"},
    {"site_id": "sit_01", "category": "facilities_space", "amount": 10296.00, "is_facilities": true, "documentation_status": "evidence_provided"}
  ],
  "totals": {"match_total": 100056.00, "facilities_used": 10296.00},
  "compliance": {
    "one_third_met": true,
    "facilities_within_cap": true,
    "per_site_met": true,
    "all_documented": true
  }
}
```
(Per the CDE match table: grant $122,850 → match $40,946 → facilities max $10,236 → other $30,710 [ASES/21st FAQ](https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf); values recomputed for the elementary cap.)

### 7.7 `view_checklist`
```json
{
  "app_id": "27-64527-6010231-26",
  "items": [
    {"item": "Cover Page", "status": "submitted", "date_submitted": "2026-01-28T11:02:00"},
    {"item": "Grant Requests Page", "status": "submitted", "date_submitted": "2026-02-02T09:41:00"},
    {"item": "Budget-Core", "status": "unsubmitted"},
    {"item": "Intent to Apply", "status": "unsubmitted"},
    {"item": "Program Narrative", "status": "unsubmitted"},
    {"item": "Certified Assurances", "status": "unsubmitted"},
    {"item": "Letters of Support / MOU", "status": "unsubmitted"}
  ],
  "note": "Verify that the Status for each item has been updated from Unsubmitted to Submitted, with a date and time stamp under Date Submitted."
}
```

### 7.8 `submit_application`
```json
{
  "success": true,
  "email": {
    "to": "ExpandedLearning@cde.ca.gov",
    "subject": "ASES Universal FY 26-27 Funding Application",
    "body": "Agency Name: San Benito Valley Unified School District | ASSIST-generated identification number: 27-64527-6010231-26",
    "attachments": ["Cover Page.pdf", "Grant Requests.pdf", "Award Calculator.pdf", "Budget-Core.pdf", "Signatures and Approvals.pdf", "Certified Assurances.pdf", "Program Narrative.docx", "Letters of Support.pdf"]
  },
  "status": "under_review",
  "note": "Mailed or in-person delivery of applications to the CDE is not permitted; all applications must be submitted electronically."
}
```
(Submission mechanics per [AfterSchool Network FY 26-27](https://www.afterschoolnetwork.org/post/fy-2026-27-ases-universal-rfa-open).)

### 7.9 `check_application_status` after review
```json
{
  "app_id": "27-64527-6010231-26",
  "status": "awarded",
  "review": {
    "stage": "final",
    "result": "awarded",
    "decided_on": "2026-05-15",
    "funding_notes": [
      "Intent to Apply submitted on time",
      "All sites meet 50% FRPM priority (EC 8482.5[a])",
      "Co-applicant designated — priority given",
      "Match compliant: 1/3 met, facilities within 25% cap, per-site, documented",
      "Budget within legislative caps; direct services ≥ 85%",
      "Certified Assurances signed in blue ink"
    ]
  }
}
```

---

### Primary sources
- CDE ASES Description: https://www.cde.ca.gov/ls/ex/asesdescrp.asp
- ASES RFA 2025-26 page (Certified Assurances, blue ink, Intent to Apply, training): https://www.cde.ca.gov/fg/fo/r27/ases25rfa.asp
- ASES Universal RFA 2026-27 page: https://www.cde.ca.gov/fg/fo/r27/ases26univrfa.asp
- ASES RFA DOCX (Program Narrative requirement): https://www.cde.ca.gov/fg/fo/r27/documents/ases26rfa.docx
- ASSIST Application Instructions (workflow): https://www.cde.ca.gov/fg/fo/r27/cclc24assist.asp
- ASES ASSIST Instructions (site/budget/caps, verbatim errors): https://www.cde.ca.gov/fg/fo/r27/assist23instruc.asp and https://www.cde.ca.gov/fg/fo/r27/assist25instruc.asp
- Match Requirements Guidance: https://www.cde.ca.gov/ls/ex/matchreqguidance.asp
- ASES/21st CCLC/ASSETs FAQ (caps, rates, ratios, 85/15, attendance): https://www.bcoe.org/documents/Learning%20Support%20Region%202/ASES-21st-ASSETS_FAQ_s.pdf
- Funding Profile (rates/caps/SACS): https://www.cde.ca.gov/fg/fo/profile.asp?id=6513 and https://www.cde.ca.gov/fg/fo/profile.asp?id=6326
- ELOP FAQ (ELOP funds as ASES match): https://www.cde.ca.gov/ls/ex/elofaq.asp
- AfterSchool Network FY 26-27 RFA announcement (email submission, dates): https://www.afterschoolnetwork.org/post/fy-2026-27-ases-universal-rfa-open
- CDE ASES Program Plan Guide (12 narrative sections): https://www.romoland.net/uploaded/ASES_Program_Plan_Guide_(24_25)_updated_on_3_25_25_.pdf