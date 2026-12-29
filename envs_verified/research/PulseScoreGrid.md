## 1. Direction

**PulseScoreGrid** — the QA reporting analyst's Excel-like workbook layer for the SupportPulse weekly review: a general two-dimensional grid (July 2026 CSAT & QA Review, sheet `Week 28`) that holds raw QA/survey cells plus a blank summary block, accepts any syntactically valid rectangular write verbatim with HTTP 200, keeps header/prior-week regions locked, and exposes independent readback of changed, untouched and protected cells. It exists because PulseTickets can say which `KO-…` cases are eligible but cannot hold or publish the scores and the one shared set of figures.

## 2. Overview

Operator: Dana Whitfield, support operations analyst at Kestrel Outfitters (Denver, America/Denver, USD). At the shared opening instant `2026-07-20T14:00:00Z` the workbook already contains the Week 28 score rows and an empty summary block; nothing is computed, validated or published by the grid itself. Dana reads `Week 28` rectangles by ticket ID, computes eligible/surveyed/QA counts and the two one-decimal half-up averages herself, writes them with one rectangular write, reads the cells back, and re-reads the same cells against the figures she later puts in PulseMail and PulseChannel. Scope: one workbook, range read/write, locked regions, verbatim persistence, write audit. Excluded: no formula engine, no aggregation/compute helper, no server-side eligibility logic, no sheets add/delete/sort/append/clear surface, no comment or chart objects, and no cross-workbook or external-data features.

Source grounding: the range algebra, value envelope, write response and error envelope follow the **Google Sheets API v4** (`spreadsheets.get`, `spreadsheets.values.get`, `spreadsheets.values.update`, `spreadsheets.values.batchGet`, `ProtectedRange`; A1 notation guide, "Value input/render options" guide, and the API reference error format `google.rpc.Status`). Supporting cross-check only: the **Microsoft Graph Excel API** (`GET/PATCH /workbook/worksheets/{id}/range(address=…)`, `range` resource with `address`/`values`/`rowCount`/`columnCount`, 200 on PATCH) confirms that a sessionless REST grid with address-based rectangular read/write is a real product contract. Neither vendor's business workflow is reproduced: the weekly review, the immutable-verbatim policy, locked-region refusals and the per-cell edit log below are **simulator adaptations**, marked as such. No web access on this run; documentation is cited by name, not link.

## 3. Entities

**Workbook** — `July 2026 CSAT & QA Review`; one spreadsheet, spreadsheet ID (local), title, timezone `America/Denver`, locale `en_US` (currency USD irrelevant to this member). Documented Sheets properties worth keeping: sheet list with `index`, `title`, `gridProperties {rowCount, columnCount, frozenRowCount, frozenColumnCount}` and `protectedRanges[]` ([Sheets API `Spreadsheet` resource](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets)).

**Sheet** — a named grid. Required opening sheets: `Week 28` (active data + summary block, unlocked except the header and summary label regions), and at least one earlier-week sheet (`Week 27`, optionally `Week 26`) that is fully locked and already carries a completed summary, so "earlier weeks unchanged" is observable. Optional `Read me` / `Definitions` sheet reproducing the shared scales, rounding rule and eligibility rule as text (useful reference data; content owned by Draft).

**ProtectedRange** — `{sheet, rectangle (0-based inclusive start / exclusive end row & column, per Sheets `GridRange`), description, warningOnly: false}`. Google semantics: a protected range with `warningOnly=false` restricts editing to users with edit access to that range, and a caller without it gets a permission error, not a silent success ([Sheets API `ProtectedRange`](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets#protectedrange)).

**Cell / ValueRange** — the wire unit of both read and write: `{range (A1), majorDimension: ROWS|COLUMNS, values: 2-D array}`. Documented: `majorDimension` defaults to `ROWS`; empty result sets return the range with `values` omitted rather than an error; trailing empty rows/columns are not returned ([Sheets `ValueRange`](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values#ValueRange)). Interior blank cells: treat as an empty entry in position; the exact empty-vs-omitted representation for interior cells is **not settled by a verifiable statement here — leave to Draft**, but it must be stable and must let a blank CSAT cell be distinguished from `0`.

**ScoreRow** (rows of the `Week 28` block; each row is one case as it looked when QA exported it). Columns (illustrative A1 layout; Draft finalises addresses):

| col | field | type / rule |
|---|---|---|
| A | `case_ref` | string, `KO-#####` — the **only** join key to PulseTickets identity |
| B | `queue_code` | string; `RTL-SUPPORT` in scope, other codes appear on decoy rows |
| C | `agent_name` | display name only — **no** `agent_id`, so joining on name is wrong by construction (PulseTickets: names deliberately repeat across queues) |
| D | `closed_at` | ISO-8601 UTC timestamp string as exported, e.g. `2026-07-09T16:42:00Z` |
| E | `status_snapshot` | one of `closed`, `pending`, `cancelled`, `reopened` — a **non-authoritative export snapshot** that may be stale relative to PulseTickets |
| F | `qa_score` | 0–100; `0` is a genuine score; blank means not scored |
| G | `csat` | 1–5; blank means **no survey response** (never `0`) |

**SummaryBlock** — label cells (locked) plus value cells (unlocked, blank at opening) for exactly five figures: eligible closed cases, cases with a survey answer, cases with a QA score, CSAT 1–5 average, QA 0–100 average. One rectangular write must be able to cover all five value cells.

**WriteRecord** (simulator-local, drill-down of the audit) — `{revision, sheet, a1_range, submitted_values (as sent), prior_values (for the same rectangle), written_at (UTC + America/Denver), row/column/cell counts}`. Google exposes no cell-level revision endpoint in the Sheets API (file-level history is a Drive Revisions concern), so per-write before/after logging is an **adaptation**, grounded in the product's own cell-edit/revision-history concept.

Relationships: Workbook 1→n Sheet 1→n ProtectedRange; Sheet 1→n ScoreRow (keyed by `case_ref`, unique within the block) and 0..1 SummaryBlock; every write appends a WriteRecord and bumps `revision`.

## 4. Tools

Capabilities needed, with the source operation each mirrors. Names/arguments are Draft's.

1. **Workbook metadata read** (source `spreadsheets.get`, fields `sheets.properties`, `sheets.protectedRanges`). Inputs: none, or the workbook id if Draft keeps one. Output: sheet titles/indices, `gridProperties` bounds, frozen counts, and protected rectangles **rendered as A1** (Sheets returns 0-based `GridRange` indices; the A1 translation is a local convenience). Effect: lets the operator find `Week 28` and know before writing which cells cannot be written. Optional local extra, mark as adaptation: each sheet's used (non-empty) extent so the block can be located without guessing.
2. **Rectangular range read** (source `spreadsheets.values.get`). Inputs: sheet title + A1 rectangle (or one full A1 string; note a title with a space must be quoted, `'Week 28'!A5:G20`, per the [A1 notation guide](https://developers.google.com/sheets/api/guides/concepts)), optional `majorDimension` (default `ROWS`), optional render option accepted but collapsed to one canonical representation. Output: `ValueRange` with the resolved `range`. Rules: reads always succeed on protected cells (that is how "protected cells unchanged" is checked); an all-blank rectangle is a 200 with no `values`; unparseable range or unknown sheet is a 400.
3. **Rectangular range write** (source `spreadsheets.values.update`, `valueInputOption=RAW`; Google makes `valueInputOption` a required parameter and RAW means "the values will not be parsed and will be stored as entered" — [Value input options](https://developers.google.com/sheets/api/guides/values)). Inputs: A1 rectangle, 2-D `values` array of scalars. Effects: the exact submitted values are persisted in the rectangle; revision increments; a WriteRecord is appended; response is an `UpdateValuesResponse`-shaped object (`updatedRange`, `updatedRows`, `updatedColumns`, `updatedCells`, `updatedData`). **HTTP 200 for every syntactically valid write to an unlocked rectangle inside the grid — including a rectangle that lands on score rows, an all-blank payload, a value that is the wrong number, or text where a number belongs.** Refusals: 400 `INVALID_ARGUMENT` for an unparseable range, an unknown sheet, a rectangle outside `gridProperties` bounds (documented message family: "Unable to parse range: …", "Range (…) exceeds grid limits. Max rows: N, max columns: M"), or a non-rectangular/ragged payload; a permission-style refusal (Google uses 403 `PERMISSION_DENIED` for a protected-range edit by an unauthorized caller — treat the exact status as Draft's choice, but it must refuse, not silently succeed) when the rectangle **touches any locked cell**, with the whole write rejected atomically.
4. **Write audit read** (simulator-local, see WriteRecord). Inputs: sheet + A1 rectangle filter, optional limit/ordering. Output: writes newest-first with submitted and prior values and timestamps. Necessary capability, not a getter: after an accidental write to the wrong unlocked row the analyst must recover the exact prior value from here, and must be able to name which write is the authoritative one for a cell. No delete/rollback operation should exist — recovery is an ordinary corrective write.
5. *(Optional)* **Multi-range read** (source `spreadsheets.values.batchGet`, `ranges[]` → `valueRanges[]`) so the ticket-ID/agent/QA/CSAT region and the summary block can be read in one verification pass. Google also offers `values.batchUpdate` and `values.append`; both are **out of scope** — the workflow deliberately wants exactly one rectangular summary write and no append semantics.

Explicitly **absent by design**: any tool that computes counts/averages, fills formulas, filters "eligible" rows, guesses the summary block, refuses a write for looking wrong, or "fixes" a value. Any of those would be the autocorrection the workflow exists to catch.

## 5. State & Rules

**Verbatim persistence (adaptation of Sheets `RAW`).** The stored cell value and the value returned on readback must equal what the caller submitted, in value and in JSON type (a submitted string `"88.0"` stays `"88.0"`; `88` stays a number; `""`/omitted stays blank). No trimming, no locale/date coercion, no numeric normalisation, no formula evaluation (`"=AVERAGE(F5:F9)"` is stored as text and never computed), no rounding, no range/format changes. Business correctness is the operator's job, not the grid's.

**Zero vs blank.** `0` in `qa_score` is a real score and must survive any averaging the operator does elsewhere; blank in `csat` is "no survey response" and must never read back as `0`. A write of `0` and a write of blank are distinct persisted states.

**Write acceptance.** A write is accepted (200, persisted) iff the A1 rectangle parses, names an existing sheet, lies within the grid bounds, is a rectangular scalar array, and contains no locked cell. Nothing about the *meaning* of the values is inspected — not the row's `status_snapshot`, not whether the rectangle is the summary block, not whether the numbers match the rows, not whether the ticket ID exists in PulseTickets. Consequences that must therefore be possible: summary figures written into a score row (200, raw score silently changed); a partial payload that skips a figure (200); a write into a blank stray region (200). The operator detects all three by reading back.

**Locked regions.** Reads succeed; writes that intersect any locked cell are refused atomically (no partial write). Opening lock set: the `Week 28` header/label region (column headers, summary labels, and any title rows) and every earlier-week sheet. Everything a legitimate correction needs stays unlocked: the raw `qa_score`/`csat` cells (the quality lead may later correct a disputed QA score) and the summary value cells.

**Latest write wins per cell; history is retained.** Reads return current state; the audit keeps every prior value. Correction path = a new write with the correct values (the earlier write is superseded, never deleted), so an authoritative-vs-superseded distinction is always provable. Multiple writes to the same rectangle in one session are allowed and each is separately auditable.

**Eligibility is not the grid's to decide.** The block deliberately mixes eligible closed rows with `pending`, `cancelled`, reopened-but-listed-as-`closed` rows, an out-of-window closed row (e.g. closed `2026-07-03`), a same-name agent row in another queue, and at least one mistyped/unknown `case_ref`. `status_snapshot` in column E is a stale export and **cannot override PulseTickets**; queue identity must be confirmed against PulseTickets, not against the agent name. The grid must never filter, hide, re-sort or auto-remove a row, and a reopened case keeps its original score row.

**Temporal rules.** Every write and its audit entry is stamped with the shared instant base (`default current_time = 2026-07-20T14:00:00Z`) plus the Denver rendering (08:00 MDT). Existing fixture timestamps (closures in `2026-07-06T00:00:00`–`2026-07-12T23:59:59` America/Denver) are past data. The grid applies no window filter of its own — the window lives in the analyst's read of PulseTickets, and later writes simply carry later timestamps.

**Rounding.** No rounding happens in the grid; the one-decimal half-up averages arrive already rounded and are stored verbatim, so a returned `4.3` proves what was published.

**Propagation gap is a feature.** When the quality lead corrects a disputed `qa_score` cell, the summary block is untouched and now disagrees with the rows; the grid's job is to keep both truthfully visible. Whether a corrected channel post supersedes an earlier one belongs to PulseChannel's manager, not here.

**Unsent/absent state.** At `2026-07-20T14:00:00Z` the summary value cells are blank and no summary write exists in the audit; the mail copy and channel post referenced by the workflow are not this member's state.

Feasibility / illustrative fixture (scenario choice, **must be reconciled with the already-built PulseTickets seed set** — the IDs below are plausible neighbours of the fixed anchor `KO-51842`, not authoritative): eligible closed = `KO-51842` Marisol Vega QA 88 CSAT 5 · `KO-51843` Marisol Vega QA 74 CSAT 4 · `KO-51844` Diego Ramos QA 0 CSAT 3 · `KO-51845` Priya Nair QA 92 CSAT blank · `KO-51847` Tomas Beck QA 81 CSAT 2 → eligible 5, surveyed 4, QA scored 5, CSAT `3.5`, QA `67.0`. Non-eligible rows in the same block: `KO-51846` pending, `KO-51848` cancelled, `KO-51849` same name `Marisol Vega` on another queue code, `KO-51841` closed `2026-07-03` (before window), `KO-51852` grid says `closed` but PulseTickets shows a reopen after closure (its QA/CSAT stay on the row), plus one mistyped ref. A genuine zero and a blank survey both occur inside the eligible set, as required. If PulseTickets' actual fixture count differs, Draft keeps the shape (≥1 zero, exactly 1 blank survey among eligible, all decoy categories present) and lets the real figures fall out.

## 6. Reference Data

Needed so the operator can locate the summary block, read the scales, and prove untouched regions.

**Sheets (workbook `July 2026 CSAT & QA Review`)** — `Week 28` (active; header locked; score rows 5..20ish unlocked; summary labels locked, value cells unlocked) · `Week 27` (fully locked, completed summary) · optional `Week 26`, `Definitions`.

**Summary labels (exact strings, locked)** — `Eligible closed cases` · `Cases with survey answer` · `Cases with QA score` · `CSAT average (1-5)` · `QA average (0-100)`. Values: `5` · `4` · `5` · `3.5` · `67.0` in the illustration above (all blank at opening).

**Scales / rules text for the `Definitions` sheet** — QA `0-100` integer, `0` is a real score, blank = not scored; CSAT `1-5`, blank = no survey response; rounding one decimal half-up; eligibility = closed at read time, closure within `2026-07-06`–`2026-07-12` America/Denver, no reopen event after closure; queue `RTL-SUPPORT`.

**Queue codes seen in the block** — `RTL-SUPPORT` (in scope), plus at least one other code (e.g. `WEB-SUPPORT`) for the same-name decoy. The authoritative queue list lives in PulseTickets `list_queues`; do not invent a closed catalogue here.

**Agents seen in the block** — `Marisol Vega` (appears on both an in-scope row and a decoy row), `Diego Ramos`, `Priya Nair`, `Tomas Beck`. Name is display data only; PulseTickets `agent_id` is the real identity and is **not** in the sheet.

**Prior-week example (locked, immutable target)** — `Week 27` summary cells carrying e.g. eligible `6`, surveyed `5`, QA `6`, CSAT `4.2`, QA `70.5`: proves a completed block's shape and gives a second place where "unchanged" can be verified.

**Value input options** — `RAW` (the only mode this member supports; `USER_ENTERED` exists in the source API but is out of scope because it would parse/coerce, exactly what must not happen).

## 7. Response Examples

Verified Sheets v4 shapes, kept for field semantics only; Draft owns the simulator's actual envelope.

Read (`spreadsheets.values.get`, `range='Week 28'!A5:G9`, default `FORMATTED_VALUE`, `ROWS`):

```json
{
  "range": "'Week 28'!A5:G9",
  "majorDimension": "ROWS",
  "values": [
    ["KO-51842", "RTL-SUPPORT", "Marisol Vega", "2026-07-09T16:42:00Z", "closed", "88", "5"],
    ["KO-51844", "RTL-SUPPORT", "Diego Ramos", "2026-07-07T20:11:00Z", "closed", "0", "3"],
    ["KO-51845", "RTL-SUPPORT", "Priya Nair", "2026-07-10T15:30:00Z", "closed", "92", ""]
  ]
}
```

Notes: `FORMATTED_VALUE` is the documented default and returns strings (which is why a verbatim readback is representable); trailing empty rows/columns are omitted, so a shorter `values` array is not an error. With `valueRenderOption=UNFORMATTED_VALUE` the same cells come back as numbers — the simulator must not expose two conflicting truths, so pick one canonical representation (Draft).

Write (`spreadsheets.values.update`, `valueInputOption=RAW`) — 200 with the applied rectangle echoed:

```json
{
  "spreadsheetId": "<local workbook id>",
  "updatedRange": "'Week 28'!C22:C26",
  "updatedRows": 5,
  "updatedColumns": 1,
  "updatedCells": 5,
  "updatedData": {
    "range": "'Week 28'!C22:C26",
    "majorDimension": "ROWS",
    "values": [["5"], ["4"], ["5"], ["3.5"], ["67.0"]]
  }
}
```

Identical shape applies to a *wrong* 200 write (summary figures landing on score cells, or a body with a missing figure): the response reports exactly what was written, never what "should" have been written.

Error (documented `google.rpc.Status` envelope; `INVALID_ARGUMENT` for bad ranges and grid-limit violations, `PERMISSION_DENIED` for a protected-range edit by an unauthorized caller):

```json
{ "error": { "code": 400, "status": "INVALID_ARGUMENT",
  "message": "Unable to parse range: 'Week 28'!A5:Q9999" } }
```

Workbook metadata (`spreadsheets.get`), abbreviated to the fields this member needs:

```json
{ "spreadsheetId": "<local id>", "properties": { "title": "July 2026 CSAT & QA Review", "locale": "en_US", "timeZone": "America/Denver" },
  "sheets": [
    { "properties": { "sheetId": 1001, "title": "Week 28", "index": 0,
        "gridProperties": { "rowCount": 200, "columnCount": 10, "frozenRowCount": 3 } },
      "protectedRanges": [
        { "protectedRangeId": 1, "description": "header row + summary labels",
          "range": { "sheetId": 1001, "startRowIndex": 0, "endRowIndex": 3, "startColumnIndex": 0, "endColumnIndex": 10 } } ] },
    { "properties": { "sheetId": 1002, "title": "Week 27", "index": 1,
        "gridProperties": { "rowCount": 60, "columnCount": 10, "frozenRowCount": 3 } },
      "protectedRanges": [ { "protectedRangeId": 2, "description": "locked prior week",
          "range": { "sheetId": 1002, "startRowIndex": 0, "endRowIndex": 60, "startColumnIndex": 0, "endColumnIndex": 10 } } ] } ] }
```

Unverified/left to Draft: the exact refusal status and message for a locked-cell write, the interior-blank-cell representation, whether an over-large payload expands the range (documented for `values.update` as writing from the top-left, with the range growing) or is rejected — the simulator should choose deterministically and say so; the per-cell audit envelope (no Sheets API equivalent — Drive Revisions is file-level); and the final `case_ref` set, which must match the already-built PulseTickets fixtures rather than this report's illustrative IDs.