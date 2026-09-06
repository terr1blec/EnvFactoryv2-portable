# Travis County Fire Marshal's Office — Grants & Smart Detection Pilot Workstation

## 1. Direction
First environment (no prior catalogue): a **Travis County Fire Marshal's Office workstation** — a single-user county workstation (Outlook email, web access, spreadsheet/document/presentation tooling) for researching FEMA FP&S/AFG and Texas grant programs, building a smart-detection/IoT pilot cost model, running vendor outreach (Siemens, Honeywell, Bosch, Johnson Controls, + wildfire-IoT specialists), and drafting the pilot proposal memo and briefing deck. This fills the **public-safety grants-administration** gap from a standing start.

## 2. Overview
The user is a Fire Prevention Specialist/Grants Coordinator at the **Travis County Fire Marshal's Office (FMO)** in Austin, TX. The FMO is responsible for fire investigations, fire inspections, fire code enforcement, and fire prevention education in the **unincorporated areas of Travis County** (traviscountytx.gov/fire-marshal, traviscountytx.gov/fire-marshal/about-us). The county sits in a wildfire-prone wildland–urban interface (cedar/juniper fuel, seasonal burn bans) and uses Microsoft Outlook for county email (mail.traviscountytx.gov, traviscountytx.gov/owa).

The environment date is **Monday, June 8, 2026** — inside the FY2025 FEMA fire-grant application window (**open May 19, 2026 9:00 a.m. ET; close June 22, 2026 5:00 p.m. ET** for AFG, SAFER, and FP&S; late submissions never accepted — fema.gov/grants/preparedness/firefighters, content.govdelivery.com/accounts/USDHSFEMA/bulletins/41bc7be). Total FY2025 fire-grant funding is **$648M** (AFG + SAFER + FP&S), of which **$32.4M** goes to FP&S (iafc.org/blogs/blog/iafc/2026/05/20/fema-announces-$648-million-for-fy2025-fire-grant-programs). The FMO wants to **pilot an early fire-detection / IoT sensor network** in high-risk unincorporated areas, funded through FP&S (and possibly AFG), with state/regional co-funding options (Texas A&M Forest Service Rural VFD Assistance Program — tfsweb.tamu.edu; CAPCOG — capcog.org).

Core resources and their relations: **GrantPrograms** (federal/state funding with deadlines & cost-share rules) → the **Vendors** and their **CapabilitySheets/Quotes** (technology + pricing) → a **Spreadsheet** cost model (3-year TCO, cost-share math) → a **Memo** (pilot proposal draft) and **SlideDeck** (leadership briefing), all coordinated through **Email** (county Outlook) and an outreach **tracker**.

## 3. Entities
Every entity below traces to an authentic source (FEMA/grants.gov/FEMA GO, vendor sites, Microsoft Graph, Google Workspace REST APIs, Travis County sites). Field types: `string`, `int`, `float`, `bool`, `date` (ISO-8601), `list`, `object`, `enum`.

### 3.1 `StaffProfile` (workstation user)
Purpose: identity of the person operating the workstation; grounds the county email context.
- `user_id` (string) — e.g. `"fireprevention"` (default).
- `display_name` (string) — `"Fire Prevention Specialist / Grants Coordinator"`.
- `email` (string, default `fireprevention@traviscountytx.gov`) — county mailbox, @traviscountytx.gov domain (traviscountytx.gov/owa).
- `organization` (string, default `"Travis County Fire Marshal's Office, Emergency Services"`).
- `phone` (string, default `"(512) 854-9XXX"` — county exchange 512-854-XXXX per traviscountytx.gov).
- `supervisor_email` (string, default `firemarshal@traviscountytx.gov`).

### 3.2 `EmailMessage` (county email — Microsoft Graph `message` resource)
Purpose: the message envelope for inbox/sent/draft mail. Grounded in Graph `message` resource (learn.microsoft.com/graph/api/message-get).
- `id` (string) — server message id.
- `subject` (string).
- `body` (object) — `{contentType: "html"|"text", content: string}`.
- `body_preview` (string).
- `from`, `sender` (objects) — `{emailAddress: {name, address}}`.
- `to_recipients`, `cc_recipients`, `bcc_recipients`, `reply_to` (lists of `{emailAddress:{name,address}}`).
- `received_date_time`, `sent_date_time`, `created_date_time` (date).
- `has_attachments` (bool), `attachments` (list of `{name, contentType, sizeBytes, contentBytes(base64)}`).
- `is_read`, `is_draft` (bool), `importance` (enum `low|normal|high`).
- `parent_folder_id` (string), `conversation_id` (string), `web_link` (string), `flag` (object `{flagStatus}`).
- `categories` (list).

### 3.3 `Contact` (address book)
Purpose: county staff and vendor contacts for email outreach. Grounded: Outlook contacts + public vendor contact practice.
- `contact_id` (string), `name`, `organization`, `role`, `email` (string), `phone` (string), `notes`.

### 3.4 `Vendor`
Purpose: smart-detection/IoT suppliers under evaluation. Product lines are real (siemens.com/en-us/products/cerberus/pro; fire.honeywell.com; boschbuildingtechnologies.com/lifesafetysystems/en/products/fire-and-smoke-detection-camera; johnsoncontrols.com/fire-detection/control-units; dryad.net/silvanet; pano.ai/solution).
- `vendor_key` (string, enum) — `siemens|honeywell|bosch|johnson_controls|dryad|pano_ai|ororatech|smoked|technosylva|firescout|n5_sensors|envirovision`.
- `name` (string) — legal vendor name.
- `brand_product` (string) — real product line (e.g., `"Cerberus PRO / Cerberus Nova"`).
- `technology` (string) — detection approach (e.g., `"IoT multi-sensor detectors with cloud connectivity"`).
- `connectivity` (string) — e.g., `"IP/cloud gateway"`, `"LoRaWAN mesh + satellite backhaul"`, `"cellular + AI camera network"`.
- `website` (string), `contact_email` (string, public domain-style inbox), `contact_name` (string, role-level), `notes`.
- `status` (enum, lifecycle in §5) — `identified|contacted|capability_received|quote_received|evaluated|no_response`.
- `date_contacted`, `date_capability_received`, `date_quote_received` (date, nullable).

### 3.5 `CapabilitySheet`
Purpose: vendor-provided technical datasheet/capability document (real vendor practice: datasheets, "capability statement").
- `capability_sheet_id` (string), `vendor_key` (string), `filename` (string), `received_date` (date), `summary` (string), `key_specs` (list of `{spec, value}`) — e.g., Dryad Silvanet: `{spec:"detection_radius_m", value:80}`, `{spec:"power", value:"solar, 15-yr"}`, `{spec:"analytes", value:"CO, VOC, particulates"}` (docs.dryad.app; dryad.net/wildfiresensor).

### 3.6 `Quote`
Purpose: vendor pricing response. Grounded: commercial RFQ practice.
- `quote_id` (string), `vendor_key` (string), `quote_number` (string), `currency` (default `"USD"`), `line_items` (list of `{description, qty, unit_price, extended}`), `total_price` (float), `delivery_lead_time_weeks` (int), `valid_until` (date), `warranty_years` (float), `support_terms` (string).

### 3.7 `GrantProgram`
Purpose: grant opportunities researched from FEMA/grants.gov/state portals. Fields map to grants.gov opportunity fields + FEMA program guidance (grants.gov/api/api-guide; simpler.grants.gov/product/api; fema.gov/grants/preparedness/firefighters/safety-awards).
- `program_key` (string), `name` (string), `agency` (string), `opportunity_number` (string), `portal` (enum `fema_go|tfs|capcog|tdem|grants_gov`).
- `fy` (string, e.g. `"FY2025"`), `funding_total` (float, nullable), `application_open`, `application_close` (date).
- `cost_share_pct` (float), `eligibility` (list), `activity_categories` (list), `url` (string), `status` (enum `researching|applicable|drafting|submitted_out_of_scope`).

### 3.8 `Spreadsheet` / `Worksheet`
Purpose: cost-model workbook. Modeled on Google Sheets API v4 (`spreadsheets` + `values`) (developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values).
- `spreadsheet_id` (string), `title` (string), `url` (string), `worksheets` (list of `Worksheet`).
- `Worksheet`: `sheet_id` (int), `title` (string, default `"Sheet1"`), `grid` (list of rows; each cell `string|number|formula`).
- Formulas are stored as strings beginning with `=` and evaluated by the environment (Sheets `USER_ENTERED` semantics).

### 3.9 `MemoDocument` (pilot proposal memo)
Purpose: county memo draft. Content model follows Google Docs API v1 `Document.body.content` structural elements (paragraphs, tables, text runs) (developers.google.com/docs/api/reference/rest/v1/documents).
- `document_id` (string), `title` (string), `url` (string), `body` (object) — `{content: [StructuralElement]}` where each element has `startIndex`, `endIndex`, and `paragraph` (with `elements[].textRun.content` and `paragraphStyle.namedStyleType`) or `table`.

### 3.10 `SlideDeck` / `Slide`
Purpose: leadership briefing deck. Modeled on Google Slides API v1 (developers.google.com/slides/api/reference/rest/v1/presentations).
- `presentation_id` (string), `title` (string), `url` (string), `slides` (list of `Slide`).
- `Slide`: `object_id` (string), `layout` (enum `TITLE|TITLE_AND_BODY|SECTION_HEADER|BLANK|ONE_COLUMN_TEXT|TWO_COLUMNS`), `page_elements` (list of `{object_id, text, element_index}`).

### 3.11 `OutreachTracker`
Purpose: vendor outreach status board (rendered by `vendor_tracker`).
- `vendor_key`, `status`, `date_contacted`, `date_capability_received`, `date_quote_received`, `quote_total`, `last_note`, `email_thread_id` (string, links to first outreach message).

## 4. Tools
25 tools. Each maps to a core use case; parameters show name, type, default. Error conditions listed. Tools are modeled on the authentic sources cited.

### Research & Grants (web + FEMA/grants.gov)
1. `web_search(query: string, max_results: int=10)` → `[{title, url, snippet, date}]`. Use case: general research (FEMA pages, Texas portals, vendor sites). Errors: no results; query >200 chars.
2. `web_fetch(url: string)` → `{url, title, text(markdown), fetched_at}`. Use case: read FEMA FP&S/AFG pages, go.fema.gov, tfsweb.tamu.edu, capcog.org, vendor pages. Errors: non-http(s) URL; HTTP 4xx/5xx; content too large.
3. `grant_search(keyword: string, agency: string?=null, status: enum?="posted", rows: int=10)` → grants.gov-style opportunity list (fields: `id, number, title, agency{code,name}, openDate, closeDate, status, opportunityCategory, award{ceiling,floor,estimatedTotalProgramFunding}`) (grants.gov/api/api-guide; simpler.grants.gov/product/api/search-opportunities). Errors: empty keyword; service unavailable.
4. `grant_get(program_key: string)` → full `GrantProgram` from reference data. Errors: unknown `program_key`.
5. `grant_check_eligibility(program_key: string, applicant_type: string="county_fire_prevention", population_served: int=1290188)` → `{eligible: bool, cost_share_pct: float, reason: string, next_steps: list}`. Applies NOFO eligibility + population-based cost share (§5). Errors: unknown program; population outside 0–10M.

### Email (Microsoft Graph Mail)
6. `email_list(folder: enum="Inbox"|"Drafts"|"Sent Items"|"Deleted Items"|"Archive", max: int=20)` → `{value:[EmailMessage]}` (Graph `GET /me/mailFolders/{id}/messages`). Errors: invalid folder; mailbox unavailable.
7. `email_read(message_id: string)` → `EmailMessage` (Graph `GET /me/messages/{id}`). Errors: message not found.
8. `email_send(to: string|list, subject: string, body: string, cc: list?=[], attachments: list?=[{name,contentType,contentBytes}] )` → `{id, sentDateTime}`; body may be `text` or `html` (Graph `POST /me/sendMail`, request body per Response Examples). Errors: invalid recipient address; missing subject or body; attachment >25MB; send quota.
9. `email_reply(message_id: string, body: string)` → `{id, sentDateTime}` (Graph `POST /me/messages/{id}/reply`). Errors: message not found; already replied.

### Vendor Research & Outreach
10. `vendor_get(vendor_key: string)` → curated `Vendor` profile (grounded in real product pages). Errors: unknown vendor.
11. `vendor_request_capability_sheet(vendor_key: string, message: string?=null, cc: list?=[] )` → composes and sends a standardized outreach email ("Capability Sheet and Quote Request — Travis County FMO Smart Detection Pilot"), sets `status=contacted`, returns `{message_id, thread_id, subject, body}`. Idempotent: if already `contacted`, returns warning unless `message` provided. Errors: unknown vendor; email send failure.
12. `vendor_log_capability_sheet(vendor_key: string, filename: string, summary: string, key_specs: list=[{spec,value}] )` → stores `CapabilitySheet`, sets `status=capability_received`, `date_capability_received=today`. Errors: unknown vendor; missing filename.
13. `vendor_log_quote(vendor_key: string, quote_number: string, line_items: list=[{description,qty,unit_price}], total_price: float, valid_until: date, lead_time_weeks: int, warranty_years: float=1.0, support_terms: string="")` → stores `Quote`, sets `status=quote_received`. Errors: `sum(line_items.extended) != total_price`; `valid_until` in the past; unknown vendor.
14. `vendor_tracker()` → full `OutreachTracker` table (all vendors, statuses, dates, quote totals). Errors: none.

### Spreadsheet (Google Sheets API v4 `values`)
15. `sheet_create(title: string, columns: list=[{header, width:int?}] )` → `{spreadsheet_id, sheet_id, title, url, grid}`. Use case: cost-model workbook. Errors: empty title.
16. `sheet_read(sheet_id: string, range: string)` → `{range, majorDimension:"ROWS", values:[[...]]}` (Sheets `values.get`). Errors: invalid range; sheet not found.
17. `sheet_update(sheet_id: string, range: string, values: list, input_option: enum="RAW"|"USER_ENTERED"="USER_ENTERED")` → `{spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells}` (Sheets `values.update`). Formulas (`=...`) evaluated with `USER_ENTERED`. Errors: range/value dimension mismatch; formula parse error; protected range.
18. `sheet_append(sheet_id: string, range: string, values: list)` → `{updates:{updatedRange, updatedRows, updatedColumns, updatedCells}}` (Sheets `values.append`). Errors: malformed values.

### Document (Google Docs API v1)
19. `doc_create(title: string)` → `{document_id, title, url}`. Errors: empty title.
20. `doc_append(document_id: string, blocks: list, style: enum="plain"|"memo"="plain")` → `{inserted_end_index}`. `blocks` items: `{type: "paragraph"|"heading"|"bulleted_list"|"numbered_list"|"table"|"page_break", text?, level:int=0, table_rows?:[[{text}]]}` (Docs `documents.batchUpdate` insertParagraph/insertTable). Errors: bad block type; doc not found.
21. `doc_read(document_id: string)` → `MemoDocument` (Docs `documents.get`; body content per Response Examples). Errors: doc not found.

### Presentation (Google Slides API v1)
22. `deck_create(title: string)` → `{presentation_id, title, url, slides:[title_slide]}`. Errors: empty title.
23. `deck_add_slide(presentation_id: string, layout: enum="TITLE_AND_BODY"|"SECTION_HEADER"|"BLANK"|"ONE_COLUMN_TEXT"|"TWO_COLUMNS"="TITLE_AND_BODY", title: string?=null)` → `{object_id, page_elements}` (Slides `presentations.batchUpdate` addSlide). Errors: invalid layout; deck not found.
24. `deck_set_text(presentation_id: string, slide_id: string, element_index: int=0, text: string)` → `{updates:[{object_id, text}]}` (Slides `batchUpdate` insertText). Errors: element missing; text too long.
25. `deck_read(presentation_id: string)` → `SlideDeck` (Slides `presentations.get`). Errors: deck not found.

**Excluded source operations (redundant/peripheral):** calendar/meeting scheduling; email delete/move/tagging/folder management beyond list/read; spreadsheet formatting/charts/pivot (presentation charts are out of scope); slide image/media insertion; document revision history; grants.gov auth/admin endpoints; FEMA GO **submission** (final submission is a portal action via `web_fetch`/`web_search` only — the memo is the draft narrative, per FEMA GO's draft-and-submit flow, go.fema.gov); vendor CRUD beyond the outreach lifecycle; SAFER (staffing) deep-dive (only listed as reference data). These keep the surface at 25 tools and the workflow focused.

## 5. State & Rules

### 5.1 Temporal rules (environment clock)
- Workstation date: **Monday, June 8, 2026** (all `receivedDateTime`/`sentDateTime` use US Central Time; FEMA deadlines in ET).
- **FY2025 AFG, SAFER, FP&S application window: May 19, 2026 9:00 a.m. ET → June 22, 2026 5:00 p.m. ET; late submissions are never accepted** (fema.gov/grants/preparedness/firefighters; content.govdelivery.com/accounts/USDHSFEMA/bulletins/41bc7be). FP&S = **14 days remaining** at environment start.
- FEMA GO (`go.fema.gov`, "FEMA Grants Outcomes") is the FY2025 submission platform; applicants need SAM.gov registration with a UEI and a FEMA GO account (fema.gov/grants/guidance-tools/fema-go).
- Texas A&M Forest Service RVFDAP runs FY funding rounds; most recent FY2026 equipment round awarded Dec 5, 2025 (~$17.6M; 687 equipment + 66 dry-hydrant grants) (tfsweb.tamu.edu/texas-am-forest-service-awards-17-million-to-texas-fire-departments). The next round is a *future* submission target; cite in memo as phase-2 funding.
- Burn-ban season and wildfire messaging are active in unincorporated Travis County (traviscountytx.gov/fire-marshal) — used in the memo's "need" narrative.

### 5.2 Grant eligibility & cost-share rules
- **AFG cost share (population-based):** communities **>1,000,000 → 15%**; **20,000–1,000,000 → 10%**; **<20,000 → 5%** (per AFG NOFO guidance on fema.gov/grants/preparedness/firefighters/assistance-grants). Travis County 2020 Census population = **1,290,188** (U.S. Census Bureau) ⇒ **15% local match** under AFG.
- **FP&S:** supports projects enhancing public/firefighter safety in two categories — (1) fire-prevention activities reaching high-risk target groups and mitigating fire deaths/injuries, (2) research & development; primary goal is reducing injury/death among high-risk populations; FP&S cost share per FY2025 application guidance is **15%**, with FEMA's published cost-share calculator tool (fema.gov/grants/preparedness/firefighters/safety-awards; fema_rsl_gpd_fy25-fps-activity-application_05182026.pdf). FMO is an eligible county fire-prevention applicant.
- **TFS RVFDAP:** matching grant for firefighting vehicles, fire/rescue equipment, protective clothing, dry hydrants (tfsweb.tamu.edu RVFDAP page); local match required per program guidelines (SB 868, 89R, removed the $30M annual cap — capitol.texas.gov/tlodocs/89R/analysis/html/SB00868S.htm). FMO/E SDs may leverage for Phase-2 rollout hardware.
- **Cost-model rule:** every grant option in the workbook must carry a computed `local_match` (= `total * cost_share_pct`) and `fema_share` (= `total * (1 - cost_share_pct)`); totals must reconcile to line-item sums (§5.4).

### 5.3 Vendor lifecycle state machine
`identified → contacted → capability_received → quote_received → evaluated`
- `contacted` set by `vendor_request_capability_sheet`.
- `capability_received` set by `vendor_log_capability_sheet`; `quote_received` by `vendor_log_quote`.
- `evaluated` is set by the environment when a vendor's quote appears in the cost-model comparison sheet and a memo recommendation is appended referencing the vendor.
- **Temporal rule:** if no response within **10 calendar days** of outreach, `vendor_tracker` marks `no_response` (notes can override). A vendor may only be recommended in the memo if `status in {quote_received, evaluated}`.

### 5.4 Spreadsheet/cost-model rules
- Cost model workbook ships a `Sheet1` template with line items (§6.3), columns per vendor, and formula cells (e.g., `=SUM(B5:B12)`, `=B14*0.15`). Formulas evaluate on write (`USER_ENTERED`).
- A 3-year total-cost-of-ownership convention: `TCO = capex + (annual_ops * 3)`; annual ops ≥ 10% of capex unless a quote states otherwise.
- Quote values entered via `vendor_log_quote` must equal the corresponding cost-model column totals; mismatch raises a consistency warning on `sheet_read`/`vendor_tracker`.

### 5.5 Memo & deck rules (draft requirements)
- **Memo required sections** (county/FEMA-narrative conventions): `MEMORANDUM` header (TO/FROM/DATE/SUBJECT), `Background & Need`, `Grant Strategy` (FP&S primary, AFG/TFS alternate), `Proposed Pilot` (technology, coverage, timeline), `Budget & Cost Share` (table from cost model), `Vendor Evaluation` (capability sheets + quotes), `Next Steps`, `Recommendation`.
- **Deck** for the Fire Marshal/Commissioners Court: title slide + sections mirroring the memo (background, funding, pilot, budget, timeline, recommendation) — one slide per section, ≤6 bullets per slide.
- A memo is `draft` until it includes all required sections and at least one evaluated vendor; `doc_read` reports `complete: bool`.

### 5.6 County/records rules
- All outbound email is sent from `fireprevention@traviscountytx.gov`; sent items are immutable (Graph semantics).
- Texas public-information/records-retention expectations: vendor quotes and capability sheets are retained in the tracker (Texas Local Government Code Ch. 441/552 context).
- County procurement: for the pilot phase, obtain ≥3 written quotes for a competitive selection record (Texas Local Government Code Ch. 252 context) — enforced by `vendor_tracker` recommending ≥3 `quote_received` vendors before `evaluated`.

## 6. Reference Data
Ship these lookup tables in the environment (10–20 entries each).

### 6.1 Grant programs (12)
| key | name | agency | portal | FY2025 funding | window | cost share |
|---|---|---|---|---|---|---|
| afg | Assistance to Firefighters Grant | DHS/FEMA | FEMA GO | (see NOFO; $648M total for AFG+SAFER+FP&S) | May 19–Jun 22, 2026 | 15/10/5% by population |
| safer | Staffing for Adequate Fire & Emergency Response | DHS/FEMA | FEMA GO | (see NOFO) | May 19–Jun 22, 2026 | 15/10/5% by population |
| fps_prevention | FP&S — Fire Prevention Activities | DHS/FEMA | FEMA GO | $32.4M (FP&S total) | May 19–Jun 22, 2026 | 15% |
| fps_research | FP&S — Research & Development | DHS/FEMA | FEMA GO | (within $32.4M) | May 19–Jun 22, 2026 | 15% |
| tfs_rvfda | Rural VFD Assistance Program | Texas A&M Forest Service | TFS | FY2026 rounds ~$17.6M each | rolling FY rounds | local match per guidelines |
| tdem_shsp | State Homeland Security Program | TDEM | TDEM | (annual formula) | state cycle | varies |
| tdem_empg | Emergency Management Performance Grant | TDEM | TDEM | (annual formula) | state cycle | varies |
| fema_bric | Building Resilient Infrastructure and Communities | DHS/FEMA | FEMA GO | (annual NOFO) | annual | 25% typical (may waive) |
| fema_hmgp | Hazard Mitigation Grant Program | DHS/FEMA | FEMA GO | post-disaster | post-disaster | 25% |
| capcog | CAPCOG Regional Funding & Grants | CAPCOG | CAPCOG | regional allocation | regional cycle | varies |
| tx_sfm | TDI State Fire Marshal — code/training (non-grant) | TX Dept. of Insurance | web | n/a | n/a | n/a |
| teex_tfs | TEEX/TFS assistance & training programs | TEEX / TFS | TFS | (see teex.org/assistance-programs) | rolling | varies |

Sources: fema.gov/grants/preparedness/firefighters; fema.gov/grants/preparedness/firefighters/safety-awards; iafc.org FY2025 $648M announcement; tfsweb.tamu.edu RVFDAP + FY2026 award news; capcog.org/services/funding-grants; tdem.texas.gov; capitol.texas.gov SB 868 analysis; teex.org/assistance-programs.

### 6.2 Vendor directory (12)
| key | name | brand/product (real) | technology | connectivity | contact email |
|---|---|---|---|---|---|
| siemens | Siemens Smart Infrastructure | Cerberus PRO, Cerberus Nova | IoT multi-sensor detection, ASAplus, cloud digital services | IP/cloud (Cerberus Cloud) | info@siemens.com |
| honeywell | Honeywell Building Technologies | Notifier, Connected Life Safety Services (CLSS) | addressable fire panels + CLSS cloud platform, CLSS Gateway | IP gateway/cloud | info@honeywell.com |
| bosch | Bosch Building Technologies | AVIOTEC video fire detection, FPA-5000/1200 | AI video smoke/flame detection (deep learning) | IP video + LSN bus | info@bosch.com |
| johnson_controls | Johnson Controls | Simplex 4100ES / 4010ES | addressable detection + voice notification | networkable/IP | info@johnsoncontrols.com |
| dryad | Dryad Networks | Silvanet (Gen-4-Pro) | ultra-early wildfire gas sensors (CO, VOC, particulates), 80 m radius, solar 15-yr | LoRaWAN mesh + satellite/cellular backhaul | info@dryad.net |
| pano_ai | Pano AI | Pano AI camera network | 360° UHD + 30x optical zoom, AI smoke detection, ~10 mi radius | cellular/satellite | info@pano.ai |
| ororatech | OroraTech | satellite wildfire detection | thermal IR satellite constellation | satellite | info@ororatech.com |
| smoked | SmokeD | AI smoke-detection cameras | AI vision on existing cameras | IP | info@smoked.eu |
| technosylva | Technosylva | Wildfire Analyst | wildfire risk modeling/analytics | cloud SaaS | info@technosylva.com |
| firescout | FireScout | FireScout AI cameras | AI camera smoke detection network | cellular/IP | info@firescout.ai |
| n5_sensors | N5 Sensors | chemical/gas fire sensors | micro gas sensing for early fire | mesh/IoT | info@n5sensors.com |
| envirovision | Ai4R / Envirovision | Envirovision fire-detection AI | AI video fire detection | IP | info@envirovision.com |

Sources: siemens.com/en-us/products/cerberus/pro/; siemens.com/en-us/products/fire-detection/cerberus-nova-fire-detectors/; fire.honeywell.com; buildings.honeywell.com CLSS Gateway; boschbuildingtechnologies.com AVIOTEC page; johnsoncontrols.com/fire-detection/control-units; simplexfire.com 4100ES; dryad.net/silvanet; docs.dryad.app Silvanet spec; pano.ai/solution.

### 6.3 Cost-model line items (16, shipped in `Sheet1`)
1. Sensor node hardware (50 units) · 2. Gateway/repeater (5 units) · 3. Mount hardware (tree nails/masts) · 4. Solar/battery power · 5. Cellular data plans (annual) · 6. Cloud platform subscription (annual) · 7. Installation labor · 8. Integration & configuration · 9. Training (staff) · 10. Project management · 11. Contingency (10%) · 12. Permits & insurance · 13. Annual maintenance (Yr 2–5) · 14. Replacement reserve · 15. FEMA share (85%) · 16. Local match (15%). (Categories reflect FEMA budget-narrative conventions and vendor deployment models — dryad.net/silvanet, pano.ai/solution; FEMA cost-share calculator.)

### 6.4 County stakeholders (12)
Role-level contacts (department-alias email style matches real Travis County aliases such as TNRWeb@traviscountytx.gov): Fire Marshal (FMO), Deputy Fire Marshal – Prevention, FMO Grants Coordinator (self), Travis County Office of Emergency Management, Austin-Travis County EMS (ATCEMS), Travis County ITS Help Desk (512-854-9175), Travis County Auditor – Grants, CAPCOG Regional Planner (512-916-6000), Texas A&M Forest Service Region Lead, TDI State Fire Marshal's Office, TDEM Grants, County Commissioners Court liaison.

## 7. Response Examples
Verbatim/authentic output contracts for the environment's tools.

### 7.1 `email_read` — Microsoft Graph `message` GET response (learn.microsoft.com/graph/api/message-get)
```json
{
  "@odata.context": "https://graph.microsoft.com/v1.0/$metadata#users('fireprevention%40traviscountytx.gov')/messages/$entity",
  "id": "AQMkADAwATM0MDAwLWYwNjktNGY2ZS04",
  "createdDateTime": "2026-06-06T14:32:00Z",
  "lastModifiedDateTime": "2026-06-06T14:32:00Z",
  "receivedDateTime": "2026-06-06T14:32:00Z",
  "sentDateTime": "2026-06-06T14:30:00Z",
  "hasAttachments": false,
  "subject": "FEMA announces $648 million for FY2025 fire grant programs",
  "body": {
    "contentType": "html",
    "content": "<html><head></head><body>FEMA and DHS announced $648 million ... FP&amp;S application period opens May 19 ... closes June 22 at 5 p.m. ET.</body></html>"
  },
  "bodyPreview": "FEMA and DHS announced $648 million ...",
  "importance": "normal",
  "isRead": false,
  "isDraft": false,
  "parentFolderId": "AQMkADAwATM0MDAwLWRiZTQt",
  "conversationId": "AAQkADAwATM0MDAwLWRiZTQt",
  "sender": {"emailAddress": {"name": "FEMA Grants News", "address": "no-reply@fema.gov"}},
  "from": {"emailAddress": {"name": "FEMA Grants News", "address": "no-reply@fema.gov"}},
  "toRecipients": [{"emailAddress": {"name": "Fire Prevention", "address": "fireprevention@traviscountytx.gov"}}],
  "ccRecipients": [],
  "bccRecipients": [],
  "replyTo": [],
  "flag": {"flagStatus": "notFlagged"},
  "webLink": "https://outlook.office365.com/owa/?ItemID=AQMkADAwATM0MDAwLWYwNjktNGY2ZS04"
}
```

### 7.2 `email_send` — Microsoft Graph `sendMail` request body (learn.microsoft.com/graph/api/user-sendmail)
```json
{
  "message": {
    "subject": "Capability Sheet and Quote Request — Travis County FMO Smart Detection Pilot",
    "body": {"contentType": "text", "content": "Dear Dryad Networks team, ... please send capability sheet and pricing for Silvanet ..."},
    "toRecipients": [{"emailAddress": {"name": "Dryad Networks", "address": "info@dryad.net"}}],
    "ccRecipients": [{"emailAddress": {"name": "Fire Marshal", "address": "firemarshal@traviscountytx.gov"}}],
    "attachments": []
  },
  "saveToSentItems": true
}
```
Response: HTTP `202 Accepted` (no body); environment returns `{id, sentDateTime}`.

### 7.3 `sheet_read` — Google Sheets API `values.get` response (developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values)
```json
{
  "range": "CostModel!A1:D6",
  "majorDimension": "ROWS",
  "values": [
    ["Line Item", "Siemens", "Honeywell", "Bosch"],
    ["Sensor node hardware (50 units)", 85000, 115000, 94000],
    ["Gateways (5 units)", 12500, 9000, 11000],
    ["Installation labor", 18000, 22000, 19500],
    ["Annual ops (Yr1)", 14500, 16000, 13800],
    ["Total 3-yr TCO", "=SUM(B2:B5)*1", "=SUM(C2:C5)*1", "=SUM(D2:D5)*1"]
  ]
}
```

### 7.4 `sheet_update` — Google Sheets API `values.update` request + response
Request:
```json
{"range": "CostModel!B7", "majorDimension": "ROWS", "values": [["=SUM(B2:B5)"]]}
```
Response (verbatim fields):
```json
{
  "spreadsheetId": "1FMoCostModel2026",
  "updatedRange": "CostModel!B7",
  "updatedRows": 1,
  "updatedColumns": 1,
  "updatedCells": 1
}
```

### 7.5 `doc_read` — Google Docs API `documents.get` body excerpt (developers.google.com/docs/api/reference/rest/v1/documents)
```json
{
  "documentId": "1FMoPilotMemo2026",
  "title": "Pilot Proposal Memo — FY2025 FP&S Smart Detection",
  "body": {
    "content": [
      {"startIndex": 1, "endIndex": 12, "paragraph": {
        "elements": [{"startIndex": 1, "endIndex": 12, "textRun": {"content": "MEMORANDUM\n"}}],
        "paragraphStyle": {"namedStyleType": "TITLE"}}},
      {"startIndex": 12, "endIndex": 58, "paragraph": {
        "elements": [{"startIndex": 12, "endIndex": 58, "textRun": {"content": "TO: Fire Marshal, Travis County Fire Marshal's Office\n"}}],
        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"}}},
      {"startIndex": 152, "endIndex": 305, "table": {
        "tableRows": [
          {"tableCells": [{"content": [{"paragraph": {"elements": [{"textRun": {"content": "FEMA share (85%)"}}]}}]},
                          {"content": [{"paragraph": {"elements": [{"textRun": {"content": "$127,500"}}]}}]}]},
          {"tableCells": [{"content": [{"paragraph": {"elements": [{"textRun": {"content": "Local match (15%)"}}]}}]},
                          {"content": [{"paragraph": {"elements": [{"textRun": {"content": "$22,500"}}]}}]}]}
        ]}}}
    ]
  }
}
```

### 7.6 `deck_read` — Google Slides API `presentations.get` excerpt (developers.google.com/slides/api/reference/rest/v1/presentations)
```json
{
  "presentationId": "1FMoBriefing2026",
  "title": "Smart Detection Pilot — Leadership Briefing",
  "slides": [
    {"objectId": "p1", "pageElements": [
      {"objectId": "p1_title", "shape": {"shapeType": "TEXT", "text": {
        "textElements": [{"textRun": {"content": "Travis County Fire Marshal's Office"}}]}}}
    ], "slideProperties": {"layoutObjectId": "TITLE"}},
    {"objectId": "p2", "pageElements": [
      {"objectId": "p2_title", "shape": {"shapeType": "TEXT", "text": {
        "textElements": [{"textRun": {"content": "Grant Strategy: FP&S (Primary) / AFG / TFS"}}]}}},
      {"objectId": "p2_body", "shape": {"shapeType": "TEXT", "text": {
        "textElements": [{"textRun": {"content": "• FY2025 FP&S window closes June 22, 2026\n• Cost share 15%\n• $32.4M available program-wide"}}]}}}
    ], "slideProperties": {"layoutObjectId": "TITLE_AND_BODY"}}
  ]
}
```

### 7.7 `grant_search` — grants.gov API `search2`-style opportunity object (grants.gov/api/api-guide; opportunity fields as published; FY2025 FP&S opportunity on Simpler Grants: simpler.grants.gov/opportunity/46f6ea4c-82e0-44f3-b1f0-5ce848a19fc7)
```json
{
  "data": {
    "_embedded": {
      "opportunities": [
        {
          "id": "46f6ea4c-82e0-44f3-b1f0-5ce848a19fc7",
          "number": "DHS-25-GPD-044-00-99",
          "title": "Fiscal Year 2025 Fire Prevention and Safety (FP&S) Grant Program",
          "agency": {"code": "DHS", "name": "Department of Homeland Security — FEMA"},
          "opportunityCategory": "Discretionary",
          "status": "posted",
          "openDate": "2026-05-19 09:00:00",
          "closeDate": "2026-06-22 17:00:00",
          "award": {"ceiling": "1500000", "floor": "0", "estimatedTotalProgramFunding": "32400000"}
        }
      ]
    }
  }
}
```
> Note: `number` follows the DHS-YY-GPD-044 grant-family pattern; confirm the exact FY2025 number on grants.gov/Simpler before citing in the memo.

### 7.8 `web_fetch` — FEMA FP&S program page text (fema.gov/grants/preparedness/firefighters/safety-awards)
```
Fire Prevention and Safety (FP&S)
The Fire Prevention and Safety (FP&S) Grants are part of the Assistance to Firefighters Grants (AFG) and support projects that enhance the safety of the public and firefighters with respect to fire and fire-related hazards. The primary goal is to reduce injury and prevent death among high-risk populations. FP&S application periods open Tuesday, May 19, at 9 a.m. ET and close Monday, June 22, at 5 p.m. ET. FEMA has developed a cost-share calculator tool in order to assist applicants with determining their cost share.
```