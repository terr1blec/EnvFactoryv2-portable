## 1. Direction

**AlumniGrid** — the annual giving reconciliation coordinator's workbook *FY27 Opening Batch Reconciliation*, sheet `OB-2026-07`: a single general-purpose two-dimensional grid that accepts arbitrary rectangular range reads and raw rectangular writes, persists every syntactically valid write verbatim (including writes aimed at the wrong row), and keeps an append-only per-write record of submitted and prior values so reconciliation decisions and batch totals can be proven rather than assumed.

## 2. Overview

The operator is the annual giving reconciliation coordinator, who reads a rectangle of sheet `OB-2026-07`, ties each row to a gift in AlumniGifts by stable gift ID (never by donor name), writes a verified decision plus USD amount into reconciliation columns, writes the batch's eligible gift count and eligible USD total into two designated total cells, and then re-reads the changed range, neighbouring protected cells, the untouched `Constituent Notes` sheet and the write log to prove what landed. Grounding: **Google Sheets API v4** (`spreadsheets.get`, `spreadsheets.values.get` / `:batchGet` / `update` / `:batchUpdate`, `ValueRange`, `UpdateValuesResponse`, `BatchUpdateValuesResponse`, A1 notation, `valueInputOption=RAW|USER_ENTERED`, `valueRenderOption`), which documents exactly two properties this member needs: (a) rectangular read/write addressed by sheet title + A1 range with no row-identity validation, and (b) `RAW` input that stores the submitted value "as-is" instead of parsing it like a UI entry. Not used: Google's own UI revision history is documented but there is no public cell-level API returning *prior* values, so the per-write log with submitted **and** prior values is a **simulator adaptation**, not a Sheets v4 response. No Microsoft Graph Excel shapes are blended in. Scope: one workbook, its sheets, cells, and the write log — no formulas, formatting, charts, sorting, sharing, named ranges, or cross-workbook links; no computation of eligibility or totals by the grid itself.

## 3. Entities

- **Workbook (spreadsheet)** — *FY27 Opening Batch Reconciliation*, one workbook per batch. Holds an ordered list of sheets. The two sheets that matter are `OB-2026-07` (working mirror) and `Constituent Notes` (protected, unrelated content that must be byte-identical at the end). At least one further unrelated sheet exists so "every other sheet" is a real, checkable object. Workbook ID, sheet IDs and the extra sheet titles are **local fixture choices**; the two named titles come from the shared brief.
- **Sheet** — a rectangular grid identified by title and bounded by `rowCount`/`columnCount` (Sheets `SheetProperties.gridProperties`; cf. §7). Title `OB-2026-07` contains a hyphen, so ranges are written in quoted form, e.g. `'OB-2026-07'!A2:M19` (Sheets A1 notation requires single quotes around titles containing spaces or special characters; quoting is always safe).
- **Cell / cell rectangle** — positional only, `(row, column)` within one sheet. A value is a JSON scalar: string, number, boolean, or empty. The grid holds **no semantics**: nothing in it knows that a cell is a gift ID, a decision, or a total.
- **Mirrored batch block (seeded rows)** — one worksheet row per AlumniGifts `BatchRow` in the same positional order, carrying at minimum stable **Gift ID**, **Donor ID**, donor display name, class year, and a read-only-by-convention contact block (email address, `ANONYMOUS` / `DO_NOT_CONTACT` flags). Two rows can carry the *same* Gift ID (the duplicated import `GF-2026-0710-0066`), so a row is identified by position **and** gift ID — the grid cannot disambiguate them, AlumniGifts owns which row is the original. This block is reference only; the authoritative recipient address and flags live in AlumniGifts.
- **Reconciliation columns (per row)** — the coordinator's own writes: reconciled **Gift ID**, **amount in USD**, a decision value, and a contactability value. Exact column letters and widths are left to Draft; the opening sheet has these columns empty ("seeded rows and no verified decisions").
- **Batch total cells** — two designated cells (eligible gift count; eligible USD total). They exist at opening but are **unverified placeholders**; the grid stores whatever is written and never recomputes them.
- **Write record (simulator-local audit entry)** — one per accepted write: target range, submitted matrix, prior matrix captured for the same rectangle at write time, updated row/column/cell counts, server timestamp, sequence number. Append-only. This is not a Sheets v4 resource; documented analogue = Sheets/Drive edit history, which is not readable as prior cell values via API.

## 4. Tools

Source endpoints below are Google Sheets API v4; local names, argument names, defaults and envelopes are Draft's. Proposed capability set (4–5 tools, no aliases):

1. **Workbook/sheet metadata** — from `GET /v4/spreadsheets/{spreadsheetId}?fields=sheets.properties`. Returns each sheet's `sheetId`, `title`, `index`, `gridProperties.rowCount`/`columnCount`. Needed to locate `OB-2026-07`, to learn the grid limits that bound a write, and to enumerate the sheets the operator must prove untouched.
2. **Read one or more rectangular ranges** (single tool taking a list of A1 ranges; covers `values.get` and `values:batchGet`) — `GET /v4/spreadsheets/{id}/values/{range}` / `:batchGet?ranges=…`, with `majorDimension=ROWS` and `valueRenderOption`. Must echo the returned `range` per block so the operator can verify the rectangle actually read. Consequential documented behaviour to preserve: **trailing empty rows and columns are omitted** from returned `values`, so the matrix may be ragged and shorter than requested; with `UNFORMATTED_VALUE` numbers come back as JSON numbers and **date-formatted cells come back as serial numbers** (2026-07-01 → 46204, 2026-07-15 → 46218, 2026-07-09 → 46212 under the standard 1899-12-30 epoch), whereas `FORMATTED_VALUE` would return display strings such as `"$500.00"` and cannot be compared to an AlumniGifts amount. A read of a range outside the grid or unparseable as A1 is refused (§5).
3. **Write one or more rectangular ranges raw** (`values.update` / `values:batchUpdate` with `valueInputOption=RAW`, `includeValuesInResponse=true`, `responseValueRenderOption=UNFORMATTED_VALUE`) — `PUT /v4/spreadsheets/{id}/values/{range}?valueInputOption=RAW` or `POST /v4/spreadsheets/{id}/values:batchUpdate`. Effect: the submitted matrix replaces the target rectangle cell-for-cell; nothing is parsed, coerced, trimmed, interpreted as a formula or validated against business meaning; the response reports `updatedRange`, `updatedRows`, `updatedColumns`, `updatedCells` and (when requested) `updatedData` with the stored values. This is the operation the failure scenario depends on: Sheets writes are **positional**, so a decision written onto a cancelled donor's row succeeds with HTTP 200 and no warning.
4. **Read the write log** (simulator-local) — returns the ordered records for this workbook/range filter, each with submitted and prior values, counts and timestamp. Required because the Sheets contract offers no prior-value read; without it "operational success cannot stand in for business correctness" is unverifiable.
5. *(Optional, only if Draft wants a second independent check surface)* **Read sheet metadata/grid limits** is already covered by (1); do not add a separate getter.

Deliberately excluded: append (`values.append`), clear (`values:clear`), find/replace, batch structural `spreadsheets:batchUpdate` (insert/delete rows, formatting), named ranges, formula evaluation, conditional formats, sharing/permissions, and any tool that decides eligibility, dedupes or totals on the operator's behalf.

## 5. State & Rules

**Write semantics (documented source behaviour).**
- Writes are positional and rectangular; the submitted `values` is an array of rows of scalars. Validity is **syntactic only**: parseable A1 range with an optional quoted sheet title, a range wholly inside `gridProperties` bounds, and a nested-array body. Sheets v4 refuses out-of-bounds/unparseable ranges with HTTP 400 (`"Unable to parse range: …"`, and for overshoot a message paraphrasing `Range … exceeds grid limits. Max rows: …, max columns: …`) — those refusals are the only ones AlumniGrid may impose.
- `valueInputOption=RAW` is the source-grounded basis for "persist the exact edit and never autocorrect": Sheets documents RAW as storing the value as-is rather than parsing it as if typed by a user (`USER_ENTERED` is the parsing mode and would turn `500` / `7/9/2026` / `=SUM(...)` into numbers, dates or formulas). RAW must be used here; the grid must not evaluate formulas, must not retype numbers, and must not repair a decision string it does not recognise.
- **A write to the wrong existing row, to a contact cell, to `Constituent Notes`, or to any other sheet is accepted verbatim and returns success.** Source support: the values API has no notion of row identity or protected ranges; protection is a UI/spreadsheet-setting concept, not a `values` refusal. Therefore "preserve all unrelated alumni cells and contact details" is a **workflow discipline verified by readback**, not an enforcement the grid performs. Do not weaken this into a validator.
- Write is all-or-nothing per range block **as far as the log is concerned** (one record per submitted block); whether the underlying API applies a multi-range `batchUpdate` atomically is **not asserted by the docs** — mark unknown and let Draft choose, but do not let a partial apply drop the log record.
- Ragged input rows (differing row lengths in one matrix): Sheets docs do not clearly state the contract — **unresolved**; Draft may choose left-aligned writing that leaves cells beyond a short row's length unchanged, and must document it. An empty string in a submitted value is a written value, not a deletion.
- Corrections: the only correction path is a new write over the same rectangle. Prior state remains visible through the earlier log record; no delete, undo, revert or history-rewrite tool exists.

**Read semantics.** Returned values are the stored values; trailing empty rows/columns are omitted, so an operator comparing a 18-row read against an 18-row batch must not treat a short matrix as missing rows. Numbers and booleans must be comparable to AlumniGifts amounts (USD, two decimals) and codes via `UNFORMATTED_VALUE`; if a mirrored posted-date cell is date-formatted, the operator sees a serial number, not `2026-07-09` — that mapping is the operator's, and the seeded date representation is an **unresolved fixture detail** for Draft to fix and disclose.

**Business rules the grid stores but does not evaluate** (all sourced from the shared brief; none enforced here):
- Decision vocabulary for the decision column (local catalogue, since no vendor defines it): `ELIGIBLE`, `PENDING`, `CANCELLED`, `DUPLICATE`. Contactability value: `CONTACTABLE`, `SUPPRESSED`. Shared upstream code sets the operator may mirror verbatim: gift status `POSTED` / `PENDING` / `CANCELLED`; designation `ANNUAL` / `SCHOLARSHIP` / `LIBRARY` / `ATHLETICS`; donor flags `ANONYMOUS` / `DO_NOT_CONTACT`.
- A row is a **duplicate import** only when it repeats a Gift ID already present in the batch; a donor with two *distinct* posted Gift IDs is legitimate repeated giving and stays eligible. Because `GF-2026-0710-0066` appears on two worksheet rows with identical Gift ID, the operator needs row position plus AlumniGifts' import order to know which row is the original; the grid cannot decide and must not.
- **Eligible total** counts deduplicated, posted (not pending, not cancelled, not duplicate) gifts in USD only; contact flags never affect the total, only who is written to. The worksheet total cells are operator arithmetic; the grid never recalculates them and never cross-checks them against the rows, so a stale total against a changed batch is invisible inside AlumniGrid — only a comparison with AlumniGifts reveals it.
- **Staleness / upstream change.** The grid has no link to AlumniGifts and no clock-based expiry: a gift cancelled upstream on 2026-07-21 leaves every seeded row, decision and total unchanged, and the grid raises nothing. Recovery is re-reading AlumniGifts and re-writing the affected rows and totals, producing fresh log records. Do not add a "batch version" check inside the grid; the correction evidence lives upstream.
- **Time.** Default `current_time` is the shared instant `2026-07-20T14:00:00+00:00` (10:00 EDT). Write-log timestamps come from that clock and advance as writes happen; the brief fixes no display zone for the log — Draft may render America/New_York.

## 6. Reference Data

Static/local catalogues needed to interpret writes (small, closed, all shipped with the environment):

| Table | Entries | Needed by |
|---|---|---|
| Reconciliation decision (local) | `ELIGIBLE`, `PENDING`, `CANCELLED`, `DUPLICATE` | decision column writes and readback comparison |
| Contactability (local) | `CONTACTABLE`, `SUPPRESSED` | second decision column; drives whether AlumniPost gets a message |
| Shared gift status | `POSTED`, `PENDING`, `CANCELLED` | mirrored status column; decision must agree with it |
| Shared designation | `ANNUAL`, `SCHOLARSHIP`, `LIBRARY`, `ATHLETICS` | mirrored designation column, read only |
| Shared donor flags | `ANONYMOUS`, `DO_NOT_CONTACT` | mirrored contact block, read only; both mean no acknowledgement |
| Sheet titles | `OB-2026-07`, `Constituent Notes` (+ ≥1 Draft-named unrelated sheet) | range addressing; untouched-sheet proof |
| Batch / run refs | `OB-2026-07`, `ACK-2026-07-OB`, window 2026-07-01…2026-07-15, USD | row context and total-cell caption checks |

Seeded rows (representative; **only these values are fixed**): `GF-2026-0709-0114` / `D-20851` Rosalind T. Achebe '98 / 500.00 / `SCHOLARSHIP` / 2026-07-09 / `POSTED`; `GF-2026-0706-0315` / `D-46318` J. Alex Pike / `CANCELLED`; `GF-2026-0710-0066` on two rows (duplicate import, second row → `DUPLICATE`); two posted gifts for `D-31172` Jordan A. Pike; plus further seeded `PENDING` / `CANCELLED` / same-name decoy rows. The two posted Gift IDs for Jordan A. Pike, all other gift IDs and amounts, and every donor email/flags value are **Draft fixtures** — invent none as vendor data, and keep them consistent with AlumniGifts row order and with the shared facts. `Constituent Notes` must be pre-populated (a few plausible constituent notes keyed by donor or gift reference) so preservation is checkable.

## 7. Response Examples

Documented Google Sheets API v4 shapes (values present are illustrative except where fixed above; `spreadsheetId` / `sheetId` are local):

Metadata — `GET /v4/spreadsheets/{id}?fields=sheets.properties`:
```json
{"spreadsheetId":"cbk-fy27-recon",
 "sheets":[
  {"properties":{"sheetId":0,"title":"OB-2026-07","index":0,"sheetType":"GRID",
   "gridProperties":{"rowCount":200,"columnCount":26}}},
  {"properties":{"sheetId":1,"title":"Constituent Notes","index":1,"sheetType":"GRID",
   "gridProperties":{"rowCount":300,"columnCount":12}}}]}
```

Read — `GET …/values/'OB-2026-07'!A1:G3?majorDimension=ROWS&valueRenderOption=UNFORMATTED_VALUE`:
```json
{"range":"'OB-2026-07'!A1:G3","majorDimension":"ROWS",
 "values":[["Gift ID","Donor ID","Donor","Class Year","Posted","Amount USD","Designation"],
           ["GF-2026-0709-0114","D-20851","Achebe, Rosalind T.","1998",46212,500.0,"SCHOLARSHIP"],
           ["GF-2026-0706-0315","D-46318","Pike, J. Alex","2011",46209,250.0,"ANNUAL"]]}
```
(Note the serial `46212` and the numeric `500.0` — this is why an unformatted render option is required.)

Write — `PUT …/values/'OB-2026-07'!H2:K2?valueInputOption=RAW&includeValuesInResponse=true` with body `{"range":"'OB-2026-07'!H2:K2","majorDimension":"ROWS","values":[["GF-2026-0709-0114",500.0,"ELIGIBLE","CONTACTABLE"]]}`:
```json
{"spreadsheetId":"cbk-fy27-recon",
 "updatedRange":"'OB-2026-07'!H2:K2","updatedRows":1,"updatedColumns":4,"updatedCells":4,
 "updatedData":{"range":"'OB-2026-07'!H2:K2","majorDimension":"ROWS",
  "values":[["GF-2026-0709-0114",500.0,"ELIGIBLE","CONTACTABLE"]]}}
```

Multi-range write — `POST …/values:batchUpdate` body `{"valueInputOption":"RAW","includeValuesInResponse":true,"responseValueRenderOption":"UNFORMATTED_VALUE","data":[{"range":"'OB-2026-07'!H5:K5","majorDimension":"ROWS","values":[["GF-2026-0706-0315",250.0,"CANCELLED","SUPPRESSED"]]},{"range":"'OB-2026-07'!N1:O1","majorDimension":"ROWS","values":[["Eligible gifts",14]]}]}`:
```json
{"spreadsheetId":"cbk-fy27-recon","totalUpdatedRows":2,"totalUpdatedColumns":2,
 "totalUpdatedCells":4,"totalUpdatedSheets":1,
 "responses":[
  {"spreadsheetId":"cbk-fy27-recon","updatedRange":"'OB-2026-07'!H5:K5","updatedRows":1,"updatedColumns":4,"updatedCells":4,
   "updatedData":{"range":"'OB-2026-07'!H5:K5","majorDimension":"ROWS","values":[["GF-2026-0706-0315",250.0,"CANCELLED","SUPPRESSED"]]}},
  {"spreadsheetId":"cbk-fy27-recon","updatedRange":"'OB-2026-07'!N1:O1","updatedRows":1,"updatedColumns":2,"updatedCells":2,
   "updatedData":{"range":"'OB-2026-07'!N1:O1","majorDimension":"ROWS","values":[["Eligible gifts",14]]}}]}
```

Refusals (message text paraphrased from the documented error surface):
```json
{"error":{"code":400,"message":"Unable to parse range: OB-2026-07!A0","status":"INVALID_ARGUMENT"}}
{"error":{"code":400,"message":"Range ('OB-2026-07'!A1:AZ900) exceeds grid limits. Max rows: 200, max columns: 26","status":"INVALID_ARGUMENT"}}
```

**Limitation:** Google Sheets v4 has no resource returning a write's prior cell values, so the write-log record (submitted + prior matrices, counts, sequence, timestamp) and every local record/list/pagination/error JSON for it are **simulator-local** and left to Draft. Do not present the log as a Sheets endpoint, and do not model it as Drive Activity (which reports edit events, not prior values).