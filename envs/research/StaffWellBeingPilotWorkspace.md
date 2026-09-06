# Staff Well-Being Pilot Workspace — Research Report

## 1. Direction
A planning workspace for hospital/health-system staff well-being teams: import and analyze staff well-being survey data (Qualtrics-style CSV export), consult NAM and CDC/NIOSH workforce well-being reference materials, build an R&R-style pilot budget, and assemble a one-page staff stress-reduction pilot proposal. This fills the underrepresented domain of **occupational health / workforce well-being planning** — no existing environment covers workplace health-program planning, and the user-provided guidance (survey analysis + NAM/CDC-NIOSH references + pilot budget + one-pager) is treated as the primary direction.

## 2. Overview
The workspace supports the end-to-end workflow a hospital well-being committee follows to prepare an evidence-based, fundable pilot:
1. **Import** a staff well-being survey dataset exported from a survey platform. The environment accepts the real Qualtrics CSV/TSV export shape (3 header rows, metadata columns, numeric recode values) (Qualtrics, "Understanding Your Dataset", https://www.qualtrics.com/support/survey-platform/data-and-analysis-module/data/download-data/understanding-your-dataset/).
2. **Analyze** the data using the scoring rules of the *NIOSH Worker Well-Being Questionnaire (WellBQ)* — the instrument NAM's National Plan explicitly recommends for measuring health-worker well-being (NAM National Plan, Priority Area 2, "Tool: NIOSH Worker Well-Being Questionnaire (WELLBQ)", https://nam.edu/publications/national-plan-for-health-workforce-well-being/; CDC/NIOSH WellBQ page, https://www.cdc.gov/niosh/twh/php/wellbq/index.html). Analysis surfaces domain scores, question distributions, unit/shift cross-tabs, and top stress drivers.
3. **Reference** a curated library of authentic NAM/CDC/NIOSH/HHS materials (National Plan priority areas, Total Worker Health strategies, Impact Wellbeing Guide actions, Surgeon General's Framework) to ground the intervention (NAM 2022; CDC/NIOSH TWH "Ideas You Can Implement Right Now", https://www.cdc.gov/niosh/twh/ideas.html; CDC/NIOSH Impact Wellbeing Guide, https://www.cdc.gov/niosh/healthcare/impactwellbeingguide/index.html).
4. **Budget** the pilot with line items in the NIH R&R Budget Form categories (personnel, fringe, equipment ≥ $10k, travel, materials & supplies, consultant services, contractual, other, indirect) (NIH General Application Guide G.300, https://grants.nih.gov/grants/how-to-apply-application-guide/forms-i/general/g.300-r&r-budget-form.htm).
5. **Draft** a one-page proposal whose sections mirror standard grant proposal components (Problem/Needs, Intervention, Evidence Base, Evaluation, Budget, Sustainability) and whose evaluation plan follows NAM Priority Area 2 ("Burnout and well-being of health workers … are routinely measured") and the Impact Wellbeing Guide action to "create a 12-month advancement plan".

Core resources: `Survey` (imported dataset), `SurveyColumn` (column metadata + WellBQ scoring bindings), `ReferenceDocument` (curated library), `BudgetLine` (R&R-category line items), `Proposal` (draft one-pager). Analysis results are returned as structured outputs; the one-pager is assembled from live survey statistics, cited references, and the budget summary.

## 3. Entities
Only entities required by the core use cases are specified.

### 3.1 Survey
Purpose: a single imported staff well-being survey dataset (one CSV/TSV file). Created by `import_survey`.
- `survey_id` (string, required, unique, e.g., `SURV-2026-001`): identifier.
- `name` (string, required): display name, e.g., "Nursing Staff Well-Being Survey 2026".
- `source_filename` (string): original file name; `"sample_staff_wellbeing_2026.csv"` for the bundled sample.
- `imported_at` (datetime): created time.
- `n_rows` (integer): total rows (responses) in file.
- `n_completed` (integer): rows with `Finished == 1` (or all rows if no `Finished` column). Only completed rows are analyzed (Qualtrics `Finished` semantics, https://www.qualtrics.com/support/survey-platform/data-and-analysis-module/data/download-data/understanding-your-dataset/).
- `n_excluded` (integer): rows excluded (preview/test statuses, `Status` codes 1/2, or incomplete).
- `status` (enum: `imported`, `analyzed`, default `imported`): becomes `analyzed` after the first analysis tool runs.
- `columns` (list[SurveyColumn]): parsed column metadata.
- `sample` (boolean, default false): true if loaded from the bundled sample fixture.

### 3.2 SurveyColumn
Purpose: metadata for one column of a Survey, binding it to a WellBQ domain/construct and scoring rule where applicable.
- `column_key` (string, required): internal ID — Qualtrics header row 1 (e.g., `Q1`, `StartDate`, `Finished`).
- `question_text` (string): Qualtrics header row 2 (question or answer text).
- `import_id` (string): Qualtrics header row 3 (import ID), where present.
- `data_type` (enum: `metadata`, `response`, `scoring`, `embedded`): column class. Metadata = Qualtrics system fields (`StartDate`, `Duration`, `Finished`, `Status`, `ResponseID`, …); `response` = question answers; `scoring` = Qualtrics scoring-category columns (`SC0`…); `embedded` = embedded data.
- `response_scale` (enum: `likert4`, `likert5`, `numeric`, `days`, `categorical`, `text`): answer scale.
- `recode_values` (dict[int,string]): numeric recode value → choice label (Qualtrics "Recode Values", https://www.qualtrics.com/support/survey-platform/survey-module/editing-questions/question-options/recode-values/).
- `wellbq_domain` (enum, nullable): `work_evaluation_experience`, `workplace_policies_culture`, `workplace_physical_safety`, `health_status`, `home_community_society` — the five NIOSH WellBQ domains (CDC WellBQ page; Chari et al. 2022, https://pmc.ncbi.nlm.nih.gov/articles/PMC9377498/).
- `construct` (string, nullable): WellBQ construct name from Chari et al. 2022 Table 4 (e.g., `job_satisfaction`, `work_overload`, `overall_stress`, `poor_mental_health`).
- `scoring_rule` (enum, nullable): `scale_mean`, `index_sum`, `single_value`, `days_band`, `reverse` — WellBQ scoring rules (Chari et al. 2022).
- `reverse_scored` (boolean, default false): true when a high raw value indicates poor well-being and must be reverse-coded so higher = better (WellBQ scoring guidance, https://workplacecomplianceinsights.com/articles/niosh-wellbq-worker-well-being-assessment-employer-guide-2026/).

### 3.3 ReferenceDocument
Purpose: a curated entry in the reference library (shipped reference data; not user-created).
- `doc_id` (string, required, unique): e.g., `NAM-NATIONAL-PLAN-2022`.
- `title` (string): document title.
- `source_org` (enum: `NAM`, `CDC/NIOSH`, `HHS/OSG`, `AHA`, `IHI`, `AMA`, `HERO`): publishing organization.
- `doc_type` (enum: `national_plan`, `framework`, `guide`, `tool`, `workbook`, `fact_sheet`, `compendium`, `white_paper`): document kind.
- `publication_year` (integer).
- `url` (string): authoritative source URL.
- `priority_area` (integer 1–7, nullable): NAM National Plan priority area the document supports (NAM 2022).
- `summary` (string): 1–3 sentence abstract.
- `key_strategies` (list[string]): evidence-based actions extracted from the document.
- `full_text` (string): stored body text for `get_reference`.

### 3.4 BudgetLine
Purpose: one line item of the pilot budget in NIH R&R categories.
- `line_id` (string, required, unique): e.g., `BL-001`.
- `category` (enum, required): `personnel`, `fringe_benefits`, `equipment`, `travel`, `materials_supplies`, `consultant_services`, `contractual`, `other`, `indirect` — the R&R Budget Form cost categories (NIH G.300, sections A–H, https://grants.nih.gov/grants/how-to-apply-application-guide/forms-i/general/g.300-r&r-budget-form.htm).
- `description` (string, required): item description.
- `quantity` (number, default 1): units (people, sessions, months, items).
- `unit_cost` (number): cost per unit in USD.
- `total` (number, computed): `round(quantity × unit_cost)` to nearest whole dollar (NIH G.300: "You must round to the nearest whole dollar amount in all dollar fields").
- `justification` (string): budget-justification narrative, required per line (NIH G.300, Section L Budget Justification).
- `category_order` (integer, computed): sort order per R&R form layout (A. personnel → B. other personnel → C. equipment → D. travel → E. participant support → F. other direct → H. indirect).

### 3.5 Proposal
Purpose: the draft one-page staff stress-reduction pilot proposal.
- `proposal_id` (string, required, unique): e.g., `PROP-2026-003`.
- `title` (string, required): proposal title.
- `status` (enum: `draft`, `ready`, `submitted`, default `draft`): lifecycle state.
- `pilot_goal` (string): one-sentence pilot objective.
- `target_population` (string): e.g., "120 nursing staff on 4 inpatient units".
- `pilot_duration_months` (integer, default 12): pilot length; evaluation re-administration at 12 months aligns with the Impact Wellbeing Guide's "12-month advancement plan" (https://www.cdc.gov/niosh/healthcare/impactwellbeingguide/index.html).
- `survey_id` (string, nullable): linked imported Survey for auto-filling the Problem/Needs section.
- `sections` (dict[string,string]): keys `problem_statement`, `intervention`, `evidence_base`, `evaluation`, `budget_narrative`, `sustainability` (standard proposal components; evaluation grounded in NAM Priority Area 2 measurement goals).
- `created_at`, `updated_at`, `submitted_at` (datetime, nullable).

## 4. Tools
22 tools, each serving a core use case. Excluded as redundant/peripheral: Qualtrics full survey CRUD + response-editing + distribution endpoints; NIH ASSIST/grants.gov submission endpoints; HERO Clearinghouse registration and benchmarking upload; per-response row editing; administrative/user-management endpoints.

### 4.1 Survey import & inspection
**import_survey** — Core use case: bring survey data into the workspace.
- Params: `name` (string, required), `csv_text` (string, optional; if omitted, loads the bundled sample fixture `sample_staff_wellbeing_2026.csv`), `format` (enum `qualtrics_csv`|`simple_csv`, default `qualtrics_csv`), `invited_count` (integer, optional; denominator for response-rate reporting).
- Behavior: parses Qualtrics-style CSV (3 header rows; data starts row 4); builds `SurveyColumn` metadata; computes `n_completed` from `Finished`; excludes preview/test/incomplete rows; auto-detects WellBQ columns by construct name; rejects files with < 1 data row or unrecognized structure.
- Returns: `Survey` object.
- Errors: `InvalidCsvFormat`, `NoResponseRows`, `ColumnMappingError`.

**list_surveys** — Core use case: discover survey identifiers. Params: none. Returns: array of `{survey_id, name, n_rows, n_completed, status, imported_at}`. Errors: none.

**get_survey** — Core use case: verify import / inspect columns. Params: `survey_id` (required). Returns: full `Survey` incl. columns (key, question_text, data_type, wellbq_domain, construct, reverse_scored). Errors: `SurveyNotFound`.

**delete_survey** — Core use case: recovery after a bad import. Params: `survey_id` (required). Returns: `{deleted: true, survey_id}`. Errors: `SurveyNotFound`.

### 4.2 Analysis
**survey_summary** — Core use case: verify the dataset and see overall well-being at a glance.
- Params: `survey_id` (required), `invited_count` (optional override).
- Behavior: computes `n_completed`, completion rate, response rate (vs `invited_count` if provided), mean per WellBQ domain (only domains with ≥50% of constructs present), and top-3 stressors by unfavorable %.
- Returns: `{survey_id, n_rows, n_completed, n_excluded, completion_rate, response_rate, domain_scores: {domain: {mean, n}}, top_stressors: [...]}`.
- Errors: `SurveyNotFound`, `NoCompletedResponses`.

**domain_scores** — Core use case: compute WellBQ domain/construct scores.
- Params: `survey_id` (required), `domain` (optional enum of the 5 WellBQ domains), `group_by` (optional column_key of a categorical column).
- Behavior: applies WellBQ scoring rules — scales = mean of constituent items after reverse-coding; indices = sum of affirmative responses; single items = response value; `days` items banded `0=0, 1–2=1, 3–5=2, 6–14=3, ≥15=4` (Chari et al. 2022); domain score = mean of available construct scores (higher = better) (WellBQ scoring guidance). Missing items ignored (pairwise); domain reported only if ≥50% constructs present.
- Returns: per-domain/construct means, SD, n; grouped variant adds per-group means with cell suppression (see State & Rules).
- Errors: `SurveyNotFound`, `DomainNotMapped`, `InvalidGroupColumn`.

**question_breakdown** — Core use case: frequency distribution for a single question.
- Params: `survey_id` (required), `column_key` (required), `include_text` (boolean, default true: report labels rather than codes).
- Behavior: counts each recode value; computes %, mean for numeric scales, and unfavorable % (bottom 2 categories for reverse-scored/negatively keyed items, per WellBQ coding).
- Returns: `{column_key, question_text, domain, construct, n_responses, distribution: [{value, label, count, percent}], mean, unfavorable_pct}`.
- Errors: `SurveyNotFound`, `ColumnNotFound`.

**cross_tab** — Core use case: compare well-being across units/shifts.
- Params: `survey_id` (required), `metric` (required: column_key or domain enum), `group_by` (required categorical column_key), `favorable_direction` (enum `higher_better`|`lower_better`, default `higher_better`).
- Behavior: groups completed responses; returns group size, metric mean, favorable %; suppresses cells with n < 5 to protect anonymity (aligns with WellBQ privacy guidance: "do not collect … potentially identifying information", https://www.cdc.gov/niosh/twh/php/wellbq/index.html).
- Returns: `{metric, group_by, groups: [{group, n, mean, favorable_pct}], suppressed_cells: [group]}`.
- Errors: `SurveyNotFound`, `InvalidMetric`, `InvalidGroupColumn`.

**top_stressors** — Core use case: identify the drivers to target in the proposal.
- Params: `survey_id` (required), `domain` (optional), `group_by` (optional), `limit` (integer, default 10).
- Behavior: ranks mapped WellBQ items/constructs by unfavorable % (and low mean) across completed responses; each result tagged with domain and recommended strategy key.
- Returns: `{survey_id, items: [{construct, column_key, domain, unfavorable_pct, mean, n}]}`.
- Errors: `SurveyNotFound`, `NoMappedWellBQColumns`.

### 4.3 Reference library
**search_references** — Core use case: discover and find NAM/CDC-NIOSH materials.
- Params: `query` (string, optional; empty = list all), `source_org` (optional), `priority_area` (integer 1–7, optional).
- Behavior: keyword search over title/summary/key_strategies/full_text of shipped `ReferenceDocument`s; results sorted by relevance, then year.
- Returns: `{query, count, results: [{doc_id, title, source_org, doc_type, year, priority_area, summary, key_strategies}]}`.
- Errors: none.

**get_reference** — Core use case: read the full text of a reference.
- Params: `doc_id` (required), `max_chars` (integer, default 5000).
- Behavior: returns document metadata + truncated `full_text`.
- Returns: full `ReferenceDocument` fields + `full_text`.
- Errors: `ReferenceNotFound`.

**get_strategy_recommendations** — Core use case: translate a stress driver into evidence-based interventions.
- Params: `need` (required enum: `work_overload`, `burnout`, `schedule_inflexibility`, `low_support`, `mental_health_stigma`, `financial_stress`, `poor_sleep`, `low_meaning`, `harassment_violence`, `work_life_conflict`, `measurement_gap`, `administrative_burden`), `category` (optional enum `organizational`|`individual`|`administrative`).
- Behavior: returns strategies from the shipped strategy map (Reference Data §6.4), each citing source org + document + NAM priority area.
- Returns: `{need, strategies: [{strategy, category, source_org, source_doc, priority_area, description}]}`.
- Errors: `UnknownNeed`.

### 4.4 Budget
**create_budget_line** — Core use case: add a pilot cost line.
- Params: `category` (required), `description` (required), `quantity` (default 1), `unit_cost` (required), `justification` (required).
- Behavior: computes `total`; enforces R&R rule that `equipment` lines have `unit_cost ≥ 10,000` (NIH G.300: "item of property that has an acquisition cost of $10,000 or more"); otherwise returns a `category_suggestion` to use `materials_supplies`.
- Returns: `BudgetLine`.
- Errors: `MissingJustification`, `EquipmentThreshold`, `InvalidCategory`.

**update_budget_line** — Core use case: correct/refine a line. Params: `line_id` (required) + any editable field. Returns: updated `BudgetLine`. Errors: `LineNotFound`.

**delete_budget_line** — Core use case: recovery. Params: `line_id` (required). Returns: `{deleted: true, line_id}`. Errors: `LineNotFound`.

**list_budget_lines** — Core use case: discover line identifiers and review items. Params: `category` (optional). Returns: array of `BudgetLine`s (ordered by `category_order`). Errors: none.

**budget_summary** — Core use case: verify the funding request.
- Params: `indirect_rate` (number, default 0.0), `include_lines` (boolean, default true).
- Behavior: direct costs = sum of non-`indirect` line totals; indirect = `round(direct × indirect_rate)`; total = direct + indirect (R&R form arithmetic, sections G/H/I/K); groups by category in R&R order; flags lines missing justification.
- Returns: `{by_category: {category: total}, direct_costs, indirect_rate, indirect_costs, total_request, incomplete_justifications: [line_id]}`.
- Errors: none.

### 4.5 Proposal drafting
**create_proposal** — Core use case: start the one-pager.
- Params: `title` (required), `pilot_goal` (required), `target_population` (required), `pilot_duration_months` (default 12), `survey_id` (optional), `link_doc_ids` (list[string], optional).
- Behavior: creates `Proposal` in `draft`; if `survey_id` given, pre-seeds `problem_statement` with survey top stressors + domain means (auto-fill).
- Returns: `Proposal`.
- Errors: `SurveyNotFound` (if survey_id invalid), `ReferenceNotFound` (if a doc_id invalid).

**set_proposal_section** — Core use case: draft section text.
- Params: `proposal_id` (required), `section` (required enum: `problem_statement`, `intervention`, `evidence_base`, `evaluation`, `budget_narrative`, `sustainability`), `content` (required string).
- Behavior: stores content; sets status to `ready` when all four core sections (`problem_statement`, `intervention`, `evidence_base`, `evaluation`) are non-empty.
- Returns: `{proposal_id, section, status, sections_complete: [section], updated_at}`.
- Errors: `ProposalNotFound`, `InvalidSection`.

**get_proposal** — Core use case: verify draft state. Params: `proposal_id` (required). Returns: full `Proposal` + readiness checklist. Errors: `ProposalNotFound`.

**generate_one_pager** — Core use case: render the one-page proposal.
- Params: `proposal_id` (required), `include_budget` (boolean, default true), `indirect_rate` (number, default 0.0).
- Behavior: assembles Markdown: title, goal, problem/needs (auto-filled from linked survey if section empty), intervention, evidence citations (source org + doc), evaluation plan, budget table (`budget_summary` output), sustainability, next steps; computes `word_count` and flags `over_one_page` if > 650 words (one-page convention).
- Returns: `{proposal_id, title, word_count, over_one_page, markdown}`.
- Errors: `ProposalNotFound`, `NotReady` (core sections missing).

**submit_proposal** — Core use case: finalize. Params: `proposal_id` (required). Behavior: requires status `ready`; sets `status = submitted`, `submitted_at`. Returns: `{proposal_id, status, submitted_at}`. Errors: `ProposalNotFound`, `NotReady`.

## 5. State & Rules
- **Survey lifecycle**: `imported` → `analyzed` (first analysis call) → deletable at any time. Analysis only over completed rows: `Finished == 1`, and `Status` not preview(1)/test(2) (Qualtrics `Finished`/`Status` semantics).
- **WellBQ scoring rules** (Chari et al. 2022; WellBQ coding & scoring): scale scores = mean of constituent items; indices = sum of affirmative responses; single items = raw value; `days` items banded `0=0, 1–2=1, 3–5=2, 6–14=3, ≥15=4`; reverse-coded items flipped so higher = better; domain score = mean of available construct scores in that domain; domain reported only when ≥50% of its constructs are present in the dataset; higher = better well-being.
- **Anonymity & disclosure rule**: no analysis output returns individual rows; cross-tabs and group means suppress groups with n < 5 (grounded in NIOSH anonymity guidance for the WellBQ).
- **Budget rules**: line `total = round(quantity × unit_cost)` to the nearest whole dollar (NIH G.300); `equipment` lines require `unit_cost ≥ $10,000`; every line requires a justification (Section L); direct = sum of non-indirect lines; indirect = `round(direct × indirect_rate)`; total = direct + indirect (R&R arithmetic, sections G/H/I/K).
- **Proposal rules**: `draft` → `ready` (all core sections non-empty) → `submitted` (terminal; sets `submitted_at`). `generate_one_pager` auto-fills the problem statement from the linked survey's top stressors when the section is empty and injects the current budget summary; flags proposals > 650 words as over one page.
- **Temporal rule**: default pilot duration is 12 months and the evaluation section template requires a re-administration point at month 12, mirroring the Impact Wellbeing Guide's "create a 12-month advancement plan" (https://www.cdc.gov/niosh/healthcare/impactwellbeingguide/index.html) and NAM Priority Area 2's routine-measurement goal.

## 6. Reference Data
The environment ships these lookup tables (10–20 realistic entries each).

### 6.1 Reference library (`ReferenceDocument`) — 15 entries
1. `NAM-NATIONAL-PLAN-2022` — National Plan for Health Workforce Well-Being (NAM, 2022, national_plan; https://nam.edu/publications/national-plan-for-health-workforce-well-being/).
2. `NAM-VALID-INSTRUMENTS` — Valid and Reliable Survey Instruments to Measure Burnout, Well-Being (NAM, tool; https://nam.edu/valid-reliable-survey-instruments-measure-burnout-well-work-related-dimensions/).
3. `NAM-COMPENDIUM` — Resource Compendium for Health Care Worker Well-Being (NAM, compendium; https://nam.edu/compendium-of-key-resources-for-improving-clinician-well-being/).
4. `NAM-PRAGMATIC-MEASUREMENT` — A Pragmatic Approach for Organizations to Measure Health Care Professional Well-Being (NAM, white_paper).
5. `NIOSH-WELLBQ-2021` — NIOSH Worker Well-Being Questionnaire (WellBQ) Full Document & User Manual (CDC/NIOSH, 2021, tool; https://www.cdc.gov/niosh/twh/php/wellbq/index.html; publication 2021-110).
6. `NIOSH-FUNDAMENTALS-TWH` — Fundamentals of Total Worker Health Approaches (CDC/NIOSH, 2017, workbook; https://www.cdc.gov/niosh/docs/2017-112/).
7. `NIOSH-IDEAS-NOW` — Ideas You Can Implement Right Now (CDC/NIOSH, 2015, guide; https://www.cdc.gov/niosh/twh/ideas.html).
8. `NIOSH-IMPACT-WELLBEING` — Impact Wellbeing Guide: Taking Action to Improve Healthcare Worker Wellbeing (CDC/NIOSH, guide; https://www.cdc.gov/niosh/healthcare/impactwellbeingguide/index.html).
9. `NIOSH-HIERARCHY-CONTROLS` — Hierarchy of Controls applied to Total Worker Health (CDC/NIOSH, guide; https://www.cdc.gov/niosh/twh/php/hierarchy/index.html).
10. `CDC-VITALSIGNS-HW-2023` — Vital Signs: Health Workers Face a Mental Health Crisis (CDC, 2023, fact_sheet; https://www.cdc.gov/vitalsigns/health-worker-mental-health/index.html).
11. `HHS-SG-FRAMEWORK-2022` — U.S. Surgeon General's Framework for Workplace Mental Health and Well-Being (HHS/OSG, 2022, framework; https://www.hhs.gov/surgeongeneral/priorities/workplace-well-being/index.html).
12. `IHI-JOY-IN-WORK` — Framework for Improving Joy in Work (IHI, white_paper; http://www.ihi.org/resources/Pages/IHIWhitePapers/Framework-Improving-Joy-in-Work.aspx).
13. `AHA-WELLBEING-PLAYBOOK` — Well-Being Playbook: A Guide for Hospital and Health System Leaders (AHA, 2019, guide; https://www.aha.org/system/files/media/file/2019/05/plf-well-being-playbook.pdf).
14. `AMA-CHIEF-WELLNESS-OFFICER` — Establishing a Chief Wellness Officer Position (AMA Steps Forward, guide; https://edhub.ama-assn.org/steps-forward/module/2767739).
15. `HERO-CLEARINGHOUSE` — HERO Worker Well-Being Clearinghouse (HERO, tool; https://hero-health.org/hero-worker-well-being-clearinghouse/).

### 6.2 NAM National Plan priority areas — 7 entries
1. Create and sustain positive work and learning environments and culture.
2. Invest in measurement, assessment, strategies, and research.
3. Support mental health and reduce stigma.
4. Address compliance, regulatory, and policy barriers for daily work.
5. Engage effective technology tools.
6. Institutionalize well-being as a long-term value.
7. Recruit and retain a diverse and inclusive health workforce.
Each stored with its goal list (e.g., PA1 Goal 4: "Leadership recognizes negative impacts of health worker burnout and fosters a culture of well-being") (NAM 2022).

### 6.3 WellBQ construct map (demo survey column bindings) — 20 entries
Construct-level bindings from Chari et al. 2022 Table 4, with authentic public item stems and the demo column keys. Scoring rule per construct:
- `job_satisfaction` (Domain 1, single, likert4, "I am satisfied with my job overall.")
- `wage_satisfaction` (D1, single, likert4)
- `advancement_satisfaction` (D1, single, likert4)
- `supervisor_support` (D1, single, likert4, "My supervisor listens to me.")
- `coworker_support` (D1, single, likert4)
- `job_autonomy` (D1, single, likert4)
- `work_overload` (D1, single, likert4, reverse; "I have enough time to get everything done in my job." — reverse)
- `meaningful_work` (D1, 2-item scale, mean)
- `work_engagement` (D1, 3-item scale, mean)
- `work_negative_affect` (D1, 4-item scale, mean, reverse; includes "I feel burned out from my work." — style of MBI/WellBQ affect items)
- `supportive_work_culture` (D2, 5-item scale, mean)
- `management_trust` (D2, single, likert4, "I trust management at my organization.")
- `workplace_flexibility` (D2, 2-item scale, mean; "My work schedule is flexible enough to meet my family needs.")
- `safety_climate` (D3, 6-item scale, mean)
- `overall_health` (D4, single, 5-cat, "Overall, how would you rate your health?")
- `days_poor_physical` (D4, single, days band)
- `days_poor_mental` (D4, single, days band; "During the past 30 days, for how many days did poor mental health keep you from doing your usual activities?" — CDC Healthy Days style, https://www.cdc.gov/hrqol/methods.htm)
- `poor_mental_health` (D4, 4-item scale, mean, reverse; PHQ-4-style items: "Over the last 2 weeks, how often have you been bothered by feeling down, depressed, or hopeless?" and "...by feeling nervous, anxious, or on edge?" — Kroenke et al., PHQ-4)
- `overall_stress` (D4, 4-item scale, mean, reverse: work/finance/health/relationship stress)
- `financial_insecurity` (D5, 2-item scale, mean, reverse)
- Demographics (unmapped columns): `department` (categorical: Med-Surg, ICU, ED, Behavioral Health), `shift` (categorical: Day, Night), `role` (categorical: RN, LPN, CNA, Unit Clerk), `years_tenure` (numeric).

### 6.4 Strategy map (`need` → evidence-based strategy) — 12 entries
- `work_overload` → "Safe staffing and voluntary overtime policies; work intensification prevention" — CDC/NIOSH TWH Ideas; NAM PA1.
- `burnout` → "Build a dedicated well-being team and visible leadership commitment" — NIOSH Impact Wellbeing Action 2; NAM PA1 Goal 4.
- `schedule_inflexibility` → "Increase worker flexibility and control over schedules" — CDC/NIOSH TWH Ideas; HHS/OSG Work-Life Harmony.
- `low_support` → "Supervisor training on supportive leadership and two-way communication" — NAM PA1; CDC/NIOSH TWH Ideas (routine two-way communications).
- `mental_health_stigma` → "Confidential mental health services; remove intrusive credentialing questions; EAP promotion" — NIOSH Impact Wellbeing Action 3; NAM PA3.
- `financial_stress` → "Financial wellness benefits; equitable wages" — CDC/NIOSH TWH Ideas; WellBQ Home domain.
- `poor_sleep` → "Fatigue risk management; review of shift scheduling and workload" — NIOSH; WellBQ Health status domain.
- `low_meaning` → "Recognition programs; invest in training and skill-building" — CDC/NIOSH TWH Ideas; HHS/OSG Mattering at Work.
- `harassment_violence` → "Discrimination, harassment, and violence prevention policies" — CDC/NIOSH TWH Ideas; CDC Vital Signs 2023 (harassment OR burnout 5.83, Nigam et al. 2023 MMWR).
- `work_life_conflict` → "Work-life integration policies; flexible scheduling; paid leave" — CDC/NIOSH TWH Ideas; HHS/OSG Work-Life Harmony.
- `measurement_gap` → "Administer validated instruments (e.g., WellBQ) routinely; integrate into quality improvement" — NAM PA2; NIOSH Impact Wellbeing Action 5.
- `administrative_burden` → "Reduce documentation burden; streamline regulations and prior authorization" — NAM PA4.

### 6.5 Budget categories (R&R order) — 9 entries
`personnel` (A. Senior/Key + B. Other Personnel), `fringe_benefits` (fringe on personnel), `equipment` (C, ≥ $10,000), `travel` (D, domestic/foreign), `materials_supplies` (F.1), `consultant_services` (F.3), `contractual` (F.5 subawards/consortium/contractual), `other` (F.6–F.17), `indirect` (H, rate applied to direct costs) (NIH G.300).

### 6.6 Sample dataset fixture
`sample_staff_wellbeing_2026.csv` — 120 completed responses, Qualtrics-style 3-header export, columns: metadata (`StartDate`, `EndDate`, `Status`, `Duration`, `Finished`, `ResponseID`, `DistributionChannel`), ~18 response columns bound per §6.3, plus `SC0` scoring column (optional). Response distributions should mirror CDC benchmarks where possible: burnout/negative-affect item unfavorable ≈ 45–50% (CDC Vital Signs: 46% health workers burned out in 2022 vs 32% in 2018); harassment exposure ≈ 13% (13.4% in 2022, Nigam et al. 2023); day-shift vs night-shift differences so cross-tabs are meaningful; Med-Surg unit worst on `work_overload` so top_stressors ranks it #1.

## 7. Response Examples
Output contracts (values grounded in the cited sources; shapes are the environment's contracts).

**import_survey**
```json
{
  "survey_id": "SURV-2026-001",
  "name": "Nursing Staff Well-Being Survey 2026",
  "source_filename": "sample_staff_wellbeing_2026.csv",
  "imported_at": "2026-06-01T09:12:00Z",
  "n_rows": 120,
  "n_completed": 120,
  "n_excluded": 0,
  "status": "imported",
  "sample": true,
  "columns": [
    {"column_key": "StartDate", "data_type": "metadata", "wellbq_domain": null},
    {"column_key": "Finished", "data_type": "metadata", "wellbq_domain": null},
    {"column_key": "Q1", "question_text": "I am satisfied with my job overall.", "data_type": "response", "response_scale": "likert4", "recode_values": {"1": "Strongly disagree", "2": "Disagree", "3": "Agree", "4": "Strongly agree"}, "wellbq_domain": "work_evaluation_experience", "construct": "job_satisfaction", "scoring_rule": "single_value", "reverse_scored": false},
    {"column_key": "Q4", "question_text": "I have enough time to get everything done in my job.", "data_type": "response", "response_scale": "likert4", "wellbq_domain": "work_evaluation_experience", "construct": "work_overload", "scoring_rule": "single_value", "reverse_scored": true}
  ]
}
```

**survey_summary**
```json
{
  "survey_id": "SURV-2026-001",
  "n_rows": 120,
  "n_completed": 120,
  "n_excluded": 0,
  "completion_rate": 1.0,
  "invited_count": 200,
  "response_rate": 0.60,
  "domain_scores": {
    "work_evaluation_experience": {"mean": 2.61, "n": 120},
    "workplace_policies_culture": {"mean": 2.44, "n": 120},
    "workplace_physical_safety": {"mean": 2.89, "n": 120},
    "health_status": {"mean": 2.35, "n": 120},
    "home_community_society": {"mean": 2.72, "n": 120}
  },
  "top_stressors": [
    {"construct": "work_overload", "unfavorable_pct": 0.54},
    {"construct": "overall_stress", "unfavorable_pct": 0.51},
    {"construct": "poor_mental_health", "unfavorable_pct": 0.47}
  ]
}
```

**domain_scores** (Domain 1)
```json
{
  "survey_id": "SURV-2026-001",
  "domain": "work_evaluation_experience",
  "constructs": [
    {"construct": "job_satisfaction", "mean": 2.68, "sd": 0.72, "n": 120},
    {"construct": "work_overload", "mean": 2.18, "sd": 0.81, "n": 120},
    {"construct": "meaningful_work", "mean": 2.94, "sd": 0.66, "n": 118},
    {"construct": "work_engagement", "mean": 2.75, "sd": 0.70, "n": 120}
  ],
  "domain_mean": 2.61,
  "scoring_note": "Scales averaged after reverse-coding; higher = better. Domain reported (4/4 constructs present)."
}
```

**question_breakdown** (Q9, burned-out affect item, reverse-scored)
```json
{
  "column_key": "Q9",
  "question_text": "I feel burned out from my work.",
  "domain": "work_evaluation_experience",
  "construct": "work_negative_affect",
  "n_responses": 120,
  "distribution": [
    {"value": 1, "label": "Strongly disagree", "count": 12, "percent": 0.10},
    {"value": 2, "label": "Disagree", "count": 22, "percent": 0.1833},
    {"value": 3, "label": "Agree", "count": 43, "percent": 0.3583},
    {"value": 4, "label": "Strongly agree", "count": 43, "percent": 0.3583}
  ],
  "mean": 2.97,
  "unfavorable_pct": 0.7167,
  "benchmark_note": "46% of U.S. health workers reported burnout often/very often in 2022, up from 32% in 2018 (CDC Vital Signs, 2023)."
}
```

**cross_tab** (metric `work_overload`, group by `department`)
```json
{
  "survey_id": "SURV-2026-001",
  "metric": "work_overload",
  "group_by": "department",
  "groups": [
    {"group": "Med-Surg", "n": 38, "mean": 1.89, "unfavorable_pct": 0.71},
    {"group": "ICU", "n": 31, "mean": 2.19, "unfavorable_pct": 0.58},
    {"group": "Emergency Dept", "n": 27, "mean": 2.30, "unfavorable_pct": 0.48},
    {"group": "Behavioral Health", "n": 24, "mean": 2.42, "unfavorable_pct": 0.42}
  ],
  "suppressed_cells": []
}
```

**top_stressors**
```json
{
  "survey_id": "SURV-2026-001",
  "items": [
    {"construct": "work_overload", "column_key": "Q4", "domain": "work_evaluation_experience", "unfavorable_pct": 0.54, "mean": 2.18, "n": 120},
    {"construct": "overall_stress", "column_key": "Q22", "domain": "health_status", "unfavorable_pct": 0.51, "mean": 2.34, "n": 120},
    {"construct": "poor_mental_health", "column_key": "Q24", "domain": "health_status", "unfavorable_pct": 0.47, "mean": 2.41, "n": 120}
  ]
}
```

**search_references** (query "flexibility schedule")
```json
{
  "query": "flexibility schedule",
  "count": 2,
  "results": [
    {"doc_id": "NIOSH-IDEAS-NOW", "title": "Ideas You Can Implement Right Now", "source_org": "CDC/NIOSH", "doc_type": "guide", "year": 2015, "priority_area": 1, "summary": "Low-cost actions to integrate safety, health, and well-being, including giving workers more flexibility and control over schedules.", "key_strategies": ["Give workers more flexibility and control over working conditions and schedules whenever possible", "Provide paid time for stress reduction resources and health education", "Prevent work intensification"]}
  ]
}
```

**get_strategy_recommendations** (need `work_overload`)
```json
{
  "need": "work_overload",
  "strategies": [
    {"strategy": "Implement safe staffing ratios and voluntary overtime policies; prevent work intensification", "category": "organizational", "source_org": "CDC/NIOSH", "source_doc": "NIOSH-IDEAS-NOW", "priority_area": 1, "description": "Organizational policies that address workload are prioritized over individual coping per the TWH hierarchy of controls (NIOSH Hierarchy of Controls)."},
    {"strategy": "Give workers more flexibility and control over schedules", "category": "organizational", "source_org": "CDC/NIOSH", "source_doc": "NIOSH-IDEAS-NOW", "priority_area": 1, "description": "Worker control over schedules is a low-cost, high-impact TWH strategy."},
    {"strategy": "Engage staff in problem-solving about workload barriers", "category": "administrative", "source_org": "CDC/NIOSH", "source_doc": "NIOSH-IMPACT-WELLBEING", "priority_area": 2, "description": "Impact Wellbeing Action 4: develop communication tools for staff engagement."}
  ]
}
```

**create_budget_line** → `{"line_id": "BL-001", "category": "personnel", "description": "Well-being program coordinator (0.25 FTE, 12 mo)", "quantity": 1, "unit_cost": 18750, "total": 18750, "justification": "Coordinates peer-support program and survey re-administration.", "category_order": 1}`

**budget_summary**
```json
{
  "by_category": {
    "personnel": 18750,
    "fringe_benefits": 5625,
    "materials_supplies": 4200,
    "consultant_services": 3000,
    "other": 1800
  },
  "direct_costs": 33375,
  "indirect_rate": 0.0,
  "indirect_costs": 0,
  "total_request": 33375,
  "incomplete_justifications": []
}
```

**create_proposal** → `{"proposal_id": "PROP-2026-003", "title": "Staff Stress-Reduction Pilot: Med-Surg & ICU Nursing Units", "status": "draft", "pilot_goal": "Reduce work overload and burnout among nursing staff on two high-stress units within 12 months.", "target_population": "120 nursing staff on Med-Surg and ICU units", "pilot_duration_months": 12, "survey_id": "SURV-2026-001", "sections": {"problem_statement": "Auto-filled: 54% unfavorable on work overload; work overload lowest on Med-Surg (mean 1.89)...", "intervention": "", "evidence_base": "", "evaluation": "", "budget_narrative": "", "sustainability": ""}, "created_at": "2026-06-01T10:00:00Z"}`

**set_proposal_section** → `{"proposal_id": "PROP-2026-003", "section": "evaluation", "status": "ready", "sections_complete": ["problem_statement", "intervention", "evidence_base", "evaluation"], "updated_at": "2026-06-01T10:20:00Z"}`

**generate_one_pager** — `word_count: 612, over_one_page: false`, and `markdown` (abridged):
```markdown
# Staff Stress-Reduction Pilot: Med-Surg & ICU Nursing Units
**Goal:** Reduce work overload and burnout among nursing staff on two high-stress units within 12 months.
**Target population:** 120 nursing staff on Med-Surg and ICU units.

## Problem / Needs
Baseline staff well-being survey (N=120, 60% response rate): 54% report unfavorable work overload; 51% unfavorable overall stress; 47% report poor mental health symptoms. Med-Surg shows the lowest work-overload score (mean 1.89/4). Nationally, 46% of U.S. health workers reported burnout in 2022, up from 32% in 2018 (CDC Vital Signs 2023).

## Intervention
1. Safe staffing review and voluntary-overtime policy pilot (TWH organizational-level control).
2. Schedule-flexibility program: self-scheduling with unit-based guardrails.
3. Peer-support program led by trained staff champions (Impact Wellbeing Guide, Action 2/3).
4. Monthly 30-min stress-reduction huddles with paid time (TWH "Ideas You Can Implement Right Now").

## Evidence Base
NAM National Plan Priority Area 1 (positive work environments, leadership commitment) and Priority Area 2 (routine measurement, e.g., WellBQ); NIOSH Total Worker Health hierarchy prioritizes organizational change over individual coping; Surgeon General's Framework Essentials: Protection from Harm, Work-Life Harmony, Mattering at Work.

## Evaluation
Re-administer the NIOSH WellBQ at months 6 and 12; primary outcome = work_overload domain score; secondary = burnout/negative affect and days of poor mental health; unit-level cross-tabs with n≥5 disclosure protection (NAM PA2: routinely measured; 12-month advancement plan per Impact Wellbeing Guide).

## Budget
| Category | Amount |
|---|---|
| Personnel (coordinator 0.25 FTE) | $18,750 |
| Fringe benefits | $5,625 |
| Materials & supplies | $4,200 |
| Consultant services | $3,000 |
| Other (incentives, snacks) | $1,800 |
| **Total request** | **$33,375** |

## Sustainability
Embed well-being metrics into monthly quality-improvement reporting; train unit champions to sustain the peer-support program; leadership commitment per NAM Priority Area 6 (institutionalize well-being as a long-term value).
```

**submit_proposal** → `{"proposal_id": "PROP-2026-003", "status": "submitted", "submitted_at": "2026-06-01T11:00:00Z"}`