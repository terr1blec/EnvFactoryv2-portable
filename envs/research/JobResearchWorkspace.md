# 1. Direction

A personal **job-research workspace** for Kevin: browse live creative-tech listings by reproducing two real, public job-board APIs (Ashby Posting API for Runway-class AI startups, Greenhouse Job Board API for Figma-class companies), and manage the entire research loop — company shortlist with creative-tech annotations, Chicago/remote/entry-level role flags, versioned resume drafts with tailoring notes, outreach tracking, and a GitHub Pages portfolio scaffold — through faithfully reproduced Notion API and GitHub REST API operations.

# 2. Overview

The environment integrates four authentic public APIs, each reproduced faithfully for the subset of operations the workspace needs:

- **Ashby Job Posting API** (`GET https://api.ashbyhq.com/posting-api/job-board/{org}`) — public, no auth; returns currently published job postings for any Ashby-hosted org (e.g., Runway at `runway-ml`). This is the "browse current listings" source for generative-AI/creative-tech startups [1].
- **Greenhouse Job Board API** (`GET https://boards-api.greenhouse.io/v1/boards/{token}/...`) — public, no auth for reads; returns jobs, full job content, offices, departments for Greenhouse-hosted boards (e.g., Figma at token `figma`). Second "browse current listings" source, and the richest source of job-description content for creative-tech-angle annotation [2].
- **Notion API** — the workspace substrate: databases (Companies shortlist, Roles, Outreach, Resume Drafts), pages (resume templates, portfolio project pages), and blocks (resume sections, outreach bodies, project content). Every workspace record is a Notion page; every schema is a Notion database [3].
- **GitHub REST API** — the portfolio site builder: create the site repo, write the project-page template file, enable GitHub Pages, and verify the published URL [4].

Relationships: listing tools (Ashby/Greenhouse) *discover* real jobs → `Role` records in the workspace link to `Company` records via Notion relations → `Company` records carry the creative-tech annotation and Chicago connection → `ResumeDraft` records link to a target company and a template → `OutreachMessage` records link to a company and track status → the GitHub repo scaffolds the portfolio that publishes the finished project. Companies whose ATS has no public jobs API (Adobe/Workday, Canva/custom, museums) are tracked manually in the workspace with annotations and reference roles, exactly like a real job-tracker product treats non-importable employers.

# 3. Entities

## 3.1 Listing objects (from the real listing APIs)

### JobPosting — Ashby posting API item [1]
Represents one published job on an Ashby job board. Read-only; created by `ashby_get_job_board`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| api_version | string | "1" | — | API version that generated the response |
| title | string | required | — | Job title |
| location | string | nullable | — | Primary location string ("Houston, TX") |
| secondary_locations | list[{location, address{address_locality, address_region, address_country}}] | optional | — | Secondary locations with structured address |
| department | string | optional | — | Job's department ("Product") |
| team | string | optional | — | Immediate team ("Growth") |
| is_listed | boolean | required | — | If false, listing is only reachable via direct link, not the board |
| is_remote | boolean | required | — | Whether the job is remote |
| workplace_type | enum | OnSite\|Remote\|Hybrid | — | Workplace type enum |
| description_html | string | optional | — | HTML description |
| description_plain | string | optional | — | Plain-text description |
| published_at | datetime (ISO 8601) | optional | — | Last published time |
| employment_type | enum | FullTime\|PartTime\|Intern\|Contract\|Temporary | — | Employment type enum |
| address | object{postal_address{address_locality, address_region, address_country}} | optional | — | Structured primary address |
| job_url | string | required | — | Ashby-hosted job page URL |
| apply_url | string | required | — | Ashby apply page URL |
| compensation | object | only when include_compensation=true | null | `compensation_tier_summary`, `scrapeable_compensation_salary_summary`, `compensation_tiers[]`, `summary_components[]` |

### GreenhouseJob — Greenhouse Job Board item [2]
Represents one published job on a Greenhouse board (e.g., Figma). Read-only; created by `greenhouse_list_jobs` / `greenhouse_get_job`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | integer | required | — | Job ID (used for `greenhouse_get_job`) |
| internal_job_id | integer | required | — | Internal job ID |
| title | string | required | — | Job title |
| updated_at | datetime | required | — | Last update time |
| requisition_id | string | nullable | — | Requisition number |
| location | object{id, name} | nullable | — | Primary location ("Remote", "San Francisco") |
| absolute_url | string | required | — | Public job posting URL |
| metadata | list | nullable | — | Custom metadata fields |
| content | string (HTML) | required on detail | — | Full job description HTML |
| departments | list[{id, name}] | required | — | Departments |
| offices | list[{id, name}] | required | — | Offices |
| education | string | nullable | — | Education requirement text |
| employment_type | string | nullable | — | e.g., "Full Time" |

## 3.2 Workspace records (Notion pages; fields = Notion database property definitions) [3]

### Company — the 12–15 company shortlist
Purpose: shortlist + creative-tech annotation + Chicago connection + pipeline status.

| field | type | constraints | default | description |
|---|---|---|---|---|
| name | title | required | — | Company name |
| board_source | select | Ashby\|Greenhouse\|Workday\|Custom\|Manual | — | ATS the company uses |
| board_identifier | rich_text | optional | — | Ashby org slug or Greenhouse board token (e.g., `runway-ml`, `figma`) |
| career_page_url | url | optional | — | Public careers page |
| creative_tech_angle | rich_text | optional | "" | Kevin's annotation of the company's creative-tech positioning |
| chicago_connection | select | Chicago HQ\|Chicago Office\|Remote-friendly\|None | — | Chicago relevance |
| status | select | Researching\|Applied\|Interviewing\|Offer\|Rejected\|Closed | Researching | Pipeline stage |
| website | url | optional | — | Company website |
| notes | rich_text | optional | "" | Free-form notes |
| created_time | created_time | auto | — | When the record was created |

### Role — tracked listing, with Chicago/remote/entry-level flags
Purpose: flag and track specific roles (entry-level data/product, Chicago-friendly, remote).

| field | type | constraints | default | description |
|---|---|---|---|---|
| title | title | required | — | Role title |
| company | relation → Companies | required | — | Owning company |
| source | select | Ashby\|Greenhouse\|Manual | — | Where the listing came from |
| external_url | url | optional | — | Original listing URL (job_url / absolute_url / careers page) |
| location | rich_text | optional | — | Location string |
| workplace | select | OnSite\|Remote\|Hybrid | — | Workplace type |
| employment_type | select | FullTime\|PartTime\|Intern\|Contract\|Temporary | — | Employment type |
| level | select | Entry\|Mid\|Senior\|Intern | — | Seniority |
| function | select | Data\|Product\|Engineering\|Design\|Research\|Marketing\|Other | — | Function |
| flags | multi_select | Chicago-friendly\|Remote\|Entry-level\|Priority | — | Kevin's flag tags |
| posted_date | date | optional | — | Published date |
| compensation | rich_text | optional | — | Salary/comp summary |
| status | select | Saved\|Applied\|Interviewing\|Offer\|Rejected | Saved | Application status |

### OutreachMessage — personalized outreach drafts + tracking
Purpose: draft and track personalized messages per company.

| field | type | constraints | default | description |
|---|---|---|---|---|
| subject | title | required | — | Message subject line |
| company | relation → Companies | required | — | Target company |
| contact_name | rich_text | optional | — | Recipient name |
| contact_channel | select | Email\|LinkedIn | — | Channel |
| status | select | Draft\|Ready to Send\|Sent\|Awaiting Reply\|Replied\|Meeting Booked\|Closed | Draft | Lifecycle status |
| sent_date | date | optional | — | Set when status → Sent |
| body | page blocks | required | — | Message body (paragraph blocks) |
| notes | rich_text | optional | "" | Follow-up notes |

### ResumeDraft — versioned resume drafts with tailoring notes
Purpose: resume drafts derived from a template, versioned, with per-company tailoring notes.

| field | type | constraints | default | description |
|---|---|---|---|---|
| name | title | required | — | e.g., "Kevin-Resume-v1" |
| target_company | relation → Companies | optional | — | Company this draft is tailored to |
| template | select | Data Analyst\|Product\|Creative Technologist | — | Template it derives from |
| version | number | integer ≥ 1 | 1 | Draft version |
| tailoring_notes | rich_text | optional | "" | What was changed for this target |
| status | select | Draft\|In Review\|Final | Draft | Draft status |
| content_blocks | page blocks | required | — | Resume sections (heading/paragraph/bulleted items) |
| created_time / last_edited_time | auto | — | — | Version timestamps |

### PortfolioSite — GitHub Pages portfolio scaffold
Purpose: the lightweight personal site: a repo, the project-page template file, and the Pages configuration.

| field | type | constraints | default | description |
|---|---|---|---|---|
| repo_name | string | required, lowercase | kevin-portfolio | GitHub repo name |
| owner | string | required | — | GitHub username (the authenticated user) |
| description | string | optional | "" | Repo description |
| private | boolean | — | false | Repo visibility |
| default_branch | string | — | main | Default branch |
| html_url | string | auto | — | Repo URL from GitHub response |
| pages_url | string | auto | — | Published site URL (`https://{owner}.github.io/{repo}/`) |
| pages_status | enum | built\|building\|errored | — | Pages build status |

## 3.3 Underlying API object types (simplified for implementation)

- **NotionDatabase** [3]: `object:"database"`, `id`, `parent`, `title[]`, `properties{}` (property type map: title, rich_text, select, multi_select, number, date, url, checkbox, relation, status, created_time), `url`, `created_time`.
- **NotionPage** [3]: `object:"page"`, `id`, `parent{type, [database_id|page_id]}`, `properties{}` (values shaped by property type), `url`, `created_time`, `last_edited_time`, `archived`, `created_by`, `last_edited_by`.
- **NotionBlock** [3]: `object:"block"`, `id`, `type` (paragraph, heading_1/2/3, bulleted_list_item, numbered_list_item, to_do, callout, divider, image, link_to_page…), `{type}: {rich_text[]|…}`, `has_children`.
- **GitHubRepository** [4]: `name`, `full_name`, `owner{login}`, `private`, `description`, `default_branch`, `html_url`, `clone_url`.
- **GitHubFile** [4]: `path`, `sha`, `size`, `html_url`, `download_url`, `content` (base64).
- **GitHubPagesConfig** [4]: `html_url`, `status` (built|building|errored), `cname`, `source{branch, path}`, `custom_404`, `build_type`.

# 4. Tools

Fifteen tools. Every parameter and return shape traces to the cited real endpoint.

## A. Listings — Ashby Job Posting API (source: [1])

### 1. `ashby_get_job_board(org, include_compensation=false)`
- **Use case:** browse current listings from Ashby-hosted creative-tech companies (Runway, OpenAI, Anthropic, etc.).
- **Params:** `org` (string, required — Ashby job-board name, e.g., `runway-ml`); `include_compensation` (boolean, default false).
- **Behavior:** `GET https://api.ashbyhq.com/posting-api/job-board/{org}?includeCompensation={bool}`. Returns all currently published postings; jobs with `isListed=false` are excluded (direct-link only).
- **Returns:** `{apiVersion, jobs: JobPosting[]}`; compensation objects included iff `include_compensation=true`.
- **Errors:** 404 org not found / no board; 400 invalid org or query param; network/rate errors.

## B. Listings — Greenhouse Job Board API (source: [2])

### 2. `greenhouse_list_jobs(board_token, page=1, per_page=100)`
- **Use case:** browse current listings from Greenhouse-hosted companies (Figma, Stripe, Duolingo…).
- **Params:** `board_token` (string, required — e.g., `figma`); `page` (integer, ≥1); `per_page` (integer, 1–100).
- **Behavior:** `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?page={page}&per_page={per_page}`. Returns published jobs with locations, departments, offices; no auth.
- **Returns:** `{jobs: GreenhouseJob[] (summary shape), meta: {total}}`.
- **Errors:** 404 board not found; 400 invalid page/per_page.

### 3. `greenhouse_get_job(board_token, job_id)`
- **Use case:** read a single listing's full HTML content (feeds the creative-tech-angle annotation and role flagging).
- **Params:** `board_token` (string, required); `job_id` (integer, required — from `greenhouse_list_jobs`).
- **Behavior:** `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}`. Returns the full job object including `content` (HTML description).
- **Returns:** `GreenhouseJob` (full shape with content).
- **Errors:** 404 job not found / not on board; 400 invalid id.

## C. Workspace — Notion API (source: [3])

### 4. `notion_search(query, filter_object="page")`
- **Use case:** discover valid identifiers (page/database IDs) for every other workspace tool; orient in the workspace.
- **Params:** `query` (string, required); `filter_object` (enum `page|database|""`, default "page").
- **Behavior:** `POST /v1/search` with `{"query":…, "filter":{"value":…,"property":"object"}}`.
- **Returns:** `{object:"list", results: NotionPage[]|NotionDatabase[], has_more, next_cursor}`.
- **Errors:** 400 invalid filter; 401/403 auth; 429 rate limit.

### 5. `notion_create_database(parent_page_id, title, properties)`
- **Use case:** scaffold the workspace schema (Companies, Roles, Outreach, Resume Drafts databases).
- **Params:** `parent_page_id` (string, required — ID of the workspace home page); `title` (string, required); `properties` (object, required — property-name → type config, e.g., `{"Name":{"title":{}},"Status":{"select":{"options":[…]}}}`).
- **Behavior:** `POST /v1/databases`.
- **Returns:** `NotionDatabase` (with generated `id` and `url`).
- **Errors:** 404 parent page; 400 invalid property types; 409 conflict.

### 6. `notion_query_database(database_id, filter=null, sorts=null, page_size=100, start_cursor=null)`
- **Use case:** browse the shortlist; filter roles by flags (e.g., `level=Entry` AND `function in [Data, Product]`, or `flags contains Remote`).
- **Params:** `database_id` (string, required); `filter` (object, optional — Notion filter, e.g., `{"property":"function","select":{"equals":"Data"}}`); `sorts` (list, optional); `page_size` (integer ≤100); `start_cursor` (string, optional — pagination).
- **Behavior:** `POST /v1/databases/{database_id}/query`. Archived pages are excluded from results.
- **Returns:** `{object:"list", results: NotionPage[], has_more, next_cursor}`.
- **Errors:** 404 database; 400 invalid filter/sort.

### 7. `notion_create_page(parent_type, parent_id, properties, children=[])`
- **Use case:** add a Company/Role/Outreach/ResumeDraft record; create a portfolio project page or resume template page.
- **Params:** `parent_type` (enum `database_id|page_id`, required); `parent_id` (string, required); `properties` (object, required — values per schema); `children` (list of blocks, optional — initial content, max 100 per call).
- **Behavior:** `POST /v1/pages`.
- **Returns:** `NotionPage` (with `id` and `url`).
- **Errors:** 404 parent; 400 invalid properties (e.g., relation target missing); 409.

### 8. `notion_update_page(page_id, properties=null, archived=null)`
- **Use case:** update creative-tech annotations, flags, statuses (Company/Role/Outreach/ResumeDraft); archive (recovery path: mark deleted).
- **Params:** `page_id` (string, required); `properties` (object, optional); `archived` (boolean, optional — `{"archived":true}` deletes).
- **Behavior:** `PATCH /v1/pages/{page_id}`.
- **Returns:** `NotionPage` (updated).
- **Errors:** 404 page; 400 invalid property values.

### 9. `notion_get_page(page_id)`
- **Use case:** verify an effect (confirm a record was created/updated).
- **Params:** `page_id` (string, required).
- **Behavior:** `GET /v1/pages/{page_id}`.
- **Returns:** `NotionPage`.
- **Errors:** 404 page.

### 10. `notion_get_block_children(block_id, start_cursor=null)`
- **Use case:** read resume/outreach/project content (needed to copy a template into a new draft or project page).
- **Params:** `block_id` (string, required); `start_cursor` (string, optional).
- **Behavior:** `GET /v1/blocks/{block_id}/children`.
- **Returns:** `{object:"list", results: NotionBlock[], has_more, next_cursor}`.
- **Errors:** 404 block; 400 invalid cursor.

### 11. `notion_append_block_children(block_id, children)`
- **Use case:** write resume sections, outreach message bodies, project-page content.
- **Params:** `block_id` (string, required); `children` (list of blocks, required, max 100 per call).
- **Behavior:** `PATCH /v1/blocks/{block_id}/children` (appends to the end of the block's children).
- **Returns:** `{object:"list", results: NotionBlock[] (created blocks)}`.
- **Errors:** 400 invalid block payload / too many children; 404 parent.

## D. Site builder — GitHub REST API (source: [4])

### 12. `github_create_repo(name, description="", private=false, auto_init=true)`
- **Use case:** scaffold the portfolio site repository.
- **Params:** `name` (string, required, lowercase); `description` (string); `private` (boolean); `auto_init` (boolean, default true — creates initial commit so a default branch exists before file writes).
- **Behavior:** `POST /user/repos` (authenticated user).
- **Returns:** `GitHubRepository`.
- **Errors:** 422 name conflict/invalid; 401/403 auth.

### 13. `github_create_or_update_file(repo, path, content, message, sha=null)`
- **Use case:** write the site's `index.html` and the `project-template.html` project-page template.
- **Params:** `repo` (string, required, `owner/name`); `path` (string, required); `content` (string, required, plain text — API base64-encodes); `message` (string, required — commit message); `sha` (string, optional — required to update an existing file).
- **Behavior:** `PUT /repos/{owner}/{repo}/contents/{path}`; creates or updates the file in a new commit.
- **Returns:** `GitHubFile` (with new `sha`).
- **Errors:** 404 repo/path; 409 sha mismatch on update; 422 invalid content.

### 14. `github_enable_pages(repo, source_branch="main", source_path="/")`
- **Use case:** publish the portfolio piece.
- **Params:** `repo` (string, required); `source_branch` (string, default "main"); `source_path` (string, default "/").
- **Behavior:** `POST /repos/{owner}/{repo}/pages` — enables GitHub Pages from the branch/path source. Requires the branch to exist (guaranteed by `auto_init`).
- **Returns:** `GitHubPagesConfig` (201 created) — or 409 if already enabled.
- **Errors:** 404 repo; 409 Pages already enabled; 422 branch missing.

### 15. `github_get_pages(repo)`
- **Use case:** verify the published site URL and build status.
- **Params:** `repo` (string, required).
- **Behavior:** `GET /repos/{owner}/{repo}/pages`.
- **Returns:** `GitHubPagesConfig` with `html_url` and `status` (`built|building|errored`).
- **Errors:** 404 Pages not enabled.

**Excluded source operations (peripheral/redundant for the core use cases):** Ashby's full recruiting API (`job.create`, `job.list`, `job.search`, `jobPosting.list`, `jobBoard.list` — key-protected admin surface) [1]; Greenhouse `offices`/`departments`/`questions`/application-submission endpoints (thin getters already represented inside job objects, or the apply flow, which is out of scope — Kevin researches, he does not apply through this workspace) [2]; Notion user/comments/relations APIs and full block CRUD beyond children (not needed by the workflow) [3]; GitHub gists/issues/pulls/deployments (peripheral to a static portfolio) [4].

# 5. State & Rules

## Resource lifecycles

- **Company status** (`Researching → Applied → Interviewing → Offer → Rejected → Closed`): `Applied` is only set when at least one linked Role has status `Applied`; `Closed` is terminal.
- **Role status** (`Saved → Applied → Interviewing → Offer → Rejected`): `Applied`/`Interviewing`/`Offer`/`Rejected` mirror the outreach/application pipeline; a Role can be `Saved` with no application.
- **OutreachMessage lifecycle** (`Draft → Ready to Send → Sent → Awaiting Reply → Replied → Meeting Booked → Closed`): `sent_date` is written when status transitions to `Sent`; `Replied` requires the reply captured in `notes`; `Closed` is terminal (won/lost/ghosted).
- **ResumeDraft versioning**: version 1 is created by copying the template's `content_blocks` into a new page (`notion_get_block_children` on the template + `notion_create_page` + `notion_append_block_children`); each new version duplicates the current draft's blocks, increments `version`, and is an immutable snapshot — prior versions are never mutated in place. `tailoring_notes` records what changed for the target company.

## Cross-entity rules

- **Relation integrity (Notion)**: a `Role`'s `company` relation must point to an existing `Company` page; an `OutreachMessage`'s `company` must exist; `ResumeDraft.target_company` is optional but, when set, must exist. Create Companies before Roles/Outreach.
- **Flag computation** (curated by the agent per listing, guided by `JobPosting`/`GreenhouseJob` fields): `Chicago-friendly` iff location contains Chicago/IL or workplace is Remote/Hybrid and the company is US-remote; `Remote` iff workplace=Remote or `is_remote=true`; `Entry-level` iff `level=Entry` or `employment_type=Intern`; `Priority` is Kevin's manual tag. Function `Data|Product` comes from department/title heuristics (e.g., department "Product", title containing "Data").
- **Ashby rules** [1]: `is_listed=false` jobs never appear in board responses; `workplace_type ∈ {OnSite, Remote, Hybrid}`; `employment_type ∈ {FullTime, PartTime, Intern, Contract, Temporary}`; compensation data present only when `include_compensation=true`.
- **Greenhouse rules** [2]: responses paginate with `page`/`per_page` (max 100) and `meta.total`; `content` is raw HTML and must be sanitized before display; job IDs from the list are valid inputs to `greenhouse_get_job`.
- **Notion rules** [3]: database properties must be defined via `notion_create_database` before pages are created against the database; archived pages (`PATCH /v1/pages/{id}` with `archived:true`) are excluded from database query results (the environment's deletion + recovery path); block payloads per call are capped at 100 children.
- **Site scaffold ordering (GitHub)** [4]: `github_create_repo` (with `auto_init=true`) → `github_create_or_update_file` for `index.html` and `project-template.html` → `github_enable_pages` → `github_get_pages` to verify. Pages build is asynchronous: `status` may be `building` immediately after enabling, converging to `built` (or `errored`).

## Temporal rules

- Listings are seed-time snapshots of each board; `published_at`/`updated_at` are preserved so Kevin can see recency, but the environment does not live-refresh.
- Outreach `sent_date` is the only time-triggered field; the agent uses it to surface follow-ups (e.g., "Awaiting Reply" > 7 days → suggest follow-up note).

# 6. Reference Data

All slugs/tokens resolve to the pattern shown; the confirmed ones were observed during research (`figma` → `job-boards.greenhouse.io/figma` [5]; `runway-ml` → `jobs.ashbyhq.com/runway-ml` [6]). Unverified slugs must be confirmed against each company's careers page at seed time.

**Table 1 — Ashby orgs (board name → company)** [1]
| board name | company | notes |
|---|---|---|
| runway-ml | Runway | confirmed; generative AI video [6] |
| openai | OpenAI | verify slug at seed |
| anthropic | Anthropic | verify slug at seed |
| elevenlabs | ElevenLabs | voice AI |
| linear | Linear | product/dev tools |
| notion | Notion | workspace AI |
| descript | Descript | AI video/audio editor |
| luma-ai | Luma AI | 3D/video gen AI |
| synthesia | Synthesia | AI video avatars |
| scale-ai | Scale AI | AI data |

**Table 2 — Greenhouse boards (token → company)** [2]
| token | company | notes |
|---|---|---|
| figma | Figma | confirmed [5] |
| stripe | Stripe | verify |
| duolingo | Duolingo | verify |
| mozilla | Mozilla | verify |
| reddit | Reddit | verify |
| pinterest | Pinterest | verify |
| airbnb | Airbnb | verify |
| gitlab | GitLab | verify |
| datadog | Datadog | verify |
| dropbox | Dropbox | verify |

**Table 3 — Companies shortlist (15 seed records)** — `Company` records
| name | board_source | board_identifier | chicago_connection | creative_tech_angle (seed) |
|---|---|---|---|---|
| Adobe (Firefly) | Workday | — | Remote-friendly | Generative AI image/video (Firefly) inside Creative Cloud |
| Figma | Greenhouse | figma | Remote-friendly | Collaborative design + AI design tooling |
| Canva | Custom | — | Remote-friendly | Accessible design platform, AI-powered Magic Studio |
| Runway | Ashby | runway-ml | Remote-friendly | Generative video models (Gen-3/Gen-4) + creative tools |
| Notion | Ashby | notion | Remote-friendly | AI workspace + docs as creative canvas |
| Linear | Ashby | linear | Remote-friendly | Product/dev tooling with AI triage |
| OpenAI | Ashby | openai | Remote-friendly | Foundation models + creative applications (Sora, DALL·E) |
| Anthropic | Ashby | anthropic | Remote-friendly | AI safety + Claude for creative workflows |
| ElevenLabs | Ashby | elevenlabs | Remote-friendly | Voice/sound AI for media |
| Descript | Ashby | descript | Remote-friendly | AI video/podcast editing |
| Luma AI | Ashby | luma-ai | Remote-friendly | 3D capture + Dream Machine video |
| Synthesia | Ashby | synthesia | Remote-friendly | AI video avatars for enterprise |
| Art Institute of Chicago | Manual | — | Chicago HQ | Digital collections, museum tech, creative education [7] |
| The Field Museum | Manual | — | Chicago HQ | Museum informatics, exhibitions technology |
| Museum of Science and Industry | Manual | — | Chicago HQ | Interactive exhibits, ed-tech, visitor data |

**Table 4 — Resume templates (4)** — pages under a "Resume Templates" page; each defines section blocks (heading + paragraphs + bulleted list items)
| template | target functions | headline sections |
|---|---|---|
| Data Analyst | Data | Summary; Skills; Data Projects (SQL/Python/Tableau); Experience; Education |
| Product | Product | Summary; Product Experience; Metrics & Impact; Tools; Education |
| Product Data Analyst | Data, Product | Summary; Analysis & Product Projects; Tech Stack; Experience; Education |
| Creative Technologist | Design, Data, Product | Summary; Creative-Tech Projects; Art/Tech Collaborations; Skills; Education |

**Table 5 — Sample flagged roles (seed `Role` records; illustrative titles sourced from each board/career site at seed time)**
| title | company | level | function | flags |
|---|---|---|---|---|
| Data Analyst | Figma | Entry | Data | Remote, Entry-level |
| Product Analyst | Runway | Entry | Product | Remote, Entry-level |
| Associate Product Manager | Canva | Entry | Product | Remote, Entry-level |
| Data Analyst, Digital Experience | Art Institute of Chicago | Entry | Data | Chicago-friendly, Entry-level |
| Museum Data Analyst | The Field Museum | Entry | Data | Chicago-friendly, Entry-level |
| Junior Data Analyst | Museum of Science and Industry | Entry | Data | Chicago-friendly, Entry-level |
| Business Intelligence Analyst | Duolingo | Entry | Data | Remote, Entry-level |
| Data Analyst, Growth | OpenAI | Entry | Data | Remote, Entry-level |
| Product Operations Analyst | Runway | Entry | Product | Remote, Entry-level |
| Junior Product Analyst | Notion | Entry | Product | Remote, Entry-level |

**Table 6 — Project-page template (GitHub file `project-template.html`)** — HTML scaffold with placeholders: hero `<h1>` project title; subtitle; tech-stack `<ul>`; 2–3 paragraph summary sections; metrics `<dl>` (outcome numbers); gallery `<figure>` image placeholders; external links. `index.html` links to each published project page. Source: GitHub Pages static-site pattern [4].

# 7. Response Examples

### A. Ashby job board — verbatim shape from the official docs [1]
`GET https://api.ashbyhq.com/posting-api/job-board/{JOB_BOARD_NAME}?includeCompensation=true`
```json
{
  "apiVersion": "1",
  "jobs": [
    {
      "title": "Product Manager",
      "location": "Houston, TX",
      "secondaryLocations": [
        {
          "location": "San Francisco",
          "address": {
            "addressLocality": "San Francisco",
            "addressRegion": "California",
            "addressCountry": "USA"
          }
        }
      ],
      "department": "Product",
      "team": "Growth",
      "isListed": true,
      "isRemote": true,
      "workplaceType": "Remote",
      "descriptionHtml": "<p>Join our team</p>",
      "descriptionPlain": "Join our team",
      "publishedAt": "2021-04-30T16:21:55.393+00:00",
      "employmentType": "FullTime",
      "address": {
        "postalAddress": {
          "addressLocality": "Houston",
          "addressRegion": "Texas",
          "addressCountry": "USA"
        }
      },
      "jobUrl": "https://jobs.ashbyhq.com/example_job",
      "applyUrl": "https://jobs.ashbyhq.com/example/apply"
    }
  ],
  "compensation": {
    "compensationTierSummary": "$81K – $87K • 0.5% – 1.75% • Offers Bonus",
    "scrapeableCompensationSalarySummary": "$81K - $87K",
    "compensationTiers": [
      {
        "id": "cedc8928-e850-47e8-a510-e412f61d068a",
        "tierSummary": "Estimated based on experience $81K – $87K • 0.5% – 1.75% • Offers Bonus",
        "title": "Zone A",
        "additionalInformation": null,
        "components": [
          {
            "id": "5c8de1b0-52d6-41d7-8ae3-671ee74c745a",
            "summary": "Estimated based on experience $81K – $87K",
            "compensationType": "Salary",
            "interval": "1 YEAR",
            "currencyCode": "USD",
            "minValue": 81000,
            "maxValue": 87000
          }
        ]
      }
    ],
    "summaryComponents": [
      {
        "compensationType": "Salary",
        "interval": "1 YEAR",
        "currencyCode": "USD",
        "minValue": 81000,
        "maxValue": 87000
      }
    ]
  }
}
```

### B. Greenhouse job list — faithful shape per Job Board API docs [2]
`GET https://boards-api.greenhouse.io/v1/boards/figma/jobs`
```json
{
  "jobs": [
    {
      "id": 5790585004,
      "internal_job_id": 5790585004,
      "title": "Manager, Product Design",
      "updated_at": "2024-05-01T14:00:00-04:00",
      "requisition_id": null,
      "location": { "id": 1785956004, "name": "San Francisco" },
      "absolute_url": "https://job-boards.greenhouse.io/figma/jobs/5790585004",
      "metadata": null,
      "content": "<h2>About the role</h2><p>We are looking for…</p>",
      "departments": [ { "id": 4405190004, "name": "Design" } ],
      "offices": [ { "id": 456, "name": "San Francisco" } ],
      "education": "Bachelor's degree",
      "employment_type": "Full Time"
    }
  ],
  "meta": { "total": 12 }
}
```

### C. Notion query database — faithful shape per API reference [3]
`POST /v1/databases/{database_id}/query` with filter `{"property":"status","select":{"equals":"Researching"}}`
```json
{
  "object": "list",
  "results": [
    {
      "object": "page",
      "id": "c8f1a2b3-4d5e-4f6a-8b7c-9d0e1f2a3b4c",
      "created_time": "2025-01-10T15:30:00.000Z",
      "last_edited_time": "2025-01-12T09:00:00.000Z",
      "created_by": { "object": "user", "id": "user-id-1" },
      "last_edited_by": { "object": "user", "id": "user-id-1" },
      "cover": null,
      "icon": null,
      "parent": { "type": "database_id", "database_id": "db-company" },
      "archived": false,
      "properties": {
        "Name": { "id": "title", "type": "title", "title": [ { "type": "text", "text": { "content": "Runway" }, "plain_text": "Runway" } ] },
        "Creative-Tech Angle": { "id": "abc1", "type": "rich_text", "rich_text": [ { "type": "text", "text": { "content": "Generative video models (Gen-3/Gen-4) + creative tools" }, "plain_text": "Generative video models (Gen-3/Gen-4) + creative tools" } ] },
        "Chicago Connection": { "id": "abc2", "type": "select", "select": { "name": "Remote-friendly", "color": "green" } },
        "Status": { "id": "abc3", "type": "select", "select": { "name": "Researching", "color": "blue" } }
      },
      "url": "https://www.notion.so/Runway-c8f1a2b34d5e4f6a8b7c9d0e1f2a3b4c"
    }
  ],
  "has_more": false,
  "next_cursor": null
}
```

### D. Notion create page — faithful shape per API reference [3]
`POST /v1/pages` with parent `{"database_id":"db-company"}`, properties `{"Name":{"title":[{"text":{"content":"Figma"}}]}}`
```json
{
  "object": "page",
  "id": "f9e0d1c2-b3a4-4c5d-8e6f-7a8b9c0d1e2f",
  "created_time": "2025-01-15T11:00:00.000Z",
  "last_edited_time": "2025-01-15T11:00:00.000Z",
  "parent": { "type": "database_id", "database_id": "db-company" },
  "archived": false,
  "properties": {
    "Name": { "id": "title", "type": "title", "title": [ { "type": "text", "text": { "content": "Figma" }, "plain_text": "Figma" } ] },
    "Board Source": { "id": "b1", "type": "select", "select": { "name": "Greenhouse", "color": "purple" } },
    "Board Identifier": { "id": "b2", "type": "rich_text", "rich_text": [ { "type": "text", "text": { "content": "figma" }, "plain_text": "figma" } ] },
    "Status": { "id": "b3", "type": "select", "select": { "name": "Researching", "color": "blue" } }
  },
  "url": "https://www.notion.so/Figma-f9e0d1c2b3a44c5d8e6f7a8b9c0d1e2f"
}
```

### E. GitHub Pages — faithful shape per REST API docs [4]
`GET /repos/{owner}/{repo}/pages`
```json
{
  "html_url": "https://kevinl.github.io/kevin-portfolio/",
  "status": "built",
  "cname": null,
  "protected_domain_state": null,
  "pending_domain_unverified_at": null,
  "source": { "branch": "main", "path": "/" },
  "custom_404": false,
  "html_url_pending": null,
  "build_type": "legacy"
}
```

---
**Sources**
1. Ashby Job Postings API — https://developers.ashbyhq.com/docs/public-job-posting-api (fields, enums, request/response verbatim; also https://developers.ashbyhq.com/reference for the excluded admin endpoints)
2. Greenhouse Job Board API — https://developers.greenhouse.io/job-board.html (endpoints `jobs`, `jobs/{id}`, pagination, response shape)
3. Notion API reference — https://developers.notion.com/reference (Post search, Create database, Query database, Create page, Patch page, Get block children, Patch block children)
4. GitHub REST API — https://docs.github.com/en/rest (Create a repository; Create or update file contents; Create a GitHub Pages site; Get information about a GitHub Pages site)
5. Figma careers on Greenhouse (observed) — https://job-boards.greenhouse.io/figma/jobs/5790585004 ("Powered by Greenhouse", Manager, Product Design at Figma)
6. Runway on Ashby (observed) — https://jobs.ashbyhq.com/runway-ml (Runway open positions)
7. Art Institute of Chicago careers (observed) — https://www.artic.edu/employment; Adobe careers on Workday (observed) — https://adobe.wd5.myworkdayjobs.com/external_experienced; Canva careers (observed) — https://www.lifeatcanva.com/en/jobs/