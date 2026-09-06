# 1. Direction

**Personal Planner** — a faithful reproduction of Airtable's **Web API v0** (records CRUD + metadata/schema endpoints), pre-seeded with a single-owner base **"Fall 2025 Plan"** that contains a digital plan journal, tuition & tool cost-projection spreadsheets with scholarship coverage and monthly savings targets, a dated January→August timeline with deadline flags, and a linked flip-cost model (parts + labor + resale) for a vintage mower project.

This is the first environment in the catalogue (no existing environments), so the gap it fills is domain coverage: **personal planning / spreadsheet modeling** — a spreadsheet-native API where every row is a record and every column is a typed field, with server-computed `formula` and `rollup` cells doing the projection and "what-if" math the user's guidance asks for.

# 2. Overview

The environment simulates one authenticated Airtable base accessible through the real `https://api.airtable.com/v0` surface (Airtable Web API, [intro](https://airtable.com/developers/web/api/introduction); mirrored verbatim in the [Airtable Records OpenAPI](https://raw.githubusercontent.com/api-evangelist/airtable/refs/heads/main/openapi/airtable-records-api-openapi.yml)). A **Base** contains **Tables** (columns are typed **Fields**, rows are **Records**, plus read-only **Views**). The base is seeded with five tables that map 1:1 onto the user's guidance:

- **Plan Journal** → digital plan journal (date + long-text entry + mood).
- **Tuition & Tools** → cost projections per item with `Cost`, `Scholarship Coverage`, an `Out of Pocket` formula, `Monthly Savings Target`, due date, status.
- **Fall Timeline** → one dated row per month (January→August, fall start 2025-08-24) with `Due Date`, a `Days Until Due` formula, and a `Deadline Flag` single-select.
- **Mower Flip** + **Flip Line Items** (linked) → flip-cost model: parts (`Parts Cost`) and labor (`Labor Hours × Labor Rate = Labor Cost`) line items linked to one project record whose `Projected Profit` formula recomputes from rollup totals against `Resale Price` — the "modeling parts, labor, resale" requirement.

The agent interacts exactly like an Airtable API consumer: discover base/table/field/record IDs via metadata and list endpoints, read with filters/sorts/pagination, and write records with `typecast` semantics. All entities, tools, parameters, rules, and response shapes below trace to the cited Airtable sources; nothing is invented.

# 3. Entities

All entity shapes are the real Airtable models ([Base schema](https://raw.githubusercontent.com/api-evangelist/airtable/refs/heads/main/json-schema/airtable-base-schema.json), [Table schema](.../airtable-table-schema.json), [Field schema](.../airtable-field-schema.json), [Record schema](.../airtable-record-schema.json)):

### Base
- `id` (string, `^app[a-zA-Z0-9]+$`) — unique base ID, prefix `app`.
- `name` (string) — display name.
- `permissionLevel` (enum: `none`, `read`, `comment`, `edit`, `create`) — the authenticated user's permission on the base.
- `tables` (array of Table) — present in the full base-schema response only.

### Table
- `id` (string, `^tbl[a-zA-Z0-9]+$`) — unique table ID, prefix `tbl`.
- `name` (string) — display name; API accepts ID or name in record paths (`tableIdOrName`).
- `description` (string|null).
- `primaryFieldId` (string, `^fld[a-zA-Z0-9]+$`) — the table's primary field.
- `fields` (array of Field), `views` (array of View).

### Field
- `id` (string, `^fld[a-zA-Z0-9]+$`), `name` (string), `description` (string|null).
- `type` (enum, from the [Field schema](.../airtable-field-schema.json)): `singleLineText`, `email`, `url`, `multilineText`, `number`, `percent`, `currency`, `singleSelect`, `multipleSelects`, `singleCollaborator`, `multipleCollaborators`, `multipleRecordLinks`, `date`, `dateTime`, `phoneNumber`, `multipleAttachments`, `checkbox`, `formula`, `createdTime`, `rollup`, `count`, `lookup`, `multipleLookupValues`, `autoNumber`, `barcode`, `rating`, `richText`, `duration`, `lastModifiedTime`, `button`, `createdBy`, `lastModifiedBy`, `externalSyncSource`, `aiText`.
- `options` (object|null) — type-specific configuration: "singleSelect fields have a choices array, number fields have a precision setting, and linked record fields specify the linked table" ([Field schema description](.../airtable-field-schema.json)). Options used in this environment:
  - `singleSelect` / `multipleSelects`: `{ "choices": [ { "id": "sel…", "name": "…", "color": "greenBright" } ] }`.
  - `number`: `{ "precision": 0 }` (0–8); `currency`: `{ "precision": 0, "symbol": "$" }`; `percent`: `{ "precision": 1 }`.
  - `date`: `{ "dateFormat": { "name": "ISO" }, "shouldRecordTime": false, "timeFormat": { "name": "default" }, "timeZone": "UTC" }`.
  - `checkbox`: `{ "icon": "check", "color": "greenBright" }`.
  - `formula`: `{ "formula": "…" }` — computed, read-only.
  - `multipleRecordLinks`: `{ "linkedTableId": "tbl…", "isReversed": false, "prefersSingleRecordLink": false }`.
  - `rollup`: `{ "fieldIdInLinkedTable": "fld…", "aggregation": "sum", "isReversed": false }` — computed, read-only.

### View
- `id` (`viw…`), `name`, `type` (e.g., `grid`). Views are read-only metadata; the API only returns them (no per-view writes in this environment).

### Record
- `id` (string, `^rec[a-zA-Z0-9]+$`) — unique record ID, prefix `rec`.
- `createdTime` (string, ISO 8601, e.g. `"2025-01-06T14:00:00.000Z"`).
- `fields` (object) — field-name (or field-ID, when `returnFieldsByFieldId=true`) → cell value. **Empty values are omitted from responses** (`""`, `[]`, `false` are not returned) ([Getting started](https://support.airtable.com/articles/6292134965-getting-started-with-airtable-s-web-api)). Cell value shapes by field type: text → string; number/currency/percent → number; date → ISO date string (`"2025-08-24"`); checkbox → boolean; singleSelect → string; multipleSelects → string[]; formula → its result type; rollup → array of values from linked records (json format); multipleRecordLinks → array of `{ "id": "rec…", "name": "…" }` objects.

### Error
- HTTP status code plus JSON body `{ "error": { "type": "…", "message": "…" } }` (and legacy flat `{ "error": "NOT_FOUND" }`) ([Common troubleshooting](https://support.airtable.com/articles/2111090641-airtable-api-common-troubleshooting)). Full catalog in §5.

### Seeded table schemas (the base ships these five tables)

**1. Plan Journal** — primary field `Title`.
| Field | Type | Options / Notes |
|---|---|---|
| Title | singleLineText | primary, e.g. "2025-01-06 — Planning kickoff" |
| Entry Date | date | dateFormat ISO, timeZone UTC |
| Entry | multilineText | long-form journal body |
| Mood | singleSelect | choices: Great / Good / Okay / Rough |

**2. Tuition & Tools** — primary field `Item`.
| Field | Type | Options / Notes |
|---|---|---|
| Item | singleLineText | primary |
| Category | singleSelect | Tuition / Fees / Books & Supplies / Tools / Other |
| Cost | currency | precision 0, symbol $ |
| Scholarship Coverage | currency | precision 0, symbol $ |
| Out of Pocket | formula | `IF({Scholarship Coverage} = BLANK(), {Cost}, {Cost} - {Scholarship Coverage})` |
| Monthly Savings Target | currency | precision 0, symbol $ |
| Due Date | date | ISO, UTC |
| Status | singleSelect | Not Started / Saving / Ready / Paid |
| Funded | checkbox | |

**3. Fall Timeline** — primary field `Milestone` (one record per month, Jan→Aug).
| Field | Type | Options / Notes |
|---|---|---|
| Milestone | singleLineText | primary, e.g. "January — Research & plan" |
| Month | singleSelect | January … August |
| Start Date | date | ISO, UTC |
| Due Date | date | ISO, UTC |
| Days Until Due | formula | `IF({Due Date}, DATETIME_DIFF({Due Date}, TODAY(), 'days'), BLANK())` |
| Deadline Flag | singleSelect | On Track / At Risk / Missed / Done |
| Notes | multilineText | |

**4. Mower Flip** — one project record; primary field `Flip Name`.
| Field | Type | Options / Notes |
|---|---|---|
| Flip Name | singleLineText | primary, e.g. "Vintage mower #1" |
| Purchase Price | currency | precision 0, symbol $ |
| Resale Price | currency | precision 0, symbol $ |
| Line Items | multipleRecordLinks | linkedTableId → Flip Line Items |
| Total Parts | rollup | fieldIdInLinkedTable = Parts Cost, aggregation sum |
| Total Labor | rollup | fieldIdInLinkedTable = Labor Cost, aggregation sum |
| Projected Profit | formula | `IF({Resale Price}, {Resale Price} - {Purchase Price} - SUM({Total Parts}) - SUM({Total Labor}), BLANK())` |
| Margin % | formula | `IF({Resale Price}, ROUND({Projected Profit} / {Resale Price} * 100, 1), BLANK())` |

**5. Flip Line Items** — primary field `Item` (parts and labor rows linked to a Mower Flip record).
| Field | Type | Options / Notes |
|---|---|---|
| Item | singleLineText | primary, e.g. "Carburetor rebuild kit" |
| Type | singleSelect | Part / Labor |
| Parts Cost | currency | precision 0, symbol $ (blank for labor rows) |
| Labor Hours | number | precision 1 (blank for part rows) |
| Labor Rate | currency | precision 0, symbol $ |
| Labor Cost | formula | `IF(AND({Labor Hours}, {Labor Rate}), ROUND({Labor Hours} * {Labor Rate}, 2), BLANK())` |
| Subtotal | formula | `IF({Parts Cost} = BLANK(), {Labor Cost}, IF({Labor Cost} = BLANK(), {Parts Cost}, {Parts Cost} + {Labor Cost}))` |

Field types and names come from the [field-type list](https://support.airtable.com/articles/4808831313-supported-field-types-in-airtable-overview) and the [Field schema enum](.../airtable-field-schema.json); formula syntax (BLANK, IF, AND, ROUND, SUM, DATETIME_DIFF, TODAY, `{Field Name}` references) is from the [formula functions reference](https://support.airtable.com/articles/7330071120-airtable-formula-field-functions-reference).

# 4. Tools

Each tool maps to one authentic Airtable endpoint ([Records OpenAPI](https://raw.githubusercontent.com/api-evangelist/airtable/refs/heads/main/openapi/airtable-records-api-openapi.yml); metadata endpoints per [apis.io Airtable metadata listing](https://apis.io/apis/airtable/airtable-records-api/) and [pyAirtable metadata docs](https://pyairtable.readthedocs.io/en/stable/metadata.html)). 12 tools ≤ 30. All requests are implicitly authenticated as the base owner (Bearer token), so no auth parameter is needed.

### 1. `list_bases` — GET `/v0/meta/bases`
- Core use case: discover the base ID (starting point of every workflow).
- Params: none.
- Returns `{ "bases": [ { "id", "name", "permissionLevel" } ] }`.
- Errors: 401, 403.

### 2. `get_base_schema` — GET `/v0/meta/bases/{baseId}/tables`
- Core use case: discover table/field/view IDs, field types, and options ("the only schema endpoint" for a whole base ([Getting started](.../6292134965-getting-started-with-airtable-s-web-api))).
- Params: `base_id` (string, required).
- Returns `{ "tables": [ Table ] }` with `fields` and `views` embedded.
- Errors: 401, 403, 404 (`INVALID_PERMISSIONS_OR_MODEL_NOT_FOUND`).

### 3. `list_fields` — GET `/v0/meta/bases/{baseId}/tables/{tableIdOrName}/fields`
- Core use case: re-discover field IDs after schema changes; verify computed-field options.
- Params: `base_id`, `table_id_or_name` (string, required).
- Returns `{ "fields": [ Field ] }`.
- Errors: 401, 403, 404.

### 4. `list_records` — GET `/v0/{baseId}/{tableIdOrName}`
- Core use case: read any spreadsheet (journal, costs, timeline, flip) with filtering and sorting; verify effects.
- Params: `base_id` (string), `table_id_or_name` (string), `fields` (list[string], default all), `filter_by_formula` (string, Airtable formula), `sort` (list of `{ "field": string, "direction": "asc"|"desc" }`), `view` (string, optional), `page_size` (int, 1–100, default 100), `max_records` (int, optional), `offset` (string, pagination cursor), `cell_format` (`json`|`string`, default `json`), `time_zone` (string, required when cell_format=string), `user_locale` (string, required when cell_format=string), `return_fields_by_field_id` (bool, default false).
- Returns `{ "records": [ Record ], "offset": "itr…/rec…" }` (offset present only when more pages exist).
- Errors: 400, 401, 403, 404, 422, 429.

### 5. `retrieve_record` — GET `/v0/{baseId}/{tableIdOrName}/{recordId}`
- Core use case: verify a single record after a write; inspect computed cells.
- Params: `base_id`, `table_id_or_name`, `record_id` (string, required), `return_fields_by_field_id` (bool).
- Returns a single `Record`.
- Errors: 401, 403, 404, 429.

### 6. `create_records` — POST `/v0/{baseId}/{tableIdOrName}`
- Core use case: add journal entries, cost items, timeline rows, flip line items.
- Params: `base_id`, `table_id_or_name`, `records` (list of `{ "fields": {...} }`, **max 10**), `typecast` (bool, default false), `return_fields_by_field_id` (bool).
- Returns `{ "records": [ Record ] }` (created records with IDs and createdTime).
- Errors: 401, 403, 404, 413, 422, 429. 422 includes `INVALID_MULTIPLE_CHOICE_OPTIONS` (select value not in choices and `typecast` false), `UNKNOWN_FIELD_NAME`, `INVALID_REQUEST_UNKNOWN`.

### 7. `update_records` — PATCH `/v0/{baseId}/{tableIdOrName}`
- Core use case: batch-update scholarship coverage, deadline flags, statuses; upsert new line items by name.
- Params: `base_id`, `table_id_or_name`, `records` (list of `{ "id", "fields" }`, **max 10**), `typecast` (bool), `perform_upsert` (object `{ "fields_to_merge_on": [string], "fields_to_update": [string] }`, optional — upsert by merge key, per [Update multiple records](https://airtable.com/developers/web/api/update-multiple-records#request-performupsert-fieldstomergeon) / pyAirtable `batch_upsert`), `return_fields_by_field_id` (bool).
- Returns `{ "records": [ Record ] }` (updated records). Partial update only: omitted fields unchanged.
- Errors: 401, 403, 404, 422, 429.

### 8. `update_record` — PATCH `/v0/{baseId}/{tableIdOrName}/{recordId}`
- Core use case: single-record edits (mark a timeline flag `Done`, set a savings target).
- Params: `base_id`, `table_id_or_name`, `record_id`, `fields` (object), `typecast` (bool).
- Returns the updated `Record`.
- Errors: 401, 403, 404, 422, 429.

### 9. `delete_record` — DELETE `/v0/{baseId}/{tableIdOrName}/{recordId}`
- Core use case: recovery/cleanup of a bad row.
- Params: `base_id`, `table_id_or_name`, `record_id`.
- Returns `{ "id": "rec…", "deleted": true }` (RecordDeleted).
- Errors: 401, 403, 404, 429.

### 10. `delete_records` — DELETE `/v0/{baseId}/{tableIdOrName}`
- Core use case: batch cleanup (max 10 IDs).
- Params: `base_id`, `table_id_or_name`, `record_ids` (list of string, 1–10).
- Returns `{ "records": [ { "id", "deleted": true } ] }`.
- Errors: 401, 403, 404, 422, 429.

### 11. `create_table` — POST `/v0/meta/bases/{baseId}/tables`
- Core use case: extensibility/recovery — stand up a new spreadsheet (e.g., a "Savings Tracker" table) with schema.
- Params: `base_id`, `name` (string), `description` (string, optional), `fields` (list of Field definitions; first field becomes the primary field), `records` (list of `{ "fields" }`, optional initial rows).
- Returns the created `Table` schema.
- Errors: 400, 401, 403, 404, 422, 429.

### 12. `create_field` — POST `/v0/meta/bases/{baseId}/tables/{tableIdOrName}/fields`
- Core use case: add a column to a spreadsheet (e.g., a new cost column on the flip model).
- Params: `base_id`, `table_id_or_name`, `name`, `type` (Field type enum), `description` (optional), `options` (object, type-specific).
- Returns the created `Field`.
- Errors: 400, 401, 403, 404, 422, 429.

**Excluded as redundant/peripheral** (noted for the Draft agent): `PUT` replace-record (destructive full replace — PATCH covers the use case), list-records-via-POST (internal fallback for URLs > 16,000 chars ([pyAirtable](https://pyairtable.readthedocs.io/en/stable/api.html))), comments, attachments upload, webhooks, collaborators, create/update/delete base/workspace, update-table/update-field, SCIM, and list-views (views already embedded in `get_base_schema`).

# 5. State & Rules

- **ID conventions** (enforced by the API): `app…` base, `tbl…` table, `fld…` field, `rec…` record, `viw…` view, `sel…` select choice ([Base/Table/Field/Record schemas](https://raw.githubusercontent.com/api-evangelist/airtable/refs/heads/main/json-schema/airtable-base-schema.json); troubleshooting article on identifiers).
- **Record lifecycle**: created with a server-assigned `id` and immutable `createdTime`; `PATCH` partially updates; `DELETE` is permanent and cannot be recovered via the API.
- **Computed fields are read-only**: `formula`, `rollup`, `createdTime`, `lastModifiedTime`, etc. Writing to them fails (422; e.g., "not possible to write directly to a formula field" ([Common troubleshooting](.../2111090641-airtable-api-common-troubleshooting))). They recompute automatically whenever a referenced source field changes — this is what makes the flip model's `Projected Profit` update when a part cost or labor line changes.
- **Rollup semantics**: a rollup cell returns the array of the linked records' values for that field in json `cellFormat`; `SUM({Total Parts})` in the profit formula safely sums it (array functions/SUM over rollups per the [formula reference](.../7330071120-airtable-formula-field-functions-reference)).
- **Pagination**: list records returns ≤100 per page (default 100, `pageSize` max 100); the `offset` cursor (format `itr…/rec…`) must be passed to fetch the next page; `maxRecords` caps the total ([Getting started](.../6292134965-getting-started-with-airtable-s-web-api)).
- **Batch limits**: max 10 records per create/update/delete request; exceeding → 422 ([Records OpenAPI](https://raw.githubusercontent.com/api-evangelist/airtable/refs/heads/main/openapi/airtable-records-api-openapi.yml); pyAirtable `MAX_RECORDS_PER_REQUEST=10`).
- **typecast semantics**: when `false`, values must match the field type exactly; a select value that is not an existing choice → 422 `INVALID_MULTIPLE_CHOICE_OPTIONS`. When `true`, Airtable best-effort coerces strings (e.g., `"1200"` → 1200) and creates new select options automatically ([Common troubleshooting](.../2111090641-airtable-api-common-troubleshooting)).
- **filterByFormula semantics**: a record is included iff the formula result is not `0`, `false`, `""`, `NaN`, `[]`, or `#Error!` ([Records OpenAPI](.../airtable-records-api-openapi.yml); [Common troubleshooting](.../2111090641-airtable-api-common-troubleshooting)).
- **Sort**: `sort` param is an array of `{field, direction}` objects (`asc`/`desc`); if a `view` is given, view order applies ([pyAirtable](https://pyairtable.readthedocs.io/en/stable/api.html)).
- **Empty cells omitted**: responses never include fields whose value is `""`, `[]`, or `false` ([Getting started](.../6292134965-getting-started-with-airtable-s-web-api)).
- **Rate limits**: 5 requests/second per base; exceeding → 429 `TOO_MANY_REQUESTS`, back off ~30s before retry; monthly call caps exist per plan (Free 1,000/month → 429 `PUBLIC_API_BILLING_LIMIT_EXCEEDED`) ([Getting started](.../6292134965-getting-started-with-airtable-s-web-api); [Common troubleshooting](.../2111090641-airtable-api-common-troubleshooting)).
- **cellFormat=string** requires `timeZone` and `userLocale`; dates are then returned as formatted strings.
- **Seeded domain rules**: the timeline covers Jan–Aug with fall start on **2025-08-24**; `Deadline Flag` is user-maintained (`On Track`/`At Risk`/`Missed`/`Done`) while `Days Until Due` is computed. In **Tuition & Tools**, `Out of Pocket = Cost − Scholarship Coverage` (blank-safe). In the flip model, `Projected Profit = Resale Price − Purchase Price − Σ Parts Cost − Σ Labor Cost`, recomputed automatically via rollups whenever a linked line item changes.

# 6. Reference Data

Seeded records (10–20 realistic rows per table). Select option lists ship with the field schemas (§3).

**Plan Journal — 10 entries** (Title / Entry Date / Mood / Entry excerpt):
1. "2025-01-06 — Planning kickoff" / 2025-01-06 / Good / "Wrote down the fall plan: tuition, tools, timeline, and the mower flip."
2. "2025-01-13 — Savings target set" / 2025-01-13 / Good / "Monthly savings target is $520 to cover out-of-pocket costs by August."
3. "2025-01-27 — FAFSA started" / 2025-01-27 / Okay / "FAFSA form is half done. Scholarship essays due end of February."
4. "2025-02-10 — Scholarship essay draft" / 2025-02-10 / Good / "Drafted the merit scholarship essay; asking teacher to review."
5. "2025-02-24 — Applications submitted" / 2025-02-24 / Good / "FAFSA and both scholarship applications are in."
6. "2025-03-10 — Mower flip begun" / 2025-03-10 / Great / "Bought the vintage mower for $120. Deck is solid; engine needs work."
7. "2025-03-17 — Waiting on awards" / 2025-03-17 / Okay / "Award letters should arrive in April. Timeline flag at risk until then."
8. "2025-03-24 — Tools ordered" / 2025-03-24 / Good / "Ordered hand tool set and drill from the tools budget."
9. "2025-04-01 — Flip parts ordered" / 2025-04-01 / Good / "Carb kit, belt, blades, battery on order."
10. "2025-04-15 — Scholarship award letter" / 2025-04-15 / Great / "Awarded $3,000 for fall tuition. Savings target cut in half."

**Tuition & Tools — 14 items** (Item / Category / Cost / Scholarship Coverage / Monthly Savings Target / Due Date / Status / Funded):
1. Fall tuition (12 credits) / Tuition / 4860 / 3000 / 150 / 2025-07-15 / Saving / false
2. Student fees / Fees / 680 / 0 / 60 / 2025-07-15 / Saving / false
3. Books & course materials / Books & Supplies / 450 / 0 / 40 / 2025-08-10 / Not Started / false
4. Meal plan deposit / Fees / 250 / 0 / 25 / 2025-08-01 / Not Started / false
5. Dorm move-in supplies / Other / 200 / 0 / 20 / 2025-08-15 / Not Started / false
6. Laptop (school tool) / Tools / 1200 / 500 / 50 / 2025-07-01 / Saving / false
7. Hand tool starter set / Tools / 180 / 0 / 20 / 2025-03-20 / Paid / true
8. Cordless drill + bits / Tools / 140 / 0 / 15 / 2025-03-25 / Paid / true
9. Safety gear (glasses, gloves) / Tools / 90 / 0 / 10 / 2025-03-15 / Paid / true
10. Mower flip seed capital / Tools / 350 / 0 / 35 / 2025-03-01 / Paid / true
11. Printer + ink / Books & Supplies / 130 / 0 / 15 / 2025-08-05 / Not Started / false
12. Backpack / Other / 60 / 0 / 10 / 2025-08-01 / Not Started / false
13. Calculator / Tools / 45 / 0 / 10 / 2025-08-05 / Not Started / false
14. Software licenses / Books & Supplies / 85 / 0 / 10 / 2025-08-10 / Not Started / false

**Fall Timeline — 8 rows** (Milestone / Month / Start Date / Due Date / Deadline Flag / Notes):
1. January — Research & plan / January / 2025-01-01 / 2025-01-31 / Done / "Programs, cost sheets, savings plan."
2. February — FAFSA & scholarships / February / 2025-02-01 / 2025-02-28 / Done / "FAFSA + two scholarship apps submitted."
3. March — Waiting on awards / March / 2025-03-01 / 2025-03-31 / At Risk / "Award letters not yet received."
4. April — Award letters & first flip sale / April / 2025-04-01 / 2025-04-30 / On Track / "Award confirmed $3,000; mower flip listed."
5. May — Register for classes / May / 2025-05-01 / 2025-05-31 / On Track / "Register when window opens; book early."
6. June — Summer job & savings milestone / June / 2025-06-01 / 2025-06-30 / On Track / "Savings at 50% of out-of-pocket goal."
7. July — Pay tuition balance / July / 2025-07-01 / 2025-07-15 / On Track / "Fall balance due before 7/15."
8. August — Move-in & fall start / August / 2025-08-01 / 2025-08-24 / On Track / "Classes start Aug 24; move-in 8/20."

**Mower Flip — 1 project record**: Flip Name "Vintage mower #1", Purchase Price 120, Resale Price 550, Line Items → all rows below, Total Parts / Total Labor / Projected Profit / Margin % computed.

**Flip Line Items — 14 rows** (Item / Type / Parts Cost / Labor Hours / Labor Rate):
1. Mower purchase (sunk) — treated as `Purchase` record in line items? *No*: purchase price lives on the Mower Flip record; line items are parts/labor only. Rows:
1. Deck belt / Part / 18 / — / —
2. Carburetor rebuild kit / Part / 32 / — / —
3. Blade set (2x 21") / Part / 36 / — / —
4. Battery, 12V / Part / 45 / — / —
5. Air & fuel filters / Part / 14 / — / —
6. Spark plug / Part / 6 / — / —
7. Fuel lines & clamps / Part / 12 / — / —
8. Deck paint & primer / Part / 28 / — / —
9. Wheel & tire set / Part / 40 / — / —
10. Disassembly & inspection / Labor / — / 2.5 / 20
11. Engine tune-up & carb rebuild / Labor / — / 3 / 20
12. Deck strip, sand, paint / Labor / — / 3 / 20
13. Reassembly & test run / Labor / — / 2 / 20
14. Detailing & listing photos / Labor / — / 1.5 / 20

(With Labor Rate $20/hr: Labor Cost = 2.5×20=50, 60, 60, 40, 30 → Total Labor $240; Total Parts $231; Projected Profit = 550 − 120 − 231 − 240 = **−$41** — a realistic result the agent can improve by updating part prices or resale, demonstrating the model.)

# 7. Response Examples

Shapes below are verbatim from the [Records OpenAPI](https://raw.githubusercontent.com/api-evangelist/airtable/refs/heads/main/openapi/airtable-records-api-openapi.yml), the [Base/Table/Field schemas](https://raw.githubusercontent.com/api-evangelist/airtable/refs/heads/main/json-schema/airtable-base-schema.json), and Airtable's [error documentation](https://support.airtable.com/articles/2111090641-airtable-api-common-troubleshooting). Record contents are the environment's seeded data; identifiers (`app…`, `tbl…`, `fld…`, `rec…`, `viw…`) are illustrative but format-true.

**GET /v0/meta/bases** (list_bases):
```json
{
  "bases": [
    { "id": "app2Z9E7k1vQmP4xa", "name": "Fall 2025 Plan", "permissionLevel": "create" }
  ]
}
```

**GET /v0/meta/bases/{baseId}/tables** (get_base_schema — one table shown; shape per Table schema):
```json
{
  "tables": [
    {
      "id": "tblLv7Q9mR2cKaD3f",
      "name": "Tuition & Tools",
      "description": "Fall 2025 cost projections with scholarship coverage and monthly savings targets.",
      "primaryFieldId": "fldP1xY8sQ5aG2vHn",
      "fields": [
        { "id": "fldP1xY8sQ5aG2vHn", "name": "Item", "description": null, "type": "singleLineText", "options": null },
        { "id": "fldQ2zW7rT4bJ9kLm", "name": "Cost", "description": null, "type": "currency", "options": { "precision": 0, "symbol": "$" } },
        { "id": "fldR3vB6yU5cK0pNq", "name": "Out of Pocket", "description": null, "type": "formula", "options": { "formula": "IF({Scholarship Coverage} = BLANK(), {Cost}, {Cost} - {Scholarship Coverage})" } }
      ],
      "views": [ { "id": "viw4dG9sT1eX7rQm", "name": "Grid view", "type": "grid" } ]
    }
  ]
}
```

**GET /v0/{baseId}/{tableIdOrName}?filterByFormula=...** (list_records — RecordList; `offset` present only when more pages exist):
```json
{
  "records": [
    {
      "id": "recA8nH2fL5tQ7xWz",
      "createdTime": "2025-01-06T14:00:00.000Z",
      "fields": {
        "Item": "Fall tuition (12 credits)",
        "Category": "Tuition",
        "Cost": 4860,
        "Scholarship Coverage": 3000,
        "Out of Pocket": 1860,
        "Monthly Savings Target": 150,
        "Due Date": "2025-07-15",
        "Status": "Saving"
      }
    }
  ],
  "offset": "itrSJ1l4jlPyxEG6c/recB9mC3dR7sV2yQp"
}
```
(The `offset` cursor format is the real one documented in [Getting started with Airtable's Web API](https://support.airtable.com/articles/6292134965-getting-started-with-airtable-s-web-api); empty cells like `Funded: false` are omitted.)

**POST /v0/{baseId}/{tableIdOrName}** (create_records — journal entry; body then response):
Request body:
```json
{
  "records": [
    { "fields": { "Title": "2025-04-20 — Journal entry", "Entry Date": "2025-04-20", "Entry": "Spring cleaning in the shop; mower deck looks great after paint.", "Mood": "Good" } }
  ],
  "typecast": false
}
```
Response:
```json
{
  "records": [
    {
      "id": "recD2kL8mN5vR3tYx",
      "createdTime": "2025-04-20T09:30:00.000Z",
      "fields": {
        "Title": "2025-04-20 — Journal entry",
        "Entry Date": "2025-04-20",
        "Entry": "Spring cleaning in the shop; mower deck looks great after paint.",
        "Mood": "Good"
      }
    }
  ]
}
```

**PATCH /v0/{baseId}/{tableIdOrName}** (update_records — raise scholarship coverage on the laptop row):
```json
{
  "records": [
    { "id": "recA8nH2fL5tQ7xWz", "fields": { "Scholarship Coverage": 3500 } }
  ],
  "typecast": false
}
```
Response (updated record with recomputed `Out of Pocket` = 1360):
```json
{
  "records": [
    {
      "id": "recA8nH2fL5tQ7xWz",
      "createdTime": "2025-01-06T14:00:00.000Z",
      "fields": {
        "Item": "Fall tuition (12 credits)",
        "Cost": 4860,
        "Scholarship Coverage": 3500,
        "Out of Pocket": 1360,
        "Monthly Savings Target": 150,
        "Due Date": "2025-07-15",
        "Status": "Saving"
      }
    }
  ]
}
```

**GET /v0/{baseId}/{tableIdOrName}/{recordId}** (retrieve_record — Mower Flip project with computed rollups; rollups serialize as arrays in json cellFormat, and the profit formula uses `SUM()` over them):
```json
{
  "id": "recX4mB6tK8wN1qZa",
  "createdTime": "2025-03-10T11:00:00.000Z",
  "fields": {
    "Flip Name": "Vintage mower #1",
    "Purchase Price": 120,
    "Resale Price": 550,
    "Line Items": [ { "id": "recF3nJ9cR6sT2vUb", "name": "Deck belt" }, { "id": "recG7pH2dS4uV5wXc", "name": "Engine tune-up & carb rebuild" } ],
    "Total Parts": [231],
    "Total Labor": [240],
    "Projected Profit": -41,
    "Margin %": -7.5
  }
}
```

**DELETE /v0/{baseId}/{tableIdOrName}/{recordId}** (delete_record):
```json
{ "id": "recD2kL8mN5vR3tYx", "deleted": true }
```

**Error bodies (verbatim from [Airtable API: Common troubleshooting](https://support.airtable.com/articles/2111090641-airtable-api-common-troubleshooting)):**
```json
// 403 Forbidden
{ "error": { "type": "INVALID_PERMISSIONS_OR_MODEL_NOT_FOUND",
  "message": "Invalid permissions, or the requested model was not found. Check that both your user and your token have the required permissions, and that the model names and/or ids are correct." } }

// 404 Not Found
{ "error": "NOT_FOUND" }

// 422 Unprocessable Entity (also used for INVALID_MULTIPLE_CHOICE_OPTIONS, UNKNOWN_FIELD_NAME, FAILED_STATE_CHECK)
{ "error": { "type": "INVALID_REQUEST_UNKNOWN", "message": "Invalid request: parameter validation failed. Check your request data." } }

// 429 Too Many Requests
{ "error": { "type": "TOO_MANY_REQUESTS", "message": "Rate limit exceeded. The API allows 5 requests per second per base." } }

// 503 Service Unavailable
{ "error": { "type": "RETRIABLE_ERROR", "message": "Server encountered an error while processing your request, and it is safe to retry the request" } }
```