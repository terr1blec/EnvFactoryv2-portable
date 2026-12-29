## 1. Direction

**RebateGrid** — the general two-dimensional reconciliation worksheet (`NRB-2026-Q2`) that sits between the rebate desk's evidence members and the communication/settlement/approval chain. It fills the gap of *"a place where the analyst's reconciled numbers actually live, written verbatim and readable back cell-by-cell"*: it is the only shared artifact whose content the controller later compares against the sent statement and the channel post, and it must accept a wrong-row write with HTTP 200 so that business correctness can only be established by range readback.

## 2. Overview

One operator — the Halbrook Components rebate analyst — works a single Google-Sheets-style workbook. The anchor product/version is the **Google Sheets API v4** (`spreadsheets.get`, `spreadsheets.values.get` / `batchGet` / `update` / `clear`; REST reference and the "A1 notation" and "Reading & writing cell values" guides at `developers.google.com/sheets/api`). Research was done from knowledge of that public documentation (this run had no web tools); every endpoint named below is a documented v4 method, and everything else is labelled as a simulation adaptation.

Two connected workflows:

1. **Write-and-verify reconciliation.** The analyst takes line facts from RebateOrders (`po_line`, `sku`, `unit_price_usd`, `ordered_qty`, `po_status`), dock facts from RebateReceipts (`receipt_id`, `accepted_qty`, `returned_qty`, `rejected_qty`, `duplicate_posting`, `posting_seq`), and the attested dispute outcome, computes eligible quantity and net rebate per NEG row, and types them into the sheet together with the Tier/rate/total block. Because the sheet is a generic cell store with no row objects and no business validation, success responses prove nothing; `A1:O13` and `Q1:R5` readback is the only evidence.
2. **Correct-and-readback recovery.** A write aimed at the wrong existing row (an HLX or NEG-F row sharing invoice `INV-88120`) returns 200 and changes that row; the analyst detects it in `A10:O13` and repairs by overwriting the exact seeded literal or by clearing the cell — never by assuming the sheet will auto-repair.

Scope in: one workbook, one sheet titled `NRB-2026-Q2`, the pinned 12 line rows, the `Q1:R5` summary block, arbitrary rectangular range reads and writes inside the grid, verbatim storage, clear-range recovery. Scope out (deliberately): formula evaluation, sheet/grid creation and resizing, number-format and style APIs, charts/data filters, Drive sharing, multi-workbook workbooks, and a batch multi-range *write* (it would collapse the whole reconciliation into one call; the multi-range *read* is kept because it is verification, not mutation).

## 3. Entities

The source resource model is thin — the Sheets API has **no row/record resource**; this is consequential for Code: nothing can "find the row for `POL-4471-02`". The analyst computes the row number from the pinned layout and passes a range. (Google Sheets API v4 `Spreadsheet` / `Sheet` / `ValueRange` resources.)

- **Spreadsheet (workbook)** — one per environment. Documented fields: `spreadsheetId`, `properties` (`title`), `sheets[]`. Adaptation: title `Halbrook Vendor Rebates Q2 2026`, `locale` en_US, single sheet.
- **Sheet** — `properties.sheetId` (int), `properties.title` = `"NRB-2026-Q2"` (equals the program code — must be single-quoted inside A1 notation because of the hyphens), `index` 0, `sheetType` `GRID`, `gridProperties.{rowCount, columnCount}`. Adaptation: 1,000 × 26 (Sheets' default grid), so the data block `A1:N13`, the summary block `Q1:R5` (col R = 18) and the read range `A1:O13` all fit, while `A1001`/`AA1` are outside the grid and must be refused.
- **Range (A1 notation)** — the addressing unit for every read and write: `'NRB-2026-Q2'!A1:O13`, `'NRB-2026-Q2'!L2:M5`, `'NRB-2026-Q2'!R3:R5`. Documented: a range without a sheet prefix applies to the first sheet; a bare cell (`R5`) is also valid; sheet titles with characters outside `[A-Za-z0-9_]` must be quoted.
- **ValueRange** — `{range: string, majorDimension: "ROWS"|"COLUMNS", values: (number|string|boolean|null)[][]}`. `values` is a rectangular-in-intent but freely ragged array of arrays; JSON types are preserved (money and quantities are numbers, SKU/invoice/receipt-list/status are strings). Documented: **trailing empty rows and trailing empty cells are omitted**, so a row whose `L`/`M` are blank reads back shorter than its neighbours. Adaptation: `majorDimension` fixed to `ROWS`.
- **Cell content (adaptation-defined, source has no such entity)** — one cell holds exactly what was sent: a JSON number (`570`, `12.5`, `2948`), a JSON string (`"POL-4471-01"`, `"Tier 3"`, `"none"`, `"RCV-90021,RCV-90034"`), or nothing (blank/absent). Amounts are stored as numbers, so `1,368.00` in the brief is a *display* rendering of the number `1368`; a stored string `"1368.00"` is a different, visually similar thing and must be distinguishable on readback.
- **Write receipt** — the documented `UpdateValuesResponse`: `{spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells}`. `updatedRange` and the change counts are how an operator proves *something* happened; they never prove the *right* thing happened (a one-cell write to `M12` returns `updatedCells: 1` just as `M3` does).
- **Clear receipt** — documented `ClearValuesResponse`: `{spreadsheetId, clearedRange}`.

## 4. Tools

Five focused capabilities, mapped to documented v4 methods. Local names, argument spellings, defaults and response envelopes are Draft's choice; only the semantics below are established.

1. **Workbook/sheet discovery** — `spreadsheets.get` with `fields=sheets.properties`. Returns sheet title(s), index, and `gridProperties` row/column limits. Needed so the operator can confirm the sheet title (`NRB-2026-Q2`) and the addressable bounds before writing, and so a range error is distinguishable from a missing sheet.
2. **Read one rectangular range** — `spreadsheets.values.get` (`GET /v4/spreadsheets/{id}/values/{range}`) with `valueRenderOption` (`UNFORMATTED_VALUE` default for this desk, `FORMATTED_VALUE` optional) and `dateTimeRenderOption`, `majorDimension=ROWS`. Effects: none. Returns a `ValueRange` echoing the resolved `range`. This is the primary independent-readback operation: `'NRB-2026-Q2'!A1:O13` for the line table, `'NRB-2026-Q2'!A10:O13` for the pinned decoy rows, `'NRB-2026-Q2'!Q1:R5` for the summary block.
3. **Read several ranges at once** — `spreadsheets.values.batchGet` (`GET …/values:batchGet?ranges=…&ranges=…`) returning `{spreadsheetId, valueRanges: [ValueRange…]}` in request order. Needed so one verification step can capture the table and the summary block at the same moment; it mutates nothing.
4. **Write one rectangular range** — `spreadsheets.values.update` (`PUT …/values/{range}`) requiring the documented `valueInputOption` query parameter and a `ValueRange` body. Documented effects and boundaries:
   - Cells are written top-left-aligned into the target range; **if the submitted `values` block is smaller than the range, only the covered cells change and the remaining target cells are untouched** — this is the mechanism by which a write that "omits business fields" still succeeds and still leaves the seeded neighbours intact.
   - The value matrix **must fit** the target range; values larger than the range are refused with `400 INVALID_ARGUMENT` (documented message shape: "Requested writing within range […], but tried writing to column […]"). This is the one legitimacy boundary: fitting-but-wrong-target succeeds, non-fitting is refused.
   - `RAW` stores the JSON value more or less as given; `USER_ENTERED` parses input as if typed in the Sheets UI (numbers, dates, and `=` formulas become live). Recommended for this desk: default `RAW` so verbatim storage is the documented behaviour, and either reject `USER_ENTERED` or document that it parses plain numbers only — draft must state which.
   - Response `UpdateValuesResponse`. Returned on success **without any business validation**: a wrong row, a wrong column, a string where money belongs, a partial row, all succeed.
5. **Clear one rectangular range** — `spreadsheets.values.clear` (`POST …/values/{range}:clear`) returning `ClearValuesResponse`. The recovery path when the mistaken write landed on a cell that was **blank** at open (e.g. `M12`, an HLX row) and there is no seeded literal to type back.

Deliberately not exposed: `values:append` (layout is pinned, nothing is appended), `values:batchUpdate` (would let one call do the entire reconciliation), `spreadsheets:batchUpdate` (grid/style mutation), `values:clear` on the whole sheet, and any "find row by po_line" or "fill eligible quantity" helper — those would be business correctness supplied by the tool, which the brief explicitly forbids.

## 5. State & Rules

**Opening state (fixed by the shared facts; sheet is the only store).**
- Grid 1,000 × 26, single sheet; `A1:N1` headers; rows 2–13 seeded exactly as the canonical table (Section 6); `O1` and column `O` blank; `Q1:R5` labels with `R1="NRB-2026-Q2"`, `R2="NEG"`, `R3` blank, `R4` blank, `R5` numeric `0`.
- `L2:M13` blank; no line rebate, tier, rate or total exists at `2026-07-20T14:00:00Z`. Later fixtures (e.g. `L4=1070`, `R5=2948`) are not present and must not be seeded.
- No approval, statement or channel state lives here; the grid never learns about peers automatically and writes nothing to them.

**Storage rules (source-grounded).**
- Write is verbatim: no trimming, no case change, no enum check, no row-identity check, no numeric repair, no auto-clear of the neighbouring cell. Writing `"1070"` as a string, `"pol-4471-03"`, `"Tier3"`, `480` into `J7`, or `1368` into `M12` all return 200 and read back exactly as sent.
- Rectangular semantics: a 4×2 block at `L2:M5` writes 8 cells; a 1×1 at `R5` writes 1; a short row (fewer values than the range has columns) leaves the trailing cells of that row untouched — documented Sheets behaviour, and the reason a "missing business fields" write is accepted and visibly incomplete on readback.
- Refusals (documented 400s, no state change): value matrix doesn't fit the range; range outside the grid (`A1001`, `AA1`); unparseable range text (e.g. an unbalanced quote, `L2:M`); unknown sheet title on a prefixed range. Empty/over-large reads are not errors: a range with no content returns a `ValueRange` with no populated `values`.
- `null` and `""` as cell content: the v4 docs are not explicit that `null` and `""` are the same as blank; **Draft must decide and document** (recommended: both leave the cell blank/omitted on readback, and `clear` is the explicit way to blank a cell).
- Official precision/type facts worth honouring: numbers are IEEE-754 doubles (this desk only needs ≤2 decimals and whole units); text and numbers are different types even when they render alike; the workbook holds ≤10,000,000 cells (trivially true here).

**Business rules — applied by the analyst, never by the sheet (adaptation bound to source: no formula evaluation).**
- `eligible_qty` = accepted − returned, duplicates counted once, pending/cancelled lines 0, disputed units excluded until the dispute analyst attests `upheld`.
- Program tier on total confirmed NEG eligible units: 1–1,499 → Tier 1 / 2.0%; 1,500–2,499 → Tier 2 / 3.5%; 2,500+ → Tier 3 / 5.0% (source of truth: the shared brief; this desk stores the outcome, it does not recompute it).
- Line net rebate = half-up to cents of `eligible_units × unit_price_usd × rate`; total = plain sum of NEG line rebates. Arithmetic check against the brief: attested path 570 / 200 / 1,070 / 690 = 2,530 units → Tier 3, 5.0% → 1,368.00 + 480.00 + 668.75 + 431.25 = **2,948.00**; unattested path 570 / 200 / 1,010 / 690 = 2,470 → Tier 2, 3.5% → 957.60 + 336.00 + 441.88 (441.875 half-up) + 301.88 (301.875 half-up) = **2,037.36**. Both match the brief's verified totals. (Note: the shared facts line "2,470 units / Tier 2 / 2.0% → 2,037.36" carries a typo — 2,470 is the 3.5% band and 2.0% would give 1,163.35; the alternate-path text and the arithmetic agree on 3.5%. Not a blocker; Draft should use 3.5%.)
- Formulas: real Sheets would evaluate `=SUM(M2:M5)`. The brief requires "the analyst writes … 2,948.00", and an evaluated formula would let the sheet compute business state. Adaptation: strings beginning with `=` are stored as text and never evaluated, so a formula in `R5` reads back as a string and does *not* satisfy the numeric check. Draft must state this in its tool docs.
- Row status vocabulary is a seeded, mixed closed set: `Eligible`, `Disputed DSP-2026-014`, `Pending receipt`, `Cancelled`, `Out of scope (NEG-F)`, `Out of scope (HLX)`. The workflow says the analyst also writes "row statuses", but the brief's expected readback prescribes **no** post-attestation status text; **unresolved** — Draft must not invent a required status literal or reject writes that leave `N4` as `Disputed DSP-2026-014`. Any status write that does occur is verbatim and readback-visible.

**Correction, stale evidence and terminal paths.**
- Stale evidence is *temporal*, and the source gives no per-write timestamp: **`UpdateValuesResponse` carries no time** (Sheets records `revisionId` only through the Drive files resource, not through `values.update`). So the dispute handoff's "compare `attested_at` with the moment the row was written" cannot be satisfied from documented fields — **limitation flagged**. The workable checks are (a) value comparison in readback (`L4 = 1010` and `R3` Tier 2 / `R5` 2037.36 means the pre-attestation case was written), and (b) whether Draft adds a *simulator-local* `written_at` in its own envelope; such a field is local audit metadata, not a Sheets field, and must be labelled as such.
- Mistaken row: a write into row 12/13 (HLX) or row 10/11 (NEG-F) returns 200. Recovery is by comparing `A10:O13` with the pinned literals and then either overwriting the exact seeded value (`F12 = 5.4`, `J12 = 40`, `N12 = "Out of scope (HLX)"`, `K3 = 1`) or clearing a cell that was blank at open (`M12`). No undo endpoint is exposed.
- Mistaken type: `"1,368.00"` or `"1368 USD"` stored as text is a *distinct* value from `1368`; the readback distinguishes them and the operator rewrites the number. The sheet must never coerce.
- Superseded totals: a pre-attestation `R5 = 2037.36` that is later overwritten to `2948` leaves one cell holding `2948`; the earlier value survives only in the operator's memory — the controller's cross-check compares sheet, statement and channel, so a sheet that still says `2037.36` while the statement says `2948.00` must be *visible* as a disagreement, not repaired.
- Repeating an identical write is idempotent (same values, another 200); no write is ever rejected for being "already there".
- Terminal/refusal summary: the sheet has exactly one refusal class — malformed or out-of-bounds range, and value-block-that-doesn't-fit. Everything else is accepted and only readback adjudicates.

## 6. Reference Data

Pinned by the brief and required verbatim by RebateOrders/RebateReceipts/RebateDisputes literals (peers confirmed: RebateOrders keys lines by `po_line` and emits `po_number, vendor_code, sku, unit_price_usd, ordered_qty, po_status`; RebateReceipts keys by `receipt_id` and emits `accepted_qty, returned_qty, rejected_qty, duplicate_posting, posting_seq, inspected_on`).

Header row (`A1:N1`, strings): `PO Line | Vendor | SKU | Receipt IDs | Invoice | Unit Price USD | Ordered | Accepted | Returned | Disputed | Dup Postings | Eligible Qty | Net Rebate USD | Status`. Money (`F`) and count (`G–K`) columns are numeric; `D` is a comma-joined receipt-id string or the literal string `none`; `E` is the invoice string or `none`; `L`/`M` blank at open.

Sheet rows 2–13 (columns A–N, in order):

| A | B | C | D | E | F | G | H | I | J | K | L | M | N |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| POL-4471-01 | NEG | NEG-BRG-220 | RCV-90021,RCV-90034 | INV-88120 | 48 | 600 | 585 | 15 | 0 | 0 | – | – | Eligible |
| POL-4471-02 | NEG | NEG-BRG-220 | RCV-90022 | INV-88120 | 48 | 220 | 200 | 0 | 0 | 1 | – | – | Eligible |
| POL-4471-03 | NEG | NEG-SLT-118 | RCV-90025 | INV-88121 | 12.5 | 1200 | 1010 | 0 | 60 | 0 | – | – | Disputed DSP-2026-014 |
| POL-4488-02 | NEG | NEG-SLT-118 | RCV-90043 | INV-88134 | 12.5 | 700 | 690 | 0 | 0 | 0 | – | – | Eligible |
| POL-4488-03 | NEG | NEG-VLV-330 | none | none | 84 | 150 | 0 | 0 | 0 | 0 | – | – | Pending receipt |
| POL-4515-01 | NEG | NEG-BRG-220 | none | none | 48 | 300 | 0 | 0 | 0 | 0 | – | – | Pending receipt |
| POL-4502-01 | NEG | NEG-VLV-330 | none | none | 84 | 400 | 0 | 0 | 0 | 0 | – | – | Cancelled |
| POL-4502-02 | NEG | NEG-SLT-118 | none | none | 12.5 | 250 | 0 | 0 | 0 | 0 | – | – | Cancelled |
| POL-NF-4471-01 | NEG-F | NF-WSH-010 | RCV-91010 | INV-88120 | 3.2 | 5000 | 5000 | 0 | 0 | 0 | – | – | Out of scope (NEG-F) |
| POL-NF-4488-02 | NEG-F | NF-BLT-044 | RCV-91011 | INV-88147 | 0.85 | 9000 | 8800 | 200 | 0 | 0 | – | – | Out of scope (NEG-F) |
| POL-HX-2201-02 | HLX | HX-GSK-077 | RCV-92007 | INV-88120 | 5.4 | 1000 | 960 | 0 | 40 | 0 | – | – | Out of scope (HLX) |
| POL-HX-2201-05 | HLX | HX-GSK-077 | none | none | 5.4 | 800 | 0 | 0 | 0 | 0 | – | – | Out of scope (HLX) |

(`–` = blank cell, absent from readback. Money literals are stored as numbers `48, 12.5, 84, 3.2, 0.85, 5.4`; a two-decimal rendering such as `12.50` is display only. Rows 10–13 are the decoy block, pinned exactly as above and verified through `A10:O13`.)

Summary block: `Q1 Program → R1 "NRB-2026-Q2"`; `Q2 Vendor → R2 "NEG"`; `Q3 Tier → R3` blank; `Q4 Rate % → R4` blank; `Q5 Total Rebate USD → R5` numeric `0`. Labels are strings; only the `R` column changes.

Worked expected values after the attested dispute (for the operator, not seeded): `L2 570, M2 1368`, `L3 200, M3 480`, `L4 1070, M4 668.75`, `L5 690, M5 431.25`, `L6:M9 = 0`, `R3 "Tier 3"`, `R4 5`, `R5 2948`. Note the internal inconsistency to settle in Draft's docs only: the brief's prose calls the tier/rate/total cells "blank" at open while the canonical table, the workflow's own stale-evidence example ("says 0.00") and the summary block all say `R5 = 0`; the explicit table wins, so `R5` opens as numeric `0`.

Not needed and deliberately absent: any eligibility, tier, SKU, vendor or rate lookup table — the sheet validates nothing, so holding a catalog here would imply a business check the member must not perform.

## 7. Response Examples

Documented Google Sheets API v4 shapes (verified method/field structure from the v4 REST reference); identifiers, `range` strings and cell content are local adaptation.

`spreadsheets.values.get` — `'NRB-2026-Q2'!A1:O13` with `valueRenderOption=UNFORMATTED_VALUE`; note the ragged tail on rows whose `L`/`M` are blank:

```json
{
  "range": "'NRB-2026-Q2'!A1:O13",
  "majorDimension": "ROWS",
  "values": [
    ["PO Line","Vendor","SKU","Receipt IDs","Invoice","Unit Price USD","Ordered","Accepted","Returned","Disputed","Dup Postings","Eligible Qty","Net Rebate USD","Status"],
    ["POL-4471-01","NEG","NEG-BRG-220","RCV-90021,RCV-90034","INV-88120",48,600,585,15,0,0,null,null,"Eligible"],
    ["POL-4488-03","NEG","NEG-VLV-330","none","none",84,150,0,0,0,0,"Pending receipt"]
  ]
}
```

Implementation notes for that example: blank `L2`/`M2` may appear as `null` for cells *between* populated ones but the trailing `L6`/`M6` on row 6 are simply **absent**, which is why that row has 14 entries where its neighbours have 14+2. Draft must pick one consistent rendering (omit trailing blanks, `null` or `""` for interior blanks) and document it.

`spreadsheets.values.batchGet` (`ranges='NRB-2026-Q2'!A1:O13`, `ranges='NRB-2026-Q2'!Q1:R5`):

```json
{
  "spreadsheetId": "1hQ2RebateGrid0000000000",
  "valueRanges": [
    {"range": "'NRB-2026-Q2'!A1:O13", "majorDimension": "ROWS", "values": [["PO Line","Vendor"]]},
    {"range": "'NRB-2026-Q2'!Q1:R5", "majorDimension": "ROWS", "values": [["Program","NRB-2026-Q2"],["Vendor","NEG"],["Tier"],[ "Rate %"],["Total Rebate USD",0]]}
  ]
}
```
(Truncation above is illustrative of the ragged `Q3`/`Q4` rows; the real response carries all 13 line rows.)

`spreadsheets.values.update` — `PUT …/values/'NRB-2026-Q2'!L2:M5?valueInputOption=RAW`, body `{"range":"'NRB-2026-Q2'!L2:M5","majorDimension":"ROWS","values":[[570,1368],[200,480],[1070,668.75],[690,431.25]]}`:

```json
{
  "spreadsheetId": "1hQ2RebateGrid0000000000",
  "updatedRange": "'NRB-2026-Q2'!L2:M5",
  "updatedRows": 4,
  "updatedColumns": 2,
  "updatedCells": 8
}
```
The same envelope is returned for an identical *wrong* write (e.g. `…!M12` → `updatedRange: "'NRB-2026-Q2'!M12"`, `updatedCells: 1`); the receipt distinguishes success, not correctness.

`spreadsheets.values.clear` — `POST …/values/'NRB-2026-Q2'!M12:clear`:

```json
{"spreadsheetId": "1hQ2RebateGrid0000000000", "clearedRange": "'NRB-2026-Q2'!M12"}
```

`spreadsheets.get?fields=sheets.properties`:

```json
{
  "spreadsheetId": "1hQ2RebateGrid0000000000",
  "properties": {"title": "Halbrook Vendor Rebates Q2 2026", "locale": "en_US"},
  "sheets": [{"properties": {"sheetId": 771726671, "title": "NRB-2026-Q2", "index": 0,
              "sheetType": "GRID", "gridProperties": {"rowCount": 1000, "columnCount": 26}}}]
}
```

Documented error envelope (`400`, e.g. out-of-grid range): `{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "Range ('NRB-2026-Q2'!A1:Z2000) exceeds grid limits. Max rows: 1000, Max columns: 26"}}`; non-fitting value block: `{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "Requested writing within range ['NRB-2026-Q2'!L2:M5], but tried writing to column [N]"}}`. `403 PERMISSION_DENIED` / `404 NOT_FOUND` are documented for auth and missing-spreadsheet cases and are out of scope for a single-operator simulator.

**Unverified/adapted and left to Draft:** exact local envelope for inner errors, whether an optional local `written_at`/`revision_id` appears on writes (no source field exists — flag as simulator-local), blank-cell rendering choice, `valueInputOption` surface (`RAW` only vs `RAW|USER_ENTERED`), and whether `FORMATTED_VALUE` rendering is offered at all. No business status codes, pagination or batch-write envelopes should be modelled — the source has none for these operations.