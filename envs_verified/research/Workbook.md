## 1. Direction

**Workbook** — the bookkeeper's July 2026 reconciliation workbook for the Riverton accounts office: the only member where bill lines, receipts and the ledger's post-credit balance are actually *matched* into specific A1 ranges, formula values are recalculated and read back, error cells are surfaced, stale exception rows are cleared, and a named reconciliation version is submitted for the supervisor's sign-off.

## 2. Overview

The signed-in operator is the accounts office bookkeeper. Two connected workflows: (a) *matching* — pull the supplier's bill lines (VendorPortal), the document clerk's received quantities and receipt references (ReceiptDrawer) and the ledger accountant's post-credit open balance and credit journal reference (LedgerBooks) into the `Jul-2026` reconciliation block, then read the recalculated matched amounts, difference and error cells; (b) *submission* — clear the stale exception rows, leave only explained exceptions, and submit a named reconciliation version whose recalculated snapshot the accounts supervisor approves in ApprovalDesk (and whose approval standing is mirrored back here when reopened or superseded).

Source basis for the wire contract: the workbook is modelled on a **Google Sheets** spreadsheet operated through the **Google Sheets API v4** (`sheets.googleapis.com`, `spreadsheets.get`, `spreadsheets.values.get / batchGet / update / append / clear`), including its A1-notation grid ranges, `valueInputOption`/`valueRenderOption` semantics, `UpdateValuesResponse` / `AppendValuesResponse` / `ClearValuesResponse` envelopes, and its `#REF!`-class error values. The simulator's reconciliation block layout, version record, exception catalog and approval-standing mirror are **local adaptations**, not Sheets endpoints — the Sheets API has no reconciliation, exception or version concept, and no explicit "recalculate" endpoint. Scope exclusions: this member approves nothing, applies no credit, allocates no payment, and files no receipt; it reads those facts as inputs and holds only its own workbook state.

## 3. Entities

**Spreadsheet (workbook)** — the office's single reconciliation workbook, titled e.g. *Riverton AP Close 2026*; carries `spreadsheet_id` (local reference), title, locale, and `timeZone` = `America/Los_Angeles`; owns tabs and named ranges. Source shape: Sheets `Spreadsheet` resource (`properties.title`, `properties.locale`, `properties.timeZone`, `sheets[].properties`, `namedRanges[]`). *Local choice:* the workbook is the operator's own artefact; there is one workbook per office and one tab per calendar-month period.

**Sheet (tab)** — a month tab such as `Jul-2026`, with `sheetId`, `title`, `gridProperties.rowCount/columnCount`, `frozenRowCount`. Sheet titles containing a hyphen must be quoted in A1 notation (`'Jul-2026'!A1:F25`) — this is documented Sheets A1 behaviour and matters for every range the operator passes.

**ReconciliationBlock** — the per-vendor-bill area inside a month tab. Purpose: hold one supplier bill's line match, the credit, the ledger comparison and its exception rows. Relationships: exactly one block per (`vendor_bill_number`, `period`); resolved by those two keys, never by internal id. Fields (layout is a simulator choice, ranges are returned by the block resolver rather than hard-coded by callers): `vendor_bill_number`, `period`, `vendor_name`, `due_date`, `currency` (USD), line rows with `line_number`, `description`, `ordered_quantity` (blank for service/freight lines), `billed_quantity`, `unit_price_usd`, `billed_amount_usd`, `received_quantity` (operator input), `receipt_reference` (operator input, free text copied from ReceiptDrawer), `matched_amount_usd` (formula), `variance_flag` (formula), `line_note` (operator input); summary cells `billed_total_usd`, `matched_total_usd`, `credit_reference`, `credit_applied_usd`, `reconciled_total_usd` (formula), `ledger_post_credit_balance_usd` (operator input), `difference_usd` (formula), `open_exception_rows` (formula), `approval_standing` (mirrored text), `status` (formula); and an exception area of up to six operator-maintained rows: `exception_ref`, `bill_line`, `code`, `note`, `variance_amount_usd`.

**MonthSummaryRow** — one row per vendor bill on the month tab, referencing the block's cells (`billed`, `matched`, `credit`, `reconciled total`, `ledger post-credit balance`, `difference`, `open exceptions`, `status`, `approval standing`). This is the "July row" whose recalculated values the operator reads for completion.

**CellValue / RangeValue** — the value contract inherited from Sheets: a `ValueRange` is `{range, majorDimension (ROWS default | COLUMNS), values: Value[][]}` where each value is a string (RAW), a JSON number/boolean (UNFORMATTED_VALUE), or formula text beginning `=` (FORMULA). Documented nullability: **trailing empty rows and columns are omitted** from `values`, and interior empty cells appear as empty strings — so a cleared exception area comes back with no values at all, not a run of `""`. Dates/times are serial numbers under `dateTimeRenderOption=SERIAL_NUMBER` (default) or formatted strings under `FORMATTED_STRING`.

**FormulaError** — an error cell read back from the block: closed set `#NULL!`, `#DIV/0!`, `#VALUE!`, `#REF!`, `#NAME?`, `#NUM!`, `#N/A` (Sheets error values; `CellData.effectiveValue.errorValue` = `{type, message}` when read via `spreadsheets.get?includeGridData=true`).

**ReconciliationVersion** — the bookkeeper's named submission, and the exact unit ApprovalDesk approves. Fields: `reconciliation_version` (local label, e.g. `NW-4471-2026-07-v1`), `version_sequence`, `vendor_bill_number`, `period`, `status` (local: `DRAFT` | `SUBMITTED` | `RETURNED` | `REOPENED` | `SUPERSEDED`, plus a mirrored `approval_standing`), `submitted_at` (UTC) / `submitted_at_local`, `submitted_by`, `sheet_title`, `block_range`, `billed_total_usd`, `matched_total_usd`, `credit_reference`, `credit_applied_usd`, `reconciled_total_usd`, `ledger_post_credit_balance_usd`, `difference_usd`, `open_exception_count`, `exceptions[]`, `formula_errors[]`, `cell_snapshot` (the recalculated values of the submitted ranges, frozen at submission), `return_reason_code`, `return_note`, `approval_id` (mirrored, opaque text), `superseded_by`. Only `vendor_bill_number`, `period`, `reconciliation_version` and the USD totals cross the member boundary; `cell_snapshot`, `sheet_title`, `block_range`, `version_sequence` are workbook-local.

**WorkbookEvent** — append-only local audit: `event_id`, `vendor_bill_number`, `period`, `reconciliation_version`, `event_type` (range written, row appended, range cleared, cell corrected, ledger balance recorded, version submitted, return recorded, standing recorded), `occurred_at` (UTC) / `occurred_at_local`, `actor`, `range`, `before`, `after`, `reason_code`, `note`.

## 4. Tools

Source operations are named where the simulator maps to a documented Sheets v4 call; everything else is a workflow capability whose signature Draft settles. All ranges are A1 notation against a month tab; all writes state the vendor bill number + period, never a block id.

- **`get_workbook`** — discovery of the workbook, its tabs and named ranges (maps to `spreadsheets.get` without grid data). Returns period tabs available (`Jun-2026`, `Jul-2026`), which month is open for the close, and the month's summary rows so the operator can pick the bill. *(read)*
- **`get_reference_data`** — closed vocabularies the other tools validate against: exception codes, variance-flag values, block status values, mirrored approval standings, the block column map and summary column map, period codes, `valueInputOption`/`valueRenderOption` enumerations, Sheets error types, USD currency, and the current instant in America/Los_Angeles (UTC-7, PDT).
- **`get_bill_block`** — resolve one bill's block by `vendor_bill_number` + `period`: returns `sheet_title`, `block_range`, `line_range`, `summary_cells` and `exception_range` as A1 strings, plus the current cell values. This is how an operator obtains the ranges instead of guessing them. *(read; fails `NOT_FOUND` for a key with no block)*
- **`read_range`** — `spreadsheets.values.get` on one A1 range with `valueRenderOption` (`FORMATTED_VALUE` default | `UNFORMATTED_VALUE` | `FORMULA`) and `majorDimension`; returns `ValueRange`. Refuses a range outside the sheet's grid (`INVALID_ARGUMENT`), which is the documented 400 behaviour for a malformed or out-of-bounds range.
- **`read_recalculated_values`** — the reconciliation readback: `values.batchGet` over the block's input ranges plus a FORMULA read, returning for each block the recalculated `billed_total_usd`, `matched_total_usd`, `reconciled_total_usd`, `difference_usd`, `open_exception_rows`, `status`, the per-line `matched_amount_usd` and `variance_flag`, and any `formula_errors` with their cell addresses. *Source limitation, stated as adaptation:* Sheets v4 has **no recalculation endpoint** — dependents are recalculated by the spreadsheet service and the API returns current computed values on read (Apps Script's `flush()` and the UI's recalculation have no REST equivalent). The simulator therefore recalculates on read and reports the same shapes.
- **`write_range`** — `spreadsheets.values.update` on one A1 range with a required `valueInputOption` (`RAW` stores strings verbatim; `USER_ENTERED` parses numbers, dates and `=`-formulas the way the Sheets UI would) and optional `includeValuesInResponse`; returns `UpdateValuesResponse` (`updatedRange`, `updatedRows`, `updatedColumns`, `updatedCells`, and `updatedData` when requested). Used for the ledger-reference cells, credit reference/amount, and line notes.
- **`match_bill_line`** — the core matching write: records `received_quantity` and `receipt_reference` into one bill line's input cells (resolved from `bill_line_number`), which recalculates that line's `matched_amount_usd` and `variance_flag`. Refused when the line number is not a line of that block, when the received quantity is negative or not numeric under USER_ENTERED, or when the block belongs to a different period.
- **`record_ledger_balance`** — writes the ledger accountant's post-credit open balance and the applied credit reference/amount into the block's summary cells (the LedgerBooks handoff). Requires the credit reference when the credit amount is non-zero; refuses a negative balance or a non-USD amount shape.
- **`append_receipt_row`** — `spreadsheets.values.append` with `insertDataOption=INSERT_ROWS` onto the month's receipt log range, appending one row per newly filed ReceiptDrawer receipt (receipt reference, bill number, period, bill line, received quantity, received date). Returns `AppendValuesResponse` with `tableRange` and the nested `updates.updatedRange`, so the operator can see exactly which row was added and never overwrites the previous week's rows.
- **`clear_exception_rows`** — `spreadsheets.values.clear` on the block's exception range (or an explicit sub-range), returning `clearedRange`. Clears stale rows from the previous week; the cleared cells read back as absent values. Refuses to clear a range that includes the exception header row or the line/summary cells.
- **`record_exception_note`** — writes the bookkeeper's explanation into one open exception row (note, and optionally variance amount), so "every exception explained" is a readable fact rather than a blank cell. Refuses an unknown exception code or a row outside the exception range.
- **`correct_block_value`** — repairs a mis-keyed cell in the block (wrong received quantity, wrong receipt reference, wrong ledger balance, wrong exception row) with a reason code, preserving before/after in the workbook event trail; if the cell is covered by an already-submitted snapshot, the snapshot is left intact and the current version is marked stale so the same version label cannot be re-submitted.
- **`check_reconciliation_readiness`** — derived pre-submission check for one bill and period: difference against zero (USD, 2dp), open unexplained exception rows, formula error cells, lines with an ordered quantity but no received quantity, missing ledger balance, missing credit reference when a credit amount is present, and whether the case already holds a standing approval. Returns per-check pass/fail plus the exact blocking cells — the evidence the operator uses before naming a version.
- **`submit_reconciliation`** — mints the next `reconciliation_version` for the bill and period (`-v1`, `-v2`, …), freezes the recalculated `cell_snapshot`, and hands `vendor_bill_number`, `period`, `reconciliation_version`, USD totals, credit reference and exception notes to ApprovalDesk. Refused (no version minted) when any readiness check fails, when the version label was already used, or when the block has no ledger post-credit balance. A returned or reopened case must submit a higher version; the earlier version stays readable.
- **`get_reconciliation_version`** — readback of one submitted version by `vendor_bill_number` + `period` + `reconciliation_version`: the frozen snapshot, the exceptions as submitted, the return or reopen history, and the mirrored `approval_id`/`approval_standing`.
- **`list_reconciliation_versions`** — discovery by bill number, period, status and submission-date window, so a superseded or returned version can be traced and the current one confirmed.
- **`record_return`** — mirrors ApprovalDesk's return of a specific version (coded reason + note) onto the block: `approval_standing` becomes `RETURNED`, the case needs a new version, and the returned version keeps its snapshot.
- **`record_approval_standing`** — mirrors the supervisor's later standing for an approval id (`APPROVED` | `REOPENED` | `SUPERSEDED`) with an evidence reference. `REOPENED`/`SUPERSEDED` sets the block's mirrored standing, marks the covered version superseded, and puts the case back in front of the bookkeeper for a new version with a new exception row (e.g. a second credit note); it does not itself edit quantities or totals.

## 5. State & Rules

**Periods and time.** The workbook's period columns and tabs are **calendar months**; the open close is period `2026-07`, fiscal month ending 2026-07-31, tab `Jul-2026`. All amounts are USD with 2-decimal rounding (`ROUND(...,2)` on every derived money cell). Recorded instants are stored UTC and rendered `America/Los_Angeles` (PDT, UTC-7 at the shared opening instant 2026-07-20T14:00:00Z → 07:00 local). *(Sourced from the shared brief; the workbook's own clock is simulator-local.)*

**Formula semantics (documented Sheets behaviour).** Formulas are cell text beginning `=`; `USER_ENTERED` writes parse numbers, dates and formulas, `RAW` writes literal strings — the input option is therefore an explicit argument on every write, and a value written RAW into a formula cell overwrites the formula. A write to an input cell makes its dependents recalculate; the API exposes the recalculated result only on a subsequent read (or in `updatedData` when `includeValuesInResponse=true`). Error cells surface as the closed Sheets error set and must block submission rather than be silently treated as zero. *(Local adaptation: recalculate-on-read; no REST recalculation trigger exists.)*

**Block formulas (simulator-local, stated so Draft does not invent them).** With line rows `r`: `matched_amount = IF(received="", billed_amount, ROUND(received*unit_price,2))`; `variance_flag = IF(ordered_qty blank, "", IF(received="", "NO_RECEIPT", IF(received<ordered_qty,"QTY_SHORT", IF(received>ordered_qty,"QTY_EXCESS",""))))` — a service/freight line with no ordered quantity is never flagged and keeps its billed amount; `billed_total = SUM(billed_amount)`; `matched_total = SUM(matched_amount)`; `reconciled_total = ROUND(matched_total - credit_applied, 2)`; `difference = ROUND(reconciled_total - ledger_post_credit_balance, 2)`; `open_exception_rows = COUNTA(exception rows)`; `status = IF(difference<>0,"MISMATCH", IF(open_exceptions>0,"EXCEPTIONS_OPEN","READY"))`.

**Eligibility to submit.** A version may only be submitted when: difference is exactly 0.00 USD; every open exception row carries a recognized code and a non-blank note; no formula error cell exists in the block; every line with an ordered quantity has a received quantity and receipt reference; the ledger post-credit balance has been recorded from LedgerBooks; a credit reference accompanies any non-zero credit; and no earlier version for that bill+period is still `SUBMITTED` awaiting sign-off.

**Version lifecycle.** Draft (edited sheet, no version) → `SUBMITTED` (snapshot frozen, handed to ApprovalDesk) → `RETURNED` (coded reason; a new higher version is required) or mirrored `APPROVED` (terminal for the workbook's matching duty) → `REOPENED`/`SUPERSEDED` when new supplier evidence (a second delivery notice, credit CN-124) or a ledger correction makes the approved numbers wrong. Reopening never rewrites the earlier snapshot; it puts the case back to matching and requires a new exception row plus a new version. A version label is single-use; a corrected cell covered by a snapshot makes the current version stale and blocks re-use of its label.

**Corrections and wrong inputs.** Mis-keyed received quantities, wrong receipt references, a mis-keyed ledger balance, an exception row written on the wrong bill line, and a version submitted against the wrong bill/period are all correctable through `correct_block_value` / a new version with a reason code, with before/after kept in the workbook event trail; nothing is erased. An unsent edit is simply the sheet's current draft state — it is not visible to ApprovalDesk until `submit_reconciliation`.

**Cross-member boundary.** The workbook never decides what a receipt says (ReceiptDrawer), what the ledger balance is (LedgerBooks), what the supplier billed (VendorPortal) or what may be paid (ApprovalDesk/PayRun). Receipt references are copied **as text**, not as foreign keys; the ledger balance and credit reference are copied values, not live links. A caller assertion cannot override a recorded predecessor fact: the workbook records what the operator enters and its own event trail, and the supervisor's approval — not the workbook — authorizes money.

**Known ambiguity, flagged for Draft.** The shared brief says that at completion "Workbook's July row recalculates to a zero balance with no exception flag". Read literally, a ledger balance cell updated to 0.00 *after* payment would create a non-zero difference against the reconciled total, which would be an infeasible rule. Resolve it as: the row's **difference** recalculates to 0.00 and **open exceptions** to 0 at reconciliation; the ledger comparison is fixed at the post-credit balance as of matching and is not re-pointed at the post-payment balance. Do not weaken the difference rule to accommodate a post-payment balance.

## 6. Reference Data

| Table | Representative entries | Needed by |
|---|---|---|
| Period codes (calendar months) | `2026-06`, `2026-07` (open close) | every tool; A1 tab names `Jun-2026`, `Jul-2026` |
| Exception codes (closed) | `QTY_SHORT`, `QTY_EXCESS`, `NO_RECEIPT`, `CREDIT_UNAPPLIED`, `CREDIT_ISSUED_AFTER_APPROVAL`, `FREIGHT_UNMATCHED`, `LEDGER_DIFF`, `DUPLICATE_BILL` | `record_exception_note`, readiness check, submission |
| Variance flag values (derived, closed) | `""`, `NO_RECEIPT`, `QTY_SHORT`, `QTY_EXCESS` | `read_recalculated_values`, readiness |
| Block status values (derived, closed) | `READY`, `EXCEPTIONS_OPEN`, `MISMATCH` | readiness, submission |
| Mirrored approval standings (closed) | `NOT_SUBMITTED`, `AWAITING_APPROVAL`, `APPROVED`, `RETURNED`, `REOPENED`, `SUPERSEDED` | `submit_reconciliation`, `record_return`, `record_approval_standing` |
| Version statuses (local, closed) | `SUBMITTED`, `RETURNED`, `REOPENED`, `SUPERSEDED`, `STALE` | version readback, discovery |
| Value input / render options | `RAW`, `USER_ENTERED`; `FORMATTED_VALUE`, `UNFORMATTED_VALUE`, `FORMULA` | `write_range`, `read_range` |
| Formula error types | `#NULL!`, `#DIV/0!`, `#VALUE!`, `#REF!`, `#NAME?`, `#NUM!`, `#N/A` | readiness check, `read_recalculated_values` |
| Block column map | `A` line, `B` description, `C` ordered qty, `D` billed qty, `E` unit price, `F` billed amount, `G` received qty, `H` receipt ref, `I` matched amount, `J` variance flag, `K` line note | `get_bill_block`, `match_bill_line` |
| Prerequisite bill data | One July block per vendor bill keyed `NW-4471` / `2026-07`; twelve bill lines; freight line with no ordered quantity; due date from Net 30 | opening fixture, matching |

Illustrative (not fixed) values for the NW-4471 block so Draft can pick a reachable case: billed total 1,540.00 USD across twelve lines, line 7 "Microfibre cloths" 10 ordered / 10 billed at 12.50 (125.00), freight line 12 with no ordered quantity; opening received quantities blank with a stale exception row `QTY_SHORT` on line 7; after matching, line 7 shows received 8, receipt reference copied from ReceiptDrawer, matched 100.00, matched total 1,515.00, credit CN-118 25.00 applied, reconciled total 1,490.00 equal to the ledger post-credit balance, difference 0.00, exception area cleared. Draft settles the actual numbers; the arithmetic relationship (matched total − credit = ledger post-credit balance) is the only fixed rule.

## 7. Response Examples

Verified Sheets API v4 shapes (documented in the Google Sheets API v4 reference for `spreadsheets.get` and `spreadsheets.values.*`); the local reconciliation version, exception and snapshot records are simulator-local and are left to Draft.

`spreadsheets.values.get` → `ValueRange` (trailing empties omitted; the cleared exception area therefore returns no rows):

```json
{"range": "'Jul-2026'!A13:K25", "majorDimension": "ROWS",
 "values": [["Line","Description","Ordered qty","Billed qty","Unit price USD","Billed amount USD","Received qty","Receipt ref","Matched amount USD","Variance flag","Line note"],
            ["7","Microfibre cloths","10","10","12.5","125","8","RCP-2026-07-0031","100","QTY_SHORT","Short-shipped 2 units; credit CN-118"]}
```

`spreadsheets.values.update` → `UpdateValuesResponse`:

```json
{"spreadsheetId": "wb-riverton-close-2026", "updatedRange": "'Jul-2026'!G21:H21",
 "updatedRows": 1, "updatedColumns": 2, "updatedCells": 2}
```

`spreadsheets.values.append` (with `insertDataOption=INSERT_ROWS`) → `AppendValuesResponse`:

```json
{"spreadsheetId": "wb-riverton-close-2026", "tableRange": "'Jul-2026'!A44:F50",
 "updates": {"spreadsheetId": "wb-riverton-close-2026", "updatedRange": "'Jul-2026'!A51:F51",
             "updatedRows": 1, "updatedColumns": 6, "updatedCells": 6}}
```

`spreadsheets.values.clear` → `ClearValuesResponse`:

```json
{"spreadsheetId": "wb-riverton-close-2026", "clearedRange": "'Jul-2026'!A36:E41"}
```

`spreadsheets.get` (trimmed) → `Spreadsheet`:

```json
{"spreadsheetId": "wb-riverton-close-2026",
 "properties": {"title": "Riverton AP Close 2026", "locale": "en_US", "timeZone": "America/Los_Angeles"},
 "sheets": [{"properties": {"sheetId": 174301, "title": "Jul-2026", "index": 1,
             "gridProperties": {"rowCount": 200, "columnCount": 12, "frozenRowCount": 3}}}],
 "namedRanges": [{"namedRangeId": "nr-1", "name": "July_Close", "range": {"sheetId": 174301,
                  "startRowIndex": 0, "endRowIndex": 200, "startColumnIndex": 0, "endColumnIndex": 12}}]}
```

Error cell read via `spreadsheets.get?includeGridData=true` (documented `errorValue` shape), and the documented HTTP error envelope for a bad range:

```json
{"effectiveValue": {"errorValue": {"type": "#REF!", "message": "Reference does not exist"}}}
{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "Unable to parse range: 'Jul-2026'!A1:"}}
```