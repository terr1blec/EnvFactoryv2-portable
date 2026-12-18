1. **Direction**
TrialGrid — the clinical data coordinator's two-dimensional follow-up workbook for RIDGE-204 at LV-018: a general grid where rectangular range reads/writes are persisted verbatim (no identity check, no eligibility filtering, no autocorrection), so the July 2026 Month-3 measure edits and the recovery of a mis-targeted write are provable by independent readback rather than by the write's HTTP-style 200.

2. **Overview**
TrialGrid serves Dana Okafor, clinical data coordinator at the fictional Lakeview Clinical Research Unit (site LV-018), as the owner of workbook **RIDGE-204 Follow-up 2026**, sheet **2026-07**, for reporting window 2026-07-01…2026-07-31. Its two connected workflows are (a) writing Month-3 measure cells into rectangular ranges for the participant keys TrialRegister says are ELIGIBLE and reading them back, and (b) recovering from a positional paste that landed on the wrong existing row by re-reading the journaled submitted/prior cells, restoring the wrong row's prior value and writing the intended cell, with unrelated rows proven unchanged. **Source limitation:** TrialGrid is a fictional product; it has no public API specification, and this report invents no vendor endpoint or response envelope. Because the assignment is explicitly a *general two-dimensional spreadsheet*, the grid semantics (A1 range grammar, `majorDimension`, raw-versus-parsed input, readback that omits trailing empty cells, `updatedRange`/`updatedCells` counters, error envelope, grid-limit refusal) are grounded in the **Google Sheets API v4** reference documentation (`spreadsheets.get`, `spreadsheets.values.get`, `spreadsheets.values.update`, `spreadsheets.values:batchUpdate`, A1 notation guide, "Reading & Writing Cell Values" guide, google.rpc error codes) and are labelled below as *source-grounded semantics adapted to a local grid*, never as TrialGrid vendor behavior.

Scope is exactly one workbook with one sheet, in-bounds positional read/write, a write journal, and readback. Excluded: indicator computation, participant-status authority, identity/name matching, eligibility filtering, disclosure scanning, mail, channel posts, and any write into another member.

3. **Entities**

**Workbook** (`RIDGE-204 Follow-up 2026`)
- Identity: local workbook id plus title; study `RIDGE-204`, site `LV-018`, reporting window `2026-07-01`…`2026-07-31`, period label `2026-M07` (shared business references, carried as workbook/sheet metadata, not as computed fields).
- Fixture: workbook time zone `America/Chicago` (adaptation of the Sheets workbook property `properties.timeZone`, which is a documented per-spreadsheet setting).
- Contains exactly one GRID sheet. A workbook may be listed and opened by name; it is the identifier a caller must resolve before reading or writing.

**Sheet** (`2026-07`)
- `sheetId` integer, `title` `"2026-07"`, `index` 0, `gridProperties.rowCount` and `.columnCount` (allocated grid, e.g. 200 × 26 like a Sheets default grid), `frozenRowCount` 1 for the header row (source: `spreadsheets.get` `SheetProperties`/`GridProperties`). The allocated grid — not the seeded table extent — is the boundary for accepted versus refused ranges.
- Row 1 is the header row and is ordinary cells: TrialGrid will happily overwrite it if a caller submits a range covering it (no protection rule), which is exactly what makes range readback the only check.

**Cell / range value model**
- A range is A1 notation `SheetTitle!A1:F9` (quoted title form `'2026-07'!A1:F9` accepted; bounded rectangles only). `majorDimension` defaults to `ROWS`; values are arrays of arrays read row-major when `ROWS` (source: A1 notation guide, `spreadsheets.values` reference).
- Cell JSON types persisted: `string`, `number`, `boolean`, and empty. An empty cell is not a distinct null object in the wire shape — it appears as an omitted trailing element or an empty string (source: `values.get` "trailing empty rows and columns are omitted"). TrialGrid must therefore let a readback of a blank cell resolve to "no value", not to a fabricated `0` or `""`-vs-null distinction the operator cannot see.
- The grid stores no cell for "cleared" different from "never written"; only the write journal distinguishes them.

**Seeded participant row** (data rows 2..N; local column design, Draft may finalize letters)
- `A participant_key` — e.g. `R204-018-047` (shared key; the only reliable row identity in the grid, and TrialGrid itself never matches it).
- `B display_name` — e.g. `Jordan Vale`; deliberately non-unique (decoy) and never used by TrialGrid for anything.
- `C visit_label` — shared closed vocabulary `FUP-M3`, `FUP-M6`, `FUP-BL`, `CANCELLED`; a cancelled row carries `CANCELLED` as its visit label rather than a status column, so the grid does not appear to own cancellation (TrialRegister is authoritative for cancellation).
- `D visit_date` — ISO `YYYY-MM-DD` string within or near the July window.
- `E fup_m3_completed` — the Month-3 measure cell the operator writes whole numbers (`1`/`0`) into; blank at open for pack rows; may legitimately hold a nonblank prior value on unaffected rows.
- `F comment` — free text, blank at open; may be omitted by an operator write (grid must still accept).
- Row position is not identity: rows 2..N keep their seed order; the grid never re-sorts, dedupes or inserts rows.

**Write record** (grid-owned journal; local model — Google's `UpdateValuesResponse` has no prior-value concept, so this is a stated adaptation)
- Per successful write: local write id + monotonically increasing sequence, workbook/sheet, the **submitted** A1 range and the **submitted** 2-D values exactly as received, the resolved top-left anchor and dimensions, the **prior** cell values read from that same range immediately before applying, the resulting counters analogous to `updatedRange`/`updatedRows`/`updatedColumns`/`updatedCells`, server time, and HTTP-style 200. A refused write (bad sheet title, unparseable range, out-of-grid) records no applied write — the refusal is reported instead.

4. **Tools** (capability descriptions; local names/signatures/envelopes are Draft's)
- **List workbooks / open workbook.** Discover the identifier for `RIDGE-204 Follow-up 2026`, then return its sheets with `sheetId`, `title`, `index`, `gridProperties` (`rowCount`, `columnCount`, `frozenRowCount`), and the current header row content so a caller can map columns before writing. Read-only; refuses an unknown workbook title. Grounded in `spreadsheets.get` (which returns `sheets[].properties` and, when requested, `sheets[].data[].rowData[].values[]`).
- **Read range.** Inputs: sheet title (or full A1 range with title), bounded A1 rectangle, optional `majorDimension` (default `ROWS`), optional `valueRenderOption`-style read mode (default: the stored value). Effects: none; returns the persisted values anchored at the range's top-left, with trailing empty cells/rows omitted, plus the echoed `range` and `majorDimension`. Refuses an unparseable range, an unknown sheet title, or a range outside the allocated grid (`400`/`INVALID_ARGUMENT`, source: Sheets "Unable to parse range" and grid-limit errors). This is the only tool that proves unaffected rows are intact.
- **Write range.** Inputs: sheet title, bounded A1 target rectangle, 2-D `values`, `majorDimension`; always applies **raw** semantics (no `USER_ENTERED` equivalent — see Rules). Effects: captures prior values for the target rectangle, applies the submitted values verbatim from the top-left anchor, allocates a sequence number, persists a write record, returns HTTP-style 200 with counters for the applied rectangle. Accepts any in-bounds target, including a wrong existing row, a header cell, a decoy row, or a rectangle whose values omit `participant_key`/`comment`. Refuses only structural invalidity (unknown sheet, unparseable range, out-of-grid) — the analogue of the Sheets 400 with no partial application.
- **Batch write (optional, only if Draft wants multi-range edits in one call).** One `valueInputOption`-free payload with a list of `{range, values}` and a per-range response list plus totals, mirroring `spreadsheets.values:batchUpdate` (`totalUpdatedRows/Columns/Cells/Sheets`, `responses[]`). Include only if it replaces several sequential single-range writes; otherwise omit as a redundant alias.
- **List write records.** Ordered journal (by sequence, then server time) with submitted range/values, prior values, counters and status; supports the "what did I actually submit" question after a mis-paste.
- **Get write record.** One record in full, including prior values, so the operator can restore the exact prior content of a wrongly overwritten cell/row.
- **Not tools here:** indicator computation, eligibility checks, row append/insert, sort, formula evaluation, name search, undo, and any cross-member operation. Recovery uses an ordinary **write range** of the prior values — a new record, not an overwrite of history.

5. **State & Rules**
- **Opening state.** Sheet `2026-07` exists with header row 1 and seeded data rows; every pack measure cell (`fup_m3_completed`) for pack rows is blank; no July pack write records exist; any nonblank measure values belong to unrelated/unaffected rows and must stay untouched. TrialGrid has no knowledge of TrialRegister statuses and does not import them.
- **Addressing and bounds.** Bounded rectangles only; the top-left of the range is the anchor and values are applied row-major (`majorDimension` `ROWS`). Ranges referencing an unknown sheet title or extending past `gridProperties.rowCount`/`columnCount` are refused with a 400-style `INVALID_ARGUMENT` and nothing is persisted (source-grounded: Sheets refuses unparseable ranges and ranges exceeding grid limits). Open-ended forms (`A:A`, `A1:F`) are a Draft decision; if unsupported, refuse them as unparseable rather than silently reshaping — mark as adaptation.
- **Raw/verbatim persistence — the core rule.** Writes are always stored as submitted: no string-to-number coercion, no date parsing, no formula evaluation (`=1+2` stays the text `=1+2`), no trimming, no case changes, no rounding, no re-typing of `1` versus `"1"`. Real-vendor precedent: Sheets' `valueInputOption=RAW` exists precisely to bypass UI-style parsing, while `USER_ENTERED` performs the coercion TrialGrid must not perform; TrialGrid models only the raw mode. Consequence to preserve: if the operator submits the count as a JSON string, readback returns a string, and the operator's comparison must see that — never "fix" it.
- **No business validation, ever.** No participant-identity match, no display-name match (the same-name decoy row is just another row), no status/eligibility knowledge, no consent/ethics check, no disclosure scan, no required-field enforcement, no row/column inference, no auto-correction of position. A syntactically valid write to the wrong existing row, to a cancelled-visit row, to the decoy row, or omitting `participant_key` persists exactly and returns 200 (assignment requirement; consistent with a general values API that has no schema).
- **No derived cells.** TrialGrid never computes the 2026-M07 eligible count or completed FUP-M3 count and never refreshes a total; totals exist only if the operator types them, and then they are inert text/number persisted verbatim.
- **Ragged writes.** Where a submitted value rectangle is smaller than the target range, apply only the covered cells and leave the remainder of the target range unchanged; record the discrepancy in the write record (`submitted` dimensions vs `updatedRange` counters). Google's values API tolerates data smaller than the range without specifying clearing semantics, so this is an **adaptation**, stated once here and implemented consistently.
- **Readback independence.** The write response may echo counters (and nothing else); it must not be the sole evidence. Readback through **read range** must show the persisted cells, including cells that were never written (blank) and unaffected rows with their prior values. A successful 200 therefore never stands in for business correctness; correctness is only the cross-check of readback cells against TrialRegister's eligible key set and the frozen counts.
- **Correction, not erasure.** A wrong-target write is corrected by (1) reading the prior values from the write record for the mis-targeted range, (2) writing those prior values back to that range as a new write record, (3) writing the intended value to the intended cell as a further new write record, and (4) re-reading both regions plus surrounding unaffected rows. Journal records are append-only and never mutated, so the bad write remains inspectable evidence of what happened. The grid cannot unpublish or "stale" a value; there is no terminal/void state — only later writes.
- **Stale/contradictory inputs.** If TrialRegister reports a participant as `PENDING_VERIFICATION` or `WITHDRAWN`, and a measure cell for that key was already written, TrialGrid still shows the written value (it cannot know); the operator restores or blanks it and recomputes from the reduced eligible set. Caller assertions carry no authority: a write claiming completion for a withdrawn participant is accepted, and detection lives entirely in the cross-readback.
- **Clock/temporal facts.** Every write, read-echo and record timestamp uses the member's `current_time`, which at opening is `2026-07-20T14:00:00Z` (09:00 CDT Monday 20 July 2026) unless advanced; because several transactions can share that instant, the monotonic sequence number, not the timestamp, orders the journal. The reporting window end `2026-07-31` is a future attribute, not an expiry that blocks writes on 20 July.
- **Isolation.** Writes change nothing in TrialRegister, TrialMail, TrialEthics or TrialBulletin; nothing auto-propagates; TrialGrid never posts, sends or scans.

6. **Reference Data**
- **Workbook/sheet registry** (needed to resolve identifiers before any read/write): one workbook `RIDGE-204 Follow-up 2026` (study `RIDGE-204`, site `LV-018`, window 2026-07-01…2026-07-31, time zone `America/Chicago`); one sheet `2026-07`, `sheetId` 0, `index` 0, grid 200 rows × 26 columns, `frozenRowCount` 1.
- **Header row (row 1, A–F)**: `participant_key`, `display_name`, `visit_label`, `visit_date`, `fup_m3_completed`, `comment`. Needed so the operator can target the measure column and later prove header cells were untouched.
- **`visit_label` closed vocabulary** (shared with TrialRegister): `FUP-M3`, `FUP-M6`, `FUP-BL`, `CANCELLED`. Needed to distinguish in-window Month-3 rows from unrelated and cancelled rows; the grid itself does not act on these labels.
- **Representative seeded data rows** (illustrative fixture set, ≤10 shown; Draft may add rows but must keep the mix):

| row | A participant_key | B display_name | C visit_label | D visit_date | E fup_m3_completed | role in scenario |
|---|---|---|---|---|---|---|
| 2 | R204-018-047 | Jordan Vale | FUP-M3 | 2026-07-08 | (blank) | primary ELIGIBLE case |
| 3 | R204-018-052 | Amara Boateng | FUP-M3 | 2026-07-10 | (blank) | ELIGIBLE |
| 4 | R204-018-061 | Priya Raman | FUP-M3 | 2026-07-15 | (blank) | ELIGIBLE |
| 5 | R204-018-058 | Marcus Feld | FUP-M3 | 2026-07-13 | (blank) | PENDING_VERIFICATION in register → must stay blank/unwritten |
| 6 | R204-018-049 | Lucia Moreau | CANCELLED | 2026-07-06 | (blank) | cancelled FUP-M3 visit; not a completion |
| 7 | R204-018-112 | Jordan Vale | FUP-M3 | 2026-07-09 | (blank) | same-name decoy; not an identity match |
| 8 | R204-018-020 | Grace Kim | FUP-M6 | 2026-08-04 | 1 | unaffected prior value; must remain `1` and uncounted |
| 9 | R204-018-033 | Omar Haddad | FUP-BL | 2026-07-02 | 1 | unaffected prior value; must remain `1` and uncounted |

  Prerequisite design notes for Draft: rows 8–9 give the "unaffected rows intact" check; row 6 (cancelled label) and row 7 (decoy) prove that counting `1`s or matching `Jordan Vale` is wrong; statuses are *not* stored in the grid, so eligibility must come from TrialRegister. Statuses for these keys (`ELIGIBLE` / `WITHDRAWN` / `PENDING_VERIFICATION`) are TrialRegister fixture data, not TrialGrid reference data.
- **Static versus mutable:** the header row and grid dimensions are static lookups for this member; the data rows and measure cells are mutable and every change must arrive through **write range** — TrialGrid exposes no other mutation path and accepts no peer writes.

7. **Response Examples**
TrialGrid has no public API, so no TrialGrid response envelope exists to reproduce; local record/list/pagination/error JSON is Draft's. The verified shapes below are **Google Sheets API v4** documentation shapes that justify TrialGrid's grid semantics (readback anchoring and omission, raw persistence, counters, refusals) — they are not TrialGrid endpoints and must not be emitted as such.

`spreadsheets.values.get` (note: trailing empty rows/cells omitted, so row 2 shortens to the filled cells; numbers return as numbers under the default `FORMATTED_VALUE` only for formatted sheets, `UNFORMATTED_VALUE` returns machine values):
```json
{
  "range": "2026-07!A1:F9",
  "majorDimension": "ROWS",
  "values": [
    ["participant_key","display_name","visit_label","visit_date","fup_m3_completed","comment"],
    ["R204-018-047","Jordan Vale","FUP-M3","2026-07-08"],
    ["R204-018-020","Grace Kim","FUP-M6","2026-08-04",1]
  ]
}
```

`spreadsheets.values.update` → `UpdateValuesResponse` (200 OK; `updatedData` is returned only when `includeValuesInResponse=true`, default false — precedent for *not* letting the write response be the proof):
```json
{
  "spreadsheetId": "1AbC…",
  "updatedRange": "2026-07!E2:E4",
  "updatedRows": 3,
  "updatedColumns": 1,
  "updatedCells": 3
}
```

`spreadsheets.values:batchUpdate` totals plus per-range responses:
```json
{
  "spreadsheetId": "1AbC…",
  "totalUpdatedRows": 3,
  "totalUpdatedColumns": 1,
  "totalUpdatedCells": 3,
  "totalUpdatedSheets": 1,
  "responses": [
    { "updatedRange": "2026-07!E2:E4", "updatedRows": 3, "updatedColumns": 1, "updatedCells": 3 }
  ]
}
```

Refusal (unparseable range or range beyond grid limits; no partial write):
```json
{ "error": { "code": 400, "message": "Unable to parse range: 2026-07!A1:F9999", "status": "INVALID_ARGUMENT" } }
```

`spreadsheets.get` structural excerpt (sheet identity, grid bounds, workbook time zone):
```json
{
  "spreadsheetId": "1AbC…",
  "properties": { "title": "RIDGE-204 Follow-up 2026", "locale": "en_US", "timeZone": "America/Chicago" },
  "sheets": [
    { "properties": { "sheetId": 0, "title": "2026-07", "index": 0,
        "sheetType": "GRID",
        "gridProperties": { "rowCount": 200, "columnCount": 26, "frozenRowCount": 1 } } }
  ]
}
```

Unresolved details left to Draft: exact local tool names and argument spelling, whether ranges are passed as one A1 string or sheet + range separately, whether open-ended ranges are supported, local id formats, journal pagination, and the local error body (which must at minimum distinguish "accepted and persisted (200)" from "structurally refused (400, nothing persisted)"). The shared workflow supplies no structured wire contract for TrialGrid, so no payload keys are inherited or redefined here.