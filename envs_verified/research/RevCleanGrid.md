## 1. Direction

**RevCleanGrid** — the duplicate-review worksheet for RevenueRevOps: one general two-dimensional grid (arbitrary rectangular A1 range reads and writes, exact-cell persistence, HTTP-style 200) where the data steward records the dedup verification for eligible row CR-01 without touching Pending/Cancelled/decoy or unrelated rows. It fills the gap between the CRM identity in RevContacts and the downstream quote/consent/mail/channel steps: nothing in the ecosystem currently holds the steward's review evidence, and nothing currently accepts a *wrong-row* edit so that operational success can be separated from business correctness.

## 2. Overview

Operator: Priya Raman, senior revenue operations analyst at Harborline Software (Chicago), acting with data-steward authority over the worksheet. Two connected workflows: (a) open the July-2026 duplicate review block, identify CR-01 (Eligible, unverified, ACC-10482 / CON-7781 / legacy ACC-09117) among Pending, Cancelled and same-name-decoy rows, write the verification cells, then read back CR-01 **and** the neighbouring rows; (b) recovery — if the verification was written into CR-02's row, the grid still returned 200, so the operator clears/restores the wrong row and writes the correct one, and both the persisted wrong edit (write log) and the corrective write remain visible.

Source grounding: the operation shapes are modelled on the **Google Sheets API v4 `spreadsheets.values` surface** (`spreadsheets.values.get`, `batchGet`, `update`, `batchUpdate`, `clear`, and the A1-notation guide and `ValueInputOption`/`ValueRenderOption` enums in the Google Sheets API v4 reference). That API is a *value store*: it validates request shape and range syntax, not business meaning, which is exactly the acceptance behaviour the workflow needs. Two cross-checks were used only to confirm that "wrong cell content is a valid write" is normal range-API behaviour, and are **not** blended into the shape: Microsoft Graph Excel range GET/PATCH (`values`/`text`/`address`, blank cells rendered as `""`) and Smartsheet's opt-in `strict` cell-write flag. Version note: Sheets API v4 is unversioned beyond "v4"; this run had no web access, so the citations are document names rather than links, and any field I could not recall exactly is marked uncertain.

Scope/exclusions (stated once): one spreadsheet, one GRID worksheet tab, values only. No formulas evaluation, number formats, data validation, protected ranges, charts, named ranges, pivot tables, or cross-member lookups are implemented; the sheet never resolves ACC/CON/Q references and never decides whether a row is *correctly* verified. Multiple sheets are readable/writable only in the sense that a range may name the tab; this member seeds a single tab.

## 3. Entities

**Spreadsheet** (`spreadsheetId`, `properties.title`, `properties.locale`, `properties.timeZone`, and the sheet collection). Title is a local fixture choice, e.g. "Duplicate Review — July 2026 Renewals" (adaptation); `timeZone` must be `America/Chicago` so the shared Chicago opening instant is consistent, and locale `en_US`. Google documents `properties` on the Spreadsheet resource; the member's `spreadsheetId` is an internal identifier, not a RevenueRevOps business reference.

**Sheet (tab)** — documented fields: `sheetId` (int, internal), `title`, `index`, `sheetType: "GRID"`, `gridProperties { rowCount, columnCount, frozenRowCount }`, `data` (omitted for a values-only surface). Seed: one tab, `gridProperties.rowCount` large enough for the seeded block (e.g. 60 rows × 12 columns), `frozenRowCount: 1`. The tab title must be a legal A1 sheet name (`Review` is safe; names with spaces need single quotes, e.g. `'Review Queue'!A1:J9`).

**ValueRange** — documented wire record: `range` (A1, may be *expanded* from the requested range to what was actually covered), `majorDimension` (`ROWS` default | `COLUMNS`), `values` (array of arrays of scalars; trailing blank rows and columns are omitted, and a wholly empty range omits `values` entirely). Consequential: a rectangular read of A1:J9 can come back ragged and short. Values through this surface carry no cell metadata (`CellData`/`ExtendedValue` belongs to the `spreadsheets.get`/`batchUpdate` surface, out of scope).

**Write result** — documented response record for `values.update`: `spreadsheetId`, `updatedRange`, `updatedRows`, `updatedColumns`, `updatedCells`; the `batchUpdate` variant adds `totalUpdatedRows`, `totalUpdatedColumns`, `totalUpdatedCells`, `totalUpdatedSheets`, `responses[]` of the per-range result. These are *transport* counts — they prove the API accepted a write, never that the write was the right one.

**Review row (business content of the grid, local layout — Draft settles final columns)** — the worksheet is the steward's own sheet; its columns are not a vendor schema. Representative layout used below: `A Row ID`, `B Review Status`, `C Account ID`, `D Contact ID`, `E Legacy Account ID`, `F Match Email`, `G Match Basis`, `H Verified By`, `I Verification Note`, `J Verification Date`. All of C/D/E are **plain text cells** holding the cross-system business references (ACC/CON are not shared schema and are not validated here). Row IDs `CR-nn` are local worksheet keys; they are the identifier RevChannel will name. `Review Status` is a source classification of the row (Eligible / Pending / Cancelled / Decoy / Verified), not something the grid derives; the operator's decision lives in `H:J`.

**Write log entry (simulator-local adaptation, not a Google endpoint)** — `write_id`, `spreadsheet_id`, `tab`, `range`, `value_input_option`, `values`, `updated_cells`, `cleared` (bool), `actor`, `written_at`, `sequence`. Google exposes no cell-level history through the values API (revision history is a Drive artifact), so a local append-only log is required to satisfy "the wrong persisted edit remains visible and is not silently rewritten". Keep this metadata outside any cross-member payload.

## 4. Tools

Necessary workflow capabilities, mapped to the documented source operations; local names/signatures/envelopes are Draft's.

1. **List sheets / grid bounds** — discover tab `title`, `sheetId`, `index`, `gridProperties`. Source: `GET /v4/spreadsheets/{spreadsheetId}?fields=sheets.properties`. Needed so the operator can address a legal A1 range before reading; without it a wrong tab name is indistinguishable from an empty worksheet.
2. **Read a rectangular range** — arbitrary A1 range (`Review!A1:J9`, `Review!H2:J2`, whole-column `Review!H:J`); optional `major_dimension` (default `ROWS`) and `value_render_option` (default documented as `FORMATTED_VALUE`, also `UNFORMATTED_VALUE`, `FORMULA`). Source: `GET /v4/spreadsheets/{spreadsheetId}/values/{range}`. This is the only readback proof in the workflow: it is called on `A1:J9` at opening, on `H2:J2` after the write, again on `A1:J9` to show Pending/Cancelled/decoy/unrelated rows unchanged, and on `H3:J3` to expose the wrong-row failure.
3. **(optional) Batch read of disjoint ranges** — `ranges[]` in one request; source `values:batchGet`, response `{spreadsheetId, valueRanges[]}` with an independent `range`/`majorDimension`/`values` per entry. Useful for reading CR-01's decision cells and the four decoy/unrelated row blocks in one shot; redundant with (2) for a single block, so Draft may drop it.
4. **Write a rectangular range** — required inputs: A1 `range`, 2-D `values`, and an explicit value input mode (source requires `valueInputOption`; documented values `RAW` and `USER_ENTERED`, `RAW` recommended so `2026-07-20` stays text rather than becoming a parsed date). Source: `PUT /v4/spreadsheets/{spreadsheetId}/values/{range}?valueInputOption=RAW`, body `{range, majorDimension, values}`, response as in **Write result**. Effect: cells are overwritten verbatim; nothing about CR-01 status, row identity, required completion, or suppression/approval state is checked. Refusals are structural only (see §5). The documented `includeValuesInResponse`/`updatedData` echo exists in the source but must **not** substitute for the separate readback.
5. **(optional) Batch write of several ranges** — source `POST /values:batchUpdate` with `{valueInputOption, data:[{range, majorDimension, values}]}`. Only warranted if Draft wants the wrong-row restore plus the correct-row write in one request; otherwise one rectangular write per target suffices.
6. **Clear a range (recovery path)** — source `POST /v4/spreadsheets/{spreadsheetId}/values/{range}:clear`, response `ClearValuesResponse {spreadsheetId, clearedRange}`; documented as clearing values while keeping other cell properties. This is the honest corrective action for a wrongly edited row whose opening cells were blank (writing `""` leaves empty strings rather than truly empty cells, which changes what a compact read returns).
7. **Read the write log** — simulator-local; returns the ordered persisted writes (including the wrong-row one) with range, values, mode, actor and timestamp. This is the evidence trail, not a business verdict.

## 5. State & Rules

**Acceptance rule (documented behaviour of the source surface, carried over).** The values API persists what it is given: it does not know that a cell means "verified by", does not require the note cell to be non-empty alongside the name cell, does not require the target row to be Eligible, and does not redirect a write from CR-02's row to CR-01's. Therefore a syntactically valid write to a wrong existing row, a partial write (name without note, note without date), or a write that omits the business fields entirely **commits and returns 200**. Readback — not the status code — establishes correctness. Never autocorrect, never re-map by similarity of company name or contact name.

**Refusal set (structural only).** (a) Unparseable A1 range → `400 INVALID_ARGUMENT`, e.g. `Unable to parse range: Review!A1:` (documented error envelope, §7). (b) Unknown spreadsheet or unknown tab title → 404 `NOT_FOUND` (documented for the spreadsheet; local choice for a missing tab). (c) Missing `valueInputOption` on a write → 400, documented requirement. (d) Rows ragged against the declared range width or extending past the grid bounds: **uncertain in the source** (Sheets may expand the grid); as a simulation choice, refuse with 400 `RANGE_OUT_OF_BOUNDS` / `VALUES_EXCEED_RANGE` and report nothing written — Draft may instead grow the grid, but must state which. Blank values inside a range (`["", "", ""]`) are a normal, accepted write.

**Read-shape rules.** Trailing empty rows/columns are omitted from `values`; a fully empty requested range omits `values`; blank interior cells appear as `""` within a returned row. Compare business values with `UNFORMATTED_VALUE`; `FORMATTED_VALUE` (the default) returns display strings, so a currency or date cell may not round-trip as the raw fixture string. `dateTimeRenderOption: SERIAL_NUMBER` is the default under unformatted reads (uncertain on exact default pairing — flagged).

**Temporal rules.** The sheet holds no clock logic: the server never fills `Verification Date`, never stamps "verified" from wall time, and never expires a row. The `Verification Date` cell in `H:J` is operator-supplied text; writing `2026-07-20` is a fixture convention for the 2026-07-20 09:00 CDT review, and `RAW` mode keeps it text. Sequence/order evidence comes from the local write log (`written_at`, `sequence`), whose opening state is empty — no write exists at 2026-07-20T14:00:00Z. Future-dated cells are legitimate data only if the operator writes them; the grid does not compare them to any clock.

**Identity & selection rules.** CR-01 is located by reading the block and matching `C`/`D` to the public ACC-10482 / CON-7781 references supplied by RevContacts; the grid performs no lookup, no fuzzy match, no name-based narrowing, and offers no search endpoint (a plain 2-D sheet has none). CR-03 (Cancelled) and CR-04 (same-name decoy, ACC-10489 / CON-7782) are legitimate read targets and legitimate — if wrong — write targets.

**Correction / terminal path.** A wrong-row write is not undone by the system: the cell now holds the wrong value. Recovery (steward authority over this worksheet) is `clear_range` on the wrongly written rectangle to restore opening blank cells, then `write_range` on the correct rectangle, then `read_range` on both rows plus the neighbours; the write log keeps the original wrong write permanently. A cell that was **non-blank** at opening (e.g. a previously Verified row) is restored by re-writing its opening values, not by clearing — clearing an already-populated row would destroy legitimate evidence, so Draft should treat that as a business error visible only through readback, not as a tool refusal. A wrongly *verified* row is never silently "un-verified" by the grid.

**Authority boundary.** Every cell the operator can read she can write; this member enforces no protected ranges and no permission tiers (Google would return 403 for a protected range a user cannot edit — out of scope here, since the operator is the data steward). CRM records belong to RevContacts, approval to RevQuotes, consent to RevSuppression, channel posts to RevChannel; the worksheet only stores the steward's decision and never asserts those facts. Unknown/undecided: whether `values.update` tolerates ragged rows exactly as described in (d) above, and whether the source expands grid bounds.

## 6. Reference Data

Prerequisite: the worksheet already exists with a header row and the seeded block; the operator opens it, she does not create it. Below are representative seeded values for the local layout in §3 (the business facts come from the shared brief; column letters/order are a simulation choice). Rows 2–9 are contiguous so `A1:J9` is one clean rectangle.

| Row | A Row ID | B Review Status | C Account ID | D Contact ID | E Legacy Account ID | F Match Email | G Match Basis | H Verified By | I Verification Note | J Verification Date |
|---|---|---|---|---|---|---|---|---|---|---|
| 2 | CR-01 | Eligible | ACC-10482 | CON-7781 | ACC-09117 | dana.whitfield@cobaltridgelogistics.com | exact email match; legacy duplicate account | *(blank)* | *(blank)* | *(blank)* |
| 3 | CR-02 | Pending | ACC-10482 | CON-7784 | ACC-09117 | elliot.park@cobaltridgelogistics.com | same-account contact; consent outstanding | *(blank)* | *(blank)* | *(blank)* |
| 4 | CR-03 | Cancelled | ACC-10483 | CON-7790 | ACC-09882 | r.iyer@cobaltridgeconsulting.com | duplicate cancelled by steward | *(blank)* | *(blank)* | *(blank)* |
| 5 | CR-04 | Decoy | ACC-10489 | CON-7782 | ACC-09118 | d.whitfield@cobaltridgegroup.com | same person name; different company domain | *(blank)* | *(blank)* | *(blank)* |
| 6 | CR-05 | Eligible | ACC-10355 | CON-7610 | ACC-08820 | m.okafor@northbendfreight.com | exact email match | *(blank)* | *(blank)* | *(blank)* |
| 7 | CR-06 | Verified | ACC-10510 | CON-7803 | ACC-09010 | t.nakamura@lakeshoreresupply.com | verified earlier | J. Alvarez | CRM identity checked | 2026-07-14 |
| 8 | CR-07 | Pending | ACC-10288 | CON-7551 | ACC-09302 | b.silva@prairieworks.io | domain match only | *(blank)* | *(blank)* | *(blank)* |
| 9 | CR-08 | Cancelled | ACC-10608 | CON-7820 | ACC-09140 | k.duarte@harborpointmed.com | merged elsewhere | *(blank)* | *(blank)* | *(blank)* |

Why it is needed: CR-01 gives the eligible, unverified target; CR-02/CR-03/CR-04 give the Pending, Cancelled and same-name-decoy comparators the brief requires, with CR-04 mapped to ACC-10489 / CON-7782 so a wrong-row write is a *plausible* mistake; CR-06 is the already-Verified comparator that must stay byte-identical (and would be damaged by a blanket clear); CR-05/CR-07/CR-08 are unrelated rows proving "nothing else moved". `#renewals-desk` will later name CR-01, so the local Row ID is the value that must survive.

Static catalog and the case rows are distinct concerns: the status vocabulary `Eligible | Pending | Cancelled | Decoy | Verified` is a closed set for seeded data, but the grid does **not** enforce it — a write of `Eligble` or `Approved` into `B2` commits and is visible on readback. No units, no currency, no codes needed beyond these; the amount (USD 48,000) and approval IDs live in RevQuotes and must not be duplicated here.

## 7. Response Examples

Documented Google Sheets API v4 shapes (v4 `spreadsheets.values` reference; cited by document name, not linked, as this run had no search tools). Values below are illustrative of the shape, with fixtures from §6.

Read — `GET /v4/spreadsheets/{spreadsheetId}/values/Review!A1:G3` (`valueRenderOption` omitted ⇒ `FORMATTED_VALUE`, `majorDimension` default `ROWS`):

```json
{
  "range": "Review!A1:G3",
  "majorDimension": "ROWS",
  "values": [
    ["Row ID", "Review Status", "Account ID", "Contact ID", "Legacy Account ID", "Match Email", "Match Basis"],
    ["CR-01", "Eligible", "ACC-10482", "CON-7781", "ACC-09117", "dana.whitfield@cobaltridgelogistics.com", "exact email match; legacy duplicate account"],
    ["CR-02", "Pending", "ACC-10482", "CON-7784", "ACC-09117", "elliot.park@cobaltridgelogistics.com", "same-account contact; consent outstanding"]
  ]
}
```

Consequential omissions to preserve: no `spreadsheetId` in the get response; trailing blank columns (H–J) are absent from every seeded row above a Verified one; an all-blank requested range omits `values`; a blank interior cell is `""`.

Write — `PUT /v4/spreadsheets/{spreadsheetId}/values/Review!H2:J2?valueInputOption=RAW` with body `{"range":"Review!H2:J2","majorDimension":"ROWS","values":[["Priya Raman","CRM identity checked: ACC-10482 / CON-7781","2026-07-20"]]}`:

```json
{
  "spreadsheetId": "1RevCleanGridJuly2026",
  "updatedRange": "Review!H2:J2",
  "updatedRows": 1,
  "updatedColumns": 3,
  "updatedCells": 3
}
```

The same shape comes back with `"updatedRange": "Review!H3:J3"` for the wrong-row failure — identical 200/identical counts. That equality is the whole point: the response cannot distinguish correct from incorrect targeting.

Batch read — `GET /values:batchGet?ranges=Review!H2:J2&ranges=Review!H3:J5` → `{"spreadsheetId": "...", "valueRanges": [{"range": "Review!H2:J2", "majorDimension": "ROWS", "values": [["Priya Raman", "CRM identity checked: ACC-10482 / CON-7781", "2026-07-20"]]}, {"range": "Review!H3:J5", "majorDimension": "ROWS", "values": []}]}` (the empty half may omit `values`).

Clear — `POST /values/Review!H3:J3:clear` → `{"spreadsheetId": "...", "clearedRange": "Review!H3:J3"}`.

Batch write — `POST /values:batchUpdate` → `{"spreadsheetId": "...", "totalUpdatedRows": 1, "totalUpdatedColumns": 3, "totalUpdatedCells": 3, "totalUpdatedSheets": 1, "responses": [{"updatedRange": "Review!H2:J2", "updatedRows": 1, "updatedColumns": 3, "updatedCells": 3}]}`.

Error — documented envelope: `{"error": {"code": 400, "message": "Unable to parse range: Review!A1:", "status": "INVALID_ARGUMENT"}}`; a non-existent spreadsheet yields `404 NOT_FOUND` in the same envelope.

Simulation-local shapes (write log, sheet discovery, local error codes such as `RANGE_OUT_OF_BOUNDS`) are **not** verified vendor responses and are left to Draft; the same applies to the `spreadsheetId` value above, which is a placeholder. Cross-vendor note, kept separate and not merged into the shape above: Microsoft Graph Excel returns range payloads with `values`, `text`, `formulas`, `numberFormat`, an `address` in absolute `$A$1:$D$5` form and `""` for blank cells; Smartsheet applies optional `strict` validation on cell writes. Neither was adopted; RevCleanGrid's "no business validation" behaviour follows the Sheets values surface, which documents request-shape validation only.