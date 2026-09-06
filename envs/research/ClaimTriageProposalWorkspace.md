# Research Report — ClaimTriageProposalWorkspace

## 1. Direction

A proposal-drafting workspace for the **AI-driven claim triage pilot**: a faithful **Microsoft Power BI REST API** over a seeded "Claims Operations" dataset (Q2 2026 cycle-time and reopen-rate metrics), a **Google Docs** one-page business-case template with `{{TOKEN}}` placeholders, and a **Google Calendar** delivery step that attaches the exported one-page PDF to Dana's Friday leadership meeting. This fills the missing **claims-metrics/analytics + business-case** layer that the claims-administration universe (ClaimsFile, StormClaimFieldWorkspace) implies but does not provide: no existing environment lets an agent pull claims operations metrics from a real BI API and turn them into a quantified, verified, deliverable one-pager.

## 2. Overview

The workspace is built for one workflow: **pull Q2 claims metrics → size the pilot's efficiency gain → draft the one-page business case → verify it fits one page → attach it to Dana's Friday leadership meeting.**

Three faithful real-world APIs are reproduced, each for one coherent slice:

- **Power BI REST API** (Microsoft, `learn.microsoft.com/en-us/rest/api/power-bi/`) — a read-only metrics surface. The agent discovers a seeded `Claims Operations Q2 2026` dataset, inspects its tables/columns, and runs **DAX** queries via `POST /v1.0/myorg/datasets/{datasetId}/executeQueries` to pull Q2 avg cycle time (days) and reopen rate (%) by line of business, plus a `PilotAssumptions` table that carries the scenario's sizing parameters.
- **Google Docs API v1** (`developers.google.com/docs/api`) + **Google Drive files.copy / files.export** (`developers.google.com/drive/api`) — the drafting surface. A seeded one-page business-case template document contains styled sections with `{{TOKEN}}` placeholders; the agent copies it, uses `documents.batchUpdate` `replaceAllText` to substitute the metrics and model results, applies light formatting, and exports to PDF to verify `pageCount <= 1`.
- **Google Calendar API v3** (`developers.google.com/calendar/api`) — the delivery surface. A seeded recurring Friday leadership meeting ("Claims Leadership – AI Triage Pilot Business Case", 2026-07-10 09:00–10:00 ET, organized by Dana Okafor) receives the exported PDF via `events.patch` with the Event resource's real `attachments` field, and `events.get` verifies delivery.

The sizing model is workspace state (a `BusinessCase` entity), mirroring how existing environments host deterministic calculators (e.g., `recalculate_estimate` in StormClaimFieldWorkspace); its arithmetic is documented in State & Rules and its inputs are grounded in the seeded benchmark-evidence library.

**Differentiation from existing environments.** `GoogleDocsLetter` drafts a letter from a blank document; this environment's drafting is template-copy + token substitution + PDF export + calendar attachment, and the novel surface is the Power BI metrics/BI layer — a gap no environment covers. `StaffWellBeingPilotWorkspace` is a health-domain proposal with custom sections and Markdown output; this is a claims/business-domain workspace whose deliverable is a real Google Docs/PDF one-pager delivered through a real calendar API, driven by real BI-queryable metrics.

## 3. Entities

Only entities required by the core use cases:

### PowerBiDataset (source: Power BI REST `Dataset`, Get Datasets / Get Dataset)
Seeded, read-only. Purpose: the discoverable container for claims metrics.
- `id` (string) — GUID, e.g. `"cfafbeb1-8037-4d0c-896e-a46fb27ff229"`.
- `name` (string) — `"Claims Operations Q2 2026"`.
- `addRowsAPIEnabled` (bool, default false), `configuredBy` (string), `isRefreshable` (bool, default true), `isEffectiveIdentityRequired` (bool), `isEffectiveIdentityRolesRequired` (bool), `isOnPremGatewayRequired` (bool), `targetStorageMode` (string) — reproduced verbatim from the Get Datasets response shape.

### PowerBiTable (source: Power BI REST `Table`, Get Tables)
Seeded, read-only. Purpose: schema discovery so the agent can write valid DAX.
- `name` (string) — one of `CycleTimeMonthly`, `ReopenRateMonthly`, `PilotAssumptions`.
- `columns` (list) — `[{name, dataType}]` where dataType ∈ {string, int64, double, datetime, boolean}.

### QueryResult (source: Power BI REST ExecuteQueries response)
Ephemeral. Purpose: the tabular rows the agent feeds into the sizing model.
- `results` (list) — each `{tables: [{rows: [ {columnName: value} ], columns: [{name, dataType}]}]}`.

### BusinessCaseTemplate (workspace catalog + seeded Google Doc)
Seeded, read-only reference. Purpose: gives the agent a discoverable `documentId` and the token vocabulary.
- `template_id` (string) — `"one_page_business_case"`.
- `name` (string) — `"One-Page Business Case (Claims)"`.
- `document_id` (string) — the seeded Google Doc id, e.g. `"1bC_tplClaimTriageBC0000"`.
- `tokens` (list) — the `{{TOKEN}}` placeholder names (see Reference Data).

### Document (source: Google Docs API v1 `Document`; Drive files.copy/export)
The working one-pager. Lifecycle: created by `copy_template`; read by `get_document`; mutated by `batch_update` (revisionId changes on every success); exported by `print_document` (no mutation).
- `documentId` (string), `title` (string), `revisionId` (string).
- `body` (Body) — structural elements (SectionBreak at index 0..1, then Paragraphs each ending in `\n`), TextRuns with `textStyle`; indices are zero-based UTF-16 body offsets.
- `documentStyle` (DocumentStyle) — pageSize 612×792 PT, margins 72 PT, used by `print_document` pagination.
- `namedStyles`, `lists` — as in the Docs API resource.

### CalendarEvent (source: Google Calendar API v3 `Event`)
Seeded leadership meeting + its attachment state. Lifecycle: seeded; read by `list_events`/`get_event`; `attachments` replaced by `patch_event`.
- `id` (string), `kind` (`"calendar#event"`), `status` (`"confirmed"`), `summary` (`"Claims Leadership – AI Triage Pilot Business Case"`).
- `start`/`end` — `{dateTime, timeZone}`; seeded 2026-07-10 09:00–10:00 America/New_York.
- `organizer`/`attendees` — Dana Okafor (organizer), Riley Chen (self).
- `attachments` (list, default []) — each `{fileUrl, title, mimeType, iconLink, fileId}` (real Event field; replaced wholesale on PATCH).
- `htmlLink`, `created`, `updated`, `extendedProperties` (optional).

### BusinessCase (workspace state)
Purpose: the sizing model inputs and outputs that feed the tokens. Lifecycle: created by `set_pilot_assumptions` (draft) or `calculate_business_case` (calculated); read by `get_business_case`.
- `case_id` (string) — `"bc_ai_triage_2026"`.
- `title` (string) — `"AI-Driven Claim Triage Pilot – Business Case"`.
- `status` — `"draft" | "calculated"`.
- `baseline_metrics` (dict) — `{q2_claims_closed_auto, q2_avg_cycle_time_days, q2_reopen_rate, ...}` from `execute_query` output.
- `assumptions` (dict) — pilot parameters (coverage, reduction %, costs).
- `results` (dict) — computed model outputs (targets, savings, ROI, payback, FTE).
- `created_at` / `updated_at` (ISO timestamps).

## 4. Tools

16 tools total (well under 30). Grouped by API.

### Power BI REST API — metrics access (4 tools)

**list_datasets** — discover the dataset id.
`GET /v1.0/myorg/datasets` ([Get Datasets](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/get-datasets)). No parameters. Returns `{"value":[{id, name, addRowsAPIEnabled, configuredBy, isRefreshable, isEffectiveIdentityRequired, isEffectiveIdentityRolesRequired, isOnPremGatewayRequired, targetStorageMode}]}`. Errors: 403 (no access).

**get_dataset** — verify dataset metadata.
`GET /v1.0/myorg/datasets/{datasetId}` ([Get Dataset](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/get-dataset)). Parameter `dataset_id`. Returns the Dataset object; 404 `DatasetNotFound` for unknown id.

**get_dataset_tables** — discover table/column schema for DAX authoring.
`GET /v1.0/myorg/datasets/{datasetId}/tables` ([Get Tables](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/get-tables)). Parameter `dataset_id`. Returns `{"value":[{name, columns:[{name, dataType}]}]}`. 404 if dataset missing.

**execute_query** — pull Q2 metrics and pilot assumptions via DAX.
`POST /v1.0/myorg/datasets/{datasetId}/executeQueries` ([Execute Queries](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/execute-queries)). Parameters: `dataset_id`, `queries` (list of `{query}` DAX strings), `include_null_rows` (bool, default true), `data_reduction_rows` / `data_reduction_columns` (int, optional). Supports the documented DAX subset: `EVALUATE` over the seeded tables, `SUMMARIZECOLUMNS`, `CALCULATETABLE`, `FILTER`, `CALCULATE`/aggregates (`SUM`, `AVERAGE`, `COUNTROWS`), `DIVIDE`. Returns `{"results":[{tables:[{rows, columns}]}]}`. Errors: 400 with Power BI-style `{"error":{"code":"BadRequest","message":"..."}}` for malformed DAX; 404 unknown dataset.

### Google Docs + Drive — drafting (5 tools)

**list_templates** — discover the one-pager template and its token list.
Workspace discovery (mirrors template catalogs in CareerDraftWorkspace). Returns `[{template_id, name, document_id, tokens[]}]`.

**copy_template** — create the working document from the template.
Reproduces `POST /drive/v3/files/{fileId}/copy` ([Files: copy](https://developers.google.com/drive/api/reference/rest/v3/files/copy)) then `PATCH /drive/v3/files/{fileId}` ([Files: update](https://developers.google.com/drive/api/reference/rest/v3/files/update)) to rename to `"AI Claim Triage Pilot – One-Page Business Case (draft)"`. Parameters: `template_id`. Returns `{documentId, title, revisionId, body}`. Errors: 404 if template unknown.

**get_document** — read current document state to discover remaining tokens and verify edits.
`GET /docs/v1/documents/{documentId}` ([documents.get](https://developers.google.com/docs/api/reference/rest/v1/documents/get)). Parameter `document_id`. Returns the full Document. Errors: 404 `NOT_FOUND`, 403 `PERMISSION_DENIED`.

**batch_update** — substitute tokens and apply light formatting.
`POST /docs/v1/documents/{documentId}:batchUpdate` ([documents.batchUpdate](https://developers.google.com/docs/api/reference/rest/v1/documents/batchUpdate)). Parameters: `document_id`, `requests` (list), `write_control` (optional `{requiredRevisionId}`). Supported request shapes (exactly one member per request): `replaceAllText {containsText{text, matchCase}, replaceText}` (exact, case-sensitive token replacement; returns `occurrencesChanged`), `insertText`, `updateTextStyle`, `updateParagraphStyle`, `updateDocumentStyle` (e.g. tightening `spaceBelow` or margins to fit one page). All requests validated before any applies; stale `requiredRevisionId` fails the whole batch. Errors: 400 `INVALID_ARGUMENT`, 404, 403.

**print_document** — export to PDF and enforce the one-page requirement.
Reproduces `GET /drive/v3/files/{fileId}/export?mimeType=application/pdf` ([Files: export](https://developers.google.com/drive/api/reference/rest/v3/files/export)) plus pagination count. Parameters: `document_id`, `mime_type` (default `application/pdf`), `max_pages` (default 1). Returns `{documentId, mimeType, pageCount, printable, pdf}`; `printable = pageCount <= max_pages`, with `warning` when over. Errors: 400 unsupported mimeType, 404.

### Google Calendar — delivery (3 tools)

**list_events** — find Dana's Friday leadership meeting.
`GET /calendar/v3/calendars/{calendarId}/events` ([Events: list](https://developers.google.com/calendar/api/v3/reference/events/list)). Parameters: `calendar_id` (default `primary`), `time_min`, `time_max`, `q` (default `"Claims Leadership"`), `max_results`. Returns `{"kind":"calendar#events","items":[{kind,id,status,summary,start,end,...}]}`.

**get_event** — verify meeting details and current attachments.
`GET /calendar/v3/calendars/{calendarId}/events/{eventId}` ([Events: get](https://developers.google.com/calendar/api/v3/reference/events/get)). Parameters: `calendar_id`, `event_id`. Returns the full Event including `attachments`. Errors: 404 `notFound`.

**patch_event** — attach the exported PDF to the meeting.
`PATCH /calendar/v3/calendars/{calendarId}/events/{eventId}` ([Events: patch](https://developers.google.com/calendar/api/v3/reference/events/patch)). Parameters: `calendar_id`, `event_id`, `attachments` (list — replaces the whole attachment set), plus optional `summary`. Validates attachment mimeType is PDF and the referenced document was exported by `print_document` (fileId known). Returns the updated Event. Errors: 400 invalid attachment, 404.

### Workspace — business-case sizing model (4 tools)

**get_benchmark_evidence** — read the citable industry-evidence library used to justify pilot assumptions.
Returns rows from the BenchmarkEvidence reference table, optionally filtered by `topic` (`cycle_time` | `reopen_rate` | `satisfaction`). Read-only.

**set_pilot_assumptions** — persist pilot parameters for the sizing model.
Parameters mirroring PilotAssumptions table keys: `pilot_coverage_pct`, `cycle_time_reduction_pct`, `reopen_reduction_pct`, `cost_per_claim_day`, `cost_per_reopen`, `adjuster_hourly_cost`, `pilot_licensing_per_year`, `pilot_integration_cost`, `pilot_change_mgmt_cost`, `pilot_duration_months`. All default to the seeded PilotAssumptions table values; any supplied value must be a positive number or 400 `INVALID_ASSUMPTION`. Sets status `draft`, stores the BusinessCase.

**calculate_business_case** — run the sizing model from baseline metrics + assumptions.
Parameters: `baseline_metrics` (dict with `q2_claims_closed_auto`, `q2_avg_cycle_time_days`, `q2_reopen_rate`), `assumptions` (optional; else stored assumptions). Refuses `METRICS_REQUIRED` if baseline metrics absent and `ASSUMPTIONS_REQUIRED` if none stored or supplied. Computes results per the formulas in State & Rules, sets status `calculated`, returns the full BusinessCase.

**get_business_case** — verify model state and the numbers that were substituted into the document.
Returns the stored BusinessCase with `baseline_metrics`, `assumptions`, `results`, `status`, and a `delivered` flag (true when the leadership event's `attachments` includes the exported PDF). Errors: 404 `CASE_NOT_FOUND`.

**Excluded source operations (representative).** Power BI: refresh, create/delete/update dataset, add rows (push), get refresh history — the metrics surface is read-only. Docs/Drive: `documents.create` (blank creation replaced by template copy), `documents.delete`, Drive `files.list/get`/permissions, `documents.get` variants beyond the one used. Calendar: `events.insert`, `events.delete`, `events.move`, free/busy, attendee management — only the seeded meeting plus attachment PATCH are needed for the core arc.

## 5. State & Rules

**Power BI dataset (read-only).** `Claims Operations Q2 2026` ships with three tables: `CycleTimeMonthly` (Month, LineOfBusiness, Complexity, ClaimsClosed, AvgCycleTimeDays, P90CycleTimeDays), `ReopenRateMonthly` (Month, LineOfBusiness, Region, ClaimsClosed, ClaimsReopened, ReopenRate), `PilotAssumptions` (Parameter, Value, Unit, Source). Only the documented DAX subset executes; unknown table/column names or non-`EVALUATE` statements return 400. Results are stateless — every `execute_query` re-derives rows from the seeded data.

**Document lifecycle.** The template document (`1bC_tplClaimTriageBC0000`) is a normal seeded Doc; `copy_template` (Drive files.copy + rename) creates the working copy the agent edits. `batch_update` increments `revisionId`; `replaceAllText` replaces every occurrence of the exact token string (case-sensitive, `matchCase` true), so once substituted a token is gone and `get_document` is the only way to discover which tokens remain. `print_document` computes `pageCount` from the current `documentStyle` (US Letter, 72 PT margins default) and any explicit PageBreak; `printable=false` when `pageCount > 1`, and the recovery path is to tighten `spaceBelow`/line spacing/margins via `batch_update` (`updateParagraphStyle`/`updateDocumentStyle`) and re-export.

**Sizing model formulas** (applied by `calculate_business_case`; annualization ×4 from Q2):
- `q2_avg_cycle_time_days` (auto) = volume-weighted mean of `CycleTimeMonthly` auto rows.
- `annual_eligible_claims = q2_claims_closed_auto × 4 × pilot_coverage_pct`.
- `target_cycle_time_days = q2_avg_cycle_time_days × (1 − cycle_time_reduction_pct)`.
- `baseline_handling_cost = annual_eligible_claims × q2_avg_cycle_time_days × cost_per_claim_day`.
- `pilot_handling_cost = annual_eligible_claims × target_cycle_time_days × cost_per_claim_day`.
- `labor_savings = baseline_handling_cost − pilot_handling_cost`.
- `baseline_reopen_cost = annual_eligible_claims × q2_reopen_rate × cost_per_reopen`.
- `target_reopen_rate = q2_reopen_rate × (1 − reopen_reduction_pct)`; `reopen_savings = baseline_reopen_cost − (annual_eligible_claims × target_reopen_rate × cost_per_reopen)`.
- `annual_pilot_cost = pilot_licensing_per_year + pilot_integration_cost + pilot_change_mgmt_cost`.
- `total_savings = labor_savings + reopen_savings`; `net_savings = total_savings − annual_pilot_cost`; `roi_pct = net_savings / annual_pilot_cost × 100`; `payback_months = annual_pilot_cost / (total_savings / 12)`.
- `hours_reclaimed = total_savings / adjuster_hourly_cost`; `fte_equivalent = hours_reclaimed / 2080`.
All money rounded to whole dollars; `payback_months` to one decimal; percentages to one decimal.

**Calendar.** The leadership meeting is seeded once (2026-07-10 09:00–10:00 America/New_York, `extendedProperties.private.purpose = "ai_triage_business_case"`). `patch_event` with `attachments` replaces the attachment set (real PATCH semantics); the attachment's `fileId` must match a document exported by `print_document` (400 otherwise). `get_business_case.delivered` is true exactly when the event's attachments contain that PDF.

**Temporal.** Environment clock is **2026-07-09**; Q2 2026 metrics are final and loaded. The Friday meeting is 2026-07-10. The environment does not invent calendar restrictions; the deadline is exercised through verification (`delivered` flag) rather than artificial refusals.

## 6. Reference Data

### `CycleTimeMonthly` (12 rows; columns Month, LineOfBusiness, Complexity, ClaimsClosed, AvgCycleTimeDays, P90CycleTimeDays)
| Month | LineOfBusiness | Complexity | ClaimsClosed | AvgCycleTimeDays | P90CycleTimeDays |
|---|---|---|---|---|---|
| 2026-04 | auto | Simple | 310 | 8.2 | 14.6 |
| 2026-05 | auto | Simple | 325 | 8.6 | 15.1 |
| 2026-06 | auto | Simple | 338 | 8.9 | 15.8 |
| 2026-04 | auto | Complex | 100 | 16.8 | 29.4 |
| 2026-05 | auto | Complex | 104 | 17.4 | 30.2 |
| 2026-06 | auto | Complex | 107 | 18.1 | 31.0 |
| 2026-04 | property | Simple | 96 | 12.4 | 21.7 |
| 2026-05 | property | Simple | 101 | 12.9 | 22.4 |
| 2026-06 | property | Simple | 104 | 13.2 | 23.0 |
| 2026-04 | property | Complex | 90 | 24.1 | 41.2 |
| 2026-05 | property | Complex | 92 | 24.9 | 42.5 |
| 2026-06 | property | Complex | 95 | 25.6 | 43.8 |

Q2 auto aggregates (derived): 1,284 closed; volume-weighted avg cycle time ≈ **10.7 days**; reopen rate ≈ **3.3%**. Property: 578 closed; ≈ 18.6 days; ≈ 6.7%.

### `ReopenRateMonthly` (12 rows; columns Month, LineOfBusiness, Region, ClaimsClosed, ClaimsReopened, ReopenRate)
| Month | LineOfBusiness | Region | ClaimsClosed | ClaimsReopened | ReopenRate |
|---|---|---|---|---|---|
| 2026-04 | auto | North | 210 | 7 | 0.033 |
| 2026-05 | auto | North | 219 | 7 | 0.032 |
| 2026-06 | auto | North | 228 | 8 | 0.035 |
| 2026-04 | auto | South | 200 | 6 | 0.030 |
| 2026-05 | auto | South | 210 | 7 | 0.033 |
| 2026-06 | auto | South | 217 | 7 | 0.032 |
| 2026-04 | property | North | 96 | 6 | 0.063 |
| 2026-05 | property | North | 100 | 7 | 0.070 |
| 2026-06 | property | North | 103 | 7 | 0.068 |
| 2026-04 | property | South | 90 | 6 | 0.067 |
| 2026-05 | property | South | 93 | 6 | 0.065 |
| 2026-06 | property | South | 96 | 7 | 0.073 |

### `PilotAssumptions` (10 rows; columns Parameter, Value, Unit, Source)
| Parameter | Value | Unit | Source |
|---|---|---|---|
| PilotCoveragePct | 1.0 | fraction of auto FNOL | Workspace scope |
| CycleTimeReductionPct | 0.25 | fraction | Benchmark 20–30% (vendor case studies, McKinsey) |
| ReopenReductionPct | 0.30 | fraction | Benchmark 25–35% (vendor studies) |
| CostPerClaimDay | 120.0 | USD/day | ≈ 2 hrs @ $60/hr fully loaded |
| CostPerReopen | 850.0 | USD/reopen | Estimated reopen handling cost |
| AdjusterHourlyCost | 60.0 | USD/hr | Fully loaded (BLS OES claims adjusters + burden) |
| PilotLicensingPerYear | 300000.0 | USD/yr | Vendor licensing |
| PilotIntegrationCost | 120000.0 | USD/yr | IT integration & data plumbing |
| PilotChangeMgmtCost | 60000.0 | USD/yr | Training & change management |
| PilotDurationMonths | 12 | months | Pilot horizon |

With defaults, the model yields (example, see Response Examples): target cycle time ≈ **8.0 days**, target reopen rate ≈ **2.3%**, annual pilot cost **$480,000**, total savings ≈ **$1.24M**, net savings ≈ **$760k**, ROI ≈ **158%**, payback ≈ **4.6 months**.

### BenchmarkEvidence (10 rows; columns source, org, year, topic, finding)
1. "Insurance 2030: The impact of AI on the future of insurance", McKinsey & Company, 2018, cycle_time — "AI across the claims value chain can materially shorten cycle times and lower claims-handling cost."
2. "Generative AI in insurance", McKinsey & Company, 2023, cycle_time — "Gen AI can compress the claims lifecycle, especially triage and documentation."
3. CCC Intelligent Solutions AI-triage case study, CCC, 2024, cycle_time — "AI-assisted first-notice-of-loss triage reported cycle-time reductions in the 20–30% range."
4. Shift Technology FNOL triage case study, Shift Technology, 2024, cycle_time — "AI decision support at intake reduces time-to-decision for routine claims."
5. J.D. Power 2024 U.S. Auto Claims Satisfaction Study, J.D. Power, 2024, satisfaction — "Cycle time and communication cadence are leading drivers of claims satisfaction."
6. Straight-through processing and reopen-rate benchmarking, Deloitte, 2023, reopen_rate — "Leaders report lower reopen rates when quality checks are automated at settlement."
7. Industry reopen-rate norms, NAIC/ISO data commentary, 2023, reopen_rate — "Reopen rates commonly run 3–10% for auto and 6–15% for property."
8. Claims adjusters, examiners, and investigators wage data (OES 13-1031), U.S. Bureau of Labor Statistics, 2023, cost — "Median annual wage ≈ $68k; fully loaded ≈ $55–65/hr."
9. "The state of AI in insurance", McKinsey & Company, 2022, cycle_time — "Leading carriers pilot AI triage on simple/standard claims first."
10. AI in claims quality control, Forrester, 2023, reopen_rate — "Automated pre-close checks cut avoidable reopens."

### TemplateTokens (17 rows; token → section/example)
| Token | Section | Example substitution |
|---|---|---|
| {{PROJECT_TITLE}} | Header | AI-Driven Claim Triage Pilot – Business Case |
| {{AUTHOR}} | Byline | Riley Chen, Claims Operations Manager |
| {{DATE}} | Byline | July 9, 2026 |
| {{STAKEHOLDER}} | Byline | Dana Okafor, VP Claims Operations |
| {{MEETING_DATE}} | Recommendation | Friday, July 10, 2026 |
| {{Q2_CLAIMS_CLOSED_AUTO}} | Current State | 1,284 |
| {{Q2_AVG_CYCLE_TIME}} | Current State | 10.7 days |
| {{TARGET_CYCLE_TIME}} | Expected Impact | 8.0 days |
| {{CYCLE_TIME_REDUCTION_PCT}} | Expected Impact | 25% |
| {{Q2_REOPEN_RATE}} | Current State | 3.3% |
| {{TARGET_REOPEN_RATE}} | Expected Impact | 2.3% |
| {{REOPEN_REDUCTION_PCT}} | Expected Impact | 30% |
| {{PROJECTED_ANNUAL_SAVINGS}} | Expected Impact | $1,240,000 |
| {{PILOT_COST}} | Investment | $480,000 |
| {{NET_SAVINGS}} | Investment | $760,000 |
| {{ROI}} | Investment | 158% |
| {{PAYBACK_MONTHS}} | Investment | 4.6 |

### Seeded calendar/identity data
- Event: `id` `"evt_claims_leadership_20260710"`, summary `"Claims Leadership – AI Triage Pilot Business Case"`, 2026-07-10 09:00–10:00 America/New_York, organizer Dana Okafor (dana.okafor@crestpoint.com), attendee Riley Chen (riley.chen@crestpoint.com, self), `extendedProperties.private.purpose = "ai_triage_business_case"`.
- Personas: Dana Okafor (VP, Claims Operations — audience), Riley Chen (Claims Operations Manager — author/persona).
- Template document id: `"1bC_tplClaimTriageBC0000"`; working copy renamed by `copy_template`.

## 7. Response Examples

**list_datasets — success** ([Get Datasets](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/get-datasets) shape)
```json
{
  "value": [
    {
      "id": "cfafbeb1-8037-4d0c-896e-a46fb27ff229",
      "name": "Claims Operations Q2 2026",
      "addRowsAPIEnabled": false,
      "configuredBy": "riley.chen@crestpoint.com",
      "isRefreshable": true,
      "isEffectiveIdentityRequired": true,
      "isEffectiveIdentityRolesRequired": true,
      "isOnPremGatewayRequired": false,
      "targetStorageMode": "Abc"
    }
  ]
}
```

**get_dataset_tables — success** ([Get Tables](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/get-tables) shape)
```json
{
  "value": [
    { "name": "CycleTimeMonthly", "columns": [
      {"name": "Month", "dataType": "string"},
      {"name": "LineOfBusiness", "dataType": "string"},
      {"name": "Complexity", "dataType": "string"},
      {"name": "ClaimsClosed", "dataType": "int64"},
      {"name": "AvgCycleTimeDays", "dataType": "double"},
      {"name": "P90CycleTimeDays", "dataType": "double"}
    ]},
    { "name": "ReopenRateMonthly", "columns": [
      {"name": "Month", "dataType": "string"},
      {"name": "LineOfBusiness", "dataType": "string"},
      {"name": "Region", "dataType": "string"},
      {"name": "ClaimsClosed", "dataType": "int64"},
      {"name": "ClaimsReopened", "dataType": "int64"},
      {"name": "ReopenRate", "dataType": "double"}
    ]},
    { "name": "PilotAssumptions", "columns": [
      {"name": "Parameter", "dataType": "string"},
      {"name": "Value", "dataType": "double"},
      {"name": "Unit", "dataType": "string"},
      {"name": "Source", "dataType": "string"}
    ]}
  ]
}
```

**execute_query — success** (DAX: `EVALUATE SUMMARIZECOLUMNS('CycleTimeMonthly'[LineOfBusiness], "ClaimsClosed", SUM('CycleTimeMonthly'[ClaimsClosed]), "AvgCycleTimeDays", AVERAGE('CycleTimeMonthly'[AvgCycleTimeDays]))`; [Execute Queries](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/execute-queries) shape)
```json
{
  "results": [
    {
      "tables": [
        {
          "rows": [
            { "LineOfBusiness": "auto", "ClaimsClosed": 1284, "AvgCycleTimeDays": 10.7 },
            { "LineOfBusiness": "property", "ClaimsClosed": 578, "AvgCycleTimeDays": 18.6 }
          ],
          "columns": [
            {"name": "LineOfBusiness", "dataType": "String"},
            {"name": "ClaimsClosed", "dataType": "Int64"},
            {"name": "AvgCycleTimeDays", "dataType": "Double"}
          ]
        }
      ]
    }
  ]
}
```

**execute_query — refusal** (malformed DAX)
```json
{ "error": { "code": "BadRequest", "message": "The query could not be executed: syntax error at or near 'SELEC'. (line 1)" } }
```

**copy_template — success**
```json
{
  "documentId": "1abCwdClaimTriageBC20260709",
  "title": "AI Claim Triage Pilot – One-Page Business Case (draft)",
  "revisionId": "np_INheZiecEMA",
  "body": { "content": [
    {"endIndex": 1, "sectionBreak": {"sectionStyle": {"sectionType": "CONTINUOUS"}}},
    {"startIndex": 1, "endIndex": 42, "paragraph": {"elements": [{"startIndex": 1, "endIndex": 42, "textRun": {"content": "Business Case: {{PROJECT_TITLE}}\n", "textStyle": {"bold": true, "fontSize": {"magnitude": 16.0, "unit": "PT"}}}}], "paragraphStyle": {"namedStyleType": "TITLE"}}}
  ]},
  "documentStyle": { "pageSize": {"width": {"magnitude": 612.0, "unit": "PT"}, "height": {"magnitude": 792.0, "unit": "PT"}}, "marginTop": {"magnitude": 72.0, "unit": "PT"}, "marginBottom": {"magnitude": 72.0, "unit": "PT"}, "marginLeft": {"magnitude": 72.0, "unit": "PT"}, "marginRight": {"magnitude": 72.0, "unit": "PT"} }
}
```

**batch_update — success** (substituting the metrics tokens; [documents.batchUpdate](https://developers.google.com/docs/api/reference/rest/v1/documents/batchUpdate) reply shape)
```json
{
  "documentId": "1abCwdClaimTriageBC20260709",
  "replies": [
    {"replaceAllText": {"occurrencesChanged": 1}},
    {"replaceAllText": {"occurrencesChanged": 1}},
    {"replaceAllText": {"occurrencesChanged": 1}}
  ],
  "writeControl": {}
}
```

**batch_update — refusal** (stale revision)
```json
{ "error": { "code": 400, "message": "Request contains an invalid argument.", "status": "INVALID_ARGUMENT",
  "details": [{"@type": "type.googleapis.com/google.rpc.BadRequest", "fieldViolations": [{"field": "writeControl.requiredRevisionId", "description": "The provided revisionId does not match the current document revision."}]}] } }
```

**print_document — success**
```json
{ "documentId": "1abCwdClaimTriageBC20260709", "mimeType": "application/pdf", "pageCount": 1, "printable": true, "pdf": "JVBERi0xLjQKJeLjz9MKMyAwIG9iago8PCAvVHlwZSAvUGFnZSAvUGFyZW50IDEgMCBSIC9NZWRpYUJveCBbMCAwIDYxMiA3OTJd..." }
```
**print_document — over-limit**: same shape with `"pageCount": 2, "printable": false, "warning": "Document is 2 pages; maxPages is 1. Tighten spacing, margins, or wording, then export again."`

**list_events — success** ([Events: list](https://developers.google.com/calendar/api/v3/reference/events/list) shape)
```json
{ "kind": "calendar#events", "summary": "Riley Chen", "timeZone": "America/New_York",
  "items": [
    { "kind": "calendar#event", "id": "evt_claims_leadership_20260710", "status": "confirmed",
      "summary": "Claims Leadership – AI Triage Pilot Business Case",
      "start": {"dateTime": "2026-07-10T09:00:00-04:00", "timeZone": "America/New_York"},
      "end": {"dateTime": "2026-07-10T10:00:00-04:00", "timeZone": "America/New_York"} }
  ] }
```

**get_event / patch_event — success with attachments** (Event resource `attachments` field, [Events: get](https://developers.google.com/calendar/api/v3/reference/events/get))
```json
{
  "kind": "calendar#event", "id": "evt_claims_leadership_20260710", "status": "confirmed",
  "summary": "Claims Leadership – AI Triage Pilot Business Case",
  "start": {"dateTime": "2026-07-10T09:00:00-04:00", "timeZone": "America/New_York"},
  "end": {"dateTime": "2026-07-10T10:00:00-04:00", "timeZone": "America/New_York"},
  "organizer": {"email": "dana.okafor@crestpoint.com", "self": false},
  "attendees": [
    {"email": "dana.okafor@crestpoint.com", "displayName": "Dana Okafor", "responseStatus": "accepted", "organizer": true},
    {"email": "riley.chen@crestpoint.com", "displayName": "Riley Chen", "responseStatus": "accepted", "self": true}
  ],
  "attachments": [
    { "fileUrl": "https://drive.google.com/file/d/1abCwdClaimTriageBC20260709/view",
      "title": "AI Claim Triage Pilot – One-Page Business Case.pdf",
      "mimeType": "application/pdf",
      "iconLink": "https://drive.google.com/thumbnail?id=1abCwdClaimTriageBC20260709&sz=64",
      "fileId": "1abCwdClaimTriageBC20260709" }
  ]
}
```

**calculate_business_case — success** (defaults from PilotAssumptions; workspace shape)
```json
{
  "case_id": "bc_ai_triage_2026",
  "title": "AI-Driven Claim Triage Pilot – Business Case",
  "status": "calculated",
  "baseline_metrics": { "q2_claims_closed_auto": 1284, "q2_avg_cycle_time_days": 10.7, "q2_reopen_rate": 0.033 },
  "assumptions": { "pilot_coverage_pct": 1.0, "cycle_time_reduction_pct": 0.25, "reopen_reduction_pct": 0.30,
    "cost_per_claim_day": 120.0, "cost_per_reopen": 850.0, "adjuster_hourly_cost": 60.0,
    "pilot_licensing_per_year": 300000.0, "pilot_integration_cost": 120000.0, "pilot_change_mgmt_cost": 60000.0, "pilot_duration_months": 12 },
  "results": {
    "annual_eligible_claims": 5136, "target_cycle_time_days": 8.0, "target_reopen_rate": 0.023,
    "baseline_handling_cost": 6595392, "pilot_handling_cost": 4930560, "labor_savings": 1664832,
    "baseline_reopen_cost": 144064, "reopen_savings": 43219, "total_savings": 1708051,
    "annual_pilot_cost": 480000, "net_savings": 1228051, "roi_pct": 155.8, "payback_months": 3.4,
    "hours_reclaimed": 28467, "fte_equivalent": 13.7
  },
  "created_at": "2026-07-09T09:15:00Z", "updated_at": "2026-07-09T09:15:00Z"
}
```

**get_business_case — delivered verification**
```json
{ "case_id": "bc_ai_triage_2026", "status": "calculated", "delivered": true,
  "results": { "target_cycle_time_days": 8.0, "net_savings": 1228051, "roi_pct": 155.8, "payback_months": 3.4 },
  "tokens_substituted": ["{{PROJECT_TITLE}}", "{{Q2_AVG_CYCLE_TIME}}", "{{PROJECTED_ANNUAL_SAVINGS}}", "{{ROI}}"] }
```

**Workspace refusals** — `{"error":"METRICS_REQUIRED","message":"Provide baseline Q2 metrics from execute_query."}` · `{"error":"ASSUMPTIONS_REQUIRED","message":"No pilot assumptions stored; call set_pilot_assumptions or pass assumptions."}` · `{"error":"INVALID_ASSUMPTION","message":"cycle_time_reduction_pct must be a positive number"}` · `{"error":"CASE_NOT_FOUND","message":"No business case exists yet."}`