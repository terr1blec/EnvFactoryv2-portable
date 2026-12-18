1. **Direction**
GrantGrid is the grant finance coordinator's reconciliation workbook — a general two-dimensional spreadsheet (`FY26 Sponsored Expense Reconciliation`, tab `June 2026`) in which the operator records the reconciled result of claim EXP-2026-06-014 (status, approved total, excluded total, ledger posting reference, reconciliation date) on exactly the intended row, and can independently prove which cells changed, what they held before, and that pending, cancelled, same-name decoy and unrelated rows were left intact.

2. **Overview**
The operator is Rina Patel, grant finance coordinator in Northbridge Research Institute's Office of Sponsored Programs (Ithaca, New York; America/New_York; USD; opening instant 2026-07-20T14:00:00Z = 10:00 EDT). GrantGrid is used twice in the shared workflow: first as the downstream consumer of the GrantLedger posting (the posting reference and the claim-level approved/excluded totals are written into the June row), and second as the upstream supplier for the GrantFinanceMail notice (the reconciled row's claim reference and totals). No public vendor API can be named for "Northbridge's reconciliation workbook": GrantGrid is a fictional internal workbook, and its range read/write semantics are modelled on the documented **Google Sheets API v4 `spreadsheets.values`** resource (A1 notation, `majorDimension`, `valueInputOption`, `ValueRange`, `UpdateValuesResponse`, Google API error envelope), with **Microsoft Graph Excel `workbook/worksheets/{name}/range(address=...)`** used only as a secondary cross-check for address/value semantics. Anything beyond those documented semantics — per-cell prior-value write log, "wrong row still returns 200" as an explicit contract, and the seeded tab contents — is a simulator adaptation for this fictional institution, labelled as such below. Excluded from scope: worksheet creation/deletion, formatting, formulas and recalculation, `append` (which performs insertion/table matching), Drive sharing/permissions, and any grant, invoice or rule decision (those belong to the sibling members).

3. **Entities**
- **Workbook** (`workbookId`, `title` = `FY26 Sponsored Expense Reconciliation`, `locale`, `timeZone` = `America/New_York`, `currency` = `USD`, `sheets[]`). Fictional internal artefact; the shape mirrors Google Sheets `Spreadsheet` (id, properties, sheets with `properties.sheetId`, `properties.title`, `properties.index`, `properties.gridProperties.rowCount/columnCount`) — Sheets API v4 `spreadsheets.get`.
- **Sheet (tab)** (`sheetId`, `title` = `June 2026`, `index`, `gridProperties {rowCount, columnCount}`). The single tab this environment serves. Tab titles with spaces must be single-quoted in A1 notation (`'June 2026'!A2:J7`) — documented Google Sheets A1 notation rule.
- **Cell range / `ValueRange`** (`range`, `majorDimension` ∈ {`ROWS`, `COLUMNS`}, `values`: array of arrays; cell value = string | number | boolean | null). Documented Sheets `ValueRange`: values are always nested arrays; with `majorDimension=ROWS` the outer array is rows. Reads trim trailing empty rows/columns at the edge of the requested range, and individual rows may be shorter than the widest row (ragged) — documented Sheets behaviour.
- **Worksheet row (business view, simulator-local)** — the same tab row interpreted by the operator. Consequential columns for this workflow (order/letters left to Draft, but the semantic set is fixed by the workflow): claim reference (the shared key `EXP-2026-06-014`), investigator/client name, period start, period end (business dates, America/New_York, text), reconciliation status text (`PENDING` / `CANCELLED` / `RECONCILED` as written by operators — Grid does not validate this vocabulary), approved total (USD to the cent), excluded total (USD to the cent), ledger posting reference (opaque text copied from GrantLedger's `posting_reference`, never generated or parsed here), reconciliation date, notes. Grid stores these as text; it computes no totals.
- **Write log entry (simulator-local, no Sheets equivalent)** — `entryId`, `sheetTitle`, `requestedRange` (exactly as submitted, including quoting), `valueInputOption`, `updatedRange`, `dataDimensions {rows, columns}`, `updatedCells`, per-cell `{row, column, address, priorValue, newValue}`, `writtenAt` (RFC 3339 instant), `status` (= 200). The Google Sheets API exposes *revision history* only through Drive `revisions.list` (revision ids and timestamps, not per-cell prior values), so per-cell prior values are a simulation adaptation serving the brief's restoration requirement.

4. **Tools** (capabilities and grounded source operations; local names/signatures/envelopes left to Draft)
- **Workbook/tab structure read** — grounded in Sheets `spreadsheets.get` (fields=`sheets.properties`): returns workbook identity plus each tab's title, index and `gridProperties.rowCount/columnCount`. Needed because a write outside the grid is a refusal (see State & Rules), and because the operator must address `June 2026` explicitly rather than assume the active tab.
- **Rectangular range read** — grounded in Sheets `spreadsheets.values.get`: inputs are tab title + A1 range, optional `majorDimension` (default `ROWS`), optional `valueRenderOption` (`UNFORMATTED_VALUE` for exact stored values, `FORMATTED_VALUE` for display, `FORMULA` to see a stored formula string). Effect: none (read-only). Needed to locate the row whose claim reference is `EXP-2026-06-014` (Grid offers no row search — see the no-row-matching rule), to read the pre-write baseline of the whole block including decoys, and to read back the changed rectangle after the write.
- **Rectangular range write** — grounded in Sheets `spreadsheets.values.update`: inputs are tab title + A1 range + a 2-D `values` array + `valueInputOption` (this workflow uses RAW semantics only). Documented effect: "the values are written to the range, replacing any existing values"; the response reports `spreadsheetId`, `updatedRange`, `updatedRows`, `updatedColumns`, `updatedCells` and `updatedData`. Google documents no business-content validation and no row matching for this call — it writes whatever values to whatever coordinates — which is exactly the brief's requirement. Refusals are syntactic only: malformed/unparseable range → HTTP 400 `INVALID_ARGUMENT` ("Unable to parse range: …"); range beyond the tab's grid → HTTP 400 (`Range … exceeds grid limits`); unknown tab title → HTTP 404.
- **Write-log read** — simulation adaptation: returns entries newest-first with filters (tab title, entry id cursor / since instant, optional row-window overlap, limit), including `priorValue` per touched cell. Needed for the failure path (identify which rectangle was hit, recover prior values) and for the independent proof that the unintended write happened and was restored. Must not restore anything itself: recovery re-uses the write tool with the logged prior values so the corrective edit is itself logged.
- Deliberately not offered: row/cell de-duplication, `values.append` (it performs table detection and insertion — an autocorrect behaviour the brief forbids), formula evaluation, `values.clear` as a separate verb (an empty-string RAW write, or restoring prior values, covers the needed cases), formatting, and any cross-member lookup (Grid cannot check that a posting reference exists in GrantLedger, that `1,657.60` equals the ledger's approved total, or that `2026-07-20` is a business date).

5. **State & Rules**
- **Addressing is purely positional.** Every read/write names a tab title and an A1 rectangle (`'June 2026'!E2:I2`, `A2:J7`, single cell `B2`). Nothing inspects column values: a write to a pending row, a cancelled row, a same-name decoy row or the wrong tab is applied exactly as asked. Sourced from Sheets A1 notation and `values.update` semantics; the "returns 200 even for the wrong existing row" contract is the brief's explicit choice and is consistent with that documentation.
- **Exact persistence (RAW).** With RAW `valueInputOption`, Sheets does not parse the input as a number, date or formula; the submitted text is stored as submitted. Therefore: `1,657.60` and `1657.60` are different stored strings and neither is normalized to a number; `EXP-2026-06-014` is never retyped, trimmed or case-folded; a leading `=` is stored as text under RAW rather than becoming a formula (USER_ENTERED parsing is explicitly out of scope for this environment, because Grid must not recalculate). Consequence for Draft: JSON strings must round-trip byte-identically through write → read with `UNFORMATTED_VALUE`; JSON numbers, if accepted, are stored as numbers and may be formatted for display on read, so the proof-of-record read should use the unformatted option or text values.
- **Rectangular write semantics.** Only the addressed rectangle changes; every cell outside it keeps its prior value (this is what makes "decoy, cancelled, pending and unrelated rows still hold prior values" checkable). When the supplied `values` block is smaller than the requested range, the applied area is clamped to the data dimensions (`updatedRange`/`updatedRows`/`updatedColumns` reflect the data, not the request) — documented Sheets behaviour. Ragged rows and omitted trailing cells are allowed; rows may be shorter than the request width.
- **No business validation, by design.** Grid never checks: that the row's claim reference matches the key from GrantFinanceMail; that the status text is in any vocabulary; that approved + excluded equals the claim total (2,773.00); that the approved total equals GrantLedger's; that the posting reference exists; that the reconciliation date is 2026-07-20; or that "no private invoice detail" appears in any cell it accepts. A syntactically valid write always returns HTTP-style 200 and is persisted exactly.
- **Refusal boundary (the only 4xx cases).** Unparseable A1 range (missing tab, unbalanced quotes, non-rectangular token, descending rectangle such as `B7:A2` — see uncertainty note) → 400 `INVALID_ARGUMENT`; rectangle outside the tab grid → 400 grid-limit error; unknown tab title → 404. These are prerequisite-discovery signals for the operator, not business exclusions. *Uncertainty:* real Sheets may normalize some reversed ranges and is lenient about some quoting; the simulator may pick either behaviour but must state it, and must not use range errors to encode eligibility.
- **Last write wins; history is append-only.** Re-writing a cell replaces its value and appends a new write-log entry preserving the value it replaced; repeated identical writes are not deduplicated (adaptation: Sheets itself offers last-write-wins plus revision history, not a per-cell change log).
- **Correction and recovery path.** Wrong-row write → read the write log for that rectangle → re-write the logged `priorValue`s to the same rectangle (restoring decoy/cancelled/pending rows exactly as they were) → write the intended row (`EXP-2026-06-014`). The erroneous entries stay in the log as evidence; Grid never silently reverts, never "moves" a write to a different row, and never blanks rows on its own.
- **Dates and time.** Reconciliation date is written as text: the business date `2026-07-20` in America/New_York (the operator supplies it; Grid derives nothing from `current_time` and does no date arithmetic). Sheet-level `timeZone`/`currency` are display metadata only. Write-log `writtenAt` is an RFC 3339 instant consistent with the shared opening instant 2026-07-20T14:00:00Z; Grid does not enforce ordering beyond entry sequence.
- **Money.** USD to the cent, compared nowhere inside Grid; no rounding, no currency symbol normalization (`USD 1,657.60`, `1,657.60` and `1657.6` are three distinct stored strings).
- **Opening state.** At 2026-07-20T14:00:00Z the June tab contains a header row plus the eligible current-claim row in `PENDING` with blank totals/posting reference/reconciliation date, alongside pending, cancelled, same-name decoy and unrelated rows that already hold values. No `RECONCILED` value, approved/excluded total or posting reference exists for `EXP-2026-06-014`, and the write log is empty. The expected post-workflow content of that row (from the shared facts, for Draft to use as the target of the write, not as a seeded value): status `RECONCILED`, approved total 1,657.60 USD, excluded total 1,115.40 USD (800.00 over-cap Conference Registration + 220.00 rejected + 95.40 incomplete), GrantLedger's opaque posting reference, reconciliation date 2026-07-20.

6. **Reference Data**
Static/lookup values needed to address and read the tab:
- Tab title: `June 2026` (within workbook `FY26 Sponsored Expense Reconciliation`); A1 references to it must be quoted because of the space.
- Header row (row 1) defines the column meanings Draft assigns; representative set: `Claim Reference`, `Investigator`, `Period Start`, `Period End`, `Reconciliation Status`, `Approved Total (USD)`, `Excluded Total (USD)`, `Ledger Posting Reference`, `Reconciliation Date`, `Notes`. Grid treats the header as ordinary text cells — it does not "know" column meanings.

Representative seeded data rows (fictional, dated to the opening state; the exact row numbers and any additional decoys are Draft's choice, and all of these are ordinary cells, not validated catalogues):

| Row | Claim Reference | Investigator | Period | Status | Approved | Excluded | Posting Ref | Recon. Date |
|---|---|---|---|---|---|---|---|---|
| 2 | `EXP-2026-06-014` | Dr. Maya Chen | 2026-06-01 → 2026-06-30 | `PENDING` | (blank) | (blank) | (blank) | (blank) |
| 3 | `EXP-2026-06-041` | Dr. Maya Chen | 2026-06-01 → 2026-06-30 | `PENDING` | (blank) | (blank) | (blank) | (blank) |
| 4 | `EXP-2026-05-021` | Dr. Maya Chen | 2026-05-01 → 2026-05-31 | `CANCELLED` | (blank) | (blank) | (blank) | (blank) |
| 5 | `EXP-2026-07-003` | Dr. Priya Raman | 2026-07-01 → 2026-07-31 | `PENDING` | (blank) | (blank) | (blank) | (blank) |
| 6 | `EXP-2026-04-008` | Dr. Alan Whitfield | 2026-04-01 → 2026-04-30 | `RECONCILED` | `980.00` | `0.00` | `GL-2026-04-008` (illustrative text) | `2026-05-06` |
| 7 | `EXP-2026-06-019` | Dr. Sofia Marquez | 2026-06-01 → 2026-06-30 | `PENDING` | (blank) | (blank) | (blank) | (blank) |

Rows 3–4 are the same-investigator / same-window decoys and the cancelled row; rows 5–7 are pending and unrelated rows with prior values that must survive the workflow. The only shared business key is the claim reference `EXP-2026-06-014` (also the required reference in the finance email body); the posting reference is peer-owned text supplied by GrantLedger (`posting_reference`) and must be stored verbatim, not synthesized.

7. **Response Examples**
No wire examples for GrantGrid were supplied in the shared contract (the contract fixes business facts, not payloads), and no vendor publishes this workbook's API. The shapes below are the **documented Google Sheets API v4 shapes** the simulator's range semantics should follow, with the local envelope, write-log entries, seeded rows, pagination and error message text left to Draft.

`spreadsheets.values.get` (documented response; default `valueRenderOption=FORMATTED_VALUE`):
```json
{
  "range": "'June 2026'!A2:E4",
  "majorDimension": "ROWS",
  "values": [
    ["EXP-2026-06-014", "Dr. Maya Chen", "2026-06-01", "2026-06-30", "PENDING"],
    ["EXP-2026-06-041", "Dr. Maya Chen", "2026-06-01", "2026-06-30", "PENDING"],
    ["EXP-2026-05-021", "Dr. Maya Chen", "2026-05-01", "2026-05-31", "CANCELLED"]
  ]
}
```
Note the documented quirks to preserve: `range` echoes the (possibly normalized) requested range, `values` is nested arrays with no keys, and ragged/trailing-empty content is trimmed.

`spreadsheets.values.update` (request `valueInputOption: "RAW"`, then documented `UpdateValuesResponse`):
```json
{
  "spreadsheetId": "wb-fy26-sponsored-expense-reconciliation",
  "updatedRange": "'June 2026'!E2:I2",
  "updatedRows": 1,
  "updatedColumns": 5,
  "updatedCells": 5,
  "updatedData": {
    "range": "'June 2026'!E2:I2",
    "majorDimension": "ROWS",
    "values": [["RECONCILED", "1657.60", "1115.40", "<ledger posting reference>", "2026-07-20"]]
  }
}
```
`updatedData` is documented as optional in the schema; whether Draft returns it is a local choice, and if returned it must echo exactly what was stored, not a normalized form.

Documented-style refusal (syntactic only), Google API error envelope:
```json
{
  "error": {
    "code": 400,
    "message": "Unable to parse range: 'June 2026'!A2:",
    "status": "INVALID_ARGUMENT"
  }
}
```
Grid must have no 4xx path for "wrong row", "reference mismatch", "wrong recipient equivalent" or "missing business fields": those return 200 and are persisted, with the mismatch discoverable only by reading the row and the write log.