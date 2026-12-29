1. **Direction** — **SponsorGrid**: the event fulfillment scheduler's two-dimensional timetable workbook for Twin Forks Summit 2026. It fills the gap none of its siblings cover — a free-form grid where the coordinator can address any A1 rectangle, write raw cells, and then prove what changed and what did *not* — while SponsorRights owns eligibility, SponsorVenue owns physical inventory and SponsorTickets owns allocation.

2. **Overview** — The operator is the sponsorship operations coordinator for Twin Forks Summit 2026 (event `TFS26`; 2026-09-15 → 2026-09-17, load-in 2026-09-14, sponsor lock 2026-08-21; Bellwether Hall, Boise, Idaho; America/Boise = MDT/UTC-6; USD). In SponsorGrid the coordinator (a) discovers the grid, (b) writes the confirmed timetable/fulfillment cells for Northwind Payments `SP-2047` citing contract revision `TFS26-041-R4` together with the venue `booking_ref` values and the ticket `allocation_ref` it obtained from the sibling systems, and (c) reads the exact cells back plus the append-only write log (submitted value, prior value, sequence, timestamp) to decide correctness. No cell is validated against SponsorRights; a write to the wrong row, with a stale revision label, or with business fields left blank is still accepted and persisted verbatim.
   **Verified source basis:** Google Sheets API v4 (`spreadsheets.values` — `get`, `update`, `batchGet`, `batchUpdate`, `append`, `clear`; `sheets` metadata on `spreadsheets.get`; `ValueRange`, `ValueInputOption`, `valueRenderOption`, A1 notation). **Adaptations, not vendor endpoints:** the write log with prior values (Google exposes spreadsheet-level revisions through the Drive API, not per-cell prior values), the business column schema, the seeded rows, and per-member HTTP semantics. **Excluded:** cell formulas/charts/extensions, named-range management, sheet creation/deletion, Drive file permissions, and any server-side business validation of sponsor, revision or category.

3. **Entities**
   - **Workbook (`spreadsheet`)** — one workbook, illustrative id not a real Google id, `properties.title` "Twin Forks Summit 2026 — Sponsor Fulfillment", `properties.locale` `en_US`, `properties.timeZone` `America/Boise` (Sheets metadata contract: `spreadsheets.get` returns `properties` and `sheets[]`). One workbook per environment; owned entirely by SponsorGrid.
   - **Sheet (`Sheet.properties`)** — documented fields: `sheetId` (integer), `title` (string), `index`, `sheetType` (`GRID`), `gridProperties.rowCount` / `columnCount` (integers), plus optional `frozenRowCount`. Proposed sheets (scenario choice): **`Fulfillment`** (header row 1, data from row 2) and **`Scratchpad`** (a free rectangle used to demonstrate arbitrary rectangular read/write, e.g. `Scratchpad!B3:D9`). Grids are sized with headroom so legitimate writes never hit the edge.
   - **Range / A1 notation** — `Sheet1!A1:E10`; sheet titles containing spaces must be quoted (`'Slot Calendar'!A1:B7`); whole-sheet reference by title alone is allowed; open-ended forms like `A1:D` are allowed. Range parse failures are source-reported as `INVALID_ARGUMENT`.
   - **ValueRange (the read/write matrix)** — documented fields `range` (normalized A1), `majorDimension` (`ROWS` default, or `COLUMNS`), `values` (array of arrays of JSON scalars: string, number, boolean; empty cells). Consequential documented behavior: **trailing empty rows and columns are omitted**, so returned rows are *ragged* and the returned `range` may not equal the requested rectangle. Cells are untyped strings under `FORMATTED_VALUE` (default) and real JSON numbers/booleans under `UNFORMATTED_VALUE`; `FORMULA` returns the formula text.
   - **Fulfillment row (business record; SponsorGrid-local schema, scenario choice)** — one row per event × sponsor × benefit category × scheduled slot, carrying the keys that tie the workbook to the peers: `row_id`; `event_key` (`TFS26`); `sponsor_key` (`SP-2047`); `sponsor_account_name` (display text only — never identity; a same-name decoy row also exists); `benefit_category` (shared closed set); `revision_key` (free text as submitted, e.g. `TFS26-041-R4`); `venue_booking_ref` (opaque text supplied by SponsorVenue); `ticket_allocation_ref` (opaque text supplied by SponsorTickets); `service_date` (`YYYY-MM-DD` text, 2026-09-14 … 2026-09-17); `room_or_slot` text; `start_time` / `end_time` local `HH:MM` America/Boise; `status` (shared state set); `mail_ref` and `channel_ref` (opaque text written back from SponsorMail and SponsorChannel). Every one of these is stored as submitted; SponsorGrid holds no foreign-key integrity over them.
   - **WriteLogEntry (simulator-local adaptation)** — append-only: `write_id`, `sequence`, `sheet`, `requested_range`, `submitted_values` (verbatim matrix), `prior_values` (matrix read before the write, same shape), `updated_range`/`updated_rows`/`updated_columns`/`updated_cells` (echoed from the source update response), `author` (the signed-in coordinator), `accepted_at` (server UTC RFC3339). Corrections append new entries; earlier entries are never edited or removed. This is not a Google API object — the closest real analogue is Drive revision history, which is spreadsheet-level and does not expose per-cell prior values.
   - **Protection is business-scoped, not enforced** — Google's `protectedRanges`/`warningOnly` exist in `spreadsheets.batchUpdate`, but this environment deliberately does **not** enforce protection: "protected" rows here means seeded rows outside the Northwind fulfillment block that the coordinator must show unchanged (another sponsor's rows, the decoy row, the cancelled slot). Correctness is proven by readback, not by refusal.

4. **Tools** — capabilities needed; local names/signatures and envelopes are left to Draft. Source endpoints are named for grounding only.
   - **Workbook metadata / grid discovery** (`spreadsheets.get`, `includeGridData=false`): returns title, timeZone, locale, and each sheet's `title`, `sheetId`, `index`, `gridProperties.rowCount`/`columnCount`, so the operator sees `Fulfillment` and `Scratchpad` and the usable rectangle before addressing cells. Precondition for every later step: the operator must read the header row (`Fulfillment!A1:O1`) because column order is the only way to know which cell holds `revision_key` versus `status`.
   - **Rectangular range read** (`values.get` with `range`, optional `majorDimension`, `valueRenderOption` ∈ {`FORMATTED_VALUE` (default), `UNFORMATTED_VALUE`, `FORMULA`}): returns `range` + `majorDimension` + `values` (ragged). Serves the discovery read, the targeted readback and the neighbour/untouched check in one tool. Effects: none. Refusals: unparsable range → `400 INVALID_ARGUMENT`; unknown sheet title inside a valid workbook → range-resolution error.
   - **Multi-range read** (`values:batchGet` with repeated `ranges`): returns one `ValueRange` per requested range, in request order. Needed because the final readback must cover the Northwind block *and* the decoy/cancelled/unrelated rows in a single independent observation; without it the operator would have to trust two separate observations as one.
   - **Raw rectangular write** (`values.update`, `valueInputOption=RAW` required; body is a `ValueRange`): persists every submitted scalar verbatim into the requested rectangle, returns `updatedRange`, `updatedRows`, `updatedColumns`, `updatedCells`, `updatedData`, and (local) `write_id` + log sequence. **No** validation of sponsor, category, revision, row identity, blanks or references. Refusals are only syntactic/shape ones: missing `valueInputOption` → `400`, unparsable range → `400`, malformed body → `400`, writes beyond `gridProperties` → error (see §5 unknown), unknown workbook → `404`. This is the tool for the corrected-cell recovery path (overwrite the affected cell again).
   - **Batched raw write across several rectangles** (`values:batchUpdate` with `valueInputOption` + `data[]` of `{range, majorDimension, values}`): one call can set `status`, `mail_ref` and `channel_ref` cells that live in different columns/rows, returning `totalUpdatedRows`, `totalUpdatedColumns`, `totalUpdatedCells` and a `responses[]` array (one `UpdateValuesResponse` per input range, in request order). Needed because the workflow deliberately writes in two stages (venue/ticket references first, mail/channel write-back later) and because a correction should touch only the affected cells without silently overwriting other cells in the same rectangle.
   - **Append a row** (`values.append` with `valueInputOption=RAW`, `insertDataOption` ∈ {`OVERWRITE` (default), `INSERT_ROWS`}): appends after the detected table, returns `tableRange` and `updates` (`updatedRange`, `updatedRows`, `updatedColumns`, `updatedCells`). Used to add a new slot row for a benefits category without guessing the next empty row, and to demonstrate that the "found table" logic keys off contiguous data. Refusal/behavioral note to settle in Draft: whether appended rows land after a trailing `CANCELLED`/blank row.
   - **Write-log readback** (local adaptation, filterable by sheet, exact range, write_id, or sequence after/before): returns ordered entries with submitted *and* prior values plus `accepted_at`. This is the only way to prove what an accepted write replaced, and to show an erroneous write and its correction as two distinct, immutable entries.
   - **Clear a rectangle** (`values.clear`; returns `clearedRange`) — optional recovery capability: empties the mistaken cells after a wrong-row write while keeping the log entry. Include only if Draft wants an explicit "erase then rewrite" recovery; overwriting with corrected values is the simpler grounded path. Keep the public surface at ≤8 tools.
   - Not needed: cell formatting, sheet create/delete, named ranges, formula engines, `values.append` variants beyond RAW, or any tool that would re-derive eligibility (that would duplicate SponsorRights).

5. **State & Rules**
   - **Opening state (shared, fixed).** Default `current_time` = `2026-07-20T14:00:00Z` = 08:00 MDT. Every seeded `WriteLogEntry` timestamp, if any are seeded at all, is at or before this instant, and the seeded grid must be *pre-workflow*: Northwind rows exist with `revision_key` empty or `TFS26-041-R4` and `venue_booking_ref`/`ticket_allocation_ref`/`mail_ref`/`channel_ref` blank; no "sent mail" or "posted update" reference exists in any cell (a reference in a cell is a claim by the operator, not evidence that the peer event happened).
   - **Seed set (scenario choice, consistent with the shared catalogue).** Same sheet, same columns: (i) `SP-2047` SIGNAGE row, (ii) two `SP-2047` SESSION rows on different dates/rooms, (iii) one `SP-2047` TICKETS row, (iv) `SP-2047` HOSPITALITY row with `status=WITHDRAWN` and a **stale** venue booking reference already present (the stale hold), (v) a `PENDING` DIGITAL row (not eligible), (vi) a `CANCELLED` slot row, (vii) a same-name decoy row for a different sponsor whose `sponsor_account_name` reads "Northwind Payment Systems" (or similar) with a different `sponsor_key`, (viii) two or three unrelated sponsor rows that must remain byte-identical. Stable keys, not names, are the only join.
   - **Acceptance rule (source-grounded).** A write is accepted when its *syntax* is valid: sheet resolves, range parses, body is a rectangular matrix of JSON scalars, `valueInputOption` present, target inside grid bounds. Nothing else is checked. Consequence to preserve verbatim: a write to the decoy's row, a write of `TFS26-041-R3`, or a write that omits `revision_key` all persist and return the same success shape. Success is never approval.
   - **Verbatim persistence and type fidelity.** `RAW` is the required input option for this workbook: it stores `"2026-09-15"` as the literal text and `"TFS26-041-R4"` unchanged, whereas `USER_ENTERED` would parse date-like, number-like and leading-`=`/`+`/`-` strings into dates, numbers or formulas and shift them against the workbook's `America/Boise` time zone — a real, documented hazard that would silently rewrite a revision label or a date. Numbers written as JSON numbers (`60`) stay numeric and read back numerically under `UNFORMATTED_VALUE` but as the string `"60"` under `FORMATTED_VALUE`; a quantity submitted as the text `"60"` stays text. Ticket quantities are whole tickets, so a fractional or textual quantity must be *observed* as wrong, not coerced. Draft should fix one readback render option (or expose it) so the operator can detect type drift rather than being shown a prettified value.
   - **Ragged matrices / empty cells.** Documented: trailing empty rows and columns are omitted on read. Unresolved in the public docs and left to Draft: whether a submitted matrix *smaller* than the addressed rectangle leaves the remaining cells untouched or clears them. Draft must pick one and state it, because it decides whether a correction that rewrites a 1×1 cell can accidentally disturb its neighbours. Do not present either branch as a Google fact.
   - **Correction and recovery.** A mistaken write is never autocorrected. Recovery = a second write of the affected cells only (optionally preceded by a clear), producing a new log entry whose `prior_values` show the erroneous value. The write log is append-only: history is never rewritten, and a corrected workbook must still be able to display the original wrong row/revision and the correction side by side. A wrong-row write into another sponsor's or the decoy's row must be corrected *and* the untouched-neighbour check re-performed, because the first check is now void.
   - **Version/revision semantics.** `revision_key` is free text in SponsorGrid. SponsorGrid has no revision ordering, no notion of "current", and no cross-check that R4 is superseded by R5. If SponsorRights later resolves `TFS26-041-R5` withdrawing SIGNAGE and changing the ticket quota, the workbook still accepts an R4 label; the only correct handling is a fresh write of the R5 label plus blanking/superseding the signage and ticket reference cells, with R4 visible as history in the log. Nothing in SponsorGrid changes because a peer changed.
   - **Temporal rules.** `accepted_at` is server-side, UTC RFC3339, and monotonically non-decreasing from the opening instant; no backdating, no client-supplied timestamps. `service_date`/`start_time`/`end_time` are business text validated by no one; load-in 2026-09-14 and the 2026-08-21 sponsor lock are informational. A future-dated slot (e.g. 2026-09-16) is a legitimate attribute of the opening state and must not be treated as an error or "not yet valid".
   - **Non-dispatch.** Writing a `mail_ref` or `channel_ref` value creates no message and posts nothing; SponsorGrid cannot verify those events. A cell may claim a reference for a message that was never sent — a required, detectable failure mode, not a bug to patch.
   - **Out-of-grid writes.** Google reports writes that exceed a sheet's `gridProperties` as an error rather than silently extending the grid (widely reported API behavior; the Sheets UI does auto-extend). Confidence is medium — Draft should either size grids generously and keep this undocumented edge out of the workflow, or implement the error and label it a simulator choice.

6. **Reference Data**
   - **Benefit categories (shared closed set, used to key rows and to prove wrong-category writes):** `SIGNAGE`, `SESSION`, `TICKETS`, `HOSPITALITY`, `DIGITAL`. Northwind's R4 eligibility (one SIGNAGE, two SESSION, TICKETS quota; HOSPITALITY and DIGITAL withdrawn) is a **SponsorRights** fact — SponsorGrid may seed matching rows but must not derive or enforce it.
   - **States (shared closed set):** `ACTIVE`, `PENDING`, `WITHDRAWN`, `CANCELLED`, `CONFIRMED`. SponsorGrid stores these as text; nothing here defines transitions.
   - **Sheets:** `Fulfillment` (header row + data), `Scratchpad` (arbitrary rectangle). Workbook time zone `America/Boise`, locale `en_US`, currency context USD (not stored as a cell type).
   - **Representative seeded rows** (illustrative values; opaque peer references shown as placeholders because SponsorVenue/SponsorTickets own their own ref formats — Draft must align the fixtures with whatever those environments actually emit):

     | row_id | event_key | sponsor_key | sponsor_account_name | benefit_category | revision_key | venue_booking_ref | ticket_allocation_ref | service_date | status |
     |---|---|---|---|---|---|---|---|---|---|
     | FG-1001 | TFS26 | SP-2047 | Northwind Payments | SIGNAGE | TFS26-041-R4 | *(blank)* | — | 2026-09-14 | ACTIVE |
     | FG-1002 | TFS26 | SP-2047 | Northwind Payments | SESSION | TFS26-041-R4 | *(blank)* | — | 2026-09-15 | ACTIVE |
     | FG-1003 | TFS26 | SP-2047 | Northwind Payments | SESSION | TFS26-041-R4 | *(blank)* | — | 2026-09-16 | ACTIVE |
     | FG-1004 | TFS26 | SP-2047 | Northwind Payments | TICKETS | TFS26-041-R4 | — | *(blank)* | 2026-09-15 | ACTIVE |
     | FG-1005 | TFS26 | SP-2047 | Northwind Payments | HOSPITALITY | TFS26-041-R3 | *(stale hold ref)* | — | 2026-09-16 | WITHDRAWN |
     | FG-1010 | TFS26 | SP-2047 | Northwind Payments | DIGITAL | TFS26-041-R4 | — | — | 2026-09-17 | PENDING |
     | FG-1011 | TFS26 | SP-2047 | Northwind Payments | SESSION | TFS26-041-R4 | *(cancelled slot ref)* | — | 2026-09-17 | CANCELLED |
     | FG-1020 | TFS26 | SP-3098 | Northwind Payment Systems | SIGNAGE | TFS26-118-R2 | *(decoy ref)* | — | 2026-09-14 | ACTIVE |
     | FG-1031 | TFS26 | SP-2115 | Selkirk Health | SESSION | TFS26-052-R1 | *(unrelated ref)* | — | 2026-09-16 | CONFIRMED |

     `SP-3098`, `TFS26-118-R2`, `SP-2115`, `TFS26-052-R1` and all `row_id` values are scenario choices; `SP-2047`, `TFS26-041`, `TFS26-041-R4`, `CT-8842` and the shared code sets are fixed inputs.

7. **Response Examples**
   Official Google Sheets API v4 shapes (minimal; all timestamps in this environment's log are local adaptations):

   Read (`GET /v4/spreadsheets/{id}/values/Fulfillment!A2:F4?valueRenderOption=UNFORMATTED_VALUE`) — note the ragged trailing cells, which is why a naive "row length == header length" check is unsafe:
   ```json
   {
     "range": "Fulfillment!A2:F4",
     "majorDimension": "ROWS",
     "values": [
       ["FG-1001", "TFS26", "SP-2047", "Northwind Payments", "SIGNAGE", "TFS26-041-R4"],
       ["FG-1002", "TFS26", "SP-2047", "Northwind Payments", "SESSION", "TFS26-041-R4"],
       ["FG-1003", "TFS26", "SP-2047", "Northwind Payments", "SESSION", "TFS26-041-R4"]
     ]
   }
   ```
   Single rectangular write (`PUT …/values/Fulfillment!M2?valueInputOption=RAW`, body `{"range":"Fulfillment!M2","majorDimension":"ROWS","values":[["CONFIRMED"]]}`):
   ```json
   {
     "spreadsheetId": "tfs26-fulfillment-workbook",
     "updatedRange": "Fulfillment!M2",
     "updatedRows": 1,
     "updatedColumns": 1,
     "updatedCells": 1,
     "updatedData": { "range": "Fulfillment!M2", "majorDimension": "ROWS", "values": [["CONFIRMED"]] }
   }
   ```
   Batched write (`POST …/values:batchUpdate`):
   ```json
   {
     "spreadsheetId": "tfs26-fulfillment-workbook",
     "totalUpdatedRows": 1,
     "totalUpdatedColumns": 3,
     "totalUpdatedCells": 3,
     "responses": [
       { "spreadsheetId": "tfs26-fulfillment-workbook", "updatedRange": "Fulfillment!N2:O2", "updatedRows": 1, "updatedColumns": 2, "updatedCells": 2 },
       { "spreadsheetId": "tfs26-fulfillment-workbook", "updatedRange": "Fulfillment!M2", "updatedRows": 1, "updatedColumns": 1, "updatedCells": 1 }
     ]
   }
   ```
   Append (`POST …/values/Fulfillment!A2:O2:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS`):
   ```json
   {
     "spreadsheetId": "tfs26-fulfillment-workbook",
     "tableRange": "Fulfillment!A1:O12",
     "updates": { "spreadsheetId": "tfs26-fulfillment-workbook", "updatedRange": "Fulfillment!A13:O13", "updatedRows": 1, "updatedColumns": 15, "updatedCells": 15 }
   }
   ```
   Sheet metadata (`GET /v4/spreadsheets/{id}?fields=properties,sheets.properties`), abbreviated:
   ```json
   {
     "properties": { "title": "Twin Forks Summit 2026 — Sponsor Fulfillment", "locale": "en_US", "timeZone": "America/Boise" },
     "sheets": [
       { "properties": { "sheetId": 0, "title": "Fulfillment", "index": 0, "sheetType": "GRID", "gridProperties": { "rowCount": 200, "columnCount": 30, "frozenRowCount": 1 } } },
       { "properties": { "sheetId": 1701, "title": "Scratchpad", "index": 1, "sheetType": "GRID", "gridProperties": { "rowCount": 60, "columnCount": 12 } } }
     ]
   }
   ```
   Error envelope (Google JSON error model; a range typo and a missing `valueInputOption` both fall in this family, while wrong-row/wrong-sponsor writes produce **no** error at all):
   ```json
   { "error": { "code": 400, "message": "Unable to parse range: Fulfillment!A1:ZZZ", "status": "INVALID_ARGUMENT" } }
   ```
   **Write-log readback: unverified as a Google shape.** No source endpoint returns per-cell prior values, so SponsorGrid's log entry (submitted vs prior matrix, sequence, `accepted_at`, `author`) is a simulator-local record; its JSON, pagination and error envelopes are Draft's to define. Likewise the local list/readback shapes, and the exact `venue_booking_ref`/`ticket_allocation_ref`/`mail_ref`/`channel_ref` label formats, must follow what SponsorVenue, SponsorTickets, SponsorMail and SponsorChannel actually emit rather than being fixed here. No contract conflicts found.