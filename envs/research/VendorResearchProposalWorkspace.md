# 1. Direction

A **vendor-research + proposal-drafting workspace** for a P&C insurance carrier evaluating AI claims-triage platforms (Shift Technology, Tractable, CCC Intelligent Solutions) on triage accuracy, Xactimate/claims-system integration, and pricing — with live web access (SerpAPI-shaped search, Jina-Reader-shaped page fetch) and a one-page business-case drafting area wired to internal Q2 cycle-time and reopen-rate metrics. This is the first environment in the catalogue; it fills the "research-to-deliverable" B2B procurement gap (vendor intelligence → evidence-backed business case) rather than the consumer/e-commerce domains that typically dominate tool-use benchmarks.

# 2. Overview

The agent plays a claims-operations analyst at a mid-size auto-property carrier preparing an **AI-driven claim triage pilot proposal** for a Q3 start. The workspace has two coupled halves:

- **Research workspace (live web)**: `web_search` reproduces SerpAPI's Google organic-results JSON; `fetch_webpage` reproduces Jina AI Reader (`r.jina.ai`) markdown extraction. The analyst researches the three vendors, saves evidence-backed `Finding`s per comparison dimension, and renders a `compare_vendors` table.
- **Proposal workspace**: `get_metrics` exposes internal Q2 KPIs (`cycle_time_days`, `reopen_rate_pct`) with industry benchmarks; `create_proposal` instantiates a one-page business case whose nine sections follow the Digital Preservation Coalition's business-case template; the analyst fills sections, snapshots metrics, shortlists vendors, and submits.

Core resources: **Vendor** (read-only reference data), **Finding** (persistent, evidence-constrained), **Metric** (reference data), **Proposal** (stateful deliverable). The workflow contract is: *search → fetch → note → compare → draft → submit*.

# 3. Entities

Only entities required by the core use cases. Types: `str`, `int`, `float`, `bool`, `list`, `dict`, `enum`.

### 3.1 Vendor (read-only reference data; seeded for the 3 target vendors)

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | str slug | enum: `shift_technology`, `tractable`, `ccc_intelligent_solutions` | — | Stable id used by all tools. |
| `name` | str | required | — | Legal/display name. |
| `hq` | str | required | — | Headquarters. |
| `founded_year` | int | 1980–2025 | — | Founding year. |
| `status` | str | required | — | `private` / `public`; ticker if public. |
| `website` | str URL | https | — | Primary site. |
| `segments` | list[str] | subset of `auto_apd`, `property`, `fraud`, `claims_ops`, `underwriting` | — | Lines/systems served. |
| `products` | list[dict] | each: `{name, description, segment}` | — | Real product names from vendor sites. |
| `published_impact` | list[dict] | each: `{label, value, source_url}` | — | Vendor-published performance claims (verbatim, with source). |
| `integration_facts` | list[dict] | each: `{system, fact, source_url}` | — | Documented system integrations. |
| `pricing_model` | str | required | — | Commercial model as publicly documented. |
| `triage_accuracy_claims` | list[dict] | each: `{claim, source_url}` | — | Accuracy/quality claims; *not* normalized — see Rules. |

### 3.2 Finding (persistent, agent-created)

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | str | auto `fnd_<uuid8>` | — | Primary key. |
| `vendor_id` | str | must be a tracked Vendor | — | Subject vendor. |
| `dimension` | enum | `triage_accuracy` \| `integration` \| `pricing` \| `deployment` \| `general` | — | Comparison axis (user-given dimensions map to these). |
| `claim` | str | 1–300 chars | — | Analyst's synthesized claim. |
| `evidence_quote` | str | required | — | Verbatim quote from the source page. |
| `source_url` | str URL | must have prior provenance (see Rules 4.2) | — | URL the evidence came from. |
| `confidence` | enum | `high` \| `medium` \| `low` | `medium` | Source strength. |
| `created_at` | datetime | auto | now | Timestamp. |

### 3.3 Metric (read-only reference data)

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `name` | enum | `cycle_time_days`, `reopen_rate_pct` | — | KPI id. |
| `period` | str | regex `^Q[1-4] \d{4}$`, seeded: `Q2 2024`, `Q1 2025`, `Q2 2025` | — | Quarter. |
| `definition` | str | required | — | KPI definition (real sources). |
| `carrier_value` | float | required | — | Carrier internal value (simulated, consistent with benchmarks). |
| `benchmark_value` | float\|null | required | — | Industry benchmark where published, else null. |
| `benchmark_source` | str | required | — | Publisher/URL of benchmark. |
| `target` | float | required | — | Pilot success target. |
| `unit` | str | `days` \| `%` | — | Unit. |

### 3.4 Proposal (stateful deliverable)

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | str | auto `prp_<uuid8>` | — | Primary key. |
| `title` | str | required | — | Proposal title. |
| `template` | str | enum: `one_page_business_case` | `one_page_business_case` | Template id. |
| `status` | enum | `draft` \| `in_review` \| `approved` | `draft` | Lifecycle state. |
| `sections` | dict[str,str] | keys = 9 DPC sections | empty strings | Section → content (word caps in Rules). |
| `shortlist` | list[dict] | each `{vendor_id, position}`; position enum `recommended`\|`alternative` | [] | Vendors recommended in Options. |
| `metric_refs` | list[dict] | each `{metric_name, period, carrier_value, benchmark_value, benchmark_source}` | [] | Snapshotted metric evidence. |
| `created_at` / `updated_at` | datetime | auto | now | Timestamps. |

**Ephemeral (not persisted)**: `SearchResult` (SerpAPI organic-result object: `position, title, link, redirect_link, displayed_link, favicon, snippet, snippet_highlighted_words, sitelinks, about_this_result, source, date`) and `ExtractedPage` (`title, url_source, content_markdown, fetched_at, engine`) — both returned by tools and used only to satisfy Finding provenance.

# 4. Tools

16 tools (≤ 30). Representative real source operations **excluded** as redundant/peripheral: SerpAPI's other engines (news, images, maps, shopping, scholar, patents), `location` and `account` endpoints; Jina's `s.jina.ai` search (overlaps `web_search`), PDF/Office upload, screenshots, VLM image captions; vendor contact/demo forms; CCC's developer Workflow API; Guidewire Marketplace browsing; CCC/Shift/Tractable CRUD-style admin surfaces.

### Web access (live)
**1. `web_search(query, max_results=10, offset=0)`** — reproduces SerpAPI `search?engine=google` (source: https://serpapi.com/organic-results). Returns SerpAPI-shaped JSON: `search_metadata`, `search_parameters`, `search_information` (incl. `organic_results_state`), `organic_results[]`. Queries are matched against a seeded index of canonical queries (Reference Data §6.4) by keyword overlap; unknown queries return `organic_results_state: "Fully empty"` with empty `organic_results`. **Errors**: `invalid_query` (empty/oversized query), `rate_limited`.

**2. `fetch_webpage(url, respond_with="markdown", engine="auto")`** — reproduces Jina AI Reader `r.jina.ai` read mode (source: https://github.com/jina-ai/reader). `respond_with` ∈ `markdown`|`text`|`frontmatter`; `engine` ∈ `auto`|`browser`|`curl`. Returns markdown with the Reader header format `Title: …` / `URL Source: …` (and YAML frontmatter if `frontmatter`). **Errors**: `unfetchable_url` (non-http, or not in the seeded page set), `blocked_by_robots` (real Reader behavior for some sites). Only URLs from `web_search` results or the known vendor page set are fetchable.

### Vendor research workspace
**3. `track_vendor(vendor_id)`** — registers a Vendor into the active workspace (validates id against reference data; error `unknown_vendor`). Advances state: `untracked → tracked`.
**4. `add_finding(vendor_id, dimension, claim, evidence_quote, source_url, confidence="medium")`** — persists a Finding after **provenance check** (Rules 4.2). Errors: `untracked_vendor`, `unverifiable_source` (source_url never returned by `web_search`/`fetch_webpage`), `invalid_dimension`, `empty_claim`.
**5. `list_findings(vendor_id=None, dimension=None)`** — returns Findings, optionally filtered; verifies research coverage per dimension.
**6. `compare_vendors(vendor_ids, dimensions=["triage_accuracy","integration","pricing"])`** — renders a Markdown comparison table from Vendor reference data + the caller's Findings. Each cell shows vendor-published claims with source links, and flags `no finding yet` for uncovered dimensions (drives the research loop).
**7. `list_sources(vendor_id=None)`** — audit trail of source URLs cited in Findings (deduped, with counts).

### Metrics
**8. `get_metrics(period="Q2 2025", metric_names=["cycle_time_days","reopen_rate_pct"])`** — returns Metric payloads (definition, carrier value, benchmark, benchmark source, target). Errors: `unknown_period` (lists seeded periods), `unknown_metric`.
**9. `get_metric_benchmarks(metric_name=None)`** — returns benchmark definitions and sources; `metric_name=None` returns all.

### Proposal workspace
**10. `create_proposal(title, template="one_page_business_case")`** — instantiates a draft Proposal with the nine DPC sections empty. Errors: `invalid_template`.
**11. `get_proposal(proposal_id)`** — renders the one-page business case as Markdown with per-section word counts and a page-footprint estimate (must be ≤ 1 page).
**12. `update_section(proposal_id, section_key, content)`** — sets a section (draft only). Enforces per-section word caps (Rules 4.5). Errors: `proposal_locked`, `unknown_section`, `section_over_budget`.
**13. `add_metric_ref(proposal_id, metric_name, period="Q2 2025")`** — snapshots a Metric (carrier value, benchmark, source, period) into `metric_refs`. Errors: `proposal_locked`, `unknown_metric`, `unknown_period`.
**14. `shortlist_vendor(proposal_id, vendor_id, position="recommended")`** — adds a tracked vendor to the shortlist. Errors: `proposal_locked`, `untracked_vendor`, `duplicate_shortlist`.
**15. `submit_proposal(proposal_id)`** — validates completeness (Rules 4.6), sets `status=in_review`, returns a submission receipt with passed checks. Errors: `incomplete_proposal` (lists missing items), `over_budget`.
**16. `list_proposals()`** — lists proposals with id, title, status, updated_at.

# 5. State & Rules

**5.1 Vendor lifecycle**: Vendors are immutable reference data. Workspace track state: `untracked → tracked` (only `track_vendor` transitions).

**5.2 Finding provenance (evidence rule)**: `add_finding` rejects `source_url` unless it (a) appears in a `web_search` result returned in the current session, or (b) is a fetchable known vendor page (Reference §6.2/6.4). This forces the intended loop and prevents invented citations. Findings are immutable once created (re-adding with the same claim+source is a no-op returning the existing id).

**5.3 Dimension enum**: `triage_accuracy | integration | pricing | deployment | general`. `compare_vendors` maps user dimensions: "triage accuracy"→`triage_accuracy`, "Xactimate/claims-system integration"→`integration`, "pricing"→`pricing`.

**5.4 Metric rules**: Periods must match `^Q[1-4] \d{4}$`; only `Q2 2024`, `Q1 2025`, `Q2 2025` are seeded. `add_metric_ref` **snapshots** values at call time (versioning — later data changes never rewrite an existing proposal's `metric_refs`).

**5.5 One-page budget**: Rendered business case must fit one page. Per-section word caps: `executive_summary` ≤ 60; `problem_statement`, `options`, `benefits`, `risks`, `cost_benefit_analysis` ≤ 80; `background_and_context`, `implementation_plan`, `resourcing_financial_analysis` ≤ 70; **total ≤ 550 words**. `update_section` and `submit_proposal` both enforce this (`section_over_budget` / `over_budget`).

**5.6 Submission completeness** (`submit_proposal`): status must be `draft`; non-empty sections required: `executive_summary`, `problem_statement`, `options` (must contain an explicit `Recommendation:` line naming a shortlisted vendor), `benefits`, `risks`, `cost_benefit_analysis`, `resourcing_financial_analysis`, `implementation_plan` (`background_and_context` optional); ≥ 2 shortlisted vendors; ≥ 1 `metric_ref`; every shortlisted vendor must have ≥ 1 Finding with a source. All must pass or the tool returns `incomplete_proposal` listing each unmet requirement.

**5.7 Proposal lifecycle**: `draft → in_review → approved`. `update_section` / `add_metric_ref` / `shortlist_vendor` fail with `proposal_locked` once status leaves `draft`. No edits after submission (recovery path: none by design — matches real submission immutability; analysts can create a new proposal).

**5.8 Accuracy-claim honesty rule**: Vendor `triage_accuracy_claims` are stored verbatim with sources and **never normalized** into a single comparable number (e.g., Shift ">99% accuracy in claims assessment" vs Tractable "instant claim classification" vs CCC "estimates in seconds" are not apples-to-apples). `compare_vendors` displays claims + sources and marks the dimension as requiring analyst judgment; the environment will not fabricate a unified accuracy score.

# 6. Reference Data

### 6.1 Vendors (seeded, real facts)
**shift_technology** — HQ Boston & Paris (press release); founded 2014 Paris; private, $320M raised as of May 2021, Series D $220M at ~$1B valuation (https://www.shift-technology.com/about, https://www.insurtechinsights.com/new-unicorn-in-town-paris-based-shift-technology-raises-220m-at-a-valuation-of-1b/). Segments: fraud, claims_ops, underwriting. Products: **Shift Claims** (agentic-AI claims transformation: assess complexity, classify/prioritize/assign, assist & advise handlers, automate tasks; launched Sep 16, 2025), **Force** (fraud-detection decisioning platform; aka "Shift Claims Fraud Detection"), (https://www.shift-technology.com/resources/news/shift-technology-launches-shift-claims-to-power-claims-transformation-with-agentic-ai, https://www.capterra.ca/software/162606/force). Published impact (early adopters): "3% lower claims losses", "30% faster claims handling", "60% overall automation rate", ">99% accuracy in claims assessment" (same launch PR). Integration facts: Guidewire ClaimCenter "Force Add-on … Ready for Guidewire … available in Guidewire Marketplace"; Guidewire named Shift a strategic partner for fraud mitigation Nov 12, 2024 (https://www.shift-technology.com/resources/news/shift-technologys-force-add-on-for-claimcenter-now-available-in-guidewire-marketplace, https://www.guidewire.com/about/press-center/press-releases/20241112/guidewire-names-shift-its-strategic-partner-to-help-mitigate-insurance-fraud); Duck Creek partner (https://www.duckcreek.com/partner/shift-technology/). Pricing: not publicly disclosed; enterprise custom quote (Capterra listing).

**tractable** — HQ London; founded 2014; private (CB Insights profile). Segments: auto_apd, fraud, claims_ops. Products: **FNOL Triage** (instant claim classification: total loss / repairable / cash settlement), **AI-generated Preliminary Estimate** (AI-verified estimates, pre-filled repair costs), **Claim Review** (AI fraud/error detection), **Subrogation** (automated contention reports) (https://tractable.ai/insurers/). Published impact: "8 days reduction in cycle times with FNOL Triage", "50% reduction in estimate writing time", "70% of claims reviewed without human involvement", "50% reduction in time to create a contention report" (same page). Integration facts: Guidewire PartnerConnect Solution Alliance, "Ready for Guidewire" for AI Review and AI Estimating (Jan 25, 2022); Duck Creek partnership for photo-based auto damage appraisal (Apr 5, 2022); "flexible desktop and API solutions integrating with FNOL, estimatics, and claim review systems" (https://www.guidewire.com/about/press-center/press-releases/20220125/tractable-joins-guidewire-partnerconnect-solution-alliance-ecosystem-to-help, https://www.duckcreek.com/resource/in-the-news/tractable-and-duck-creek-technologies-partner-to-transform-pc-claims-with-industry-leading-ai/). Customers incl. American Family (subrogation + claims settlement, 2022) (https://www.repairerdrivennews.com/2022/07/13/american-family-to-use-tractable-ai-in-claims-settlement-process/). Pricing: not publicly disclosed; demo-gated custom quote (tractable.ai/demo-request).

**ccc_intelligent_solutions** — HQ Chicago; founded 1980; public, Nasdaq: CCCS (went public July 2021; "leading SaaS platform for the P&C insurance economy") (https://www.nasdaq.com/press-release/ccc-intelligent-solutions-and-dragoneer-investment-group-llc-announce-closing-of). Segments: auto_apd, fraud, claims_ops, payments. Products: **CCC First Look** (claims triage: AI predictions of repairable vs total loss, primary point of impact, from vehicle-damage photos), **CCC Intelligent Estimating** (line-level estimates in seconds; AI-built estimates; parts sourcing), **CCC Advanced Estimating**, **CCC Core Estimating**, **CCC ONE Estimating – IQ** (https://www.cccis.com/insurance-carriers/apd/claims-management, https://www.cccis.com/insurance-carriers/apd/claims-estimating). Published impact: "30% efficiency gains … time savings per estimate" for a national insurer (case-study claim on estimating page); "estimates in seconds instead of days" (NVIDIA resource, https://resources.nvidia.com/en-us-dgx-cloud/ccc-ai-insurance-claims); processed 14M+ unique claims with advanced AI in 2022 (https://www.cccis.com/news-and-insights/posts/auto-insurers-taking-ai-broader-deeper-across-claims-in-2022). Integration facts: operates its own network connecting insurers, repairers, OEMs, parts suppliers (cccis.com); no public documentation found of Xactimate integration (Xactimate is Verisk's competing property estimating standard). Pricing: "cost is customizable according to your organization's type and needs" (https://softwarefinder.com/auto-repair-software/ccc-intelligent-solutions).

### 6.2 Xactimate / claims-system integration context (dimension reference)
- **Xactimate** = Verisk's property-claims estimating software; **XactAnalysis** = Verisk's network for exchanging estimates; both under Verisk Property & Restoration Solutions / Xactware (https://www.verisk.com/products/xactimate/, https://www.xactware.com/home/).
- The documented integration pattern for AI property vendors is via Verisk's ecosystem: HOVER (measurement models imported into Xactimate/XactAnalysis, Mar 2022) and Loveland Innovations IMGING (3D models + property data into Xactimate/XactAnalysis, Jun 2022) (https://hover.to/blog/hover-and-verisk-streamline-property-claims-with-new-integration, https://www.lovelandinnovations.com/news/verisk-and-loveland-innovations-integration-streamlines-property-claims-handling/).
- Core claims systems: Guidewire ClaimCenter (both Shift and Tractable have documented integrations, §6.1), Duck Creek Claims (Shift and Tractable documented partners, §6.1). CCC's own platform is the integration hub for its ecosystem.
- **Encoded research finding**: none of the three vendors publicly documents a native Xactimate integration; the environment's `integration` dimension therefore contrasts (a) verified claims-system integrations (Shift, Tractable) and (b) CCC's in-house estimating network, plus (c) the XactAnalysis ecosystem as the property-AI integration path.

### 6.3 Metrics (seeded; carrier values are simulated internal data consistent with published benchmarks)
| name | definition (source) | period | carrier_value | benchmark_value | benchmark_source | target | unit |
|---|---|---|---|---|---|---|---|
| `cycle_time_days` | "number of days from FNOL to closure" (https://vcasoftware.com/insurance-kpis/) | Q2 2025 | 21.6 | 23.9 | Industry avg; policyholders expect 11 (https://www.assured.com/blog/claims-cycle-time-benchmarks); typical range 10–30, one study 32.4 (https://matterport.com/blog/claims-cycle-time) | 16.0 | days |
| `cycle_time_days` | same | Q1 2025 | 23.1 | 23.9 | same | 16.0 | days |
| `cycle_time_days` | same | Q2 2024 | 24.8 | 23.9 | same | 16.0 | days |
| `reopen_rate_pct` | "share of closed claims that get reopened" — indicator of "quality of initial investigations" (https://www.moxo.com/blog/moxo-claims-templates-kpis, https://vcasoftware.com/insurance-kpis/) | Q2 2025 | 3.4 | null (no public insurance standard; quality signal: <5% strong, >10% investigate per helpdesk-analog https://www.givainc.com/blog/ticket-reopen-rate-causes/; reinsurance GL reopen 4–11% context https://insurnest.com/blog/reopened-claims-and-adverse-development/) | — | 2.5 | % |
| `reopen_rate_pct` | same | Q1 2025 | 3.8 | null | same | 2.5 | % |
| `reopen_rate_pct` | same | Q2 2024 | 4.1 | null | same | 2.5 | % |

### 6.4 Search seed set (real URLs/snippets; ~12 canonical queries)
The `web_search` index ships curated SerpAPI-shaped results for the canonical queries used by this workflow. Representative entries (full set includes 5–8 results each): **"Shift Technology AI claims triage"** → shift-technology.com home; duckcreek.com/partner/shift-technology; capterra.ca/software/162606/force; microsoft.com customer story; **"Shift Technology Shift Claims launch"** → the Sep 16, 2025 press release; **"Tractable AI triage"** → tractable.ai/insurers/; claimspages.com 2017 pilots; apis.io/providers/tractable/; **"Tractable Guidewire Duck Creek"** → Guidewire Jan 2022 press release, Duck Creek Apr 2022 in-the-news; **"CCC Intelligent Estimating"** → cccis.com/insurance-carriers/apd/claims-estimating; NVIDIA resource; repairerdrivennews.com Nov 2023 (First Look); **"CCC First Look"** → cccis.com/insurance-carriers/apd/claims-management; cccis.zendesk.com Total Loss Prediction; **"Xactimate Verisk integration"** → verisk.com/products/xactimate/; HOVER blog; Loveland news; **"claims cycle time benchmark"** → assured.com, matterport.com, vcasoftware.com; **"reopen rate claims"** → moxo.com, vcasoftware.com, insurnest.com; **"AI claims triage pricing"** → softwarefinder.com (CCC customizable cost), rfp.wiki comparison, Capterra listings; **"one page business case template"** → dpconline.org template; projectmanager.com; smartsheet.com. All snippets verbatim from the sources cited throughout this report.

### 6.5 One-page business-case template (nine sections, DPC Business Case Toolkit; https://www.dpconline.org/digipres/implement-digipres/business-case-toolkit/template-business-case)
`executive_summary`, `problem_statement`, `background_and_context`, `options`, `implementation_plan`, `benefits`, `risks`, `resourcing_financial_analysis`, `cost_benefit_analysis` — each seeded with the DPC guidance text (e.g., Executive Summary: "A concise and persuasive summary of the rationale for undertaking the proposed work…"; Options: "A careful assessment of the potential approaches… with a recommendation for the best option").

# 7. Response Examples

**7.1 `web_search("Shift Technology AI claims triage")` → SerpAPI-shaped JSON (schema per https://serpapi.com/organic-results):**
```json
{
  "search_metadata": { "id": "sg-<uuid>", "status": "Success", "total_time_taken": 1.07, "engine": "google" },
  "search_parameters": { "engine": "google", "q": "Shift Technology AI claims triage", "hl": "en", "gl": "us" },
  "search_information": { "organic_results_state": "Results for exact spelling", "total_results": "3,100,000" },
  "organic_results": [
    {
      "position": 1,
      "title": "Shift Technology | Agents that transform insurers' most critical workflows",
      "link": "https://www.shift-technology.com/",
      "displayed_link": "https://www.shift-technology.com",
      "favicon": "https://serpapi.com/searches/<id>/images/<hash>.png",
      "snippet": "Discover how Shift Technology empowers insurers' most critical work with AI agents that detect more fraud, streamline claims processing, ...",
      "snippet_highlighted_words": ["Shift Technology"],
      "about_this_result": { "source": { "description": "Shift Technology is an AI platform for insurance...", "security": "secure", "icon": "..." } },
      "source": "Shift Technology"
    },
    {
      "position": 2,
      "title": "Shift Technology Launches Shift Claims to Power Claims Transformation with Agentic AI",
      "link": "https://www.shift-technology.com/resources/news/shift-technology-launches-shift-claims-to-power-claims-transformation-with-agentic-ai",
      "displayed_link": "https://www.shift-technology.com › resources › news",
      "snippet": "New Solution Helps Insurers Reduce Claims Leakage, Speed Resolution, and Improve Customer Satisfaction... early adopters report 3% lower claims losses, 30% faster claims handling, a 60% overall automation rate, and greater than 99% accuracy in claims assessment.",
      "date": "Sep 16, 2025",
      "source": "Shift Technology"
    },
    { "position": 3, "title": "Partner: Shift Technology", "link": "https://www.duckcreek.com/partner/shift-technology/", "displayed_link": "https://www.duckcreek.com › partner", "snippet": "Shift Claims Fraud Detection uses artificial intelligence to effectively identify suspicious claims with a high degree of accuracy.", "source": "Duck Creek Technologies" },
    { "position": 4, "title": "Shift Claims Fraud Detection Pricing, Reviews & Features", "link": "https://www.capterra.ca/software/162606/force", "displayed_link": "https://www.capterra.ca › software", "snippet": "Our fraud detection solution Force provides a decision-making platform specifically designed for insurance fraud handlers...", "source": "Capterra" }
  ]
}
```

**7.2 `fetch_webpage("https://www.shift-technology.com/resources/news/shift-technology-launches-shift-claims-to-power-claims-transformation-with-agentic-ai")` → Jina Reader output (format per https://github.com/jina-ai/reader; body excerpt verbatim from the live page):**
```
Title: Shift Technology Launches Shift Claims to Power Claims Transformation with Agentic AI
URL Source: https://www.shift-technology.com/resources/news/shift-technology-launches-shift-claims-to-power-claims-transformation-with-agentic-ai
Published Time: 2025-09-16T00:00:00.000Z

# Shift Technology Launches Shift Claims to Power Claims Transformation with Agentic AI

**BOSTON & PARIS, September 16, 2025** – Shift Technology, the leading AI platform for insurance, today launched Shift Claims. Powered by agentic artificial intelligence (AI), Shift Claims helps transform claims operations by assessing and prioritizing cases, guiding and assisting claim handlers and automating tasks across the claims lifecycle.

Early adopters of the solution report 3% lower claims losses, 30% faster claims handling, a 60% overall automation rate, and greater than 99% accuracy in claims assessment.

Shift Claims transforms four key areas of claim management:
- **Assess claims complexity:** Agentic AI reviews all claim documentation to evaluate for coverage exclusion, liability, damage, injury, subrogation, and litigation exposure.
- **Classify, prioritize, and assign claims:** An AI agent classifies the claim and scores it for complexity, urgency or priority, and exposure level...
- **Assist and advise claims handlers:** ...an agent dynamically guides document review, decision-making, communication, negotiation...
- **Automate claims and tasks:** An STP agent automates claims processing and individual tasks...
```

**7.3 `get_metrics(period="Q2 2025", metric_names=["cycle_time_days","reopen_rate_pct"])`:**
```json
{
  "period": "Q2 2025",
  "metrics": [
    {
      "name": "cycle_time_days",
      "definition": "Number of days from first notice of loss (FNOL) to claim closure. Source: vcasoftware.com/insurance-kpis/.",
      "carrier_value": 21.6,
      "benchmark_value": 23.9,
      "benchmark_source": "Industry average; policyholders expect ~11 days (assured.com/blog/claims-cycle-time-benchmarks); typical range 10-30 days (matterport.com/blog/claims-cycle-time)",
      "target": 16.0,
      "unit": "days"
    },
    {
      "name": "reopen_rate_pct",
      "definition": "Share of closed claims that get reopened; indicator of quality of initial investigations. Sources: moxo.com, vcasoftware.com.",
      "carrier_value": 3.4,
      "benchmark_value": null,
      "benchmark_source": "No public insurance standard published; <5% indicates strong resolution quality (givainc.com); reinsurance GL reopen rates 4-11% context (insurnest.com)",
      "target": 2.5,
      "unit": "%"
    }
  ]
}
```

**7.4 `add_finding("tractable", "triage_accuracy", "Tractable's FNOL Triage classifies photos into total loss / repairable / cash settlement at intake; vendor claims 8-day cycle-time reduction.", "Capture FNOL photos to instantly classify claims as total loss, repairable, or cash settlement. ... 8 days Reduction in cycle times with FNOL Triage", "https://tractable.ai/insurers/", "high")`:**
```json
{ "id": "fnd_9f2a41c7", "vendor_id": "tractable", "dimension": "triage_accuracy", "claim": "Tractable's FNOL Triage classifies photos into total loss / repairable / cash settlement at intake; vendor claims 8-day cycle-time reduction.", "evidence_quote": "Capture FNOL photos to instantly classify claims as total loss, repairable, or cash settlement. ... 8 days Reduction in cycle times with FNOL Triage", "source_url": "https://tractable.ai/insurers/", "confidence": "high", "created_at": "2025-07-08T14:03:22Z" }
```

**7.5 `compare_vendors(["shift_technology","tractable","ccc_intelligent_solutions"], ["triage_accuracy","integration","pricing"])` → Markdown table (cells = vendor claims + source links; uncovered dimensions flagged):**
```
| Dimension | Shift Technology | Tractable | CCC Intelligent Solutions |
|---|---|---|---|
| Triage accuracy | Shift Claims scores complexity/urgency/exposure; ">99% accuracy in claims assessment" (launch PR, Sep 16 2025) | FNOL Triage classifies total loss / repairable / cash settlement; "8 days cycle-time reduction" (tractable.ai/insurers/) | First Look predicts repairable vs total loss and point of impact from photos (cccis.com) |
| Integration | Guidewire ClaimCenter add-on (Ready for Guidewire); Duck Creek partner. Xactimate: not documented | Guidewire PartnerConnect (Ready for Guidewire); Duck Creek partner. Xactimate: not documented | Own claims/estimating network; Xactimate (Verisk): not documented — competing property standard |
| Pricing | Custom quote; not public (Capterra) | Custom quote; demo-gated (tractable.ai) | Customizable cost (softwarefinder.com); public co. (CCCS) |
```

**7.6 `get_proposal(prp_… )` → rendered one-page business case (sections per DPC template; ≤ 550 words):**
```markdown
# Business Case — AI-Driven Claim Triage Pilot (Q3 2025)

**Executive Summary** (58 words)
Auto APD claim cycle time is 21.6 days (Q2 2025) vs a 23.9-day industry average; reopen rate is 3.4%. An AI triage pilot
classifying FNOL photos (total loss / repairable / cash settlement) is expected to cut cycle time to ~16 days and reopen
rate to ~2.5%. Recommend piloting Tractable's FNOL Triage, with CCC First Look as the integrated alternative.

**Problem Statement** (72 words)
[carrier context, cost of delay, adjuster workload, reopen-driven leakage]

**Background and Context** (64 words)
[Q2 2024 baseline 24.8 days / 4.1%; vendor landscape researched live]

**Options** (76 words)
Option A — Tractable FNOL Triage (recommended): best-published triage cycle impact, Guidewire & Duck Creek integration.
Option B — CCC First Look: bundled with existing CCC estimating network. Option C — Shift Claims: agentic claims
transformation incl. fraud scoring; broader scope, longer pilot.

**Implementation Plan** (58 words)
[8-week pilot, 3 regions, 1,500 claims/month, success gates]

**Benefits** (66 words)
[cycle time −5.6 days → ~16; reopen −0.9pp → ~2.5%; adjuster capacity]

**Risks** (62 words)
[accuracy not apples-to-apples across vendors; Xactimate integration not documented for any vendor; model drift]

**Resourcing / Financial Analysis** (54 words)
[pilot budget; cost per claim vs custom quote pricing]

**Cost/Benefit Analysis** (48 words)
[quantified benefit vs pilot cost; payback < 1 quarter]

Metrics cited: cycle_time_days Q2 2025 21.6 (benchmark 23.9, assured.com); reopen_rate_pct Q2 2025 3.4%.
Shortlist: tractable (recommended), ccc_intelligent_solutions (alternative). Sources: [7 URLs].
```

**7.7 `submit_proposal(prp_… )` → receipt:**
```json
{
  "proposal_id": "prp_3b7d90ea",
  "title": "AI-Driven Claim Triage Pilot",
  "status": "in_review",
  "submitted_at": "2025-07-08T15:30:00Z",
  "checks": {
    "required_sections_filled": true,
    "recommendation_present": true,
    "shortlist_ok": true,
    "metric_refs_ok": true,
    "vendor_evidence_ok": true,
    "word_count_ok": true
  },
  "total_words": 538,
  "page_footprint": "1 page",
  "next_step": "Executive review queue"
}
```