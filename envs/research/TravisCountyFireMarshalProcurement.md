# Travis County Fire Marshal's Office — RFI + Cost-Model Procurement Environment

## 1. Direction
A procurement and spreadsheet environment for the Travis County Fire Marshal's Office (TCFM): issue a real-world RFI to **Siemens, Honeywell, and Bosch** requesting (a) capability sheets, (b) gateway interoperability details, and (c) ballpark quotes for an IoT detection layer, then build and iterate a line-item **12-month cost model** in a faithful **Google Sheets API v4** reproduction with vendor quote entry and per-square-foot benchmarking against commercial fire alarm costs. This fills the gap left by **TravisCountyFMD** (records/inspection/maintenance history — no acquisition path) and **FireCodeReference** (regulatory corpus and compliance mapping — no procurement path): once detection-layer compliance gaps are identified, the county must buy the hardware; and no existing environment reproduces the Google Sheets API v4 spreadsheet surface (PersonalPlanner reproduces Airtable, YNAB reproduces YNAB).

## 2. Overview
The environment reproduces two real API surfaces plus a procurement workspace layer:

- **RFI transmission** — a scoped **Gmail API v1** surface (`users.messages.send`, `users.threads.list/get`, `users.messages.get`) over the Fire Marshal procurement mailbox. The office creates an RFI record (modeled on standard county RFI practice under **Texas Local Government Code Chapter 262**, County Purchasing and Contracting, and Travis County Central Procurement solicitations), sends it to the three manufacturers' registered contacts, and tracks replies as Gmail threads. RFI responses arrive as **CapabilitySheet**, **GatewayInterop**, and **Quote** records.
- **Cost model** — a faithful **Google Sheets API v4** reproduction (`spreadsheets.get`, `spreadsheets.values.get/update/append/batchUpdate`, `spreadsheets.batchUpdate`) over a pre-seeded spreadsheet `TCFM IoT Detection Layer — RFI Cost Model` with five sheets: **Line Items**, **Vendor Quotes**, **Benchmarks**, **Monthly Rollup**, **RFI Summary**. Formula cells (monthly cost, annual cost, rollup totals, $/sf) recompute on read, exactly like real Sheets.
- **Analysis** — `compute_cost_model` derives 12-month totals by category (sensors, gateways, cloud subscription, installation, maintenance), divides by the seeded facility square footage (962,376 sf across three county facilities), and compares the result to seeded commercial fire-alarm benchmark bands; `generate_rfi_report` produces the consolidated deliverable.

Core resources and their relations: **Vendor** (Siemens/Honeywell/Bosch) ← **Rfi** (with per-vendor **RfiRecipient** status) → **CapabilitySheet** / **GatewayInterop** / **Quote**; the **Spreadsheet** (Google Sheets model) holds the **line-item rows**, **vendor quote rows** (written by `record_quote`), **benchmark rows**, and formula rollups keyed to the seeded **Facility** square footages.

## 3. Entities

### Vendor
Purpose: the three solicited manufacturers, with real product lines and contacts. Seeded, read-only reference (Sources: siemens.com fire safety / Cerberus FIT; firesecurityproducts.com + notifier.com for Honeywell; boschsecurity.com fire detection for Bosch).
- `id` (string, PK, `ven_siemens` | `ven_honeywell` | `ven_bosch`)
- `name` (string): Siemens Smart Infrastructure / Honeywell Building Technologies / Bosch Building Technologies
- `product_lines` (list[string]): e.g. Siemens `["Cerberus FIT", "Cerberus PRO", "Desigo Fire Safety", "Siemens Xcelerator / Cerberus Cloud"]`; Honeywell `["Notifier NFS2-3030", "Fire-Lite", "Gamewell-FCI", "Honeywell CLSS"]`; Bosch `["FPA-5000", "FPA-1200", "AVENAR detector 8000/9000", "BIS"]`
- `gateway_models` (list[string]): e.g. Siemens `["Cerberus FIT gateway", "OZW772 web server"]`; Honeywell `["CLSS Gateway", "IPGSM-DP"]`; Bosch `["BIS server gateway", "FMM-5000 Ethernet module"]`
- `cloud_platform` (string): e.g. "Siemens Xcelerator / Cerberus Cloud", "Honeywell Forge / CLSS cloud", "Bosch Remote Portal"
- `website` (string)
- `contacts` (list[VendorContact], embedded)

### VendorContact
Purpose: RFI recipient mailbox + region/role. Seeded. (Source: vendor official contact pages; representative role addresses.)
- `id` (string, PK, `vc_siemens_1`…)
- `vendor_id` (FK Vendor.id)
- `name` (string)
- `role` (string): e.g. "Regional Sales Engineer — Fire Safety", "Quotes & Estimating"
- `email` (string): e.g. `siemens.fire.quote.us@siemens.com`, `notifier.estimating@honeywell.com`, `bosch.fire.us@bosch.com`

### Facility
Purpose: the pilot scope for per-square-foot benchmarking. Seeded from the county inventory (Source: TravisCountyFMD inventory — Travis County Administration Building 366,376 sf; Blackwell-Thurman Criminal Justice Center and Elroy Community Library per county facility records).
- `id` (string, PK `fac_700lavaca` | `fac_btcjc` | `fac_elroy`)
- `name` (string)
- `total_square_feet` (integer): 366376 / 580000 / 16000 (total 962,376)
- `floors` (integer)
- `fmd_building_id` (string, nullable FK cross-ref to TravisCountyFMD building)

### Rfi
Purpose: the solicitation record; the anchor for vendor correspondence and responses. (Source: standard RFI structure under Texas LG Code Ch. 262 / Travis County Central Procurement.)
- `id` (string, PK `rfi_2026_001`)
- `rfi_number` (string): auto `RFI-2026-001`
- `title` (string): "IoT Detection Layer for County Facilities — Request for Information"
- `description` (string): free-text scope
- `issue_date` (date): seeded `2026-01-09` (environment clock)
- `due_date` (date): seeded `2026-02-06` (4-week response window)
- `status` (enum): `draft` → `sent` → `responses_open` → `responses_closed` → `evaluated`
- `request_categories` (list[enum]): `["capability_sheet", "gateway_interoperability", "ballpark_quote"]`
- `facility_ids` (list[FK Facility.id])
- `mailbox` (string): `tcfm.procurement@traviscountytx.gov`
- `recipients` (list[RfiRecipient], embedded)
- `notes` (string)

### RfiRecipient
Purpose: per-vendor RFI status; the state unit the dashboard rolls up.
- `id` (string, PK `rrec_*`)
- `rfi_id` (FK Rfi.id)
- `vendor_id` (FK Vendor.id)
- `contact_id` (FK VendorContact.id)
- `thread_id` (string, Gmail thread id, set on send)
- `status` (enum): `pending_send`, `sent`, `acknowledged`, `responded`, `no_response`
- `sent_at` (datetime), `acknowledged_at` (datetime), `responded_at` (datetime)
- `response_notes` (string)

### CapabilitySheet
Purpose: a vendor-submitted capability/product documentation record (request category 1).
- `id` (string, PK `cs_*`)
- `rfi_id` (FK), `vendor_id` (FK)
- `device_category` (enum): `sensor`, `gateway`, `cloud_platform`, `control_unit`, `system`
- `document_title` (string), `file_reference` (string, e.g. `attachments/cs_siemens_cerberus_fit.pdf`)
- `received_date` (date)
- `status` (enum): `received` → `reviewed`
- `notes` (string)

### GatewayInterop
Purpose: a vendor's gateway interoperability details (request category 2) — the technical heart of the RFI.
- `id` (string, PK `gi_*`)
- `rfi_id` (FK), `vendor_id` (FK)
- `gateway_model` (string)
- `protocols` (list[enum]): `BACnet`, `Modbus`, `OPC UA`, `SNMP`, `MQTT`, `REST API`, `LonWorks`, `S-Bus` (Siemens proprietary), `proprietary`
- `cloud_platform` (string)
- `api_documented` (boolean)
- `ul_listings` (list[enum]): `UL 864`, `UL 827`, `UL 2524`, `UL 294`, `pending`
- `nfpa_72_pathway_class` (enum): `Class A`, `Class B`, `Class X`, `Level 0`, `Level 1`, `Level 2`, `Level 3` (NFPA 72 2022 Ch. 12)
- `cybersecurity` (string): e.g. "IEC 62443-3-3 claim; NIST SP 800-82 mapping"
- `supervising_station_compatible` (boolean)
- `received_date` (date), `notes` (string)

### Quote
Purpose: a vendor's ballpark quote line (request category 3); feeds the Vendor Quotes sheet.
- `id` (string, PK `qt_*`)
- `rfi_id` (FK), `vendor_id` (FK)
- `category` (enum): `sensors`, `gateways`, `cloud_subscription`, `installation`, `maintenance`
- `item` (string), `quantity` (number > 0), `unit_cost` (number ≥ 0)
- `frequency` (enum): `one_time`, `monthly`, `annual`
- `monthly_amount` (derived), `annual_amount` (derived = monthly × 12)
- `currency` (string, default `USD`)
- `status` (enum): `draft` → `submitted` → `evaluated` → `declined`
- `submitted_date` (date), `valid_until` (date)
- `spreadsheet_range` (string, e.g. `Vendor Quotes!A2:K2`)

### Spreadsheet / Sheet / CellValue
Purpose: faithful Google Sheets API v4 data model for the cost model. (Source: developers.google.com/sheets/api/reference/rest/v4 — Spreadsheet, SheetProperties, GridProperties, CellData/ValueRange.)
- `spreadsheet_id` (string, PK): seeded `"1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi"` (id must pass the sheets ID pattern: alphanumerics + `_-`)
- `properties.title`: "TCFM IoT Detection Layer — RFI Cost Model"
- `properties.locale`: "en_US", `properties.timeZone`: "America/Chicago", `properties.autoRecalc`: "ON_CHANGE"
- `sheets` (list[Sheet]): five sheets with `sheetId` 0–4, `title`, `index`, `sheetType: "GRID"`, `gridProperties{rowCount, columnCount, frozenRowCount: 1}`; `data[0].rowData[].values[]` with `userEnteredValue` (`stringValue`/`numberValue`/`formulaValue`), `effectiveValue`, `formattedValue`
- `namedRanges`: `LineItemsData` → `'Line Items'!A1:J40`, `VendorQuoteData` → `'Vendor Quotes'!A1:K30`, `BenchmarkData` → `'Benchmarks'!A1:F20`, `MonthlyRollupData` → `'Monthly Rollup'!A1:N14`, `FacilitySquareFeet` → `'Monthly Rollup'!B12:B14`

Sheet layouts (column keys fixed; header row frozen):
- **Line Items** (40×10): `A` id, `B` category, `C` item, `D` qty, `E` unit, `F` unit_cost, `G` frequency, `H` monthly_cost `=IF(G2="monthly",D2*F2,IF(G2="annual",D2*F2/12,IF(G2="one_time",D2*F2/12,0)))`, `I` annual_cost `=H2*12`, `J` quote_source
- **Vendor Quotes** (30×11): `A` quote id, `B` vendor, `C` category, `D` item, `E` qty, `F` unit_cost, `G` frequency, `H` monthly (`=E*F` /12 logic), `I` annual, `J` status, `K` valid_until
- **Benchmarks** (20×6): `A` benchmark, `B` component, `C` unit, `D` low, `E` high, `F` source
- **Monthly Rollup** (14×15): rows = 5 categories + `Total` + 3 facilities; columns Jan–Dec + `Annual` (`=SUM(B12:M12)` style) + `$/sf`
- **RFI Summary** (10×8): vendor, recipient status, capability sheets count, gateway interop count, quote total

### CostBenchmark (reference)
Purpose: seeded commercial fire alarm cost reference (Source: RSMeans/Gordian mechanical & electrical cost data; NFPA 72 Ch. 14 testing requirements; industry estimator ranges). 16 rows, see Reference Data.

## 4. Tools

All responses below are contract shapes; errors follow the Google REST error envelope `{"error":{"code":int,"message":string,"status":string,"details":[...]}}` (Source: Google APIs error model).

### RFI / procurement core

**list_vendors** — discover vendor ids. Returns `{vendors:[{id,name,product_lines,gateway_models,cloud_platform,website,contact_count}]}`. No params. Errors: none.

**get_vendor** — vendor profile with embedded contacts. Params: `vendor_id` (required). Returns `{vendor:{...full, contacts:[{id,name,role,email}]}}`. Errors: `vendor_not_found` (404-style `NOT_FOUND`).

**create_rfi** — create RFI draft. Params: `title` (default "IoT Detection Layer for County Facilities — Request for Information"), `description`, `due_date` (default `2026-02-06`), `facility_ids` (default all three), `request_categories` (default all three), `notes`. Behavior: status `draft`; creates one `RfiRecipient` per vendor with status `pending_send`; `issue_date` = env clock. Returns the Rfi. Errors: `validation_error` on unknown facility/category.

**get_rfi** — read RFI with recipients, request categories, counts of capability sheets / gateway interops / quotes per vendor. Params: `rfi_id`. Errors: `rfi_not_found`.

**update_rfi** — edit mutable fields: `due_date`, `description`, `notes`, `status`. Lifecycle: `draft→sent` is refused here (use `send_rfi`); `sent→responses_open` allowed; `responses_open→responses_closed` allowed (auto-flags un-responded recipients `no_response`); `responses_closed→evaluated` allowed only when at least one quote exists per category in `request_categories` where ≥1 vendor responded; otherwise `state_error`. `due_date` must be ≥ `issue_date`. Errors: `state_error`, `validation_error`.

**send_rfi** — dispatch the RFI to selected vendors via Gmail. Params: `rfi_id`, `vendor_ids` (default all), `subject` (default "RFI-2026-001 — IoT Detection Layer for County Facilities"), `body` (default RFI template referencing the three request categories and due date), `attach_quote_template` (boolean, default true). Behavior: requires status `draft`; for each vendor calls Gmail `users.messages.send` to the recipient contact, creates a thread, sets recipient status `sent` + `sent_at`, sets RFI status `sent`; a `Label_1` "RFI-2026-001" is applied. Returns `{rfi_id, status, sent:[{vendor_id, thread_id, message_id}], failures:[]}`. Errors: `state_error` if not draft; `vendor_not_found`.

**list_rfi_threads** — Gmail `users.threads.list` scoped to the RFI label. Params: `rfi_id`, `label_ids` (default `["Label_1"]`), `max_results` (default 20). Returns `{threads:[{id,snippet,historyId}], resultSizeEstimate}`. Errors: `rfi_not_found`.

**get_rfi_thread** — Gmail `users.threads.get` (format=full). Params: `thread_id`. Returns Thread `{id, historyId, messages:[Message]}` with headers `From/To/Subject/Date/Message-ID/References/In-Reply-To`, payload parts, `internalDate`, `labelIds`. Errors: `thread_not_found`.

**send_rfi_reply** — Gmail `users.messages.send` replying in-thread (sets `In-Reply-To`/`References`, threadId). Params: `thread_id`, `body`, `subject` (default: prefix "Re: "). Behavior: appends message to thread; if the vendor message was an acknowledgment, sets recipient `acknowledged` + timestamp. Returns the created Message. Errors: `thread_not_found`.

**record_capability_sheet** — log a vendor capability sheet (request category 1). Params: `rfi_id`, `vendor_id`, `device_category`, `document_title`, `file_reference`, `received_date` (default env clock), `status` (default `received`), `notes`. Behavior: recipient must be `sent`/`acknowledged`/`responded` (else `state_error`); `received_date` ≤ due_date else `validation_error` (late flag supported via notes). Returns the CapabilitySheet. Errors: `vendor_not_found`, `state_error`, `validation_error`.

**list_capability_sheets** — verify capability sheet state. Params: `rfi_id`, `vendor_id`, `device_category`, `status`. Returns `{capability_sheets:[...]}`.

**record_gateway_interop** — log gateway interoperability details (request category 2). Params: `rfi_id`, `vendor_id`, `gateway_model`, `protocols` (list, validated against enum), `cloud_platform`, `api_documented` (bool), `ul_listings` (list), `nfpa_72_pathway_class`, `cybersecurity`, `supervising_station_compatible` (bool), `received_date`, `notes`. Behavior: recipient must be responded or acknowledged; validates protocol/listing enums; at least one protocol required. Returns the GatewayInterop. Errors: `validation_error` (bad enum), `state_error`.

**list_gateway_interops** — read back gateway interop records. Params: `rfi_id`, `vendor_id`, `protocols`. Returns list.

**record_quote** — enter a vendor ballpark quote line (request category 3); writes the row to the **Vendor Quotes** sheet and derives monthly/annual. Params: `rfi_id`, `vendor_id`, `category`, `item`, `quantity`, `unit_cost`, `frequency`, `currency` (default `USD`), `status` (default `submitted`), `valid_until` (default due_date + 90d), `notes`. Behavior: recipient must be responded or acknowledged; only one active (`submitted`) quote per (vendor, category) — a new one supersedes the previous (sets it `declined`); appends row via the sheets append semantics and returns `{quote:{...}, append_response:{spreadsheetId, tableRange, updates:{updatedRange, updatedRows, updatedColumns, updatedCells}}}`. Errors: `validation_error`, `state_error`.

**update_quote** — revise quote status/amounts. Params: `quote_id`, `status` (draft→submitted→evaluated→declined; evaluated requires `annual_amount` present; declined requires `declined_reason`), `quantity`, `unit_cost`, `frequency`, `valid_until`. Behavior: syncs the Vendor Quotes sheet row. Errors: `state_error`, `quote_not_found`.

**list_quotes** — read back quotes. Params: `rfi_id`, `vendor_id`, `category`, `status`. Returns `{quotes:[...]}` with derived amounts.

**get_rfi_dashboard** — live status rollup. Params: `rfi_id`. Returns per-vendor `{vendor, recipient_status, sent_at, responded_at, capability_sheets_count, gateway_interops_count, quotes:{by_category:{category, count, total_annual}}, all_responded}` plus `due_date` and `days_remaining`. Errors: `rfi_not_found`.

### Spreadsheet (Google Sheets API v4)

**get_spreadsheet** — `spreadsheets.get`. Params: `spreadsheet_id` (default the seeded id), `ranges` (optional). Returns Spreadsheet resource: `{spreadsheetId, properties:{title,locale,timeZone,autoRecalc}, sheets:[{properties:{sheetId,title,index,sheetType,gridProperties}, data:[{rowData:[{values:[{userEnteredValue,effectiveValue,formattedValue}]}]}]}], namedRanges, spreadsheetUrl}`. Errors: `spreadsheet_not_found` (`NOT_FOUND`).

**get_values** — `spreadsheets.values.get`. Params: `spreadsheet_id`, `range` (required, e.g. `Line Items!A1:I16`), `majorDimension` (default `ROWS`), `value_render_option` (default `FORMATTED_VALUE`; `UNFORMATTED_VALUE` | `FORMULA`). Returns ValueRange `{range, majorDimension, values}`. Errors: `invalid_range` (`INVALID_ARGUMENT`).

**update_values** — `spreadsheets.values.update` with `valueInputOption` (default `USER_ENTERED`). Params: `spreadsheet_id`, `range`, `values` (list[list]), `majorDimension`. Returns UpdateValuesResponse `{spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells}`. Errors: `invalid_range`, `invalid_value`.

**append_values** — `spreadsheets.values.append` with `valueInputOption=USER_ENTERED`, `insertDataOption=INSERT_ROWS`. Params: `spreadsheet_id`, `range` (e.g. `Line Items!A1`), `values`. Returns AppendValuesResponse `{spreadsheetId, tableRange, updates:{spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells}}`. Errors: `invalid_range`.

**batch_update_values** — `spreadsheets.values.batchUpdate`. Params: `spreadsheet_id`, `data` (list of ValueRange `{range, majorDimension, values}`), `value_input_option`. Returns BatchUpdateValuesResponse `{spreadsheetId, totalUpdatedCells, totalUpdatedRows, totalUpdatedColumns, totalUpdatedSheets, responses:[UpdateValuesResponse]}`. Errors: `invalid_value` with per-cell message.

**batch_update_sheet** — `spreadsheets.batchUpdate` (structural/formula/format requests). Params: `spreadsheet_id`, `requests` (list of `updateCells`, `appendCells`, `setBasicFilter`, `addNamedRange`, `repeatCell`, `setDataValidation`), `include_spreadsheet_in_response` (default false). Returns BatchUpdateSpreadsheetResponse `{spreadsheetId, totalUpdatedCells, totalUpdatedRows, totalUpdatedColumns, totalUpdatedSheets, responses}`. Errors: `invalid_request`.

### Analysis

**get_benchmarks** — read the seeded commercial fire alarm benchmark table. Params: `component` (optional enum filter), `category` (optional). Returns `{benchmarks:[{id, benchmark, component, unit, low, high, source}]}`. Errors: `invalid_component`.

**compute_cost_model** — derive the cost model over the spreadsheet's Line Items. Params: `spreadsheet_id` (default), `facility_ids` (default all), `benchmark_component` (default `addressable_system_new_install`). Behavior: reads Line Items, applies the monthly/annual formula semantics to raw rows, sums by the five categories, totals annual, computes `per_sq_ft = total_annual / total_facility_sf`, fetches the benchmark band, and reports `comparison: below|within|above` and `margin_pct`. Also returns per-vendor quote totals by category. No mutation. Errors: `spreadsheet_not_found`.

**generate_rfi_report** — the consolidated deliverable: RFI header, per-vendor response matrix (recipient status, capability sheets, gateway interop summary with protocols/UL/pathway class, quote totals by category), 12-month cost model table by category with $/sf, benchmark comparison, and recommendation placeholder. Params: `rfi_id`, `include_cost_model` (default true), `format` (default `markdown`). Returns `{report:{...}}`. Errors: `rfi_not_found`.

Excluded as redundant/peripheral (not reproduced): Gmail drafts, labels CRUD, message modification, full `users.messages` CRUD matrix (existing envs already reproduce the full Gmail surface); Sheets `spreadsheets.create`, sheet CRUD, `values.clear`, `values.batchGetByDataFilter`, sheets permissions, drive integration; no admin/owner endpoints.

## 5. State & Rules

- **RFI lifecycle**: `draft → sent → responses_open → responses_closed → evaluated`. `send_rfi` is the only `draft→sent` transition and requires ≥1 vendor recipient. `responses_open` may reopen from `responses_closed` if due_date not passed. `responses_closed` auto-sets recipients still in `sent`/`acknowledged` to `no_response`. `evaluated` requires, for every category in `request_categories`, at least one `submitted`/`evaluated` quote from a responding vendor; else `state_error`. (Modeled on county RFI practice under Texas LG Code Ch. 262.)
- **Recipient status**: `pending_send → sent → acknowledged → responded → no_response`; `acknowledged`/`responded` set on Gmail reply/response recording; `no_response` also derivable when `env_clock > due_date` and not responded. No response may be recorded before `sent`.
- **CapabilitySheet**: requires recipient in `sent|acknowledged|responded`; `received_date` must be ≤ `due_date` (late entries require a `notes` flag); status `received → reviewed` only.
- **GatewayInterop**: enums validated (`protocols`: BACnet, Modbus, OPC UA, SNMP, MQTT, REST API, LonWorks, S-Bus, proprietary; `ul_listings`: UL 864, UL 827, UL 2524, UL 294, pending; `nfpa_72_pathway_class`: Class A/B/X, Level 0–3). ≥1 protocol required; `supervising_station_compatible` must be consistent with a UL 827 listing claim when true. (Sources: NFPA 72 2022 Ch. 12 circuits/pathways, Ch. 26 supervising stations; UL 827; UL 864.)
- **Quote**: quantity > 0, unit_cost ≥ 0; derived `monthly_amount` = qty×unit×frequency factor (monthly 1, annual 1/12, one_time 1/12) and `annual_amount` = monthly×12; exactly one active quote per (vendor, category); status flow `draft→submitted→evaluated|declined`; `valid_until` defaults to due_date+90d; `evaluated` requires non-null annual amount.
- **Spreadsheet formulas**: monthly/annual cost formulas, Monthly Rollup `SUMIF`/`SUM` cells, and `$/sf` cell recompute on every read (`effectiveValue`/`formattedValue`), mirroring Sheets `autoRecalc=ON_CHANGE`; `valueInputOption=USER_ENTERED` parses `=...` into `formulaValue`, numeric strings into `numberValue`; unknown sheet/range → `INVALID_ARGUMENT`.
- **Cost model math**: category enum fixed (`sensors`, `gateways`, `cloud_subscription`, `installation`, `maintenance`); annual cost = sum of Line Items column I; per_sq_ft = annual / 962,376 sf (facility scope); benchmark comparison against the `addressable_system_new_install` band ($1.20–$2.50/sf) with status `below|within|above` (Source: RSMeans/Gordian commercial cost ranges).
- **Temporal rules**: environment clock **2026-01-09**; RFI issue 2026-01-09, due 2026-02-06; quotes valid 90 days past due; `days_remaining` in dashboard; `no_response` auto-derivation after due date; Gmail `internalDate` in epoch millis.

## 6. Reference Data

**Vendors** (3): Siemens, Honeywell, Bosch — product lines/gateways/cloud per §3, with contacts e.g. `siemens.fire.quote.us@siemens.com`, `notifier.estimating@honeywell.com`, `bosch.fire.us@bosch.com` (representative role addresses; Source: vendor official product/contact pages).

**Facilities** (3): 700 Lavaca Administration Building 366,376 sf / 15 floors; Blackwell-Thurman Criminal Justice Center 580,000 sf / 11 floors; Elroy Community Library 16,000 sf / 1 floor (Source: TravisCountyFMD inventory; county facility records).

**CostBenchmark** (16 rows, `low`–`high`):
1. `conventional_system_new_install` — Conventional fire alarm system, new install — $/sf — 0.55–1.10
2. `addressable_system_new_install` — Addressable fire alarm system, new install — $/sf — 1.20–2.50
3. `addressable_voice_new_install` — Addressable w/ voice evacuation — $/sf — 2.00–4.00
4. `addressable_retrofit` — Addressable retrofit / expansion — $/sf — 0.75–1.50
5. `aspirating_detection` — Aspirating (VESDA-class) detection — $/sf — 1.50–3.00
6. `wireless_add_on` — Wireless initiating device add-on — $/device — 40–90
7. `smoke_detector_installed` — Addressable smoke detector, installed — $/ea — 95–160
8. `heat_detector_installed` — Addressable heat detector, installed — $/ea — 75–120
9. `duct_detector_installed` — Duct smoke detector w/ relay, installed — $/ea — 180–320
10. `pull_station_installed` — Manual pull station, installed — $/ea — 120–220
11. `notification_installed` — Horn/strobe notification appliance, installed — $/ea — 70–140
12. `facp_addressable` — Addressable FACP control panel — $/ea — 2500–8000
13. `iot_gateway` — IoT gateway / IP communicator — $/ea — 600–1800
14. `central_station_monitoring` — Central station monitoring — $/mo/system — 25–60
15. `annual_inspection_testing` — NFPA 72 annual inspection & testing — $/sf/yr — 0.02–0.06
16. `battery_replacement` — Panel battery replacement cycle — $/panel — 150–400
(Source: RSMeans/Gordian cost data; NFPA 72 Ch. 14 testing requirements; industry estimator ranges.)

**Seeded Line Items** (16 starter rows; categories per user guidance): sensors — 1,150 addressable smoke detectors @$92, 320 heat detectors @$78, 45 duct detectors w/ relay @$260, 180 pull stations @$150, 260 monitor/control modules @$65; gateways — 3 IoT gateways @$1,450, 3 cellular backup communicators @$850, 3 POE switches @$1,100; cloud_subscription — 1,955 device cloud subscriptions @$0.85/mo, 3 platform licenses @$180/mo; installation — 1,955 devices @$55 labor, 962,376 sf @$0.12 cable/conduit, 3 buildings @$4,800 commissioning; maintenance — 962,376 sf @$0.035/yr NFPA 72 inspection, 3 buildings @$6,500/yr PM contract, 9 panels @$180/yr battery reserve.

**Gmail labels seeded**: `Label_1` = "RFI-2026-001", plus standard `INBOX`, `SENT`, `UNREAD`.

## 7. Response Examples

**`get_values`** (verbatim ValueRange contract; Source: developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values/get):
```json
{
  "range": "Line Items!A1:I4",
  "majorDimension": "ROWS",
  "values": [
    ["ID", "Category", "Item", "Qty", "Unit", "Unit Cost", "Frequency", "Monthly Cost", "Annual Cost"],
    ["li_001", "sensors", "Addressable photoelectric smoke detector", "1150", "ea", "92", "one_time", "8816.67", "105800.00"],
    ["li_002", "sensors", "Addressable heat detector", "320", "ea", "78", "one_time", "2080.00", "24960.00"],
    ["li_006", "cloud_subscription", "Device cloud monitoring subscription", "1955", "ea", "0.85", "monthly", "1661.75", "19941.00"]
  ]
}
```

**`append_values`** (verbatim AppendValuesResponse; Source: developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values/append):
```json
{
  "spreadsheetId": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi",
  "tableRange": "Line Items!A1:I17",
  "updates": {
    "spreadsheetId": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi",
    "updatedRange": "Line Items!A18:I18",
    "updatedRows": 1,
    "updatedColumns": 9,
    "updatedCells": 9
  }
}
```

**`batch_update_values`** (verbatim BatchUpdateValuesResponse; Source: developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values/batchUpdate):
```json
{
  "spreadsheetId": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi",
  "totalUpdatedCells": 2,
  "totalUpdatedRows": 1,
  "totalUpdatedColumns": 2,
  "totalUpdatedSheets": 1,
  "responses": [
    { "spreadsheetId": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi", "updatedRange": "Vendor Quotes!J2", "updatedRows": 1, "updatedColumns": 1, "updatedCells": 1 },
    { "spreadsheetId": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi", "updatedRange": "Vendor Quotes!K2", "updatedRows": 1, "updatedColumns": 1, "updatedCells": 1 }
  ]
}
```

**`get_spreadsheet`** (excerpt, verbatim shape; Source: developers.google.com/sheets/api/reference/rest/v4/spreadsheets/get):
```json
{
  "spreadsheetId": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi",
  "properties": { "title": "TCFM IoT Detection Layer — RFI Cost Model", "locale": "en_US", "autoRecalc": "ON_CHANGE", "timeZone": "America/Chicago" },
  "sheets": [
    {
      "properties": { "sheetId": 0, "title": "Line Items", "index": 0, "sheetType": "GRID",
        "gridProperties": { "rowCount": 40, "columnCount": 10, "frozenRowCount": 1 } },
      "data": [
        { "rowData": [
            { "values": [
                { "userEnteredValue": { "stringValue": "ID" }, "formattedValue": "ID" },
                { "userEnteredValue": { "formulaValue": "=H2*12" }, "effectiveValue": { "numberValue": 105800.0 }, "formattedValue": "$105,800.00" }
            ] }
        ] }
      ]
    }
  ],
  "namedRanges": [
    { "namedRangeId": "nr_1", "name": "LineItemsData",
      "range": { "sheetId": 0, "startRowIndex": 0, "endRowIndex": 40, "startColumnIndex": 0, "endColumnIndex": 10 } }
  ],
  "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi/edit"
}
```

**`send_rfi`** (workspace result wrapping Gmail `users.messages.send`; Source: developers.google.com/gmail/api/reference/rest/v1/users.messages/send):
```json
{
  "rfi_id": "rfi_2026_001",
  "status": "sent",
  "sent": [
    { "vendor_id": "ven_siemens", "contact": "siemens.fire.quote.us@siemens.com",
      "thread_id": "18ec3f1d9e1c4f1a", "message_id": "18ec3f1d9e1c4f1a",
      "message": { "id": "18ec3f1d9e1c4f1a", "threadId": "18ec3f1d9e1c4f1a",
        "labelIds": ["SENT", "Label_1"],
        "snippet": "Request for Information RFI-2026-001: capability sheets, gateway interoperability, ballpark quotes…",
        "payload": { "mimeType": "text/plain",
          "headers": [
            { "name": "From", "value": "tcfm.procurement@traviscountytx.gov" },
            { "name": "To", "value": "siemens.fire.quote.us@siemens.com" },
            { "name": "Subject", "value": "RFI-2026-001 — IoT Detection Layer for County Facilities" },
            { "name": "Date", "value": "Fri, 09 Jan 2026 10:00:00 -0600" } ],
          "body": { "size": 320, "data": "UkVRVUVTVCBGT1IgSU5GT1JNQVRJT04gUkZJLTIwMjYtMDAx…" } },
        "internalDate": "1768053600000" } }
  ],
  "failures": []
}
```

**`record_gateway_interop`** (workspace contract; Source: vendor gateway product data + NFPA 72 Ch. 12):
```json
{
  "gateway_interop": {
    "id": "gi_002",
    "rfi_id": "rfi_2026_001",
    "vendor_id": "ven_honeywell",
    "gateway_model": "CLSS Gateway (Notifier NFS2-3030)",
    "protocols": ["REST API", "MQTT", "BACnet"],
    "cloud_platform": "Honeywell Forge / CLSS cloud",
    "api_documented": true,
    "ul_listings": ["UL 864", "UL 827"],
    "nfpa_72_pathway_class": "Class B",
    "cybersecurity": "TLS 1.2; IEC 62443-3-3 mapping",
    "supervising_station_compatible": true,
    "received_date": "2026-01-20",
    "notes": "Gateway upgrades existing NFS2-3030 at 700 Lavaca; DACT path retained as primary per 26.2.1."
  }
}
```

**`record_quote`** (workspace result with the sheets append response):
```json
{
  "quote": {
    "id": "qt_007",
    "rfi_id": "rfi_2026_001",
    "vendor_id": "ven_siemens",
    "category": "sensors",
    "item": "Cerberus FIT addressable photoelectric detector",
    "quantity": 1150,
    "unit_cost": 88.5,
    "frequency": "one_time",
    "monthly_amount": 8481.25,
    "annual_amount": 101775.0,
    "currency": "USD",
    "status": "submitted",
    "submitted_date": "2026-01-27",
    "valid_until": "2026-05-07",
    "spreadsheet_range": "Vendor Quotes!A4:K4"
  },
  "append_response": {
    "spreadsheetId": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi",
    "tableRange": "Vendor Quotes!A1:K3",
    "updates": { "spreadsheetId": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi",
      "updatedRange": "Vendor Quotes!A4:K4", "updatedRows": 1, "updatedColumns": 11, "updatedCells": 11 }
  }
}
```

**`compute_cost_model`** (workspace analysis result; benchmark source RSMeans/Gordian):
```json
{
  "spreadsheet_id": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms_tcfm_rfi",
  "facility_scope": { "facilities": 3, "total_square_feet": 962376 },
  "by_category": [
    { "category": "sensors", "monthly": 15530.0, "annual": 186360.0 },
    { "category": "gateways", "monthly": 850.0, "annual": 10200.0 },
    { "category": "cloud_subscription", "monthly": 2201.75, "annual": 26421.0 },
    { "category": "installation", "monthly": 19784.17, "annual": 237410.0 },
    { "category": "maintenance", "monthly": 4566.92, "annual": 54803.0 }
  ],
  "total_annual": 515194.0,
  "per_sq_ft_annual": 0.535,
  "benchmark": { "component": "addressable_system_new_install", "low": 1.20, "high": 2.50, "source": "RSMeans/Gordian commercial fire alarm cost data" },
  "comparison": "below",
  "margin_pct": 55.4,
  "vendor_quote_totals": [
    { "vendor_id": "ven_siemens", "total_annual": 502110.0 },
    { "vendor_id": "ven_honeywell", "total_annual": 518940.0 },
    { "vendor_id": "ven_bosch", "total_annual": null }
  ]
}
```

**`generate_rfi_report`** — `{report: {rfi_number, title, issue_date, due_date, status, vendors:[{vendor_id, recipient_status, capability_sheets:[...], gateway_interops:[{gateway_model, protocols, ul_listings, pathway_class}], quotes_by_category:{...}, quote_total_annual}], cost_model: {by_category, total_annual, per_sq_ft_annual, benchmark_comparison}, recommendation: null}}`.

**Errors** (verbatim Google REST error envelope used by both APIs; Source: Google APIs error model, e.g. developers.google.com/sheets/api/guides/errors):
```json
{
  "error": {
    "code": 400,
    "message": "Invalid value at 'data.values[2][2]' (TYPE_MISMATCH)",
    "status": "INVALID_ARGUMENT",
    "details": [ { "@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "VALUE_TYPE_MISMATCH" } ]
  }
}
```