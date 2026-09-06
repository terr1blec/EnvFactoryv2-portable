# CPA Evolution Discipline Research (BAR / ISC / TCP)

## 1. Direction
A read-only research environment that reproduces the **official AICPA/NASBA public data surface for the three CPA Evolution discipline sections** — Business Analysis and Reporting (BAR), Information Systems and Controls (ISC), and Tax Compliance and Planning (TCP) — so a candidate (Fernando) can (a) study each discipline's blueprint content, (b) compare the disciplines against the **October testing window** (discipline testing Oct 1–31 → target score release Dec 15) and the year-round Core schedule, and (c) match blueprint content to his **audit-analytics and ESG-reporting** interests. This fills the certification/professional-credential research gap: no existing environments exist, and the disciplines are exactly the "choose your specialty" decision point created by CPA Evolution.

## 2. Overview
The environment models the Uniform CPA Examination's **core-plus-discipline model** (AICPA, "The new CPA exam, two years in," 2026): every candidate passes three 4-hour Core sections (AUD, FAR, REG) plus **one** 4-hour Discipline section chosen from BAR, ISC, or TCP. The environment's resources mirror what AICPA/NASBA actually publish: **Sections** (6), **ContentAreas → ContentGroups → TaskStatements** (the CPA Exam Blueprints effective January 1, 2026), **TestingWindows** and **ScoreReleaseRows** (the AICPA score-release schedule), **PassRates**, and the **Policy on New Pronouncements** and **candidate rules** (NASBA Score Information). Tools are read-only queries that reproduce the candidate-facing information services (blueprint downloads, score-release pages, transition FAQs) — there is no official machine REST API for this data, so the "API surface" is the official published data, and every field below is traceable to an AICPA/NASBA document. Discipline sections are administered **in the first month of each quarter** (Jan 1–31, Apr 1–30, Jul 1–31, Oct 1–31), while Core sections are under **continuous testing** year-round (AICPA "Find out when you'll get your CPA Exam score," 2026).

## 3. Entities

### 3.1 `Section`
Purpose: the six exam sections and their official structure/format, scoring, skills, pass rates, and careers.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `code` | enum | AUD, FAR, REG, BAR, ISC, TCP | — | AICPA section codes |
| `name` | string | — | — | Full section name (e.g., "Business Analysis and Reporting") |
| `kind` | enum | core, discipline | — | Core (all candidates) vs Discipline (choose one) (AICPA "two years in") |
| `focus` | string | — | — | One-line official focus description (AICPA "two years in" at-a-glance table) |
| `related_core` | enum \| null | AUD, FAR, REG | null | Discipline it extends: BAR→FAR, ISC→AUD, TCP→REG (AICPA "two years in"; UWorld discipline pages) |
| `duration_minutes` | int | 240 | 240 | Each section is 4 hours; total exam is 16 hours (AICPA "two years in") |
| `mcq_count` | int | per table below | — | Official item counts (AICPA "Learn what to study") |
| `tbs_count` | int | per table below | — | Official item counts (AICPA "Learn what to study") |
| `mcq_weight` | int | 50 or 60 | — | MCQ score weight; 50 for all except ISC=60 (NASBA Score Information) |
| `tbs_weight` | int | 50 or 40 | — | TBS score weight; 50 for all except ISC=40 (NASBA Score Information) |
| `testlets` | list[{sequence, item_type, item_count}] | 5 testlets | — | Testlet 1-2 MCQ, 3-5 TBS (AICPA "Learn what to study" table) |
| `skill_levels` | list[{skill, weight_min, weight_max}] | R&U, Application, Analysis | — | No Evaluation in disciplines (AICPA Blueprints 2026 skill tables) |
| `careers` | list[str] | — | — | Real career roles per discipline (UWorld discipline pages) |
| `pass_rates` | list[{year, rate, note}] | 2024, 2025, 2026* (disciplines); 2025 (cores) | — | AICPA pass-rate data as mirrored by UWorld/AICPA |

Official structure (AICPA "Learn what to study for the CPA Exam," testlet table; NASBA for weights):

| Section | Kind | MCQ | TBS | Testlet 1 | Testlet 2 | Testlet 3 | Testlet 4 | Testlet 5 | MCQ% / TBS% |
|---|---|---|---|---|---|---|---|---|---|
| AUD | core | 78 | 7 | 39 MCQ | 39 MCQ | 2 TBS | 3 TBS | 2 TBS | 50/50 |
| FAR | core | 50 | 7 | 25 MCQ | 25 MCQ | 2 TBS | 3 TBS | 2 TBS | 50/50 |
| REG | core | 72 | 8 | 36 MCQ | 36 MCQ | 2 TBS | 3 TBS | 3 TBS | 50/50 |
| BAR | discipline | 50 | 7 | 25 MCQ | 25 MCQ | 2 TBS | 3 TBS | 2 TBS | 50/50 |
| ISC | discipline | 82 | 6 | 41 MCQ | 41 MCQ | 1 TBS | 3 TBS | 2 TBS | **60/40** |
| TCP | discipline | 68 | 7 | 34 MCQ | 34 MCQ | 2 TBS | 3 TBS | 2 TBS | 50/50 |

### 3.2 `ContentArea`
Purpose: the top-level blueprint content division ("Area") for a discipline, with its official score-weight range and groups (AICPA Blueprints 2026, mirrored by UWorld "CPA Exam Blueprints 2026–2027").
| Field | Type | Constraints | Description |
|---|---|---|---|
| `section_code` | enum | BAR, ISC, TCP | Discipline owning the area |
| `area_code` | enum | I, II, III, IV | Blueprint area number |
| `name` | string | — | Official area name |
| `weight_min` / `weight_max` | int | — | Official percentage range (e.g., BAR Area I 40–50%) |
| `groups` | list[ContentGroup] | — | Blueprint groups under the area |

### 3.3 `ContentGroup`
Purpose: blueprint "Group" under an Area, with its topics and sample task statements.
| Field | Type | Constraints | Description |
|---|---|---|---|
| `section_code`, `area_code` | enum | valid for discipline | — |
| `name` | string | — | Official group name (AICPA Blueprints 2026) |
| `topics` | list[str] | may be empty | Blueprint topics where published |
| `task_statements` | list[TaskStatement] | — | Sample task statements for the group |

### 3.4 `TaskStatement`
Purpose: "sample task statements that represent what you may be asked to do when testing" (AICPA "Learn what to study").
| Field | Type | Constraints | Description |
|---|---|---|---|
| `id` | string | e.g., `BAR-I-A1-1` | Stable key |
| `section_code`, `area_code`, `group` | enum/string | — | Location in blueprint |
| `skill` | enum | R&U, Application, Analysis | Skill level at which the task is tested (disciplines test only these three; Evaluation is assessed in AUD only — UWorld Blueprints skill tables) |
| `topic` | string | — | Blueprint topic the task supports |
| `text` | string | verbatim | The sample task statement |

### 3.5 `TestingWindow`
Purpose: official administration window per section type (AICPA score-release article).
| Field | Type | Constraints | Description |
|---|---|---|---|
| `year` | int | 2024–2027 | — |
| `section_type` | enum | core, discipline | — |
| `window_label` | string | e.g., "October 1–31, 2026" | Official label |
| `start_date` / `end_date` | date | end null for core | Core = continuous (year-round); discipline = first month of each quarter |
| `target_score_release_date` | date | — | Official target date (AICPA) |
| `note` | string | — | e.g., "Scores released about six weeks after the discipline window closes" (AICPA "two years in") |

### 3.6 `ScoreReleaseRow` (Core sections)
Purpose: the Core rolling score-release table — "If the AICPA receives your exam data file by X, your target score release date is Y" (AICPA score-release article).
| Field | Type | Description |
|---|---|---|
| `year` | int | Schedule year |
| `data_file_received_by` | date | Cutoff for receipt of exam data file from Prometric |
| `target_score_release_date` | date | Target release date |

### 3.7 `PassRate`
Purpose: published pass rates per section/year (AICPA "Learn more about CPA Exam scoring and pass rates"; rates as quoted by UWorld pass-rate tables).
| Field | Type | Description |
|---|---|---|
| `section_code` | enum | AUD, FAR, REG, BAR, ISC, TCP |
| `year` | int | 2024, 2025, 2026 (through Q2) |
| `rate` | decimal | e.g., 43.64 |
| `note` | string | e.g., "Through Q2 2026" |

### 3.8 `InterestMatch` (computed, not stored)
Purpose: result of matching a candidate interest phrase against blueprint text (see matching rules in §5.6).
| Field | Type | Description |
|---|---|---|
| `interest` | string | Input phrase, e.g., "audit analytics" |
| `discipline_code` | enum | BAR, ISC, TCP |
| `match_score` | int (0–100) | Normalized overlap score |
| `matched_items` | list[{type, area_code, group, text, terms_matched}] | Supporting blueprint items (areas/groups/tasks) |
| `related_note` | string | e.g., "No direct match for 'ESG' in blueprint text; related content surfaced via documented synonym map" |

## 4. Tools
All tools are read-only queries over the official data surface (AICPA/NASBA published documents). 12 tools, all within the 30-tool cap.

1. **`list_sections()`** — *discovery*. Returns all six `Section` summaries (code, name, kind, related_core, item counts). No parameters.
2. **`get_section(code)`** — *discovery of a valid identifier*. Returns the full `Section` profile: focus, related_core, testlets, item counts, score weights, skill_levels, careers, pass_rates.
3. **`get_content_areas(code)`** — *advances core state (content study)*. Returns `ContentArea[]` with groups for a discipline.
4. **`get_task_statements(code, area=None, group=None, skill=None, keyword=None)`** — *discovery of content*. Filters blueprint sample task statements by location, skill, or keyword.
5. **`search_blueprint(query, code=None, area=None)`** — *discovery of content*. Full-text search over area/group/topic/task text; returns ranked hits with matched terms.
6. **`compare_sections(codes, include_score_release=False)`** — *advances core state (decision support)*. Side-by-side comparison of 2–3 disciplines: structure, weights, skills, content areas, pass rates, and (optionally) their testing windows vs the same calendar year.
7. **`get_testing_windows(year=2026, section_type="discipline")`** — *decision support*. For `discipline`: the four quarterly windows (Jan 1–31, Apr 1–30, Jul 1–31, Oct 1–31) with target score-release dates — this surfaces the **October window (Oct 1–31 → Dec 15)**. For `core`: continuous-testing notice plus rolling release rows.
8. **`get_score_release_schedule(year, section_type)`** — *verify an effect*. Returns the official cutoff→target-release table (`ScoreReleaseRow[]` for core; `TestingWindow[]` for discipline).
9. **`match_interests(interests, codes=["BAR","ISC","TCP"])`** — *advances core state (interest fit)*. For each interest phrase and each discipline, returns `InterestMatch` with matched blueprint items and a related_note. Matching = token overlap + documented synonym map (§5.6, §6.6); phrases with no blueprint match are reported honestly with related content only.
10. **`get_policy_new_pronouncements()`** — *verification*. Returns the six CPA Exam Policy on New Pronouncements timing rules (AICPA "Learn what to study").
11. **`get_candidate_rules()`** — *verification*. Returns candidate-facing rules: 75 to pass, 0–99 scale, not curved, 30-month credit clock, one-discipline credit, score-release mechanics, CPR, pre-test questions.
12. **`get_pass_rates(code=None, year=None)`** — *verification*. Returns the pass-rate table (optionally filtered by section/year).

**Representative source operations excluded as redundant/peripheral:** Prometric appointment scheduling/seat availability (separate vendor system — NASBA Transition FAQ Q19); jurisdiction application/NTS (Notice to Schedule) lifecycles (state-board specific); score review ($240) and appeal ($550 + $100/item) submission workflows (jurisdiction-specific, only after a fail — NASBA Score Information); the Elijah Watt Sells award (AICPA "two years in"); the AICPA sample-test software (no machine-readable public API).

**Errors:** `INVALID_SECTION` (code not in {AUD,FAR,REG,BAR,ISC,TCP}), `INVALID_AREA` (area code not valid for that discipline, e.g., `IV` on ISC), `INVALID_SKILL` (not R&U/Application/Analysis for disciplines), `UNSUPPORTED_YEAR` (year outside 2024–2027), `NO_MATCH` (empty search/interest match).

## 5. State & Rules

### 5.1 Section registry
Exactly six sections; disciplines BAR/ISC/TCP map to related cores FAR/AUD/REG respectively; only one discipline may be chosen and retained (NASBA Transition FAQ Q16: "Candidates are allowed to pass and retain credit for only one Discipline section"; a candidate may switch disciplines after a fail or credit expiration).

### 5.2 Structure & scoring rules
- Item counts and 5-testlet layout per the AICPA table in §3.1; every section is 240 minutes.
- MCQ/TBS weight = 50/50 for AUD, FAR, REG, BAR, TCP; **ISC is 60/40** (NASBA Score Information; AICPA "two years in").
- Scores are scaled 0–99; **75 is passing**; not curved; contains unscored pre-test questions that look identical (NASBA Score Information; AICPA "two years in").
- Disciplines test only Remembering and Understanding, Application, and Analysis (Evaluation is assessed in AUD only) (UWorld Blueprints skill tables).
- A failed section produces a Candidate Performance Report comparing performance to the 75–80 just-passing range as Stronger/Comparable/Weaker (NASBA Score Information).

### 5.3 Temporal rules — testing windows
- **Discipline sections are administered in the first month of each quarter** (AICPA score-release article): Jan 1–31, Apr 1–30, Jul 1–31, Oct 1–31. Target score release ≈ 6 weeks after the window closes (AICPA "two years in").
- **2026 discipline windows:** Jul 1–31 → Sep 11; **Oct 1–31 → Dec 15** (AICPA). **2027:** Jan 1–31 → Mar 16; Apr 1–30 → Jun 9 (AICPA).
- **Core sections: continuous testing** year-round; scores "typically released in one to two weeks" (AICPA "two years in"); exact target date depends on when the AICPA receives the exam data file from Prometric, per the published cutoff table (AICPA score-release article).
- Cutoff mechanics: testing on a cutoff date does **not** guarantee inclusion in that release cycle; NASBA recommends testing 1–2 days before the cutoff (NASBA Score Information).
- Credit clock: pass all four sections within **30 months** of the first passed section (state-dependent, up to 3 years) (AICPA score-release article; AICPA "two years in").

### 5.4 Policy on New Pronouncements (AICPA "Learn what to study")
1. Accounting/auditing pronouncements: testable later of (a) first calendar quarter after earliest mandatory effective date, or (b) first quarter beginning 6 months after issuance.
2. IRC/federal tax regulation changes: testable the quarter beginning 6 months after effective/enactment date, whichever is later.
3. Other federal laws: 6 months after effective date.
4. Uniform acts: 1 year after adoption by simple majority of jurisdictions.
5. All other subjects: later of first quarter after earliest mandatory effective date or 6 months after issuance.
6. Once eligible, previous content impacted is removed.
Example: H.R. 1 (One Big Beautiful Bill Act, signed Jul 4, 2025) provisions with 2024/2025 effective dates became testable in REG and TCP **July 1, 2026**, with later provisions phasing in 6 months after effective dates (AICPA "two years in").

### 5.5 Blueprint versioning
Blueprints are "typically published one to two times per year" (AICPA "Learn what to study"); the environment ships the **CPA Exam Blueprints effective January 1, 2026** (3-area BAR, 3-area ISC, 4-area TCP per the 2026 blueprint, as mirrored by UWorld 2026–2027 pages and the AICPA 2026 blueprint PDF).

### 5.6 Interest-matching algorithm
- Tokenize the interest phrase; expand via the documented synonym map (§6.6); score = weighted overlap against blueprint area names, group names, and task-statement text; per-discipline score normalized to 0–100.
- Terms with **no** blueprint occurrence (e.g., "ESG," "sustainability") do not fabricate matches: the tool reports "no direct match," then surfaces related content via the synonym map (e.g., ISC Area III SOC engagements — the AICPA's SOC for Sustainability extends the Trust Services Criteria to ESG/sustainability reporting; BAR Area II "Public company reporting topics"; BAR Area I "Non-financial and Non-GAAP Measures of Performance") with an explicit related_note.

## 6. Reference Data

### 6.1 Section registry (6 rows) — AICPA/NASBA
See table in §3.1; each row carries focus text: AUD "Audits, attestation, ethics, professional responsibilities"; FAR "Financial statements, transactions, and not-for-profit"; REG "Federal tax, business law, professional responsibilities"; BAR "Financial analysis, technical accounting, accounting for state and local governments, data and reporting"; ISC "IT audit, SOC engagements, data management, security and privacy"; TCP "Advanced individual and entity tax compliance and planning" (AICPA "two years in").

### 6.2 Content areas & groups — AICPA Blueprints 2026 (mirrored by UWorld)
**BAR** (3 areas):
- Area I (40–50%) **Business Analysis**: Current period/historical analysis, including the use of data; Prospective analysis, including the use of data
- Area II (35–45%) **Technical Accounting and Reporting**: Indefinite-lived intangible assets, including goodwill; Internally developed software; Revenue recognition; Stock compensation (share-based payments); Research and development costs; Business combinations; Consolidated financial statements; Derivatives and hedge accounting; Leases; Public company reporting topics; Financial statements of employee benefit plans
- Area III (10–20%) **State and Local Governments**: Format and content of the financial section of the annual comprehensive financial report; Deriving government-wide financial statements and reconciliation requirements; Typical items and specific types of transactions and events: measurement, valuation, calculation and presentation in governmental entity financial statements

**ISC** (3 areas):
- Area I (35–45%) **Information Systems and Data Management**: Information systems; Data management
- Area II (35–45%) **Security, Confidentiality, and Privacy**: Regulations, standards, and frameworks; Security; Confidentiality and privacy; Incident response
- Area III (15–25%) **Considerations for System and Organization Controls (SOC) Engagements**: Considerations specific to planning and performing a SOC engagement; Considerations specific to reporting on a SOC engagement

**TCP** (4 areas):
- Area I (30–40%) **Tax Compliance and Planning for Individuals and Personal Financial Planning**: Individual compliance and tax planning considerations for gross income, AGI, taxable income, and estimated taxes; Compliance for passive activity and at-risk loss limitations (excluding tax credit implications); Gift taxation compliance and planning; Personal financial planning for individuals
- Area II (30–40%) **Entity Tax Compliance**: C corporations; S corporations; Partnerships; Trusts; Tax-exempt organizations
- Area III (10–20%) **Entity Tax Planning**: Formation and liquidation of business entities; Tax planning for C corporations; Tax planning for S corporations; Tax planning for partnerships
- Area IV (10–20%) **Property Transactions (Disposition of Assets)**: Nontaxable disposition of assets; Amount and character of gains and losses on asset disposition and the netting process; Related party transactions, including imputed interest

### 6.3 Sample task statements (verbatim from AICPA Blueprints, as mirrored by UWorld)
**BAR Area I, group A.1 "Financial Statement Analysis"** (skill: Analysis/Application): "Interpret financial statement fluctuations and ratios (e.g., profitability, liquidity, solvency, performance)." · "Use outputs (e.g., reports, visualizations) from data analytic techniques to identify patterns, trends, and correlations to explain an entity's results." · "Compare current period financial statement accounts to prior periods or the budget and explain variances." · "Derive the impact of transactions on the financial statements and notes to the financial statements."
**BAR Area I, group A.2 "Non-financial and Non-GAAP Measures of Performance"**: "Use a balanced scorecard approach to measure an entity's performance." · "Interpret non-financial (e.g., customer retention rate, employee turnover, labor productivity rate, ticket response time) and non-GAAP (e.g., EBITDA, free cash flow, core earnings, adjusted net income for non-recurring expenses) measures and analyze specific aspects of an entity's performance and risk profile."
**ISC Area III, group A "Considerations specific to planning and performing a SOC engagement"**: "Explain the purpose of the Trust Services Criteria and its organization (e.g., alignment with the COSO Internal Control – Integrated Framework, supplemental criteria, common criteria, and additional specific criteria)." · "Identify management assertions specific to the different categories and types (Type 1 and Type 2) of SOC engagements (SOC 1, SOC 2, SOC 3)." · "Recall the intended users of SOC 1, SOC 2, and SOC 3 reports." · "Explain the considerations for deciding between, and the use of, the inclusive and carve-out method for subservice organizations and complementary subservice organization controls (CSOCs)."
**TCP Area I, group A "Individual compliance and tax planning…"**: "Recall the impact of equity compensation awards on taxable income." · "Calculate the estimated tax payments required for an individual to avoid underpayment penalties, given a specific planning scenario." · "Calculate the potential tax savings when donating noncash property to a charitable organization, given a specific planning scenario." · "Review an individual's projected income and expenses prior to year-end to determine the tax implications, and provide options to minimize tax liability, given a specific planning scenario."

### 6.4 Testing windows & score release (AICPA)
**Discipline (first month of each quarter):**
| Year | Window | Target score release |
|---|---|---|
| 2026 | July 1–31 | September 11 |
| 2026 | **October 1–31** | **December 15** |
| 2027 | January 1–31 | March 16 |
| 2027 | April 1–30 | June 9 |
(2025 followed the same quarterly pattern; 2024 was atypical at launch, with disciplines only Feb 6–29 in Q1 — NASBA Transition FAQ Q10.)

**Core rolling release (2026, as published from Jul 23; 2027 full first half):**
2026: received by Jul 23→Aug 7; Aug 15→Aug 25; Sep 7→Sep 15; Sep 30→Oct 9; Oct 23→Nov 10; Nov 15→Nov 24; Dec 8→Dec 16; Dec 31→Jan 12.
2027: Jan 23→Feb 9; Feb 14→Feb 23; Mar 9→Mar 17; Mar 31→Apr 9; Apr 23→May 11; May 16→May 25; Jun 8→Jun 16; Jun 30→Jul 13.

### 6.5 Pass rates (AICPA; as quoted by UWorld)
| Section | 2024 | 2025 | 2026 (through Q2) |
|---|---|---|---|
| BAR | 38.08% | 41.94% | 43.64% |
| ISC | 58.00% | 67.79% | 67.45% |
| TCP | 73.91% | 77.65% | 79.53% |
Cores (2025 full-year, AICPA "two years in"): AUD ≈ 48%, FAR ≈ 42%, REG ≈ 63%. Note: pass rates reflect self-selection, not difficulty (AICPA "two years in").

### 6.6 Interest → blueprint-phrase synonym map (all phrases from AICPA Blueprints 2026)
| Interest term | Expands to blueprint phrases | Where |
|---|---|---|
| audit analytics | "use of data", "data analytic techniques", "data management", "information systems", "internal control", "SOC", "risk assessment", "controls" | BAR Area I; ISC Areas I–III; AUD core |
| data analytics | "use of data", "data analytic techniques", "data management", "data life cycle" | BAR Area I; ISC Area I |
| ESG reporting / sustainability | "non-financial", "non-GAAP", "public company reporting topics", "SOC", "Trust Services Criteria", "governance" | BAR Areas I–II; ISC Area III |
| IT audit / security | "security", "confidentiality", "privacy", "incident response", "regulations, standards, and frameworks" | ISC Area II |
| financial analysis | "financial statement analysis", "ratios", "prospective analysis", "forecasting" | BAR Area I |
| tax planning | "tax planning", "estimated taxes", "formation and liquidation", "gains and losses" | TCP Areas I, III, IV |

### 6.7 Careers per discipline (real, from AICPA-aligned UWorld discipline pages)
BAR: Advisory Services; Financial Analysis & Reporting; Financial Operations; Management (managerial accounting); Governmental Accounting. ISC: System and Organization Controls (SOC); Advisory Services; Internal Audit; Governance, Risk, and Compliance (GRC); ERP & Data Management. TCP: Financial Advisor; Tax Consultant; Tax Preparer; Tax Auditor; Wealth Manager.

## 7. Response Examples
Verbatim shapes grounded in the sources above.

**`list_sections()` →**
```json
{"sections": [
  {"code":"AUD","name":"Auditing and Attestation","kind":"core","related_core":null,"mcq_count":78,"tbs_count":7},
  {"code":"FAR","name":"Financial Accounting and Reporting","kind":"core","related_core":null,"mcq_count":50,"tbs_count":7},
  {"code":"REG","name":"Taxation and Regulation","kind":"core","related_core":null,"mcq_count":72,"tbs_count":8},
  {"code":"BAR","name":"Business Analysis and Reporting","kind":"discipline","related_core":"FAR","mcq_count":50,"tbs_count":7},
  {"code":"ISC","name":"Information Systems and Controls","kind":"discipline","related_core":"AUD","mcq_count":82,"tbs_count":6},
  {"code":"TCP","name":"Tax Compliance and Planning","kind":"discipline","related_core":"REG","mcq_count":68,"tbs_count":7}
]}
```
Sources: AICPA "Learn what to study" (item counts), AICPA "two years in" (focus/mapping), NASBA (weights).

**`get_section("ISC")` →**
```json
{"code":"ISC","name":"Information Systems and Controls","kind":"discipline","related_core":"AUD",
 "focus":"IT audit, SOC engagements, data management, security and privacy",
 "duration_minutes":240,"mcq_count":82,"tbs_count":6,"mcq_weight":60,"tbs_weight":40,
 "testlets":[{"sequence":1,"item_type":"MCQ","item_count":41},{"sequence":2,"item_type":"MCQ","item_count":41},
             {"sequence":3,"item_type":"TBS","item_count":1},{"sequence":4,"item_type":"TBS","item_count":3},
             {"sequence":5,"item_type":"TBS","item_count":2}],
 "skill_levels":[{"skill":"Remembering and Understanding","weight_min":55,"weight_max":65},
                 {"skill":"Application","weight_min":20,"weight_max":30},
                 {"skill":"Analysis","weight_min":10,"weight_max":20}],
 "careers":["System and Organization Controls (SOC)","Advisory Services","Internal Audit",
            "Governance, Risk, and Compliance (GRC)","ERP & Data Management"],
 "pass_rates":[{"year":2024,"rate":58.00,"note":"full year"},{"year":2025,"rate":67.79,"note":"full year"},
               {"year":2026,"rate":67.45,"note":"through Q2"}]}
```
Sources: AICPA "Learn what to study" (testlets), NASBA Score Information (60/40), UWorld Blueprints (skills/pass rates), AICPA "two years in" (focus).

**`get_content_areas("BAR")` →** (abridged)
```json
{"section_code":"BAR","content_areas":[
  {"area_code":"I","name":"Business Analysis","weight_min":40,"weight_max":50,
   "groups":[{"name":"Current period/historical analysis, including the use of data"},
             {"name":"Prospective analysis, including the use of data"}]},
  {"area_code":"II","name":"Technical Accounting and Reporting","weight_min":35,"weight_max":45,
   "groups":[{"name":"Indefinite-lived intangible assets, including goodwill"},{"name":"Internally developed software"},
             {"name":"Revenue recognition"},{"name":"Stock compensation (share-based payments)"},
             {"name":"Research and development costs"},{"name":"Business combinations"},
             {"name":"Consolidated financial statements"},{"name":"Derivatives and hedge accounting"},
             {"name":"Leases"},{"name":"Public company reporting topics"},
             {"name":"Financial statements of employee benefit plans"}]},
  {"area_code":"III","name":"State and Local Governments","weight_min":10,"weight_max":20,
   "groups":[{"name":"Format and content of the financial section of the annual comprehensive financial report"},
             {"name":"Deriving government-wide financial statements and reconciliation requirements"},
             {"name":"Typical items and specific types of transactions and events: measurement, valuation, calculation and presentation in governmental entity financial statements"}]}
]}
```
Source: AICPA Blueprints 2026 (mirrored by UWorld 2026–2027).

**`get_task_statements("TCP", area="I", skill="Application")` →**
```json
{"section_code":"TCP","area_code":"I","count":2,"tasks":[
 {"id":"TCP-I-A-1","group":"Individual compliance and tax planning considerations for gross income, adjusted gross income, taxable income, and estimated taxes",
  "skill":"Application","topic":"Estimated taxes",
  "text":"Calculate the estimated tax payments required for an individual to avoid underpayment penalties, given a specific planning scenario."},
 {"id":"TCP-I-A-2","group":"Individual compliance and tax planning considerations for gross income, adjusted gross income, taxable income, and estimated taxes",
  "skill":"Application","topic":"Charitable giving",
  "text":"Calculate the potential tax savings when donating noncash property to a charitable organization, given a specific planning scenario, including identification of the property to be donated to minimize the individual's current-year tax liability."}
]}
```
Source: AICPA Blueprints sample task statements (UWorld mirror).

**`compare_sections(["BAR","ISC","TCP"])` →** (abridged)
```json
{"comparison":[
 {"field":"Related core","values":{"BAR":"FAR","ISC":"AUD","TCP":"REG"}},
 {"field":"Item types","values":{"BAR":"50 MCQ / 7 TBS","ISC":"82 MCQ / 6 TBS","TCP":"68 MCQ / 7 TBS"}},
 {"field":"Score weighting","values":{"BAR":"50/50","ISC":"60/40 (MCQ/TBS)","TCP":"50/50"}},
 {"field":"Dominant skill","values":{"BAR":"Application 45-55% / Analysis 30-40%","ISC":"R&U 55-65%","TCP":"Application 55-65%"}},
 {"field":"Content areas","values":{"BAR":"3 areas (I Business Analysis 40-50%)","ISC":"3 areas (I Info Systems & Data Mgmt 35-45%)","TCP":"4 areas (I Individuals & PFP 30-40%)"}},
 {"field":"2025 pass rate","values":{"BAR":"41.94%","ISC":"67.79%","TCP":"77.65%"}},
 {"field":"Next discipline window","values":{"BAR":"Oct 1-31, 2026 -> Dec 15","ISC":"Oct 1-31, 2026 -> Dec 15","TCP":"Oct 1-31, 2026 -> Dec 15"}}
]}
```
Sources: AICPA/NASBA/UWorld as in §6.

**`get_testing_windows(year=2026, section_type="discipline")` →**
```json
{"year":2026,"section_type":"discipline","note":"Discipline sections are administered in the first month of each quarter; scores released about six weeks after each window closes.",
 "windows":[
  {"window_label":"January 1-31, 2026","start_date":"2026-01-01","end_date":"2026-01-31","target_score_release_date":"2026-03-16"},
  {"window_label":"April 1-30, 2026","start_date":"2026-04-01","end_date":"2026-04-30","target_score_release_date":"2026-06-09"},
  {"window_label":"July 1-31, 2026","start_date":"2026-07-01","end_date":"2026-07-31","target_score_release_date":"2026-09-11"},
  {"window_label":"October 1-31, 2026","start_date":"2026-10-01","end_date":"2026-10-31","target_score_release_date":"2026-12-15","note":"Fall discipline window; the October option to compare against"}
 ]}
```
Source: AICPA score-release article (2026 Jul/Oct rows; 2027 Jan/Apr rows confirm the quarterly pattern).

**`get_score_release_schedule(year=2026, section_type="core")` →** (abridged)
```json
{"year":2026,"section_type":"core","note":"Continuous testing — Core sections can be scheduled at any time of the year; target release depends on when the AICPA receives your exam data file from Prometric. Testing on a cutoff date does not guarantee inclusion in that release.",
 "rows":[
  {"data_file_received_by":"2026-07-23","target_score_release_date":"2026-08-07"},
  {"data_file_received_by":"2026-08-15","target_score_release_date":"2026-08-25"},
  {"data_file_received_by":"2026-09-30","target_score_release_date":"2026-10-09"},
  {"data_file_received_by":"2026-10-23","target_score_release_date":"2026-11-10"},
  {"data_file_received_by":"2026-12-08","target_score_release_date":"2026-12-16"},
  {"data_file_received_by":"2026-12-31","target_score_release_date":"2027-01-12"}
 ]}
```
Source: AICPA score-release article; NASBA Score Information (cutoff mechanics).

**`match_interests(["audit analytics","ESG reporting"])` →**
```json
{"interests":[
 {"interest":"audit analytics","results":[
   {"discipline_code":"ISC","match_score":92,"matched_items":[
     {"type":"content_area","area_code":"I","group":"Data management","terms_matched":["data management"]},
     {"type":"content_area","area_code":"I","group":"Information systems","terms_matched":["information systems"]},
     {"type":"content_area","area_code":"II","group":"Security","terms_matched":["security"]},
     {"type":"content_area","area_code":"III","group":"Considerations specific to planning and performing a SOC engagement","terms_matched":["SOC","risk assessment","controls"]}],
    "related_note":"ISC builds on AUD and is the closest fit to audit analytics (IT audit, data management, SOC engagements)."},
   {"discipline_code":"BAR","match_score":61,"matched_items":[
     {"type":"content_area","area_code":"I","group":"Current period/historical analysis, including the use of data","terms_matched":["use of data"]},
     {"type":"task","area_code":"I","group":"Financial Statement Analysis","text":"Use outputs (e.g., reports, visualizations) from data analytic techniques to identify patterns, trends, and correlations to explain an entity's results.","terms_matched":["data analytic"]}],
    "related_note":"BAR emphasizes data analytics for financial analysis and reporting."},
   {"discipline_code":"TCP","match_score":8,"matched_items":[],
    "related_note":"No meaningful overlap with audit analytics."}]},
 {"interest":"ESG reporting","results":[
   {"discipline_code":"ISC","match_score":45,"matched_items":[
     {"type":"content_area","area_code":"III","group":"Considerations for System and Organization Controls (SOC) Engagements","terms_matched":["SOC","Trust Services Criteria"]}],
    "related_note":"No direct match for 'ESG' or 'sustainability' in blueprint text. Related content: the AICPA's SOC for Sustainability applies the Trust Services Criteria to sustainability/ESG reporting, tested in ISC Area III."},
   {"discipline_code":"BAR","match_score":38,"matched_items":[
     {"type":"content_area","area_code":"I","group":"Non-financial and Non-GAAP Measures of Performance","terms_matched":["non-financial"]},
     {"type":"content_area","area_code":"II","group":"Public company reporting topics","terms_matched":["public company reporting"]}],
    "related_note":"BAR Area II 'Public company reporting topics' is where SEC-type disclosure matters, including ESG-related reporting, would surface; no explicit ESG topic in the blueprint."},
   {"discipline_code":"TCP","match_score":0,"matched_items":[],
    "related_note":"No direct match and no related content."}]}
]}
```
Source: blueprint text per AICPA Blueprints 2026; matching per §5.6; SOC-for-Sustainability context per AICPA SOC service line.

**`get_candidate_rules()` →** (abridged)
```json
{"rules":[
 {"rule":"pass_score","value":75,"note":"Scaled 0-99; 75 does not equal 75% correct."},
 {"rule":"curved","value":false,"note":"Performance evaluated against an established standard, not other candidates."},
 {"rule":"credit_clock","value":"30 months","note":"Pass all four sections within 30 months of your first section; some states allow up to 3 years."},
 {"rule":"discipline_credit","value":"one","note":"Candidates may pass and retain credit for only one Discipline; may switch after a fail or credit expiration."},
 {"rule":"score_release","value":"target dates","note":"Based on when the AICPA receives the exam data file from Prometric; test 1-2 days before a cutoff to be safe."},
 {"rule":"score_notice","value":"within ~72 hours","note":"Official score notice available after advisory score posts; CPR issued for failed sections."}
]}
```
Sources: NASBA Score Information; NASBA Transition FAQ Q16; AICPA score-release article.

**`get_policy_new_pronouncements()` →**
```json
{"rules":[
 {"subject":"Accounting and auditing pronouncements","rule":"Testable in the later of (1) the first calendar quarter after the earliest mandatory effective date, regardless of entity type, or (2) the first calendar quarter beginning 6 months after issuance."},
 {"subject":"Internal Revenue Code and federal taxation regulations","rule":"Testable in the calendar quarter beginning 6 months after the change's effective date or enactment date, whichever is later."},
 {"subject":"Other federal laws","rule":"Testable in the calendar quarter beginning 6 months after their effective date."},
 {"subject":"Uniform acts","rule":"Testable 1 year after adoption by a simple majority of the jurisdictions."},
 {"subject":"All other subjects","rule":"Testable in the later of (1) the first calendar quarter after the earliest mandatory effective date, or (2) 6 months after issuance."},
 {"subject":"Retirement of old content","rule":"Once a change becomes eligible for testing, previous content impacted by the change is removed."},
 {"subject":"Worked example","rule":"H.R. 1 (One Big Beautiful Bill Act) 2024/2025 provisions are testable in REG and TCP starting July 1, 2026."}
]}
```
Source: AICPA "Learn what to study" (Policy on New Pronouncements); AICPA "two years in" (H.R. 1 example).