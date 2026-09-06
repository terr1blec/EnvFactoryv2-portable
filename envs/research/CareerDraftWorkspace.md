# Career Draft Workspace — Resume Templates + LinkedIn Drafting for a Healthcare Operations Leader

## 1. Direction
A single-profile career document workspace: one JSON Resume–standard profile drives ATS-friendly resume documents (templates + deterministic leadership reframing) and LinkedIn drafting tools (headline, About, and Posts-API-shaped post drafts with real character limits and lifecycle states), purpose-built to reframe 30+ years of clinic operations, EHR, budget optimization, and staff wellness experience for a regional leadership move. This is the first environment in the catalogue; it fills the job-search/document-workspace domain with a faithfully reproduced combination of the JSON Resume standard, the LinkedIn Profile/Posts APIs, and ATS-optimization practice.

## 2. Overview
The workspace holds one **career profile** (a JSON Resume v1.0.0 `resume.json` object — the single source of truth), from which the user can produce multiple **resume documents** instantiated from **resume templates** (ATS-friendly layout catalogs), and a set of **LinkedIn artifacts**: a **LinkedIn profile draft** (headline ≤ 220 chars, About ≤ 2,600 chars, per-role experience descriptions ≤ 2,000 chars, ≤ 50 skills) and **LinkedIn post drafts** that mirror the LinkedIn Posts API schema and lifecycle (`DRAFT → PUBLISH_REQUESTED → PUBLISHED | PUBLISH_FAILED`). A **job description** store plus an **ATS scan** tool produces Jobscan-style match reports (match score, missing keywords, formatting flags). All LinkedIn text fields are validated against LinkedIn's real character limits; all resume data is validated against the JSON Resume schema; post publishing uses the Posts API request/response shapes verbatim. Sources: [JSON Resume schema](https://jsonresume.org/schema/), [LinkedIn Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api), [LinkedIn Profile API](https://learn.microsoft.com/en-us/linkedin/shared/integrations/people/profile-api), [Google Docs document structure](https://developers.google.com/workspace/docs/api/concepts/structure), [Jobscan ATS keyword guide](https://www.jobscan.co/blog/top-resume-keywords-boost-resume/) and [ATS-friendly format checklist](https://www.jobscan.co/blog/20-ats-friendly-resume-templates/), [ResumeAdapter healthcare manager keywords](https://www.resumeadapter.com/blog/healthcare-manager-resume-keywords), [AuthoredUp LinkedIn character limits](https://authoredup.com/blog/linkedin-character-limit), [LinkedIn Talent Blog — profile summaries](https://www.linkedin.com/business/talent/blog/product-tips/linkedin-profile-summaries-that-we-love-and-how-to-boost-your-own).

## 3. Entities
Only entities required by the core use cases (profile → resume → LinkedIn drafting → ATS scan) are listed. All resume-side fields follow the JSON Resume schema v1.0.0 exactly (source: jsonresume.org/schema); LinkedIn-side fields follow the Profile API and Posts API (source: Microsoft Learn) and LinkedIn character limits (source: authoredup.com/blog/linkedin-character-limit).

### 3.1 `profile` (the workspace's single source of truth)
Purpose: canonical career data. Internally a JSON Resume object (`basics`, `work[]`, `education[]`, `skills[]`, `certificates[]`, `awards[]`, `publications[]`, `references[]`) plus a workspace `linkedin` sub-object for drafting. The schema also carries `volunteer[]`, `languages[]`, `interests[]`, `projects[]` — validated if present in an imported payload, but with no dedicated CRUD tools (peripheral for this persona; see excluded operations in §4).

| field | type | constraints / default | description |
|---|---|---|---|
| `basics.name` | string | required, non-empty | Person's name (JSON Resume required field). |
| `basics.label` | string | default `""` | Headline/title line, e.g. "Regional Healthcare Operations Leader". |
| `basics.image`, `basics.email`, `basics.phone`, `basics.url` | string | default `""` | Contact/profile URL fields (JSON Resume). |
| `basics.summary` | string | default `""` | Professional summary paragraph. |
| `basics.location` | object | default `{}` | `{address, postalCode, city, countryCode, region}` (JSON Resume). |
| `basics.profiles` | array | default `[]` | `[{network, username, url}]` — e.g. LinkedIn. |
| `work[]` | array | default `[]` | Entries: `{name, position, url, startDate, endDate, summary, highlights[]}`. Dates `YYYY-MM-DD`; blank `endDate` = current ("Present"). |
| `skills[]` | array | default `[]` | `{name, level, keywords[]}`. |
| `certificates[]` | array | default `[]` | `{name, date, issuer, url}`. |
| `education[]` | array | default `[]` | `{institution, url, area, studyType, startDate, endDate, score, courses[]}`. |
| `awards[]` | array | default `[]` | `{title, date, awarder, summary}`. |
| `publications[]` | array | default `[]` | `{name, publisher, releaseDate, url, summary}`. |
| `references[]` | array | default `[]` | `{name, reference}`. |
| `meta` | object | default `{}` | `{canonical, version, lastModified}` (JSON Resume schema metadata). |
| `linkedin.headline` | string | ≤ 220 chars | LinkedIn headline (source: AuthoredUp). |
| `linkedin.about` | string | ≤ 2,600 chars | LinkedIn About/Summary (source: LinkedIn Talent Blog — "2,600 characters max"). |
| `linkedin.vanity_name` | string | default `""` | Public URL slug: `www.linkedin.com/in/{vanityName}` (source: LinkedIn Profile API). |
| `linkedin.person_id` | string | default `""` | Person ID used to build `urn:li:person:{id}` (source: LinkedIn Profile API). |

### 3.2 `resume_template` (read-only catalog)
Purpose: template reference data; discovered via `list_templates`. Grounded in Jobscan's ATS-friendly format guidance and classic resume formats (source: Jobscan ATS-friendly checklist; resume.io/Zety format families as commonly implemented — the catalog is shipped reference data, §6).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | string | unique | e.g. `ats_chronological`, `executive`. |
| `name` | string | — | Display name. |
| `target` | string | — | Audience: `ats`, `executive`, `functional`, `career_change`. |
| `section_order` | array[string] | — | Ordered JSON Resume sections, e.g. `["basics","work","education","skills","certificates"]`. |
| `layout` | object | — | ATS anatomy: `{columns: 1, tables: false, fonts: ["Calibri","Arial"], body_pt: "10-12", headers_pt: "14-16"}` (source: Jobscan 5-point checklist). |
| `notes` | string | — | Usage guidance. |

### 3.3 `resume_document`
Purpose: an instantiated resume. Resource shape follows the Google Docs API document resource (`documentId`, `title`, `revisionId`) with body content as an ordered set of structural elements (source: developers.google.com/workspace/docs/api/concepts/structure — `document: { title: …, revisionId: …, documentId: …, suggestionsViewMode: …, tabs: … }`).

| field | type | constraints / default | description |
|---|---|---|---|
| `document_id` | string | auto | `resume_{uuid}`. |
| `title` | string | required | e.g. "2026 Regional Operations Leader — ATS". |
| `template_id` | string | required, from catalog | Template instantiated. |
| `revision_id` | integer | starts 1, +1 per edit | Google Docs-style revision counter. |
| `sections` | object | from template `section_order` | Keyed content per section: `basics`, `summary`, `work` (array of `{work_id, position, company, start_date, end_date, highlights[]}`), `education`, `skills`, `certificates`. |
| `status` | enum | `draft` \| `complete` | Document lifecycle. |
| `created_at` / `updated_at` | timestamp | auto | Audit timestamps. |

### 3.4 `linkedin_profile_draft`
Purpose: the LinkedIn profile side-by-side with the resume, validated against real limits.

| field | type | constraints / default | description |
|---|---|---|---|
| `headline` | string | ≤ 220 | LinkedIn headline. |
| `about` | string | ≤ 2,600 | LinkedIn About. |
| `experience[]` | array | — | `{work_id, title, company, start_date, end_date, location?, description}` — `description` ≤ 2,000 chars per role (source: AuthoredUp "Experience descriptions: 2,000 characters per role"); `location` optional (LinkedIn experience supports location). |
| `skills[]` | array[string] | ≤ 50 skills; each ≤ 80 chars | LinkedIn skill list. |
| `last_checked_at` | timestamp | null | Last `validate_linkedin_profile` run. |

### 3.5 `linkedin_post`
Purpose: a LinkedIn post draft/published post. Schema mirrors the Posts API exactly (source: Microsoft Learn Posts API): `author`, `commentary`, `visibility`, `distribution`, `lifecycleState`, `isReshareDisabledByAuthor`, `content` (optional media/article), `reshareContext`.

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | string | local: `draft:{uuid}`; after publish: `urn:li:share:{id}` or `urn:li:ugcPost:{id}` | Post URN; returned in `x-restli-id` on creation (201). |
| `author` | string | `urn:li:person:{person_id}` | Person URN author. |
| `commentary` | string | ≤ 3,000 chars; required | Post text (source: AuthoredUp post limit 3,000). |
| `visibility` | enum | `PUBLIC` | Only value used here (Posts API enum). |
| `distribution` | object | `{feedDistribution: "MAIN_FEED", targetEntities: [], thirdPartyDistributionChannels: []}` | Feed distribution (Posts API). |
| `lifecycle_state` | enum | `DRAFT` \| `PUBLISH_REQUESTED` \| `PUBLISHED` \| `PUBLISH_FAILED` | `PUBLISHED` is the only value accepted at creation in the real API; `DRAFT` is returned and updatable (source: Posts API lifecycle states). |
| `is_reshare_disabled_by_author` | boolean | `false` | Posts API field. |
| `content` | object | null | Optional `{media: {title, id}}` or `{article: {source, thumbnail, title, description}}` — accepted but not required for text posts. |
| `reshare_context` | object | null | `{parent, root}` — only used for reshares (excluded from tools). |
| `created_at`, `last_modified_at`, `published_at` | epoch ms | auto | Posts API timestamps. |
| `lifecycle_state_info` | object | `{isEditedByAuthor: false}` | Posts API field. |

### 3.6 `job_description`
Purpose: target JD for tailoring and ATS scanning (Jobscan workflow: paste resume + job description → match report; source: jobscan.co).

| field | type | constraints / default | description |
|---|---|---|---|
| `job_description_id` | string | auto | `jd_{uuid}`. |
| `title` / `company` / `region` | string | required | e.g. "Regional Director of Clinic Operations", "Multi-State Health System", "Midwest". |
| `body` | string | required | Full JD text pasted by user. |
| `extracted_keywords[]` | array[string] | computed | Frequency-based JD keywords filtered against the workspace keyword tables (§6). |

### 3.7 `ats_report`
Purpose: result of `scan_resume`. Models Jobscan's Match Report (resume score, missing keywords, formatting issues; source: Jobscan scanner docs/blog).

| field | type | constraints / default | description |
|---|---|---|---|
| `resume_id` / `job_description_id` | string | — | Inputs scanned. |
| `match_score` | integer | 0–100 | % of JD keywords found in resume text. |
| `matched_keywords[]` / `missing_keywords[]` | array[string] | — | Keyword coverage. |
| `formatting_flags[]` | array[string] | — | From Jobscan checklist (e.g. "tables detected", "content in header/footer", "non-web-safe font"). |
| `job_title_present` | boolean | — | Jobscan: including the job title makes candidates **10.6×** more likely to get an interview — surfaced as a flag, not a probability. |

## 4. Tools
29 tools (≤ 30). Every tool either discovers a valid input/identifier (`list_templates`, `get_template`, `get_post`), advances core state (profile/resume/post mutations), verifies an effect (`scan_resume`, `validate_linkedin_profile`, `get_profile`, `get_post`), or provides a recovery path (`delete_resume`, `delete_post`, `update_post_draft` for `PUBLISH_FAILED`).

**Profile management (single source of truth; JSON Resume schema):**
1. `create_profile(name, label="", email="", phone="", url="", summary="", location={}, profiles=[], linkedin={})` — Creates the profile; `basics.name` required (JSON Resume). Optionally accepts a full `resume_json` payload (validates against schema). Returns `{profile_id, profile}`.
2. `get_profile()` — Returns the full profile (JSON Resume object + `linkedin` sub-object). Verifies current state.
3. `update_profile_basics(patch)` — Partial update of `basics` fields. Returns updated basics + validation result.
4. `set_linkedin_profile_fields(headline=None, about=None, vanity_name=None)` — Sets LinkedIn fields; errors if `headline > 220` or `about > 2,600`. Returns fields + char counts.
5. `add_work(name, position, url="", start_date, end_date="", summary="", highlights=[])` — Adds work entry; validates `YYYY-MM-DD` and `endDate ≥ startDate`. Returns `{work_id, entry}`.
6. `update_work(work_id, patch)` — Partial update of a work entry (incl. highlights). Returns updated entry.
7. `remove_work(work_id)` — Removes entry; also removes its linked experience draft. Returns removed entry.
8. `add_skill(name, level="", keywords=[])` — Adds skill. Returns skill.
9. `add_certificate(name, date, issuer, url="")` — Adds certificate. Returns certificate.
10. `add_education(institution, url="", area="", study_type="", start_date="", end_date="", score="", courses=[])` — Adds education entry. Returns entry.
11. `add_accomplishment(kind="award"|"publication", title, date, issuer, url="", summary="")` — Adds an award (`{title,date,awarder,summary}`) or publication (`{name,publisher,releaseDate,url,summary}`). Returns entry.

**Resume documents (Google Docs document resource + template catalog):**
12. `list_templates()` — Returns the template catalog (ids, names, targets, section orders). *Discovers valid template ids.*
13. `get_template(template_id)` — Returns one template's full spec; 404 if unknown.
14. `create_resume(title, template_id, overrides={})` — Instantiates a `resume_document` from the profile using `template.section_order`; `revision_id = 1`; returns `{document_id, title, revision_id, sections}`.
15. `update_resume_section(resume_id, section, content)` — Replaces one section's content; bumps `revision_id`. Returns `{section, revision_id}`.
16. `reframe_highlights(resume_id, work_id=None, highlights=None)` — Deterministic leadership reframe of work highlights (see §5 rules): weak verb → leadership verb, JD-keyword mirroring, metric-gap notes. Returns `{work_id, reframed_highlights[], notes[]}`.
17. `export_resume(resume_id, format="json"|"markdown")` — `json`: schema-validated `resume.json`; `markdown`: ATS-readable plain text with standard section headers ("Work Experience", "Education", "Skills" — Jobscan checklist). Returns `{format, content, validation}`.
18. `delete_resume(resume_id)` — Removes document; idempotent (204-style).

**Job description & ATS scan (Jobscan workflow):**
19. `save_job_description(title, company, region, body)` — Stores JD, extracts keywords. Returns `{job_description_id, extracted_keywords[]}`.
20. `scan_resume(resume_id, job_description_id)` — Produces `ats_report`: match score (0–100), matched/missing keywords, formatting flags, job-title-present flag.

**LinkedIn drafting (Profile API fields + character limits + summary best practices):**
21. `generate_headline(mode="role"|"expertise")` — Rule-based headline candidate(s) ≤ 220 from `basics.label`, top skill categories, tenure (e.g. "Regional Healthcare Operations Leader | EHR & Revenue Cycle Optimization | 30+ Years Multi-Site Clinic Leadership"). Returns candidates with char counts; first 60–70 chars front-loaded per LinkedIn best practice.
22. `generate_about()` — Assembles About draft ≤ 2,600 from `basics.summary`, top accomplishments, and a "Specialties" keyword list + CTA; hook (first ~300 chars) surfaced separately (LinkedIn Talent Blog: first ~300 chars visible before "See more").
23. `validate_linkedin_profile()` — Checks all LinkedIn drafts vs real limits; returns report `{headline: {chars, limit, ok}, about: {...}, experience: [{work_id, chars, limit, ok}], skills: {count, limit, ok}}`.
24. `create_post_draft(commentary, visibility="PUBLIC", feed_distribution="MAIN_FEED", is_reshare_disabled_by_author=false, content=None)` — Creates a post with `lifecycle_state=DRAFT`, `author=urn:li:person:{person_id}`; errors `400 FIELD_LENGTH_TOO_LONG` if `commentary > 3000`. Returns the post object with local `id`.
25. `update_post_draft(post_id, commentary=None, lifecycle_state=None)` — Posts API `PARTIAL_UPDATE` semantics (`patch.$set`); only `commentary` and `lifecycleState` editable here. Returns `204` + refreshed object via AUTHOR view.
26. `publish_post(post_id)` — Transitions DRAFT → `PUBLISH_REQUESTED` → `PUBLISHED` (or `PUBLISH_FAILED` on processing error); assigns `urn:li:share:{id}` + `published_at`, mirrors POST `/rest/posts` with `lifecycleState: PUBLISHED`. Returns post.
27. `list_posts(sort_by="LAST_MODIFIED", count=10, start=0)` — Finder `GET /rest/posts?author={urn}&q=author`; returns `{paging, elements[]}`.
28. `get_post(post_id, view_context="AUTHOR")` — `GET /rest/posts/{urn}?viewContext=AUTHOR`; returns the verbatim Posts API response shape (DRAFT states visible only to author).
29. `delete_post(post_id)` — `DELETE /rest/posts/{urn}`; idempotent 204 (source: "Post deletions are idempotent").

**Excluded source operations (redundant/peripheral for this persona):** LinkedIn `BATCH_GET` posts; reshare/targeted/dark post creation; image/video/article/document/carousels/poll post types and the Images/Videos/Documents upload APIs; Comments/Likes APIs; Audience Counts; Profile API reads of *other* members; Google Docs `documents.batchUpdate`/`insertText` low-level text manipulation (we reuse only the document resource shape); JSON Resume `volunteer/languages/interests/projects` arrays (carried and validated by the schema, no dedicated CRUD); JSON Resume `references` (schema-only).

## 5. State & Rules

**Profile validation (JSON Resume schema v1.0.0; source: jsonresume.org/schema, @jsonresume/schema):**
- `basics.name` is required; all other fields optional.
- All dates are `YYYY-MM-DD`; `endDate` may be blank to mean "current" ("Present" on both resume and LinkedIn); `endDate ≥ startDate` enforced.

**LinkedIn hard limits (source: authoredup.com/blog/linkedin-character-limit; cross-checked hooktide.io, LinkedIn Talent Blog):** headline ≤ 220; About ≤ 2,600; experience description ≤ 2,000 per role; post commentary ≤ 3,000 (exceeding returns `400 FIELD_LENGTH_TOO_LONG`); LinkedIn skill count ≤ 50, each name ≤ 80 chars; article title ≤ 150 (only if `content.article` used). All whitespace/emoji count toward limits. Soft guidance surfaced (not enforced): ~300 chars of About and ~210 (~140 mobile) chars of a post are visible before truncation — the "hook" is generated/checked first.

**Post lifecycle (source: Microsoft Learn Posts API):** `DRAFT → PUBLISH_REQUESTED → PUBLISHED`, with failure to `PUBLISH_FAILED` (editable, then re-publish via `update_post_draft` + `publish_post`). In the real API, `PUBLISHED` is the only `lifecycleState` accepted at creation; the workspace keeps drafts locally in `DRAFT` and transitions on `publish_post`, consistent with the API's AUTHOR `viewContext` which returns `PUBLISHED, DRAFT, PROCESSING` states. `viewContext=READER` returns only published content. Deletion is idempotent (204). Error mapping for post tools follows the Posts API table verbatim: 400 `INVALID_URN_TYPE`, 400 `MISSING_FIELD`, 400 `INVALID_VALUE_FOR_FIELD`, 400 `FIELD_LENGTH_TOO_LONG`, 400 `INVALID_VALUE_BLANK_FIELD`, 401 `EMPTY_ACCESS_TOKEN`, 403 `ACCESS_DENIED`, 404 `NOT_FOUND`, 409 `CONFLICT`, 422 `UNPROCESSABLE_ENTITY`, 429 `TOO_MANY_REQUESTS`, 500 `INTERNAL_SERVER_ERROR`, 503 `SERVICE_UNAVAILABLE`.

**Resume documents:** sections follow the template's `section_order`; every `update_resume_section` increments `revision_id` (Google Docs resource semantics). `export_resume` always re-validates against the schema before returning.

**ATS scan (source: Jobscan scanner + ATS-friendly checklist):** JD keywords = exact phrases and terms in the JD body ranked by frequency and filtered by the §6 keyword tables; `match_score = covered JD keywords / total JD keywords × 100`. Formatting flags from the Jobscan 5-point checklist: single-column layout; no tables/columns/graphics; content not in headers/footers; web-safe fonts (Calibri, Cambria, Georgia, Arial, Helvetica, Times New Roman, Garamond, Tahoma, Verdana); body 10–12 pt, headings 14–16 pt; standard section headers ("Work Experience", "Education", "Skills"); standard bullet glyphs only. Missing job title flagged (10.6× interview claim).

**Reframe rules (`reframe_highlights`; grounded in Jobscan's "action + keyword + result" formula and "mirror the exact phrasing" advice):** For each highlight: (1) replace a weak verb (`managed, handled, oversaw, worked, helped, assisted, responsible for`) with a leadership verb from the §6 verb table; (2) detect domain categories via keyword tables (EHR, clinic ops, budget, staff wellness, compliance, leadership); (3) if a category is detected but the exact JD phrasing isn't present, append the JD keyword phrase naturally; (4) if the highlight contains no number/percent/$, emit a `note` "Add metric (e.g., %, $, FTE count)"; (5) preserve all user-provided metrics verbatim — no fabricated numbers. Output: `{reframed_highlights[], notes[]}`.

**Cross-entity rules:** `remove_work` cascades to the LinkedIn experience draft; `scan_resume` uses the resume document's current sections; `publish_post` requires `linkedin.person_id` to build `urn:li:person:{id}`; `generate_about`'s output is written to `linkedin.about` only when the user calls `set_linkedin_profile_fields` (generation is non-mutating).

## 6. Reference Data
Lookup tables shipped with the environment (10–20 realistic entries each unless noted).

**6.1 `resume_templates`** (ids + section orders; grounded in Jobscan ATS-friendly anatomy and classic formats)
| id | name | target | section_order |
|---|---|---|---|
| `ats_chronological` | ATS Chronological | ats | basics, work, education, skills, certificates |
| `executive_leadership` | Executive Leadership | executive | basics, summary, work, awards, education, skills |
| `functional_skills` | Functional / Skills-Based | career_change | basics, summary, skills, work, education, certificates |
| `combination` | Combination / Hybrid | ats | basics, summary, work, skills, education |
| `healthcare_ops` | Healthcare Operations | ats | basics, summary, work, skills, certificates, awards |
| `one_page_ats` | One-Page ATS | ats | basics, work, skills, education |

**6.2 `leadership_verbs`** (Jobscan "powerful action verbs" style) — `Led, Directed, Drove, Spearheaded, Orchestrated, Optimized, Streamlined, Transformed, Scaled, Standardized, Implemented, Launched, Revitalized, Championed, Aligned, Mentored, Negotiated, Reduced, Improved, Increased`.

**6.3 `weak_verbs` → replacements** — `managed→Led`, `handled→Directed`, `oversaw→Orchestrated`, `worked on→Drove`, `helped→Championed`, `assisted→Supported`, `responsible for→Owned`, `did→Implemented`, `made→Created`, `took part in→Contributed to`.

**6.4 `ehr_systems`** (ResumeAdapter + Jobscan) — `Epic Systems, Cerner (Oracle Health), MEDITECH, Allscripts, athenahealth, eClinicalWorks, NextGen, McKesson, Practice Fusion, Kareo, PatientKeeper, Health Information Exchange (HIE)`.

**6.5 `compliance_frameworks`** (ResumeAdapter) — `HIPAA, HITECH Act, Joint Commission (TJC), NCQA, AAAHC, DNV Healthcare, CMS, Medicare, Medicaid, EMTALA, OSHA, MIPS, ICD-10, CPT Coding`.

**6.6 `clinic_ops_keywords`** (ResumeAdapter + Jobscan) — `Clinical Operations, Patient Flow, Capacity Planning, Throughput Optimization, Length of Stay, Patient Access, Same-Day Scheduling, Referral Management, FTE Management, Workforce Planning, Staff Scheduling, Credentialing, Revenue Cycle Management, Denial Management, Prior Authorization`.

**6.7 `budget_finance_keywords`** (ResumeAdapter finance + Jobscan business) — `Budget Management, Operating Budget, Capital Budget, P&L Management, Cost Containment, Cost Per Case, Variance Analysis, Financial Forecasting, Accounts Receivable, Payer Mix Analysis, Benchmarking, Capital Planning`.

**6.8 `staff_wellness_keywords`** (ResumeAdapter people-management + LinkedIn talent practice) — `Employee Engagement, Staff Retention, Turnover Reduction, Team Building, Performance Management, Succession Planning, Mentoring, Culture Transformation, Organizational Development, Talent Management, Retention Strategies, Recognition Programs`.

**6.9 `leadership_competencies`** (ResumeAdapter leadership/strategy + health-system administrator) — `Strategic Planning, Multi-Site Operations, Change Management, Cross-Functional Leadership, Physician Relations, Stakeholder Management, Board Reporting, System Integration, Merger Integration, Value-Based Care Transformation, Population Health, C-Suite Presentations`.

**6.10 `certifications`** (ResumeAdapter) — `FACHE, CMM, CPHQ, CHAP, Lean Six Sigma (Green Belt), Lean Six Sigma (Black Belt), PMP, CRCR (Certified Revenue Cycle Representative), CPHIMS, CHCIO`.

**6.11 `linkedin_hashtags`** (editorial data; hashtags supported in Posts API commentary via little-text format) — `#HealthcareLeadership #ClinicOperations #EHR #RevenueCycleManagement #StaffWellness #AmbulatoryCare #ValueBasedCare #HealthcareManagement #OperationsLeadership #RegionalLeadership #QualityImprovement #PatientExperience`.

**6.12 `ats_fonts`** (Jobscan) — `Calibri, Cambria, Georgia, Arial, Helvetica, Times New Roman, Garamond, Tahoma, Verdana`.

## 7. Response Examples
Verbatim output contracts from the authoritative sources, for reference and demonstration.

**7.1 Profile payload (JSON Resume v1.0.0 sample, verbatim from jsonresume.org/schema)**
```json
{
  "basics": {
    "name": "John Doe", "label": "Programmer", "image": "",
    "email": "john@gmail.com", "phone": "(912) 555-4321",
    "url": "https://johndoe.com", "summary": "A summary of John Doe…",
    "location": { "address": "2712 Broadway St", "postalCode": "CA 94115", "city": "San Francisco", "countryCode": "US", "region": "California" },
    "profiles": [ { "network": "Twitter", "username": "john", "url": "https://twitter.com/john" } ]
  },
  "work": [ { "name": "Company", "position": "President", "url": "https://company.com",
              "startDate": "2013-01-01", "endDate": "2014-01-01", "summary": "Description…",
              "highlights": ["Started the company"] } ],
  "education": [ { "institution": "University", "area": "Software Development", "studyType": "Bachelor",
                   "startDate": "2011-01-01", "endDate": "2013-01-01", "score": "4.0",
                   "courses": ["DB1101 - Basic SQL"] } ],
  "awards": [ { "title": "Award", "date": "2014-11-01", "awarder": "Company", "summary": "There is no spoon." } ],
  "certificates": [ { "name": "Certificate", "date": "2021-11-07", "issuer": "Company", "url": "https://certificate.com" } ],
  "skills": [ { "name": "Web Development", "level": "Master", "keywords": ["HTML","CSS","JavaScript"] } ]
}
```

**7.2 LinkedIn Profile API — `GET https://api.linkedin.com/v2/me` (verbatim from Microsoft Learn Profile API)**
```json
{
  "firstName": { "localized": { "en_US": "Bob" }, "preferredLocale": { "country": "US", "language": "en" } },
  "localizedFirstName": "Bob",
  "headline": { "localized": { "en_US": "API Enthusiast at LinkedIn" }, "preferredLocale": { "country": "US", "language": "en" } },
  "localizedHeadline": "API Enthusiast at LinkedIn",
  "vanityName": "bsmith",
  "id": "yrZCpj2Z12",
  "lastName": { "localized": { "en_US": "Smith" }, "preferredLocale": { "country": "US", "language": "en" } },
  "localizedLastName": "Smith",
  "profilePicture": { "displayImage": "urn:li:digitalmediaAsset:C4D00AAAAbBCDEFGhiJ" }
}
```
Person URN construction: `urn:li:person:{id}`; public URL: `www.linkedin.com/in/{vanityName}` (source: Profile API).

**7.3 Posts API — create text post (verbatim request from Microsoft Learn)**
```
POST https://api.linkedin.com/rest/posts
{
  "author": "urn:li:organization:5515715",
  "commentary": "Sample text Post",
  "visibility": "PUBLIC",
  "distribution": { "feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": [] },
  "lifecycleState": "PUBLISHED",
  "isReshareDisabledByAuthor": false
}
```
→ `201`; response header `x-restli-id` contains the Post ID, e.g. `urn:li:share:6844785523593134080` or `urn:li:ugcPost:68447855235931240`.

**7.4 Posts API — get post by URN with `viewContext=AUTHOR` (verbatim response)**
```json
{
  "lifecycleState": "PUBLISHED",
  "lastModifiedAt": 1634790968774,
  "visibility": "PUBLIC",
  "publishedAt": 1634790968774,
  "author": "urn:li:organization:5515715",
  "distribution": { "feedDistribution": "NONE", "thirdPartyDistributionChannels": [] },
  "content": { "media": { "id": "urn:li:video:C5F10AQGKQg_6y2a4sQ" } },
  "lifecycleStateInfo": { "isEditedByAuthor": false },
  "isReshareDisabledByAuthor": false,
  "createdAt": 1634790968743,
  "id": "urn:li:ugcPost:6856810298419044352",
  "commentary": "comment on Oct 20",
  "adContext": { "dscStatus": "ACTIVE", "dscAdType": "VIDEO", "isDsc": true, "dscAdAccount": "urn:li:sponsoredAccount:520866471" }
}
```

**7.5 Posts API — find posts by author (verbatim response; `GET /rest/posts?author={urn}&q=author&count=10&sortBy=LAST_MODIFIED`)**
```json
{
  "paging": { "start": 0, "count": 10, "links": [] },
  "elements": [
    { "lifecycleState": "PUBLISHED", "lastModifiedAt": 1634817395768, "visibility": "PUBLIC", "publishedAt": 1634817394721,
      "author": "urn:li:organization:2414183",
      "distribution": { "feedDistribution": "MAIN_FEED", "thirdPartyDistributionChannels": [] },
      "content": {}, "lifecycleStateInfo": { "isEditedByAuthor": false },
      "isReshareDisabledByAuthor": false, "createdAt": 1634817394721,
      "id": "urn:li:share:6856921137721544704", "commentary": "" }
  ]
}
```

**7.6 Posts API — PARTIAL_UPDATE (verbatim request; success = 204)** — headers include `X-RestLi-Method: PARTIAL_UPDATE`:
```json
POST https://api.linkedin.com/rest/posts/{encoded ugcPostUrn|shareUrn}
{
  "patch": { "$set": { "commentary": "Update to the post", "contentCallToActionLabel": "LEARN_MORE" } }
}
```
**7.7 Posts API — error example (verbatim message pattern):** `400 FIELD_LENGTH_TOO_LONG — "{field}" length exceeds the allowed maximum. Reduce the length of the "commentary" or other text fields.` Full table implemented: 400 `INVALID_URN_TYPE / INVALID_URN_ID / MISSING_FIELD / INVALID_VALUE_FOR_FIELD / FIELD_LENGTH_TOO_LONG / INVALID_VALUE_BLANK_FIELD`, 401 `EMPTY_ACCESS_TOKEN`, 403 `ACCESS_DENIED`, 404 `NOT_FOUND`, 409 `CONFLICT`, 422 `UNPROCESSABLE_ENTITY`, 429 `TOO_MANY_REQUESTS`, 500/503.

**7.8 Document resource shape (verbatim from Google Docs API structure page)** — the `resume_document` mirrors this envelope:
```
document: { title: ..., revisionId: ..., documentId: ..., suggestionsViewMode: ..., tabs: ... }
```
Body content = sequence of `StructuralElement`s (`Paragraph`, `Table`, `SectionBreak`, `TableOfContents`); paragraphs contain `ParagraphElement`s (`TextRun`, `AutoText`, `PageBreak`); text indexed by `startIndex`/`endIndex` in UTF-16 code units (source: developers.google.com/workspace/docs/api/concepts/structure).

**7.9 ATS scan output (modeled on Jobscan Match Report)** — example of a real report excerpt (source: Jobscan blog): the report shows a resume score and highlights missing keywords such as `office management`, `patient care`, and `dental care` alongside formatting recommendations. The environment returns `{match_score, matched_keywords[], missing_keywords[], formatting_flags[], job_title_present}`.

**7.10 Reference demonstration of reframe output (keyword-optimized experience bullets, verbatim from ResumeAdapter's healthcare manager example)** — used as the target style for `reframe_highlights`:
```
- Directed clinical operations across 12 ambulatory clinics serving 180,000+ annual patient visits, managing a $28M operating budget and 220 FTEs
- Led Epic EHR implementation and optimization, increasing provider adoption to 98% and reducing documentation time by 25% through workflow optimization
- Achieved 97th percentile HCAHPS scores by implementing patient experience initiatives
- Reduced claim denials by 34% through revenue cycle management optimization, denial management workflow redesign, and staff training on ICD-10 and CPT coding accuracy
- Maintained continuous Joint Commission accreditation readiness ... zero critical findings across three consecutive surveys
- Implemented Lean Six Sigma methodology across all clinics ... reduced patient wait times by 40% and improved throughput by 22%
```