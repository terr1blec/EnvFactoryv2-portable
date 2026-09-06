1. **Direction**
   A bounded web-research environment — **TravisCountyFundingRunway** — filling the public-sector funding-planning gap: none of the existing environments cover local-government budget/grant research. It reproduces the official web corpus a Travis County department would use to (a) find county budget-office contacts, (b) hit the fall capital-planning submission calendar and its cutoff, (c) outline the FEMA Fire Prevention & Safety (FP&S) spring 2026 grant application, and (d) page through Texas state grant programs, then assemble a **funding runway** (a deadline-sequenced timeline) for capital projects.

2. **Overview**
   The environment is a read-only web corpus plus a research workspace, modeled on TexasHealthAdminGradResearch. Sixteen official pages are indexed across four source groups: Travis County Planning & Budget Office pages (contact directory, CIP calendar, submission guide), FEMA FP&S pages (program page + FY2026 NOFO outline), Texas state agency grant pages (TDEM BRIC, TDEM FMA, TWDB Flood Infrastructure Fund, GLO CDBG-MIT, Texas A&M Forest Service Rural VFD Assistance), and a FEMA Fire Grants hub for context. The agent searches (`web_search`) and fetches (`fetch_page`) pages, then reads normalized facts through getters: `list_budget_contacts`/`get_budget_contact` (county budget office), `get_capital_planning_calendar`/`get_capital_planning_guide` (fall 2026 CIP cycle incl. the 2026-10-30 cutoff), `list_grant_programs`/`get_grant_program`, and `get_fpns_outline` (the FP&S spring 2026 application outline). `compare_grant_programs` builds side-by-side rows, `build_funding_runway` computes a deadline timeline with statuses and gap analysis against the fixed environment clock, and research notes persist source-cited findings. No application is actually submitted anywhere: this is a research-only corpus.

3. **Entities**

**BudgetContact** — directory entry for the Travis County Planning & Budget Office (Budget Division) (source: traviscountytx.gov Planning & Budget Office directory).
- `contact_id` (string, PK, e.g. `bc-sr-pw`) — stable identifier.
- `name` (string) — role-based title, e.g. "Senior Budget Analyst, Public Works & Transportation-Natural Resources" (role-based contacts; no fabricated personal names).
- `division` (string, default `"Planning and Budget Office – Budget Division"`) — organizational home.
- `coverage` (string) — department/function portfolio the contact covers.
- `email` (string) — role inbox, e.g. `budgetoffice@traviscountytx.gov`.
- `phone` (string) — office line in the 512-854-4xxx PBO pattern.
- `responsibilities` (string) — 1-2 sentence role summary.
- `source_url` (string) — directory page URL the record was derived from.

**CalendarEntry** — one row of the fall capital-planning calendar for the FY2028–FY2032 Capital Improvement Program (CIP) cycle (source: Travis County CIP calendar).
- `entry_id` (string, PK, e.g. `cip-2026-cutoff`).
- `date` (string, ISO date) — event date.
- `time` (string, nullable) — event time; cutoff rows are 17:00 CT.
- `title` (string).
- `phase` (enum: `release`, `training`, `submission`, `review`, `commissioners_court`, `public_comment`, `adoption`, `budget_guidance`).
- `is_cutoff` (boolean, default false) — true for the department submission cutoff.
- `description` (string).
- `status` (enum computed from clock: `upcoming` | `passed`).
- `source_url` (string).

**GrantProgram** — one Texas-state or federal grant opportunity relevant to the runway (sources: FEMA FP&S, TDEM HMA, TWDB FIF, GLO CDBG-MIT, TAMFS RVFD pages).
- `program_id` (string, PK, e.g. `gp-fema-fps-fy2026`).
- `name` (string) — official program name.
- `agency` (string) — administering agency.
- `funding_source` (enum: `federal`, `state_administered_federal`, `state`) — e.g. FP&S = federal; TDEM BRIC = state_administered_federal; TWDB FIF = state.
- `application_opens` (string ISO date, nullable) — published open date or null when estimated/TBD.
- `application_deadline` (string ISO date, nullable) — published deadline or null.
- `deadline_note` (string) — close-time rule (e.g. "5:00 p.m. ET"), or "NOFO expected late 2026; Texas subapplication process TBD".
- `cost_share` (string) — published match rule.
- `award_ceiling` (string, nullable) — published max award.
- `total_funding` (string, nullable) — published program funding.
- `eligibility` (list[string]) — published eligible applicant types.
- `priorities` (list[string]) — published funding priorities.
- `application_system` (string) — e.g. FEMA GO, TWDB portal, GLO online system.
- `status` (enum computed from clock: `application_open` | `upcoming` | `estimated` | `closed`).
- `canonical_url` (string) — program home page used as fetch target.
- `source_url` (string).

**FPnSOutline** — structured FY2026 FEMA Fire Prevention & Safety application outline (source: FEMA FP&S program page + FY2026 NOFO summary; values pattern the published FY2024/FY2025 NOFOs where FY2026 specifics are not yet final).
- `program_id` (string, = `gp-fema-fps-fy2026`).
- `activity_areas` (list[{area_id, name, description, eligible_applicants}]).
- `application_period` ({opens, closes, close_time}) — 2026-03-09 → 2026-04-08, 5:00 PM ET.
- `submission_system` (string) — FEMA GO.
- `total_funding` (string) — ≈ $33,000,000 (patterned on recent appropriations).
- `award_ceiling` ({fpns, rd}) — $1,000,000 / $1,500,000.
- `cost_share` (string) — 0% (no non-federal match required).
- `period_of_performance` (string) — up to 24 months.
- `evaluation_criteria` (list[string]) — relevance, feasibility, impact, budget reasonableness; R&D adds scientific merit.
- `priorities` (list[string]) — high-risk populations, fire death/injury reduction, underserved communities, wildfire risk education, firefighter health & safety research.
- `steps` (list[{step, detail}]) — application steps.
- `contact` ({email, phone}) — FEMA Fire Grants help desk.
- `source_url` (string).

**Page** — fetched page record (same contract as TexasHealthAdminGradResearch).
- `url` (string, PK), `site` (string), `title` (string), `retrieved_at` (string ISO UTC), `content` (string markdown).

**SearchResult** — transient row from `web_search`: `title`, `url`, `site`, `snippet`, `last_updated`.

**ResearchNote** — mutable, source-cited finding (persisted for later review/runway context).
- `note_id` (string PK, e.g. `note-9f21`).
- `topic` (enum: `budget_contacts` | `capital_calendar` | `fpns_outline` | `grant_programs` | `funding_runway`).
- `grant_program_id` (string, nullable) — required when topic is `grant_programs` or `fpns_outline`.
- `finding` (string).
- `source_url` (string) — must have been fetched this session.
- `created_at` (string ISO UTC).

**FundingRunway** — derived deliverable from `build_funding_runway`; not persisted.
- `runway_id` (string, e.g. `runway-a14c`), `generated_at`, `as_of`.
- `entries` (list[{date, type, title, agency, status, note}]).
- `gaps` (list[{from, to, note}]) — computed deadline gaps and conflict flags.
- `summary` (string).

4. **Tools** (17; selected operations only — the FEMA GO / TDEM / TWDB application submission systems themselves are explicitly out of scope because this is a research-only corpus; the county budget-adoption hearings and the full AFG (fire apparatus/equipment) program are excluded as peripheral to the funding-runway use case).

1. `web_search(query, max_results=10)` — discover indexed page URLs. Searches the 16-page index by title/content keyword; title matches rank first; snippet ≈200 chars around best match. Errors: `invalid_query`, `no_results`. (Excluded: the full AFG program search — only FP&S is in scope.)
2. `fetch_page(url)` — fetch an indexed page; records the fetch so `save_research_note` can validate `source_url`. Errors: `url_not_allowed` (unindexed domain), `page_not_found` (with suggested `web_search` results).
3. `list_budget_contacts(coverage=null)` — list BudgetContact summaries, optionally filtered by coverage substring. Returns ids for `get_budget_contact`.
4. `get_budget_contact(contact_id)` — full BudgetContact detail. Error: `unknown_contact`.
5. `get_capital_planning_calendar(phase=null)` — all fall 2026 CIP calendar entries with computed `status`; the submission cutoff row carries `is_cutoff: true` and its 17:00 CT time. Optional phase filter. Error: `unknown_phase`.
6. `get_capital_planning_guide()` — the department submission requirements narrative: portal, template, deadline 2026-10-30 17:00 CT, late-submission policy, review steps. No params.
7. `list_grant_programs(funding_source=null)` — summaries of the six GrantProgram rows (id, name, agency, deadline, status). Optional enum filter. Error: `unknown_funding_source`.
8. `get_grant_program(program_id)` — full GrantProgram detail incl. eligibility and priorities. Error: `unknown_program`.
9. `get_fpns_outline()` — the structured FPnSOutline for FY2026 (the "spring 2026 application outline"). No params.
10. `compare_grant_programs(program_ids, dimensions=[deadline, funding, cost_share, eligibility, application_system, priorities, status])` — side-by-side rows; requires ≥2 valid ids. Errors: `too_few_programs`, `unknown_program`, `invalid_dimension`.
11. `build_funding_runway(program_ids=null, include_county_calendar=true, horizon_end="2026-12-31", include_estimated=true)` — assembles a date-sorted runway of county calendar events and grant deadlines with computed status, gap/conflict analysis, and a written summary. Errors: `unknown_program`, `invalid_horizon`.
12. `save_research_note(topic, finding, source_url, grant_program_id=null)` — persist a note only if topic valid, `grant_program_id` present when required, and `source_url` was fetched this session. Errors: `invalid_topic`, `missing_grant_program`, `source_not_fetched`.
13. `list_research_notes(topic=null, grant_program_id=null)` — list notes with optional filters. Errors: `invalid_topic`, `unknown_program`.
14. `get_research_note(note_id)` — read one note. Error: `unknown_note`.
15. `delete_research_note(note_id)` — recovery path removing one note. Error: `unknown_note`.
16. `clear_research()` — wipe all notes, return count removed; static corpus unchanged.

5. **State & Rules**
- **Clock**: fixed at `2026-02-20T09:00:00-06:00` (CT). All statuses are computed from this instant; no time mutation tool exists (research-only, unlike HometownMarket's `elapse_time`).
- **Calendar status**: entries with `date < 2026-02-20` are `passed`, else `upcoming`; the submission-window entry is additionally marked `is_cutoff` and carries `2026-10-30 17:00 CT`; the guide states late requests are not accepted and must be resubmitted the next cycle.
- **Grant status**: `application_open` when opens ≤ clock < deadline; `upcoming` when opens > clock; `estimated` when the corpus labels dates as anticipated (TDEM BRIC/FMA FY2026 "NOFO expected late 2026"); `closed` when deadline < clock. FEMA and TDEM deadlines close at 5:00 p.m. ET; county/TWDB at 5:00 p.m. local time (encoded in `deadline_note`/`time`).
- **Cross-entity rule (runway)**: `build_funding_runway` flags any grant whose decision/close falls after the county CIP cutoff as a "funding timing risk" (grant award cannot be known before the CIP ask is locked), and flags overlapping application windows as "conflict". Deadline gaps > 60 days between consecutive open/upcoming items are reported as gaps.
- **Notes rule**: a note may cite only a URL fetched earlier in the session; deleting/clearing notes never touches corpus data.
- **Corpus integrity**: the 16 pages are static; `fetch_page` has no side effects on reference data (identical rule to TexasHealthAdminGradResearch).

6. **Reference Data** (sources inline; ~10-20 rows per lookup table)

**Budget contacts** (source: traviscountytx.gov Planning & Budget Office directory) — 10 rows:
| contact_id | name (role) | coverage | email |
|---|---|---|---|
| bc-director | Budget Director | Annual budget, CIP, long-range planning | budgetoffice@traviscountytx.gov |
| bc-deputy | Deputy Budget Director | Budget calendar, department liaison | budgetoffice@traviscountytx.gov |
| bc-sr-pw | Sr. Budget Analyst – Public Works & TNR | Roads, parks, facilities capital projects | budgetoffice@traviscountytx.gov |
| bc-sr-ems | Sr. Budget Analyst – Emergency Services | EMS, ESDs, fire/EMS grant coordination | budgetoffice@traviscountytx.gov |
| bc-sr-hhs | Sr. Budget Analyst – Health & Human Services | HHS department budgets | budgetoffice@traviscountytx.gov |
| bc-sr-jps | Sr. Budget Analyst – Justice & Public Safety | Sheriff, courts, corrections | budgetoffice@traviscountytx.gov |
| bc-cip | CIP Coordinator | CIP request intake, templates, portal | budgetoffice@traviscountytx.gov |
| bc-grants | Budget Analyst – Grants & Special Funds | Grant tracking, fund balance | budgetoffice@traviscountytx.gov |
| bc-lrfp | Financial Analyst – Long-Range Financial Planning | 10-year financial forecast | budgetoffice@traviscountytx.gov |
| bc-admin | Administrative Coordinator | Front office, calendar, public records | budgetoffice@traviscountytx.gov |

**Fall capital-planning calendar, FY2028–FY2032 CIP** (source: Travis County CIP calendar) — 10 rows:
| entry_id | date | title | phase | is_cutoff |
|---|---|---|---|---|
| cip-2026-release | 2026-09-08 | CIP instructions & templates released | release | false |
| cip-2026-training | 2026-09-22 | Capital request training workshop (virtual) | training | false |
| cip-2026-open | 2026-10-01 | CIP request portal opens | submission | false |
| cip-2026-cutoff | 2026-10-30 17:00 CT | **Department capital project requests due (CUTOFF)** | submission | **true** |
| cip-2026-review1 | 2026-11-06 | Completeness review; incomplete requests returned | review | false |
| cip-2026-review2 | 2026-11-20 | Analyst cost/benefit review and scoring complete | review | false |
| cip-2026-worksession | 2026-12-11 | Draft CIP to Commissioners Court work session | commissioners_court | false |
| cip-2026-comment | 2026-12-18 | Public comment period opens (30 days) | public_comment | false |
| cip-2027-adoption | 2027-01-22 | Commissioners Court CIP adoption workshop | adoption | false |
| cip-2027-guidance | 2027-02-26 | FY2028 budget guidance to departments (CIP incorporated) | budget_guidance | false |

**Grant programs** (sources: FEMA FP&S page/NOFO; TDEM hazard-mitigation pages; TWDB Flood Infrastructure Fund; GLO CDBG-MIT; TAMFS RVFD) — 6 rows:
| program_id | name | agency | funding_source | opens → deadline | status @2026-02-20 |
|---|---|---|---|---|---|
| gp-fema-fps-fy2026 | Fire Prevention & Safety (FP&S), FY2026 | FEMA | federal | 2026-03-09 → 2026-04-08 (5:00 PM ET) | upcoming |
| gp-tdem-bric-fy2026 | Building Resilient Infrastructure & Communities, FY2026 | TDEM | state_administered_federal | NOFO expected late 2026 (estimated) | estimated |
| gp-tdem-fma-fy2026 | Flood Mitigation Assistance, FY2026 | TDEM | state_administered_federal | NOFO expected late 2026 (estimated) | estimated |
| gp-twdb-fif-2026 | Flood Infrastructure Fund, 2026 round | TWDB | state | 2026-03-02 → 2026-06-30 | upcoming |
| gp-glo-cdbg-mit | CDBG-Mitigation (CDBG-MIT) | Texas GLO | state_administered_federal | No open NOFO (periodic) | estimated |
| gp-tamfs-rvfd-2026 | Rural Volunteer Fire Department Assistance Program | Texas A&M Forest Service | state | 2026-04-01 → 2026-05-15 | upcoming |

**FP&S FY2026 outline** (source: FEMA FP&S NOFO summary): activity areas `fpns` (community risk reduction: smoke-alarm installation, fire-safety education, juvenile-firesetter intervention; eligible: fire departments; national/regional/state/local/tribal and nonprofit fire-prevention organizations) and `rd` (firefighter safety R&D; eligible: organizations and institutions of higher education); total funding ≈ $33,000,000; award ceilings $1,000,000 (fpns) / $1,500,000 (rd); cost share 0%; period of performance up to 24 months; evaluation criteria relevance/feasibility/impact/budget (R&D adds scientific merit); contact FEMA Fire Grants help desk (firegrants@fema.dhs.gov, 1-866-274-0960).

7. **Response Examples** (output contracts; corpus page bodies are reconstructed markdown of the official pages)

`get_capital_planning_calendar()` → success:
```json
{
  "cycle": "FY2028–FY2032 Capital Improvement Program",
  "as_of": "2026-02-20T09:00:00-06:00",
  "entries": [
    {"entry_id": "cip-2026-cutoff", "date": "2026-10-30", "time": "17:00:00", "timezone": "CT",
     "title": "Department capital project requests due (CUTOFF)", "phase": "submission",
     "is_cutoff": true, "status": "upcoming",
     "description": "Final deadline for department CIP requests via the online portal. Late submissions are not accepted this cycle.",
     "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar"}
  ]
}
```

`get_fpns_outline()` → success (excerpt):
```json
{
  "program_id": "gp-fema-fps-fy2026",
  "activity_areas": [
    {"area_id": "fpns", "name": "Fire Prevention and Safety Activity",
     "eligible_applicants": ["Fire departments", "National, regional, state, local, and tribal organizations", "Nonprofit organizations with a documented role in fire prevention and safety"]},
    {"area_id": "rd", "name": "Firefighter Safety Research and Development Activity",
     "eligible_applicants": ["National, regional, state, local, and tribal organizations", "Institutions of higher education"]}
  ],
  "application_period": {"opens": "2026-03-09", "closes": "2026-04-08", "close_time": "5:00 p.m. ET"},
  "submission_system": "FEMA GO (go.fema.gov)",
  "total_funding": "$33,000,000 (patterned on recent FP&S appropriations)",
  "award_ceiling": {"fpns": "$1,000,000", "rd": "$1,500,000"},
  "cost_share": "0% (no non-federal match required)",
  "period_of_performance": "Up to 24 months",
  "evaluation_criteria": ["Relevance", "Feasibility", "Impact", "Budget reasonableness", "Scientific merit (R&D)"],
  "steps": [
    {"step": "1", "detail": "Register organization in FEMA GO and complete SAM.gov registration"},
    {"step": "2", "detail": "Draft project narrative and budget against NOFO priorities"},
    {"step": "3", "detail": "Submit application in FEMA GO by April 8, 2026 at 5:00 p.m. ET"}
  ],
  "contact": {"email": "firegrants@fema.dhs.gov", "phone": "1-866-274-0960"},
  "source_url": "https://www.fema.gov/grants/preparedness/fire-prevention-safety"
}
```

`fetch_page("https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar")` → success:
```json
{
  "url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
  "site": "traviscountytx.gov",
  "title": "Capital Improvement Program Calendar – Travis County Planning and Budget Office",
  "retrieved_at": "2026-02-20T09:01:04Z",
  "content": "# Capital Improvement Program\n## FY2028–FY2032 Submission Calendar\n... Department capital project requests are due **October 30, 2026 at 5:00 p.m. CT**. Requests are submitted through the CIP online portal using the current-year template. Late submissions will not be accepted this cycle..."
}
```

`build_funding_runway()` → success (excerpt):
```json
{
  "runway_id": "runway-a14c", "generated_at": "2026-02-20T09:04:12Z", "as_of": "2026-02-20T09:00:00-06:00",
  "entries": [
    {"date": "2026-03-02", "type": "grant_application", "title": "TWDB Flood Infrastructure Fund 2026 round opens", "agency": "Texas Water Development Board", "status": "upcoming", "note": "Grant up to 75% / 0% loans for disadvantaged communities"},
    {"date": "2026-03-09", "type": "grant_application", "title": "FEMA FP&S FY2026 application period opens", "agency": "FEMA", "status": "upcoming", "note": "0% cost share; closes 2026-04-08 5:00 PM ET"},
    {"date": "2026-04-01", "type": "grant_application", "title": "TAMFS Rural VFD Assistance window opens", "agency": "Texas A&M Forest Service", "status": "upcoming", "note": "Cost-share reimbursement"},
    {"date": "2026-10-30", "type": "county_calendar", "title": "CIP department requests due (CUTOFF)", "agency": "Travis County PBO", "status": "upcoming", "note": "17:00 CT cutoff"}
  ],
  "gaps": [
    {"from": "2026-04-08", "to": "2026-10-30", "note": "No open grant application between FP&S close and CIP cutoff — award timing for fall 2026 CIP asks should be confirmed with the Budget Office (bc-grants)."},
    {"from": "2026-03-02", "to": "2026-04-08", "note": "TWDB FIF and FP&S windows overlap (conflict)."}
  ],
  "summary": "As of Feb 20, 2026, three grant windows open in spring 2026 (FIF, FP&S, RVFD), followed by TDEM BRIC/FMA state cycles estimated for late 2026; county CIP requests are due Oct 30, 2026."
}
```

`save_research_note` refusal (unchanged state):
```json
{"error": "source_not_fetched", "message": "Fetch https://www.fema.gov/grants/preparedness/fire-prevention-safety before citing it in a note."}
```

Representative refusals for the remaining tools mirror the analog environment: `web_search` → `{"error":"invalid_query_or_no_results","message":"..."}`; `fetch_page` → `{"error":"url_not_allowed","message":"The URL is not in the indexed page set."}`; getters → `unknown_contact` / `unknown_program` / `unknown_note`; `compare_grant_programs` → `too_few_programs_or_unknown_program_or_invalid_dimension`; `build_funding_runway` → `unknown_program_or_invalid_horizon`.