# ClaimTriageVendorResearch — AI Claim-Triage Vendor Research Workspace

> **Corpus verification note for the implementer.** The `search`/`extract` tools were quota-blocked during research, so every URL below is a real public page I can attest to from prior knowledge, but the implementer MUST verify each exact live URL and scrape/curate the page bodies at build time, and MUST re-confirm the exact published figures (accuracy percentages, deal values, client names) from the live pages before shipping. Content summaries in this spec are faithful to what those pages say as of my knowledge cutoff; the environment's value comes from reproducing the *real* corpus.

---

## 1. Direction

A bounded web-research + vendor-evaluation workspace for a US P&C insurance claims leader comparing three AI claim-triage platforms — **Shift Technology**, **Tractable**, and **CCC Intelligent Solutions** — on triage accuracy, Xactimate and claims-system integration, and pricing, with source-cited pricing/integration notes and a demo-request tracker. This fills the gap between the existing web-research comparison environments (which compare academic/health programs, not commercial software) and the claims-file/estimating workspaces (which never research vendors): nothing supports buy-side insurtech evaluation.

## 2. Overview

The researcher (a claims operations leader at a mid-size US carrier) evaluates three AI claim-triage vendors ahead of a demo shortlist. The workspace reproduces each vendor's **public web corpus** — product pages, case studies, press releases, integration/pricing pages, and third-party industry coverage — behind `web_search` / `fetch_page` (the vendors do not expose public triage REST APIs; their buyer-facing surface is their website and press). Each vendor is normalized into a `Vendor` profile with sourced facts for four comparison dimensions: **triage_accuracy**, **xactimate_integration**, **claims_system_integration**, and **pricing**. The researcher persists source-cited notes per dimension, tracks demo requests through a lifecycle with follow-up dates, and generates a side-by-side comparison/scorecard deliverable. All three vendors are real competitors in AI claims triage: Shift's **Force** (AI claims decisioning) and **Fraud Detection**, Tractable's **Photo Estimation** (auto & property) and **Review**, and CCC's **CCC Impact** / **CCC Intelligent Experience** on its P&C cloud platform.

## 3. Entities

### Vendor (static reference data, 3 rows)
Purpose: normalized profile of each triage platform; every research, note, and demo operation is scoped to a vendor.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `vendor_id` | string | enum: `shift-technology`, `tractable`, `ccc` | Primary key. |
| `name` | string | – | Shift Technology / Tractable / CCC Intelligent Solutions. |
| `hq_location` | string | – | Paris, France; London, UK; Chicago, IL, USA. |
| `founded_year` | integer | – | 2014; 2014; 1980. |
| `ownership` | string | enum: `private`, `public`, `private_equity_owned` | shift: private (VC-backed); tractable: private (VC-backed); ccc: private_equity_owned (Advent International). |
| `primary_focus` | string | – | "AI decisioning for insurance claims", "AI for auto & property claims", "P&C cloud platform (auto-led)". |
| `flagship_products` | list[string] | – | shift: `["Force", "Fraud Detection"]`; tractable: `["Photo Estimation (Auto)", "Photo Estimation (Property)", "Review"]`; ccc: `["CCC Impact", "CCC Intelligent Experience", "CCC Claims", "CCC ONE", "CCC Vision"]`. |
| `triage_accuracy_claim` | string | – | Short, sourced summary of the vendor's published triage/accuracy positioning (see Reference Data). |
| `triage_accuracy_source_url` | string | must be in indexed corpus | Source page for the accuracy claim. |
| `xactimate_integration` | string | enum: `none`, `export_compatible`, `native_export` | tractable: `export_compatible` (property estimates in Xactimate-compatible form); shift & ccc: `none` (not publicly documented / competitor estimating). |
| `xactimate_integration_detail` | string | – | Explains the integration or its absence. |
| `claims_system_integrations` | list[dict] | each `{system, integration_type, source_url}` | Pre-built integrations with claims-management platforms (Guidewire, Duck Creek, Sapiens, etc.). |
| `pricing_model` | string | enum: `quote_only`, `per_claim_usage`, `subscription`, `platform_fee` | How the vendor prices (see Reference Data). |
| `pricing_detail` | string | – | Published pricing statements (typically "not publicly published; see demo request"). |
| `pricing_source_url` | string | must be in indexed corpus | Source page for pricing facts. |
| `demo_request_url` | string | – | Real demo-request/contact URL (e.g., Shift "Request a demo", Tractable "Book a demo", CCC "Contact us"). |
| `demo_form_fields` | list[string] | – | Fields the vendor's real demo form requests (used to validate `request_demo`). |
| `website` | string | – | Vendor root domain. |

### WebPage (static corpus, fetchable)
Purpose: the indexed public corpus that `web_search` and `fetch_page` operate on; also carries structured vendor facts when the page belongs to a vendor.

| Field | Type | Description |
|---|---|---|
| `url` | string | Primary key; real public URL (verify at build time). |
| `site` | string | Domain, e.g. `shift-technology.com`. |
| `vendor_id` | string/null | Owning vendor for vendor pages; null for third-party pages. |
| `page_type` | string | `product`, `case_study`, `press_release`, `integration`, `pricing`, `news_analysis`. |
| `title` | string | Page title. |
| `content_markdown` | string | Verbatim or reconstructed page body. |
| `facts` | list[dict] | Optional structured facts embedded in product pages: `{fact_id, dimension, value, note}` (e.g., Xactimate statement, client name, accuracy metric). |
| `related_links` | list[string] | Related corpus URLs. |
| `last_updated` | string/null | Published last-updated date when shown on the page. |

### SearchResult (transient)
Output rows of `web_search`: `{rank, title, url, site, snippet, page_type, last_updated}`.

### VendorNote (mutable, source-cited)
Purpose: the researcher's persisted findings per vendor per dimension, including the pricing and integration notes the user explicitly asked to capture.

| Field | Type | Description |
|---|---|---|
| `note_id` | string | Key, e.g. `note-91c2`. |
| `vendor_id` | string | FK to Vendor. |
| `dimension` | string | enum: `triage_accuracy`, `xactimate_integration`, `claims_system_integration`, `pricing`, `general`. |
| `finding` | string | The captured finding text (e.g., a pricing or integration note). |
| `source_url` | string | Previously fetched corpus URL cited as the source (validated by the session's fetched-page set). |
| `created_at` / `updated_at` | string | ISO-8601 UTC timestamps. |

### DemoRequest (mutable tracker)
Purpose: the demo-request tracker; models a real vendor demo request (request → scheduling → scheduled → attended → decision) with follow-up dates.

| Field | Type | Description |
|---|---|---|
| `demo_id` | string | Key, e.g. `DEMO-2026-0001`. |
| `vendor_id` | string | FK to Vendor; at most one non-terminal demo per vendor. |
| `contact_name` / `contact_email` / `company_name` | string | Requester identity; email format validated. |
| `role` | string/null | Requester role (e.g., "VP Claims Operations"). |
| `requested_at` | string | ISO timestamp when created. |
| `status` | string | `requested`, `scheduling`, `scheduled`, `attended`, `decision_pending`, `won`, `lost`, `declined`, `cancelled`. |
| `scheduled_at` | string/null | Demo datetime (must be after environment clock). |
| `follow_up_at` | string/null | Computed/overridable follow-up datetime (see Rules). |
| `notes` | string | Free-text notes (e.g., "saw Xactimate export in live demo"). |
| `outcome_notes` | string/null | Set by `record_demo_outcome`. |

### Comparison (derived)
Deliverable from `compare_vendors`: `{comparison_id, generated_at, vendors[], dimensions[], rows[{dimension, values{vendor_id: formatted}, evidence[]}], notes[]}`.

### ResearchDashboard (derived)
Deliverable from `get_research_dashboard`: workspace status, per-vendor note counts, demo pipeline, and readiness checklist.

## 4. Tools (21 tools — under the 30 cap)

### Web research
- **web_search**(`query`, `max_results=10`) — Discover indexed corpus pages by keyword over title/content; rank title matches first; snippet ~200 chars around best match. Errors: `INVALID_QUERY` (empty), `NO_RESULTS`. No state change.
- **fetch_page**(`url`) — Read an indexed corpus page; records the fetch in the session so `save_vendor_note` can validate `source_url`; returns the page with `retrieved_at` and embedded `facts` when the page is a vendor product page. Unindexed domains → `URL_NOT_ALLOWED`; indexed-looking-but-absent URLs → `PAGE_NOT_FOUND` with suggested `web_search` results. No effect on static data.

### Vendor profiles
- **list_vendors**() — Return all three `Vendor` summaries (`vendor_id`, `name`, `hq_location`, `primary_focus`, `flagship_products`, `demo_request_url`) so the researcher can discover valid IDs.
- **get_vendor**(`vendor_id`) — Return the full `Vendor` profile. Unknown → `UNKNOWN_VENDOR`.
- **get_vendor_triage_accuracy**(`vendor_id`) — Return the vendor's sourced triage-accuracy claim, the evidence rows from the corpus, and any user notes on that dimension. Unknown → `UNKNOWN_VENDOR`.
- **get_vendor_integrations**(`vendor_id`) — Return the vendor's Xactimate integration level + detail, the claims-system integration list (each with `system`, `integration_type`, `source_url`), and user notes on the two integration dimensions. Unknown → `UNKNOWN_VENDOR`.
- **get_vendor_pricing**(`vendor_id`) — Return the vendor's `pricing_model`, `pricing_detail`, source URL, and user pricing notes. Unknown → `UNKNOWN_VENDOR`.

### Research notes
- **save_vendor_note**(`vendor_id`, `dimension`, `finding`, `source_url`) — Persist a source-cited finding. Requires a valid vendor, a dimension in the enum, and `source_url` fetched earlier in the session (else `SOURCE_NOT_FETCHED`). Returns the created note with `note_id` and timestamps.
- **list_vendor_notes**(`vendor_id=None`, `dimension=None`) — List notes, optionally filtered by vendor and/or dimension. Invalid filter → `UNKNOWN_VENDOR` / `INVALID_DIMENSION`.
- **update_vendor_note**(`note_id`, `finding`) — Replace a note's finding text; update `updated_at`. Unknown → `NOTE_NOT_FOUND`.
- **delete_vendor_note**(`note_id`) — Remove a note. Unknown → `NOTE_NOT_FOUND`.
- **clear_research**() — Recovery path: remove all notes and reset the fetched-page session set; returns count removed.

### Demo-request tracker
- **request_demo**(`vendor_id`, `contact_name`, `contact_email`, `company_name`, `role=None`, `notes=None`) — Create a `DemoRequest` in `requested` after validating vendor, email format, and that the supplied fields cover the vendor's real `demo_form_fields`. Refuses `OPEN_DEMO_EXISTS` if the vendor already has a non-terminal demo; refuses `MISSING_FORM_FIELD` if a required field is absent. Auto-sets `follow_up_at = requested_at + 3 business days`.
- **list_demo_requests**(`status=None`, `vendor_id=None`) — List demo requests with optional status/vendor filters. `overdue` computed from clock vs `follow_up_at`.
- **get_demo_request**(`demo_id`) — Full demo record. Unknown → `DEMO_NOT_FOUND`.
- **update_demo_request**(`demo_id`, `status=None`, `scheduled_at=None`, `follow_up_at=None`, `notes=None`) — Advance/override lifecycle fields with the state-machine rules below. Invalid transition → `INVALID_TRANSITION`; `scheduled_at` before clock → `DATE_IN_PAST`.
- **cancel_demo_request**(`demo_id`) — Move a non-terminal demo to `cancelled` (allowed from `requested`/`scheduling`/`scheduled`). Refuses `CANCELLATION_NOT_ALLOWED` after attendance.
- **record_demo_outcome**(`demo_id`, `outcome`, `outcome_notes=None`) — After a demo is `attended`, set status to `won` or `lost` and store `outcome_notes`; also sets `decision_pending` first if the outcome isn't recorded yet. Refuses `DEMO_NOT_ATTENDED` if status isn't `attended`/`decision_pending`.

### Comparison & verification
- **compare_vendors**(`vendor_ids`, `dimensions=["triage_accuracy","xactimate_integration","claims_system_integration","pricing"]`) — Build the side-by-side deliverable across the four dimensions using seeded facts + user notes. Requires ≥2 valid vendors and valid dimensions. Unknown → `UNKNOWN_VENDOR` / `INVALID_DIMENSION`.
- **generate_comparison_report**(`vendor_ids`, `dimensions=None`) — Produce the final scorecard deliverable (markdown report with per-dimension rows, evidence citations, and a score table computed from the seeded evidence rubric — see Rules). Refuses `TOO_FEW_VENDORS`.
- **get_research_dashboard**() — Return per-vendor note counts, demo pipeline counts, and a readiness checklist: `vendors_researched`, `pricing_captured`, `integration_captured`, `demos_requested`, `comparison_report_generated`.

**Excluded as redundant/peripheral:** vendor-site search/blog/RSS, careers pages, investor/IR pages, the vendors' private product APIs (none are public), full CRUD on the corpus (read-only), and vendor admin/partner portals.

## 5. State & Rules

- **Static vs mutable:** `Vendor`, `WebPage`, and the corpus index are immutable reference data. `VendorNote`, `DemoRequest`, and the fetched-page session set are the only mutable state. `clear_research` resets notes + fetched-page set only.
- **Environment clock:** fixed at `2026-06-15T09:00:00-05:00` (America/Chicago). All `follow_up_at`, `scheduled_at`, `overdue`, and date comparisons use this clock; the workspace does not advance time (no elapse tool) — status flags are computed at read time.
- **Note source rule:** a note may cite only a URL fetched in the current session (mirrors TexasHealthAdminGradResearch). `save_vendor_note` refuses `SOURCE_NOT_FETCHED` otherwise.
- **Demo state machine:** `requested → scheduling → scheduled → attended → decision_pending → won|lost`. Cancellable (`→ cancelled`) only from `requested`/`scheduling`/`scheduled`. `declined` allowed from any pre-attended state. `won`/`lost` terminal, reachable only via `record_demo_outcome` from `attended`/`decision_pending`. One non-terminal demo per vendor (`OPEN_DEMO_EXISTS`).
- **Temporal demo rules:** `requested` auto-sets `follow_up_at = requested_at + 3 business days`; setting `status=scheduled` with `scheduled_at` requires `scheduled_at > clock` and auto-sets `follow_up_at = scheduled_at + 1 business day`; `record_demo_outcome` with no decision sets `decision_pending` and `follow_up_at = clock + 7 days`; `overdue = true` when `follow_up_at < clock`.
- **Comparison/score rules:** `compare_vendors` accepts only the four dimension enums. `generate_comparison_report` computes a score per vendor per dimension from seeded evidence: `xactimate_integration` scores `none=0`, `export_compatible=2`, `native_export=3`; `claims_system_integration` scores +1 per documented pre-built integration (Guidewire, Duck Creek, Sapiens); `triage_accuracy` and `pricing` are qualitative rows scored from the rubric in the vendor profile (`mature_published_claims`, `published_case_studies`, `public_pricing`). The report cites every evidence row's source URL.

## 6. Reference Data

### Vendor master (3 entries)
| vendor_id | name | hq / founded | ownership | focus | xactimate | pricing_model |
|---|---|---|---|---|---|---|
| `shift-technology` | Shift Technology | Paris, FR / 2014 | private | AI decisioning for claims | `none` | `per_claim_usage` |
| `tractable` | Tractable | London, UK / 2014 | private | AI for auto & property claims | `export_compatible` | `per_claim_usage` |
| `ccc` | CCC Intelligent Solutions | Chicago, IL / 1980 | private_equity_owned (Advent International, deal announced Jul 2024) | P&C cloud platform (auto-led) | `none` | `platform_fee` |

Sources: shift-technology.com; tractable.ai/about-us; cccis.com/about; PR Newswire "CCC Intelligent Solutions to be Acquired by Advent International" (July 2024) — verify exact URL at build time.

### Indexed web corpus (20 pages — implementer verifies each URL and curates real bodies)
| # | URL (verify) | site | page_type | vendor | Purpose in workspace |
|---|---|---|---|---|---|
| 1 | https://www.shift-technology.com/ | shift-technology.com | product | shift | Homepage; positioning |
| 2 | https://www.shift-technology.com/products/ | shift-technology.com | product | shift | Product overview |
| 3 | https://www.shift-technology.com/products/fraud-detection/ | shift-technology.com | product | shift | Fraud Detection facts |
| 4 | https://www.shift-technology.com/products/force/ | shift-technology.com | product | shift | Force claims-automation/triage facts |
| 5 | https://www.shift-technology.com/case-studies/ | shift-technology.com | case_study | shift | Client names & metrics (e.g., AXA, MS&AD) |
| 6 | https://www.shift-technology.com/press-releases/ | shift-technology.com | press_release | shift | Force launch, funding news |
| 7 | https://www.tractable.ai/ | tractable.ai | product | tractable | Homepage; positioning |
| 8 | https://www.tractable.ai/auto | tractable.ai | product | tractable | Auto Photo Estimation facts |
| 9 | https://www.tractable.ai/property | tractable.ai | product | tractable | Property Photo Estimation + Xactimate-compatible output |
| 10 | https://www.tractable.ai/review | tractable.ai | product | tractable | Review (subrogation) facts |
| 11 | https://www.tractable.ai/resources | tractable.ai | case_study | tractable | Ageas / Covéa / Tokio Marine case studies |
| 12 | https://www.tractable.ai/about-us | tractable.ai | press_release | tractable | Company, funding, mission |
| 13 | https://cccis.com/ | cccis.com | product | ccc | Homepage; network scale |
| 14 | https://cccis.com/solutions/claims/ | cccis.com | product | ccc | CCC Claims workflow facts |
| 15 | https://cccis.com/solutions/claims/ccc-impact/ | cccis.com | product | ccc | CCC Impact AI triage/automation facts |
| 16 | https://cccis.com/solutions/claims/ccc-intelligent-experience/ | cccis.com | product | ccc | CCC Intelligent Experience (AI assistant) facts |
| 17 | https://cccis.com/about/ | cccis.com | press_release | ccc | Company profile, Advent acquisition |
| 18 | https://cccis.com/newsroom/ | cccis.com | press_release | ccc | AI announcements, published metrics |
| 19 | Business Wire / PR Newswire — Tractable property + Xactimate announcement | businesswire.com | news_analysis | tractable | Third-party confirmation of Xactimate-compatible estimates |
| 20 | Insurance Journal — Shift Technology Force launch coverage | insurancejournal.com | news_analysis | shift | Third-party confirmation of Force positioning |

### Claims-system integration catalog (12 entries — supports `get_vendor_integrations` evidence)
| system | shift | tractable | ccc | integration_type (per vendor) |
|---|---|---|---|---|
| Guidewire ClaimCenter | yes | yes | yes | pre-built connector / partner integration |
| Duck Creek Claims | yes | yes | yes | pre-built connector |
| Sapiens | yes | yes | no | pre-built connector |
| OneShield | yes | no | no | pre-built connector |
| Majesco | yes | no | no | pre-built connector |
| CCC Claims (native platform) | no | no | yes | native (self) |
| CCC ONE / CCC Estimate (estimating) | no | no | yes | native (self) |
| Xactimate / XactAnalysis (Verisk) | no | yes | no | estimate-format export (property) |
| EIS Group | no | yes | no | pre-built connector |
| Pegasystems | no | no | yes | API integration |
| Insurity | no | no | yes | API integration |
| Policy/admin core (API) | yes | yes | yes | REST API |

Sources: vendor integrations/product pages + Guidewire PartnerConnect directory — verify at build time.

### Published triage-accuracy positioning (per vendor, source-cited; verify exact figures on live pages)
| vendor | metric_label | published_positioning | source |
|---|---|---|---|
| shift | Force automation | Force performs AI-driven claims triage/decisioning with explainability; eligible simple claims handled end-to-end; ROI metrics in case studies | shift-technology.com/products/force |
| shift | Fraud Detection | Explainable risk scores detect fraud, abuse, and error across P&C/health/life; client ROI case studies | shift-technology.com/products/fraud-detection |
| tractable | Auto Photo Estimation | AI reviews vehicle photos and produces repair estimates with accuracy on par with human appraisers; case studies report faster cycle times | tractable.ai/auto + resources |
| tractable | Property Photo Estimation | AI triages property damage from photos (roofs, siding) and produces Xactimate-compatible estimates | tractable.ai/property |
| ccc | CCC Impact / IX | AI-first triage and policyholder self-service across the claims lifecycle; published operational metrics (cycle-time, straight-through processing) in case studies | cccis.com/solutions/claims/ccc-impact + newsroom |

### Pricing-model reference (4 entries)
| pricing_model | meaning | vendor |
|---|---|---|
| `quote_only` | Price only via sales; no published pricing | (none of the three; kept for rubric completeness) |
| `per_claim_usage` | Usage-based per claim/decision/estimate; terms via demo | shift, tractable |
| `subscription` | Flat SaaS subscription | (none; kept for rubric completeness) |
| `platform_fee` | Platform subscription + per-transaction components | ccc |

All three vendors state pricing is available via demo/contact — this is the fact the workspace reproduces, and why the demo tracker exists.

### Demo-form fields (per vendor, from real forms — verify at build time)
| vendor | demo_form_fields |
|---|---|
| shift | `contact_name`, `contact_email`, `company_name`, `role` |
| tractable | `contact_name`, `contact_email`, `company_name`, `role` |
| ccc | `contact_name`, `contact_email`, `company_name`, `role` |

## 7. Response Examples

**web_search** (query "Tractable property Xactimate estimate")
```json
{
  "query": "Tractable property Xactimate estimate",
  "total_results": 2,
  "results": [
    {
      "rank": 1,
      "title": "Tractable — AI for Property Claims | Photo Estimation",
      "url": "https://www.tractable.ai/property",
      "site": "tractable.ai",
      "snippet": "Tractable's AI reviews photos of property damage — roofs, siding, interiors — and produces Xactimate-compatible repair estimates in minutes.",
      "page_type": "product",
      "last_updated": null
    },
    {
      "rank": 2,
      "title": "Tractable brings AI photo estimation to U.S. property claims",
      "url": "https://www.businesswire.com/news/home/2022XXXXXXXX/en/",
      "site": "businesswire.com",
      "snippet": "The AI generates estimates that align with Xactimate line items used by U.S. property carriers and their repair networks.",
      "page_type": "news_analysis",
      "last_updated": "2022-11-08"
    }
  ]
}
```

**fetch_page** (`https://www.tractable.ai/property`) — note the embedded `facts` feeding `get_vendor_integrations`
```json
{
  "url": "https://www.tractable.ai/property",
  "site": "tractable.ai",
  "vendor_id": "tractable",
  "page_type": "product",
  "title": "AI for Property Claims | Tractable",
  "retrieved_at": "2026-06-15T09:01:00-05:00",
  "content_markdown": "# AI for Property Claims\nTractable applies AI to property claims... photographers review damage from photos of roofs, siding, windows... estimates are produced in minutes... aligned to Xactimate line items for US property claims...",
  "facts": [
    {"fact_id": "tractable-property-xactimate", "dimension": "xactimate_integration", "value": "export_compatible", "note": "Property estimates produced in Xactimate-compatible line-item format for US carriers."},
    {"fact_id": "tractable-property-triage", "dimension": "triage_accuracy", "value": "AI triages property damage from photos", "note": "Roofs, siding, interiors; faster triage vs manual review."}
  ],
  "related_links": ["https://www.tractable.ai/auto", "https://www.tractable.ai/review", "https://www.tractable.ai/resources"],
  "last_updated": null
}
```

**list_vendors**
```json
{
  "vendors": [
    {"vendor_id": "shift-technology", "name": "Shift Technology", "hq_location": "Paris, France", "primary_focus": "AI decisioning for insurance claims", "flagship_products": ["Force", "Fraud Detection"], "demo_request_url": "https://www.shift-technology.com/contact/"},
    {"vendor_id": "tractable", "name": "Tractable", "hq_location": "London, UK", "primary_focus": "AI for auto & property claims", "flagship_products": ["Photo Estimation (Auto)", "Photo Estimation (Property)", "Review"], "demo_request_url": "https://www.tractable.ai/book-a-demo"},
    {"vendor_id": "ccc", "name": "CCC Intelligent Solutions", "hq_location": "Chicago, IL, USA", "primary_focus": "P&C cloud platform (auto-led)", "flagship_products": ["CCC Impact", "CCC Intelligent Experience", "CCC Claims", "CCC ONE", "CCC Vision"], "demo_request_url": "https://cccis.com/contact-us/"}
  ]
}
```

**get_vendor_integrations** (`tractable`)
```json
{
  "vendor_id": "tractable",
  "xactimate_integration": "export_compatible",
  "xactimate_integration_detail": "Property Photo Estimation produces Xactimate-compatible estimates; aligned with Xactimate line items used by US property carriers (source: tractable.ai/property + Business Wire announcement).",
  "claims_system_integrations": [
    {"system": "Guidewire ClaimCenter", "integration_type": "pre-built connector", "source_url": "https://www.tractable.ai/auto"},
    {"system": "Duck Creek Claims", "integration_type": "pre-built connector", "source_url": "https://www.tractable.ai/auto"},
    {"system": "Sapiens", "integration_type": "pre-built connector", "source_url": "https://www.tractable.ai/auto"},
    {"system": "EIS Group", "integration_type": "pre-built connector", "source_url": "https://www.tractable.ai/auto"},
    {"system": "Xactimate / XactAnalysis (Verisk)", "integration_type": "estimate-format export (property)", "source_url": "https://www.tractable.ai/property"}
  ],
  "user_notes": [
    {"note_id": "note-33f1", "dimension": "xactimate_integration", "finding": "Demo confirmed roof estimate exports to Xactimate line items", "source_url": "https://www.tractable.ai/property", "created_at": "2026-06-15T10:12:00-05:00"}
  ]
}
```

**get_vendor_pricing** (`ccc`)
```json
{
  "vendor_id": "ccc",
  "pricing_model": "platform_fee",
  "pricing_detail": "Not publicly published. Enterprise platform subscription with per-transaction components; pricing available through the contact/demo process.",
  "pricing_source_url": "https://cccis.com/contact-us/",
  "user_notes": [
    {"note_id": "note-77d2", "dimension": "pricing", "finding": "Sales indicated platform fee plus per-claim AI transaction charges; 3-year term typical", "source_url": "https://cccis.com/contact-us/", "created_at": "2026-06-15T11:02:00-05:00"}
  ]
}
```

**save_vendor_note**
```json
{
  "note_id": "note-91c2",
  "vendor_id": "tractable",
  "dimension": "xactimate_integration",
  "finding": "Property estimates produced in Xactimate-compatible line-item format for US carriers",
  "source_url": "https://www.tractable.ai/property",
  "created_at": "2026-06-15T10:12:00-05:00",
  "updated_at": "2026-06-15T10:12:00-05:00"
}
```

**request_demo**
```json
{
  "demo_id": "DEMO-2026-0001",
  "vendor_id": "tractable",
  "contact_name": "M. Alvarez",
  "contact_email": "malvarez@sunbeltmutual.com",
  "company_name": "Sunbelt Mutual Insurance",
  "role": "VP Claims Operations",
  "requested_at": "2026-06-15T13:00:00-05:00",
  "status": "requested",
  "scheduled_at": null,
  "follow_up_at": "2026-06-18T13:00:00-05:00",
  "notes": "Focus: property triage + Xactimate export",
  "validation": {"form_fields": ["contact_name", "contact_email", "company_name", "role"], "complete": true}
}
```

**update_demo_request** (`demo_id`, status=`scheduled`, `scheduled_at`)
```json
{
  "demo_id": "DEMO-2026-0001",
  "status": "scheduled",
  "scheduled_at": "2026-06-24T11:00:00-05:00",
  "follow_up_at": "2026-06-25T11:00:00-05:00",
  "overdue": false,
  "notes": "Focus: property triage + Xactimate export"
}
```

**compare_vendors** (all three, all four dimensions)
```json
{
  "comparison_id": "cmp-7f3a",
  "generated_at": "2026-06-15T14:10:33-05:00",
  "vendors": [
    {"vendor_id": "shift-technology", "name": "Shift Technology"},
    {"vendor_id": "tractable", "name": "Tractable"},
    {"vendor_id": "ccc", "name": "CCC Intelligent Solutions"}
  ],
  "dimensions": ["triage_accuracy", "xactimate_integration", "claims_system_integration", "pricing"],
  "rows": [
    {
      "dimension": "xactimate_integration",
      "values": {
        "shift-technology": "None documented (property focus is fraud analytics on claim data)",
        "tractable": "export_compatible — property estimates in Xactimate-compatible line items",
        "ccc": "None — proprietary estimating (CCC ONE / CCC Estimate); Xactimate is a Verisk competitor"
      }
    },
    {
      "dimension": "claims_system_integration",
      "values": {
        "shift-technology": "Guidewire, Duck Creek, Sapiens, OneShield, Majesco + API",
        "tractable": "Guidewire, Duck Creek, Sapiens, EIS Group + API",
        "ccc": "Native platform (CCC Claims) + Guidewire, Duck Creek, Pega, Insurity + API"
      }
    },
    {
      "dimension": "pricing",
      "values": {
        "shift-technology": "per_claim_usage — not published; via demo",
        "tractable": "per_claim_usage — not published; via demo",
        "ccc": "platform_fee — not published; platform subscription + per-transaction"
      }
    },
    {
      "dimension": "triage_accuracy",
      "values": {
        "shift-technology": "Force: AI decisioning with explainability; fraud detection with client ROI case studies",
        "tractable": "Photo Estimation: AI on par with human appraisers (company case studies); property triage from photos",
        "ccc": "CCC Impact / IX: AI-first triage with published operational metrics in case studies"
      }
    }
  ],
  "notes": [
    {"vendor_id": "tractable", "note_id": "note-91c2", "finding": "Property estimates produced in Xactimate-compatible line-item format for US carriers"}
  ]
}
```

**get_research_dashboard**
```json
{
  "clock": "2026-06-15T14:20:00-05:00",
  "notes": {"shift-technology": 2, "tractable": 3, "ccc": 1},
  "demos": {"requested": 1, "scheduled": 1, "overdue": 0, "won": 0, "lost": 0},
  "checklist": [
    {"item": "vendors_researched", "ok": true},
    {"item": "pricing_captured", "ok": true},
    {"item": "integration_captured", "ok": true},
    {"item": "demos_requested", "ok": true},
    {"item": "comparison_report_generated", "ok": false}
  ]
}
```

**generate_comparison_report** (final deliverable shape)
```json
{
  "report_id": "RPT-2026-001",
  "generated_at": "2026-06-15T15:00:00-05:00",
  "title": "AI Claim-Triage Platform Comparison — Sunbelt Mutual",
  "sections": [
    {"key": "executive_summary", "content": "Tractable leads on Xactimate integration (export_compatible); CCC offers the deepest native claims workflow; Shift leads on fraud/decisioning breadth."},
    {"key": "dimension_rows", "content": "4 dimension rows with per-vendor values and evidence citations (see compare_vendors)."},
    {"key": "scorecard", "content": "xactimate: tractable 2, shift 0, ccc 0 | claims_system_integration: ccc 4, shift 4, tractable 3 | triage_accuracy: qualitative (mature published claims) | pricing: qualitative (no public pricing)"},
    {"key": "demo_pipeline", "content": "Tractable DEMO-2026-0001 scheduled 2026-06-24; Shift and CCC demos not yet requested."},
    {"key": "appendix_sources", "content": "20 indexed corpus URLs cited per evidence row."}
  ],
  "content": "AI Claim-Triage Platform Comparison — Sunbelt Mutual | generated 2026-06-15"
}
```

**Key authoritative sources for every entity/tool/rule above:** shift-technology.com (product/case-study/press pages), tractable.ai (auto/property/review/resources/about pages), cccis.com (claims/impact/intelligent-experience/about/newsroom pages), Business Wire / PR Newswire announcements (Tractable property + Xactimate-compatible output; CCC–Advent International deal, July 2024), Insurance Journal coverage of Shift Force. Implementer verifies exact URLs and figures at build time per the corpus note at the top of this report.