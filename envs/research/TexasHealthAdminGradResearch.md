# 1. Direction

**TX Health Admin Grad Program Research Web** — an online research environment with web access for comparing three Texas graduate programs in healthcare administration: the UT Dallas MS in Healthcare Leadership and Management, the UNT online MS in Health Services Administration, and the UNT Health (UNTHSC) online MHA. It fills the gap of a "web-research/compare" environment (no existing environments yet): the agent's job is to search an indexed set of real university pages, fetch and read them, extract structured facts (curriculum, cost, credits, start dates, application deadlines), and produce a side-by-side comparison with saved, source-cited research notes.

# 2. Overview

The environment simulates a bounded web containing **12 official university pages** (UT Dallas JSOM catalog/tuition/admissions pages, UNT online/PAHS/UNT.edu program pages, and UNT Health online-MHA program/curriculum/tuition/deadlines pages). The agent uses `web_search` to discover page URLs, `fetch_page` to read them, structured extraction tools (`get_program_overview`, `get_curriculum`, `get_tuition_estimate`, `get_admission_deadlines`) that normalize each page's facts, and `compare_programs` to assemble a side-by-side comparison. `save_research_note`/`list_research_notes` persist source-cited findings, and `clear_research` resets them.

Core resources and relations: **Institution** (3) → **Program** (3) → **Course** (curriculum) + **Deadline** + **TuitionEstimate**; the **web** is a set of **Page** objects; research state is a set of **ResearchNote**; **Comparison** is derived from program data. All facts below trace to the cited official pages and were verified by direct extraction during research.

# 3. Entities

### 3.1 `Institution`
Purpose: the three universities behind the programs.
- `institution_id` (string, required, pk) — `utd`, `unt`, `unthsc`.
- `name` (string, required) — e.g. "The University of Texas at Dallas".
- `system` (string, required) — "UT System" / "UNT System".
- `city_state` (string, required) — "Richardson, TX" / "Denton, TX" / "Fort Worth, TX".
- `website` (string, required) — official root domain.
- `source_url` (string, required) — the official page this record was derived from.

### 3.2 `Program`
Purpose: the three compare targets; central entity of the environment.
- `program_id` (string, required, pk) — `utd-ms-hclm`, `unt-ms-hsa`, `unthsc-mha-online`.
- `name` (string, required) — official degree name, e.g. "Master of Science in Healthcare Leadership and Management".
- `degree` (string, required) — "MS" or "MHA".
- `institution_id` (string, required, fk) — `utd` | `unt` | `unthsc`.
- `college_school` (string, required) — e.g. "Naveen Jindal School of Management (JSOM)" (source: [UTD catalog](https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management)); "College of Public Affairs and Health Sciences (PAHS), Dept. of Rehabilitation & Health Services" (source: [UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html)); "Texas College of Osteopathic Medicine (TCOM), Dept. of Health Administration and Health Policy" (source: [UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)).
- `format` (string, required) — `utd-ms-hclm`: "On-campus (all core courses also available online)" ([JSOM program page](https://jindal.utdallas.edu/healthcare-management/ms-healthcare-management/) and [HCLM tuition page](https://hclm.utdallas.edu/admissions/tuition-and-financial-aid/)); `unt-ms-hsa`: "100% Online"; `unthsc-mha-online`: "100% Online (8-week accelerated terms)".
- `total_credits` (int, required) — 36 / 39 / 48.
- `estimated_duration` (string, nullable) — `unt-ms-hsa`: "2 years" ([UNT.edu](https://www.unt.edu/academics/programs/health-services-administration-masters.html)); `unthsc-mha-online`: "3 years part-time (1 course per 8-week term)" ([UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)); `utd-ms-hclm`: null (not published on fetched pages).
- `accreditation` (string, nullable) — `unt-ms-hsa`: "CAHME candidate status (not accredited)" ([UNT online](https://online.unt.edu/programs/graduate/health-services-administration.html)); `unthsc-mha-online`: "CAHME accredited (7-year re-accreditation); department CEPH-accredited; institution SACSCOC-accredited" ([UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)); `utd-ms-hclm`: null (not stated on fetched pages).
- `application_system` (string, required) — `utd-ms-hclm`: "UT Dallas Graduate Admissions online application" ([JSOM MS admission](https://jindal.utdallas.edu/admission-requirements/masters/)); `unt-ms-hsa`: "GradCAS (new streamlined UNT system for Fall 2026 onward)" ([UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html)); `unthsc-mha-online`: "SOPHAS" ([UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)).
- `gre_required` (boolean, required) — `utd-ms-hclm`: false (optional; "GRE/GMAT not required… only used if provided", [JSOM](https://jindal.utdallas.edu/admission-requirements/masters/)); `unt-ms-hsa`: false ("no GRE requirement", [UNT online](https://online.unt.edu/programs/graduate/health-services-administration.html)); `unthsc-mha-online`: false ("Neither the GRE nor GMAT is required", [UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)).
- `work_experience_required` (string, required) — `utd-ms-hclm`: "Not required (applicants without experience regularly admitted)"; `unt-ms-hsa`: "Not required; program fits applicants with a few years of healthcare experience, but motivated applicants with minimal experience are considered"; `unthsc-mha-online`: "Minimum of 2 years relevant healthcare management or clinical experience and be gainfully employed in the field".
- `admission_requirements` (list of strings, required) — see Reference Data.
- `next_start_date` (date, nullable) — `unt-ms-hsa`: `2027-01-11` ("Next Start Date January 11, 2027", [UNT online](https://online.unt.edu/programs/graduate/health-services-administration.html)); others: null (term-based only).
- `start_terms` (list of strings, required) — `utd-ms-hclm`: ["fall","spring","summer"]; `unt-ms-hsa`: ["summer","fall","spring"] ("summer, fall and spring admissions", [UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html)); `unthsc-mha-online`: ["fall","spring"] ("accepts applications for fall and spring semesters", [UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)).
- `canonical_url` (string, required) — the program home page used as the fetch target.

### 3.3 `Course`
Purpose: curriculum entries for `get_curriculum`.
- `course_id` (string, required, pk) — e.g. `hmgt6320`, `hlsv5400`, `hmap5328`.
- `program_id` (string, required, fk).
- `code` (string, required) — e.g. "HMGT 6320".
- `title` (string, required) — e.g. "The American Healthcare System".
- `credits` (int, required).
- `category` (string, required) — `core` | `elective` | `concentration` | `capstone` | `internship` | `prerequisite`.
- `term_sequence` (string, nullable) — e.g. "Semester 1: Fall", "Spring 1" (only where the source publishes a sequence).
- `description` (string, required) — short official description.
- `source_url` (string, required).

### 3.4 `Deadline`
Purpose: application deadlines for `get_admission_deadlines`.
- `deadline_id` (string, required, pk) — e.g. `utd-ms-hclm-fall-2027`.
- `program_id` (string, required, fk).
- `term` (string, required) — `fall` | `spring` | `summer`.
- `cycle_label` (string, required) — e.g. "Fall 2027".
- `application_opens` (string, nullable) — e.g. "July 1 (year prior)".
- `priority_deadline` (string, nullable) — recommended deadline.
- `close_date` (string, required) — final date the application closes.
- `notes` (string, nullable) — e.g. "Rolling review; materials due 5:00 p.m. CT on deadline day".
- `source_url` (string, required).

### 3.5 `TuitionEstimate`
Purpose: cost data for `get_tuition_estimate`.
- `estimate_id` (string, required, pk).
- `program_id` (string, required, fk).
- `residency` (string, required) — `tx_resident` | `nonresident` | `any`.
- `basis` (string, required) — `per_credit` | `per_class` | `total_program` | `fee_line_item`.
- `amount` (number, required) — USD.
- `credits` (int, nullable) — credits the estimate covers.
- `note` (string, nullable).
- `source_url` (string, required).

### 3.6 `Page`
Purpose: fetched web pages.
- `url` (string, required, pk).
- `site` (string, required) — domain.
- `title` (string, required).
- `retrieved_at` (timestamp, required).
- `content` (string, required) — markdown body of the page.

### 3.7 `SearchResult`
Purpose: output of `web_search`.
- `title`, `url`, `site`, `snippet` (string), `last_updated` (string, nullable).

### 3.8 `ResearchNote`
Purpose: mutable research state.
- `note_id` (string, required, pk).
- `program_id` (string, required, fk).
- `dimension` (string, required) — one of the comparison dimensions.
- `finding` (string, required).
- `source_url` (string, required) — must be a previously fetched page.
- `created_at` (timestamp, required).

### 3.9 `Comparison`
Purpose: derived side-by-side output of `compare_programs`.
- `comparison_id` (string, required), `generated_at` (timestamp, required).
- `programs` (list of {program_id, name, institution}).
- `dimensions` (list of strings).
- `rows` (list of {dimension, values: {program_id → formatted string}}).
- `notes` (list of ResearchNote included, optional).

# 4. Tools

Public tool surface: **11 tools** (≤ 30). Source operations deliberately **excluded** as redundant/peripheral: UTD coursebook per-course lookups, UTD certificate programs (Yellow Belt in Healthcare Lean Six Sigma, Graduate Certificate in HIT), UTD double MS+MBA plan, UNT MBA Health Services Management track, UNT Health residential/full-time MHA and graduate certificate, UNT tuition-estimator interactivity, scholarship/FAFSA pages, and career-outlook pages.

1. **`web_search(query, max_results=10)`** — Core use case: discover valid page URLs. Searches the environment's web index (12 pages) by keyword; returns `SearchResult[]` with title, url, site, snippet, last_updated. Behavior: substring/keyword match against page title + content; ranks title matches first; snippet = first ~200 chars around best match. Errors: `invalid_query` if query empty; `no_results` if nothing matches. (Modeled on the real search results found during research, e.g. [UTD catalog snippet](https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management).)
2. **`fetch_page(url)`** — Core use case: read an official page. Returns `Page` (title, site, retrieved_at, markdown content). Behavior: only URLs in the web index are fetchable; tracks the fetch in the session so `save_research_note` can require a fetched source. Errors: `page_not_found` (with suggestions from `web_search`), `url_not_allowed` (non-indexed URL).
3. **`list_programs()`** — Core use case: discover valid `program_id`s. Returns `ProgramSummary[]` (program_id, name, degree, institution_id, total_credits, canonical_url).
4. **`get_program_overview(program_id)` — Core use case: read normalized program facts (format, credits, duration, accreditation, application system, GRE policy, work experience, admission requirements). Return: full `Program`. Errors: `unknown_program`.
5. **`get_curriculum(program_id)` — Core use case: compare curriculum. Returns `Course[]` (code, title, credits, category, term_sequence, description) plus `total_credits_verified` and `catalog_total_credits`. Errors: `unknown_program`.
6. **`get_tuition_estimate(program_id, residency="tx_resident")` — Core use case: compare cost. Returns `TuitionEstimate[]` (basis, amount, credits, note, source_url) and a `summary` string. Behavior: residency filters the line items (tx_resident/nonresident/any). Errors: `unknown_program`, `unsupported_residency`.
7. **`get_admission_deadlines(program_id, term=None)` — Core use case: compare application deadlines. Returns `Deadline[]`, optionally filtered by term, each with computed `status` = `open` | `closed` | `rolling` against the env clock (per close date; UNT RHS deadlines close at 5:00 p.m. CT). Errors: `unknown_program`, `unsupported_term`.
8. **`compare_programs(program_ids, dimensions=["credits","cost","curriculum","start_dates","deadlines"])` — Core use case: produce the deliverable side-by-side comparison. Behavior: requires ≥ 2 programs; validates dimensions ⊆ allowed set (`credits`, `cost`, `curriculum`, `start_dates`, `deadlines`, `format`, `accreditation`, `admission_requirements`); builds one row per dimension with per-program formatted values; attaches any saved notes for the programs. Errors: `too_few_programs`, `unknown_program`, `invalid_dimension`.
9. **`save_research_note(program_id, dimension, finding, source_url)` — Core use case: persist a source-cited finding. Behavior: requires `source_url` to have been fetched this session; dimension must be valid. Errors: `source_not_fetched`, `invalid_dimension`, `unknown_program`.
10. **`list_research_notes(program_id=None)` — Core use case: review accumulated findings; optional filter. Returns `ResearchNote[]`.
11. **`clear_research()` — Recovery path: wipes all saved notes. Returns confirmation `{cleared: n}`.

# 5. State & Rules

- **Static vs mutable**: Institutions, Programs, Courses, Deadlines, TuitionEstimates, and the 12 Pages are static reference data. ResearchNotes are the only mutable state; `clear_research` is the recovery path.
- **Credit-sum rule**: `get_curriculum` verifies that required course credits reconcile with the program total — UTD: 9 core (27 SCH) + 3 electives (9 SCH) = 36 ([UTD catalog](https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management)); UNT: 13 courses × 3 = 39 ([UNT online](https://online.unt.edu/programs/graduate/health-services-administration.html)); UNT Health: term sequence sums to 48 ([UNTHSC 2026-27 page](https://www.unthealth.edu/tcom/public-health/mha-master-health-administration-online-2026-2027.html)). If verified credits < catalog total, the response must flag `data_complete: false` with the gap.
- **Deadline/status rule**: UTD uses priority deadlines with application close dates ([JSOM MS admission](https://jindal.utdallas.edu/admission-requirements/masters/)); UNT MS-HSA is rolling with published close dates per cycle ([UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html)); UNT Health online MHA has fixed dates — Fall: July 1, Spring: Dec. 1 ([UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)). `status` is computed against the environment clock; UNT RHS materials are due 5:00 p.m. CT on the close date.
- **Term/start rule**: UTD admits Fall/Spring/Summer; UNT MS-HSA admits Summer/Fall/Spring; UNT Health online MHA admits Fall/Spring only. UNT Health online courses run in 8-week accelerated terms, five terms per academic year; recommended pace is 1 course per term → 3 years.
- **Residency rule**: tuition estimates are residency-sensitive (UTD cost "varies, depending on residency status" ([OSIM FAQ](https://osim.utdallas.edu/voices/general-questions-healthcare-management/what-is-the-cost-of-the-ms-in-healthcare-leadership-and-management-program/)); UNT estimate "varies by state residency" ([UNT online](https://online.unt.edu/programs/graduate/health-services-administration.html))).
- **Source-citation rule**: `save_research_note` rejects a `source_url` that was never fetched; every structured extractor returns `source_url` on each fact/course/deadline/estimate.
- **GPA rule (reference, enforced in overview text)**: UTD requires 3.0 GPA in core and all graduate courses in the degree; UNT applicants typically need 3.0+ on last 60 undergraduate hours or 3.4 on a completed master's; UNT Health applicants with cumulative GPA 3.0+ are eligible for automatic admission.

# 6. Reference Data

### 6.1 Programs (3) — with sources
| program_id | name | degree | institution | credits | format | accreditation |
|---|---|---|---|---|---|---|
| `utd-ms-hclm` | MS in Healthcare Leadership and Management ([UTD catalog](https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management)) | MS | UT Dallas (JSOM) | 36 SCH | On-campus; core courses online | not stated on fetched pages |
| `unt-ms-hsa` | MS in Health Services Administration ([UNT online](https://online.unt.edu/programs/graduate/health-services-administration.html)) | MS | UNT (PAHS/RHS) | 39 (13 courses) | 100% online | CAHME candidate status |
| `unthsc-mha-online` | MHA – Online ([UNTHSC](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)) | MHA | UNT Health (TCOM) | 48 | 100% online, 8-week terms | CAHME accredited |

### 6.2 Curriculum — UTD MS-HCLM core (27 SCH) ([UTD catalog](https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management))
HMGT 6311 Healthcare Financial and Operations Accounting · HMGT 6320 The American Healthcare System · HMGT 6321 Strategic Leadership of Healthcare Organizations · HMGT 6323 Healthcare Informatics · HMGT 6324 Healthcare Negotiation and Dispute Resolution · HMGT 6325 Healthcare Operations Management · HMGT 6330 Healthcare Law, Policy and Regulation · HMGT 6331 Healthcare Economics · HMGT 6332 Quality Improvement in Healthcare: Six Sigma and Beyond (each 3 SCH; prerequisite MAS 6102 Professional Development, 1 SCH, no degree credit; 9 SCH electives; optional concentrations: Healthcare Informatics, Healthcare Internal Auditing, Quality Improvement, Supply Chain Management).

### 6.3 Curriculum — UNT MS-HSA (11 of 13 courses verified by name; 39 SCH / 13 courses per [UNT online](https://online.unt.edu/programs/graduate/health-services-administration.html))
HLSV 5300 Information Systems for Healthcare Management · HLSV 5400 Health Delivery Systems · HLSV 5450 Health Services Administration · HLSV 5500 Healthcare Quality Management · HLSV 5550 Health Insurance and Managed Care · HLSV 5710 Theories and Measures for Health and Wellness · HLSV 5740 Financial Issues in Health Services Administration · HLSV 5820 Marketing Health Services · HLSV 5860 Healthcare Economics · HLSV 5880 Health Care Law and Ethics · HLSV 5940 Health Services Administration Capstone (each 3 SCH). **Known gap for the Draft agent**: the official catalog ([UNT catalog](https://catalog.unt.edu/preview_program.php?catoid=39&poid=20857&returnto=4523), catoid 34 poid 15601) lists 13 required courses; 2 course numbers could not be verified from extractable pages — complete the list from the catalog before shipping, or ship the 11 with `data_complete: false`.

### 6.4 Curriculum — UNT Health online MHA (48 SCH) ([UNTHSC 2026-27 page](https://www.unthealth.edu/tcom/public-health/mha-master-health-administration-online-2026-2027.html))
Semester 1 Fall: HMAP 5300 Intro to Health Management and Policy (3), HMAP 5302 Healthcare Data Management and Analysis (3), HMAP 5306 Health Finance I (3), HMAP 5314 Health Insurance and Managed Care (3) · Semester 2 Spring: HMAP 5310 Healthcare Operations Management (3), HMAP 5312 Process Improvement (3), HMAP 5116 MHA Internship I (1) · Semester 3 Summer: HMAP 5216 MHA Internship II (2) · Semester 4 Fall: HMAP 5324 Strategic Management & Health Economics (3), HMAP 5326 Health Finance II (3), HMAP 5330 Healthcare Operations Management II (3), Elective (3) · Semester 5 Spring: HMAP 5328 Organizational Leadership (3), HMAP 5320 Health Care Law (3), HMAP 5338 MHA Capstone (3), Elective (3), Elective (3). Elective codes published only as "HMAP XXXX: Elective".

### 6.5 Deadlines
| program | term | priority / close | source |
|---|---|---|---|
| utd-ms-hclm | Fall | Priority May 1; closes Aug 1; opens Jul 1 (year prior) | [JSOM](https://jindal.utdallas.edu/admission-requirements/masters/) |
| utd-ms-hclm | Spring | Priority Oct 1; closes Dec 1; opens Jan 15 (year prior) | [JSOM](https://jindal.utdallas.edu/admission-requirements/masters/) |
| utd-ms-hclm | Summer | Priority Mar 1; closes May 1; opens Jul 1 (year prior) | [JSOM](https://jindal.utdallas.edu/admission-requirements/masters/) |
| unt-ms-hsa | Fall 2026 | Closes Aug 1, 2026 (5:00 p.m. CT) | [UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html) |
| unt-ms-hsa | Spring 2027 | Closes Jan 4, 2027 | [UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html) |
| unt-ms-hsa | Summer 2027 | Closes May 1, 2027 | [UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html) |
| unt-ms-hsa | Fall 2027 | Closes Aug 1, 2027 | [UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html) |
| unthsc-mha-online | Fall | July 1 | [UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html) |
| unthsc-mha-online | Spring | Dec. 1 | [UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html) |

### 6.6 Tuition
| program | figure | basis | source |
|---|---|---|---|
| utd-ms-hclm | $4,292 cost per class; **$38,628 total program cost** (36 credits) | per_class / total_program | [HCLM tuition page](https://hclm.utdallas.edu/admissions/tuition-and-financial-aid/) |
| unt-ms-hsa | **$18K estimated TX resident tuition & fees** (39 SCH) | total_program (tx_resident) | [UNT online](https://online.unt.edu/programs/graduate/health-services-administration.html) |
| unthsc-mha-online | MHA Online Year 1 fee line items: Board Authorized $174.00; Board Designated Tuition $510.00; Instructional Fee – Academic Resources Fee $18.00 (per semester) | fee_line_item | [UNTHSC MHA Online tuition](https://www.unthealth.edu/tuition-and-fees/tcom-tuition-and-fees/cph-master-of-health-administration-online-year-1.html) |

**Data note**: the UNT Health full per-semester totals are on image-based tables at the tuition URL; the environment ships the verified line items and directs users to the [tuition calculator](https://www.unthealth.edu/tuition-and-fees/tuition-calculator.html) for totals. UNT Health describes the program as offering "competitive tuition rates" and "the most affordable CAHME-accredited institution in Texas" ([newsroom](https://www.unthealth.edu/newsroom/story/hscs-mha-online-program-ranked-as-one-of-the-best-in-texas-by-edumed-org.html)).

### 6.7 Admission requirements (per program) — reference strings
- **utd-ms-hclm** ([catalog](https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management)): one letter of recommendation; statement of purpose/essay; resume; GRE/GMAT optional; applications complete by deadline reviewed in order.
- **unt-ms-hsa** ([UNT PAHS](https://pahs.unt.edu/academics/health-services-admin-ms.html)): holistic review; self-statement (double-spaced essay); one professional letter of recommendation on letterhead with signature; transcripts; possible faculty interview (phone/Zoom); typical GPA 3.0+ (last 60 hrs) or 3.4+ (master's); rolling admissions via GradCAS.
- **unthsc-mha-online** ([UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html)): bachelor's degree; official transcripts; 3 letters of recommendation; resume/CV; 3 essay responses; $75 processing fee + SOPHAS fees; ≥2 years relevant healthcare experience and gainfully employed; GPA 3.0+ → automatic admission; international: WES ICAP, TOEFL 85+ / IELTS 6.5+.

# 7. Response Examples

**`web_search("UT Dallas MS healthcare management")`**
```json
{
  "query": "UT Dallas MS healthcare management",
  "total_results": 3,
  "results": [
    {
      "title": "Healthcare Leadership and Management Program - UT Dallas 2025 Graduate Catalog",
      "url": "https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management",
      "site": "catalog.utdallas.edu",
      "snippet": "The Master of Science in Healthcare Leadership and Management is a minimum 36 semester credit hours degree program... Core Courses: 27 semester credit hours [HMGT 6311, HMGT 6320, ...]",
      "last_updated": "2025-08-04"
    },
    {
      "title": "Tuition and Financial Aid - Healthcare Leadership and Management for Professionals",
      "url": "https://hclm.utdallas.edu/admissions/tuition-and-financial-aid/",
      "site": "hclm.utdallas.edu",
      "snippet": "MS Healthcare Leadership & Management — On-Campus — 36 credits — Cost Per Class $4,292 — Total Program Cost $38,628",
      "last_updated": null
    }
  ]
}
```

**`fetch_page("https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management")`**
```json
{
  "url": "https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management",
  "site": "catalog.utdallas.edu",
  "title": "Healthcare Leadership and Management Program - UT Dallas 2025 Graduate Catalog - The University of Texas at Dallas",
  "retrieved_at": "2026-01-15T14:02:11Z",
  "content": "# Naveen Jindal School of Management\n## Master of Science in Healthcare Leadership and Management\n36 semester credit hours minimum\n\n### Admission Requirements\n- One letter of recommendation.\n- A statement of purpose/essay.\n- A resume.\n- GRE/GMAT scores (optional).\n\n### Degree Requirements\n... Core Courses: 27 semester credit hours\n- HMGT 6311 Healthcare Financial and Operations Accounting\n- HMGT 6320 The American Healthcare System\n...\n### Prerequisite\n- MAS 6102 Professional Development (1 SCH, no degree credit)\n..."
}
```

**`get_curriculum("unthsc-mha-online")`** (abbreviated)
```json
{
  "program_id": "unthsc-mha-online",
  "total_credits_verified": 48,
  "catalog_total_credits": 48,
  "data_complete": true,
  "courses": [
    {"course_id": "hmap5300", "code": "HMAP 5300", "title": "Introduction to Health Management and Policy", "credits": 3, "category": "core", "term_sequence": "Semester 1: Fall", "source_url": "https://www.unthealth.edu/tcom/public-health/mha-master-health-administration-online-2026-2027.html"},
    {"course_id": "hmap5302", "code": "HMAP 5302", "title": "Healthcare Data Management and Analysis", "credits": 3, "category": "core", "term_sequence": "Semester 1: Fall", "source_url": "https://www.unthealth.edu/tcom/public-health/mha-master-health-administration-online-2026-2027.html"},
    {"course_id": "hmap5116", "code": "HMAP 5116", "title": "MHA Internship I", "credits": 1, "category": "internship", "term_sequence": "Semester 2: Spring", "source_url": "https://www.unthealth.edu/tcom/public-health/mha-master-health-administration-online-2026-2027.html"},
    {"course_id": "hmap5338", "code": "HMAP 5338", "title": "Master of Healthcare Administration Capstone", "credits": 3, "category": "capstone", "term_sequence": "Semester 5: Spring", "source_url": "https://www.unthealth.edu/tcom/public-health/mha-master-health-administration-online-2026-2027.html"}
  ]
}
```

**`get_tuition_estimate("utd-ms-hclm", residency="any")`**
```json
{
  "program_id": "utd-ms-hclm",
  "residency": "any",
  "currency": "USD",
  "summary": "Cost per class $4,292; total program cost $38,628 (36 credits, on-campus). Cost varies by residency status.",
  "estimates": [
    {"estimate_id": "utd-ms-hclm-perclass", "basis": "per_class", "amount": 4292, "credits": null, "note": "Cost Per Class (HCLM tuition page)", "source_url": "https://hclm.utdallas.edu/admissions/tuition-and-financial-aid/"},
    {"estimate_id": "utd-ms-hclm-total", "basis": "total_program", "amount": 38628, "credits": 36, "note": "Total Program Cost (36 credits, on-campus)", "source_url": "https://hclm.utdallas.edu/admissions/tuition-and-financial-aid/"}
  ]
}
```

**`get_admission_deadlines("unthsc-mha-online")`**
```json
{
  "program_id": "unthsc-mha-online",
  "admissions_model": "fixed deadlines; reviewed once complete and verified by SOPHAS",
  "deadlines": [
    {"deadline_id": "unthsc-mha-online-fall", "term": "fall", "cycle_label": "Fall enrollment", "application_opens": null, "priority_deadline": null, "close_date": "July 1", "status": "open", "source_url": "https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html"},
    {"deadline_id": "unthsc-mha-online-spring", "term": "spring", "cycle_label": "Spring enrollment", "application_opens": null, "priority_deadline": null, "close_date": "Dec. 1", "status": "open", "source_url": "https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html"}
  ]
}
```

**`compare_programs(["utd-ms-hclm","unt-ms-hsa","unthsc-mha-online"], ["credits","cost","start_dates","deadlines"])`**
```json
{
  "comparison_id": "cmp-7f3a",
  "generated_at": "2026-01-15T14:10:33Z",
  "programs": [
    {"program_id": "utd-ms-hclm", "name": "MS in Healthcare Leadership and Management", "institution": "UT Dallas (JSOM)"},
    {"program_id": "unt-ms-hsa", "name": "MS in Health Services Administration", "institution": "University of North Texas (PAHS/RHS)"},
    {"program_id": "unthsc-mha-online", "name": "MHA – Online", "institution": "UNT Health (TCOM)"}
  ],
  "dimensions": ["credits", "cost", "start_dates", "deadlines"],
  "rows": [
    {"dimension": "credits", "values": {"utd-ms-hclm": "36 semester credit hours", "unt-ms-hsa": "39 credit hours (13 courses)", "unthsc-mha-online": "48 credit hours"}},
    {"dimension": "cost", "values": {"utd-ms-hclm": "$38,628 total ($4,292/class)", "unt-ms-hsa": "~$18K TX resident tuition & fees", "unthsc-mha-online": "See Office of Student Finance; ~$174 Board Authorized + $510 Board Designated + $18 Academic Resources per semester"}},
    {"dimension": "start_dates", "values": {"utd-ms-hclm": "Fall, Spring, Summer", "unt-ms-hsa": "Next start Jan 11, 2027; Summer/Fall/Spring", "unthsc-mha-online": "Fall and Spring; 8-week terms"}},
    {"dimension": "deadlines", "values": {"utd-ms-hclm": "Priority: Fall May 1 / Spring Oct 1 / Summer Mar 1", "unt-ms-hsa": "Rolling; Fall 2026 closes Aug 1, 2026", "unthsc-mha-online": "Fall Jul 1 / Spring Dec 1"}}
  ]
}
```

**`save_research_note("unthsc-mha-online", "accreditation", "CAHME accredited (7-year re-accreditation)", "https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html")`**
```json
{
  "note_id": "note-91c2",
  "program_id": "unthsc-mha-online",
  "dimension": "accreditation",
  "finding": "CAHME accredited (7-year re-accreditation)",
  "source_url": "https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html",
  "created_at": "2026-01-15T14:12:01Z"
}
```
Error example: `{"error": "source_not_fetched", "message": "Fetch https://www.unthealth.edu/tcom/public-health/master-of-health-administration.html before citing it in a note."}`

**Sources cited inline throughout** — every entity field, rule, reference row, and response example above traces to one of: [UTD 2025 catalog](https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management), [UTD HCLM tuition](https://hclm.utdallas.edu/admissions/tuition-and-financial-aid/), [UTD JSOM MS admission](https://jindal.utdallas.edu/admission-requirements/masters/), [UTD JSOM program page](https://jindal.utdallas.edu/healthcare-management/ms-healthcare-management/), [UNT online MS-HSA](https://online.unt.edu/programs/graduate/health-services-administration.html), [UNT PAHS MS-HSA](https://pahs.unt.edu/academics/health-services-admin-ms.html), [UNT.edu MS-HSA](https://www.unt.edu/academics/programs/health-services-administration-masters.html), [UNT catalog](https://catalog.unt.edu/preview_program.php?catoid=39&poid=20857&returnto=4523), [UNTHSC online MHA](https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html), [UNTHSC MHA 2026-27](https://www.unthealth.edu/tcom/public-health/mha-master-health-administration-online-2026-2027.html), [UNTHSC MHA Online tuition](https://www.unthealth.edu/tuition-and-fees/tcom-tuition-and-fees/cph-master-of-health-administration-online-year-1.html), [UNTHSC newsroom](https://www.unthealth.edu/newsroom/story/hscs-mha-online-program-ranked-as-one-of-the-best-in-texas-by-edumed-org.html).