## 1. Direction

**AfterGrid** — the compensation analyst's July 2026 Post-Sale Compensation Review workbook for Pine & Parcel: a genuine two-dimensional spreadsheet whose A1 range read/write semantics, verbatim persistence of accepted writes, and out-of-band edit history let the analyst change exactly three cells on claim CMP-2026-0715-042 and then prove, independently of the HTTP 200, that the decoy, cancelled and unrelated rows are untouched. It fills the gap left by AfterOrders (read-only order/credit ledger): no member holds the authoritative *decision* record, and no member can demonstrate that a decision was written to the right row rather than merely accepted.

## 2. Overview

Operator: the compensation analyst at Pine & Parcel's post-sale resolutions desk (Raleigh, NC, America/New_York, USD), acting in one workbook at 2026-07-20 10:00 EDT. Connected workflow: (a) locate claim row CMP-2026-0715-042 for order PP-104882 line 2 and write resolution `REFUND`, amount `129.00`, status `ELIGIBLE` into the three decision cells; (b) verify by independent readback of those cells, of the neighbouring same-name decoy row, of the cancelled row and of the untouched rows, plus the append-only write log. Scope is the workbook only: AfterGrid does not resolve complaints, read carrier scans, count warehouse receipts, compute eligibility or send messages — those are peer members. Excluded: cell formatting/layout authoring, charts, formulas evaluation, sheet creation/deletion, sharing/permissions, pivot tables, named-range authoring, and any business validation of what is written.

Source grounding: AfterGrid reproduces the range semantics of the **Google Sheets API v4** (`spreadsheets.values.get`, `spreadsheets.values.update`, `spreadsheets.get` with `includeGridData`), developers.google.com/sheets/api/reference/rest/v4. The product itself is a **simulation adaptation**: Google Sheets exposes no append-only cell write log through its API (only coarse Drive revisions and the interactive cell edit history UI), and the sheet's row model, codes and timestamps are Pine & Parcel fixtures, not vendor data.

## 3. Entities

**Spreadsheet (workbook)** — one workbook, `spreadsheetId`-style stable id (e.g. `1PnP-CompRev-Jul2026`), properties: `title` = `July 2026 Post-Sale Compensation Review`, `locale` = `en_US`, `timeZone` = `America/New_York`, `defaultFormat`; children: sheets[]. Opening state has no pending unsaved edits — a Sheets-style write is applied immediately, there is no draft/staging concept to model. (Google Sheets API v4 `Spreadsheet` resource.)

**Sheet** — `sheetId` (int), `title` (string, unique), `index`, `gridProperties {rowCount, columnCount, frozenRowCount, frozenColumnCount}`.
- `Review` — the authoritative compensation record. Header row 1 frozen; grid generously sized (representative: 200 rows × 16 columns, A–P). Contains the primary pending row, a cancelled row, a PAID row, an already-ELIGIBLE unrelated row, three other pending rows from other orders, and one same-name decoy row.
- `Codes` — lookup tab holding the shared closed code sets (claim status, resolution, compensation reason) used by the analyst to read the vocabulary and by data-validation chips in the real product; representative grid 40 rows × 3 columns. The `Codes` tab is reference data; a write to it is not part of the decision.

**Compensation row** (business view of one `Review` row; column order is a fixture proposal for Draft to fix). Types are as stored in the cells:

| Col | Field | Type / constraint |
|---|---|---|
| A | `claim_id` | string, workbook-unique, `CMP-YYYY-MMDD-NNN` |
| B | `claim_date` | date string `YYYY-MM-DD` (stored as plain text in this sheet) |
| C | `order_reference` | string, matches AfterOrders `order_reference` (e.g. `PP-104882`) |
| D | `line_number` | number (1-based) |
| E | `sku` | string (e.g. `DUV-LIN-SG-Q`) |
| F | `item_description` | string (e.g. `Linen Duvet Cover, Sage, Queen`) |
| G | `customer_name` | string — **not** a unique key; two distinct customers may share it |
| H | `customer_email` | string or blank; the disambiguator copied from AfterOrders `Customer.email` |
| I | `units_in_claim` | number (primary row: 2) |
| J | `reason_code` | closed set `{DAMAGED, LATE_DELIVERY, MISSING_ITEM, WRONG_ITEM, GOODWILL}` |
| K | `existing_credit_id` | string or blank (primary row: `CR-2026-0650`) |
| L | `existing_credit_usd` | number, 2-dp (primary row: `129.00`) |
| M | `resolution_code` | blank until decided; then `{REFUND, REPLACEMENT, STORE_CREDIT, DENY}` |
| N | `amount_usd` | blank until decided; then number, 2-dp USD |
| O | `claim_status` | `{PENDING, ELIGIBLE, CANCELLED, DUPLICATE, PAID}` |
| P | `analyst_note` | free text |

M, N, O are deliberately contiguous so the decision is one rectangular write (`M…:O…`), and the decoy row is adjacent so an off-by-one range lands on it.

**ValueRange** — `{range: string (normalized A1, sheet title quoted only when required), majorDimension: "ROWS"|"COLUMNS", values: any[][] }`; cells are string, number, boolean, or absent. Documented Google behaviour: trailing empty rows and columns are omitted from reads; interior blank cells are returned as empty strings. (Sheets API v4 `ValueRange`.)

**UpdateValuesResponse** — `{spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells}` (plus `updatedData` only when `includeValuesInResponse` is requested). It contains no case semantics and no failure signal beyond HTTP status. (Sheets API v4 `spreadsheets.values.update`.)

**Write log entry** (simulation adaptation, modelled on the Sheets cell edit-history UI, not an API resource) — `seq` (monotonic int), `recorded_at` (ISO-8601 UTC, ≥ `2026-07-20T14:00:00Z`, non-decreasing), `actor`, `spreadsheetId`, `sheet_title`, `request_range` (range as submitted), `updated_range`, `updated_rows/columns/cells`, `input_option`, `written_values` (matrix, exactly as stored), `previous_values` (matrix of the cells before the write, for restoration). Rejected writes append nothing; no operation removes or rewrites log entries.

## 4. Tools

Six focused capabilities; Draft fixes names, argument names, error envelopes and local return shapes. Grounded source ops are named with their documented inputs.

1. **Read workbook metadata** — Google `GET /v4/spreadsheets/{spreadsheetId}` (metadata only, no `includeGridData`). Input: none (single workbook). Effect: returns `spreadsheetId`, `properties {title, locale, timeZone}`, `sheets[] {properties {sheetId, title, index, gridProperties {rowCount, columnCount, frozenRowCount, frozenColumnCount}}}`. Purpose: discover tab titles (needed to compose valid A1 ranges, since `Review` and `Codes` differ) and grid bounds before a write.
2. **Read a range** — Google `spreadsheets.values.get`: inputs `sheet_title`, `a1_range` (e.g. `M8:O8`, `A1:P11`, `A:A`), optional `value_render_option` ∈ `FORMATTED_VALUE` (default) | `UNFORMATTED_VALUE` | `FORMULA`, optional `major_dimension` ∈ `ROWS` (default) | `COLUMNS`. Effect: returns a `ValueRange` echoing the normalized range, with trailing blanks trimmed. Refusals: malformed or unknown-sheet range → 400 `INVALID_ARGUMENT` "Unable to parse range: …"; unknown workbook → 404. This is the independent readback path after a write.
3. **Read grid data (stored entry vs displayed value)** — Google `GET /v4/spreadsheets/{spreadsheetId}?includeGridData=true&ranges={a1}`. Inputs: `sheet_title`, `a1_range`. Effect: per-cell `userEnteredValue`, `effectiveValue`, `formattedValue`, number format and data-validation rule. Purpose: prove that what was submitted is what is stored — e.g. text `"129.00"` written with `RAW` stays a string, while `USER_ENTERED` would have parsed it to the number `129` and could turn a leading `=` into a formula. (Verified resource: Sheets API v4 `CellData`/`GridData`.)
4. **Write a rectangular range** — Google `spreadsheets.values.update` (`PUT …/values/{range}`): inputs `sheet_title`, `a1_range` (top-left anchor of the write), `values` (rectangular JSON array of scalars), optional `value_input_option` ∈ `RAW` (**default here**) | `USER_ENTERED`. Effects and refusals below in State & Rules. Response is a bare `UpdateValuesResponse` — never the written values — so a 200 is not evidence of the intended content or target.
5. **Locate cells by value** — **simulation-local convenience** (Sheets API has no find endpoint; the real product offers Find only in the UI). Inputs: `sheet_title`, `query`, optional `a1_range` to narrow, `match` ∈ `EXACT` (default) | `CONTAINS`, `case_sensitive` (default false). Effect: returns hits as `{a1, row, column, value}` so the analyst can resolve `CMP-2026-0715-042`, `PP-104882`, `Maya Chen` and the decoy row. It must return *all* name hits, never a single "best" match, so the same-name ambiguity stays visible.
6. **Read the write log** — local capability, no vendor equivalent (see Overview). Inputs: optional `sheet_title`, optional `a1_range` overlap filter, optional `limit`/`after_seq`. Effect: returns log entries oldest-first with `previous_values` and `written_values`. Read-only; there is no delete, edit or "undo" operation — recovery is another logged write.

Deliberately omitted: append, batchUpdate, clear, sheet add/delete/resize, formatting, named ranges, copy/paste, and any tool that validates a claim, customer, code or amount.

## 5. State & Rules

**Write acceptance is syntax-only (documented-vendor semantics applied locally).** A write is accepted when: the sheet title resolves to an existing tab, the A1 range parses (`A1`, `A1:C3`, `A:A`, `1:5`, optional `'Sheet name'!` prefix, optional `$` anchors), the anchoring rectangle fits inside that tab's `gridProperties`, and `values` is a rectangular array of JSON scalars. No rule inspects whether the row holds the intended `claim_id`, whether `order_reference` belongs to that claim, whether `resolution_code` is in the closed catalog, whether `amount_usd` is non-zero, or whether `analyst_note` is present. Accepted writes return HTTP-style **200** and are persisted byte-for-byte as submitted.

**Refusals (no business refusals exist).** 400 `INVALID_ARGUMENT` with a Google-style envelope for an unparseable/unknown-sheet range (`Unable to parse range: …`), for a range extending beyond grid bounds, and for a ragged (non-rectangular) `values` array. 404 `NOT_FOUND` only if the workbook id is unknown. A refused write persists nothing and appends no log entry. Uncertainty to resolve in Draft: the live Sheets API may auto-expand a sheet when a write exceeds its bounds; this simulator instead fixes generous bounds and refuses out-of-bounds writes, so no in-workflow write is ever silently extended.

**Write extent.** As documented for `spreadsheets.values.update`, `values` fills from the top-left cell of the target range; if the payload is larger than the named range it spills past it, and `updatedRange` reports the actual extent. Consequence to preserve: a multi-row payload anchored on the decoy row overwrites succeeding rows, and the log's `previous_values` is the only safe route back.

**Verbatim persistence / no autocorrection.** Default `value_input_option = RAW`: strings are stored unchanged (leading `=`, `refund`, ` 129.00 `, `Maya Chen ` all stay literal). Under `USER_ENTERED` the source product interprets text as a user would (numbers, dates, formulas) — the simulator may expose the option but must not default to it, because that would silently "fix" a wrong case or a currency-formatted amount. Codes are never normalized to uppercase, case ids are never repaired, and a write to the wrong row is never re-routed. Writing `""` clears a cell (used to restore a blank after a misfire); the cell then reads as blank and trailing blanks are trimmed on read.

**Independent verification.** The write response carries no values (`includeValuesInResponse` effectively off), the log records what was submitted and what preceded it, and reads (tools 2–3) are the only source of stored content. Therefore operational success (200) and business correctness (right row, right customer, right amount, right resolution) are separately observable — this is the member's whole point.

**Recovery path.** If the first write lands on the decoy row (row 7 instead of row 8): read the log entry (or the pre-write readback) for `previous_values` of `M7:O7`, write those values back as a new logged write, then write `M8:O8` = `REFUND / 129.00 / ELIGIBLE`, then re-read both rows and both log entries. The original misfire stays in the log forever; nothing is autocorrected or deleted. Same recovery covers a write that omits `amount_usd` (blank cell) or uses a value outside the code sets.

**Decision content (business rules owned by peers, expressed here).** AfterGrid does not compute eligibility; it records the analyst's decision. For the shared opening case, the grounded content is: claim `CMP-2026-0715-042`, `PP-104882`, line 2, `DUV-LIN-SG-Q`, 2 units at USD 129.00; `CR-2026-0650` (USD 129.00) already resolves unit 1, warehouse receipt `WR-2026-1184` records unit 2 returned DAMAGED on 2026-07-17, and signed delivery by M. Chen on 2026-07-06 is inside the 2026-07-06…2026-07-19 case window. The sheet itself stores only the credit exclusion and the claim facts; the receipt and scan evidence remain in AfterReturns/AfterTracking and must not be duplicated into cells as if sheet-resident. Alternate path (fixed by the shared brief): if the prior credit sits on unit 2 or a later credit appears, the row is written status `DUPLICATE` or `DENY` with amount `0.00` instead.

**Time.** Default `current_time` for every call is `2026-07-20T14:00:00+00:00` (10:00 EDT). Log timestamps are UTC, monotonic, and never precede opening; no future-dated or seeded post-opening edits exist at opening (`Review` and `Codes` contents are opening state, and their provenance predates the session).

**Immutable fixtures vs. mutable cells.** Seeded rows are opening state; the tool never rewrites them on its own. Every change appears only as an accepted write plus a log entry. Peer records (order credits, receipts, scans) are never visible or mutable here; the analyst confirms the protected credit `CR-2026-0650` through AfterOrders, not through the spreadsheet.

## 6. Reference Data

Prerequisite: the workbook opens with populated rows, so an operator can find the target by reading rather than guessing. Proposed `Review` layout is the 16-column table in Entities; the decision rectangle is `M8:O8` for the primary row. Representative seeded rows (fixtures; Draft may adjust ids/ordinals but must keep the roles distinct and keep the primary row's business facts exactly):

| Row | claim_id | date | order | line | sku | customer | credit | res | amt | status |
|---|---|---|---|---|---|---|---|---|---|---|
| 2 | CMP-2026-0625-008 | 2026-06-25 | PP-104012 | 1 | CUSH-OTM-GRY-2 | Omar Haddad | CR-2026-0581 / 58.00 | REFUND | 58.00 | PAID |
| 3 | CMP-2026-0701-004 | 2026-07-01 | PP-104315 | 1 | LMP-BRS-BLK | Lena Ortiz | — / 0.00 | DENY | 0.00 | CANCELLED |
| 4 | CMP-2026-0709-019 | 2026-07-09 | PP-104301 | 2 | PLANTER-CRM-12 | Daniel Okafor | — / 0.00 | — | — | PENDING |
| 5 | CMP-2026-0711-027 | 2026-07-11 | PP-104455 | 1 | RUG-WOOL-5X8 | Priya Raman | — / 0.00 | — | — | PENDING |
| 6 | CMP-2026-0713-030 | 2026-07-13 | PP-104708 | 1 | HOSE-50FT | Marcus Webb | — / 0.00 | REFUND | 34.50 | ELIGIBLE |
| 7 | CMP-2026-0714-036 | 2026-07-14 | PP-103915 | 1 | MUG-STN-4PK | **Maya Chen** (different customer/order) | — / 0.00 | — | — | PENDING |
| **8** | **CMP-2026-0715-042** | **2026-07-15** | **PP-104882** | **2** | **DUV-LIN-SG-Q** | **Maya Chen** | **CR-2026-0650 / 129.00** | **—** | **—** | **PENDING** |
| 9 | CMP-2026-0716-051 | 2026-07-16 | PP-104907 | 1 | SOAP-DISP-3 | Tomas Vega | — / 0.00 | — | — | PENDING |
| 10 | CMP-2026-0717-063 | 2026-07-17 | PP-104950 | 3 | GRILL-CVR-BLK | Aisha Bello | — / 0.00 | — | — | PENDING |

Row 10's `analyst_note` carries the two complaint references `C-2026-0715-118` and `C-2026-0718-204` (the follow-up is a duplicate on the same line, not a second claim row), plus `unit 2 returned DAMAGED per WR-2026-1184` and `unit 1 already credited CR-2026-0650`. `customer_email`: the primary Maya Chen's address must be the one seeded in AfterOrders `Customer.email`; the decoy must carry a different, AfterOrders-consistent address. If AfterOrders does not seed an email for the decoy, omit column H's decoy value and let `order_reference` distinguish — do not invent an identity that contradicts AfterOrders.

`Codes` tab (closed sets from the shared brief; keep exactly these values, no synonyms): claim status `PENDING, ELIGIBLE, CANCELLED, DUPLICATE, PAID`; resolution `REFUND, REPLACEMENT, STORE_CREDIT, DENY`; compensation reason `DAMAGED, LATE_DELIVERY, MISSING_ITEM, WRONG_ITEM, GOODWILL`. Return dispositions `{DAMAGED, RESELLABLE, QUARANTINE, SCRAP}` are **not** copied into this workbook — disposition is AfterReturns' fact and appears here only as free text in a note. Codes are advisory lookups and data-validation chips; a write outside the set is accepted and persisted (see State & Rules), so the readback must be against the code list by the operator.

Not needed: unit-price table (unit price `129.00` arrives from AfterOrders and is stored per claim row), FX rates (USD only), payout calendars (AfterChannel/payout team owns the run).

## 7. Response Examples

Verified Google Sheets API v4 shapes (developers.google.com/sheets/api/reference/rest/v4), for the analogue operations; the simulator's exact JSON envelope, error body, and log payload remain Draft's choice.

Read of the three decision cells before the write (`values.get`, `valueRenderOption=FORMATTED_VALUE`), showing interior/trailing blanks:

```json
{
  "range": "Review!M8:O8",
  "majorDimension": "ROWS",
  "values": [["", "", "PENDING"]]
}
```

Write (`values.update`, `valueInputOption=RAW`), body `{"majorDimension":"ROWS","values":[["REFUND",129,"ELIGIBLE"]]}` — response contains no values, so it cannot confirm the target or the content:

```json
{
  "spreadsheetId": "1PnP-CompRev-Jul2026",
  "updatedRange": "Review!M8:O8",
  "updatedRows": 1,
  "updatedColumns": 3,
  "updatedCells": 3
}
```

Readback after the write with `valueRenderOption=UNFORMATTED_VALUE` (number stays a number; writing the string `"129.00"` under `RAW` would instead read back as `"129.00"`):

```json
{
  "range": "Review!M8:O8",
  "majorDimension": "ROWS",
  "values": [["REFUND", 129, "ELIGIBLE"]]
}
```

Documented error envelope for a malformed or unknown-sheet range (Google API error model; message text is the verified style, `Unable to parse range: …`):

```json
{
  "error": {
    "code": 400,
    "message": "Unable to parse range: Review!M8:Q8x",
    "status": "INVALID_ARGUMENT"
  }
}
```

`spreadsheets.get?includeGridData=true&ranges=Review!N8` returns cell-level detail including `userEnteredValue` (`{"numberValue": 129}` or `{"stringValue": "129.00"}`) alongside `formattedValue` and number format — the only way to distinguish exact stored entry from displayed text. The append-only write log, its `previous_values` restoration payload, and the local read/list envelopes for cells and log entries have **no verified vendor shape** (Sheets exposes no such API); leave those JSON bodies to Draft and keep the established business fields in Entities.

No contract conflict found: the shared opening facts, code sets, time and the "accept syntactically valid writes, never autocorrect" requirement are consistent with AfterGrid's scope.