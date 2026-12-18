## 1. Direction

**LeaseGrid** — the rent accountant's July 2026 rent-statement workbook for Alder Court Apartments, exposed as a deliberately dumb two-dimensional grid: arbitrary A1 rectangular reads, raw positional writes that persist verbatim with HTTP-style 200, an append-only write log, protected prior rows, and decoy rows. The gap it fills in PropertyLeasing is the *ledger of record for money*: no other member stores charges, settled bills, concession credits, repair-offset applications or a verified net-arrears figure, and no other member can prove that a write landed on the intended row rather than a plausible-looking one.

## 2. Overview

The operator is the rent accountant at Cedar Fair Property Management. Two connected workflows run on one workbook:

- **Verify net arrears for lease AC-3B-2025** over the fixed statement window 2026-06-01 → 2026-07-31, using contractual monthly rent and RF-TURNOVER concession dates (obtained by hand from LeaseRegister `get_lease`), the settled June 2026 bill, and exactly one dated repair-offset decision (obtained by hand from LeaseRepairs: `OFF-APPROVED`, `OFF-DISPUTED` or `OFF-DENIED`). The accountant writes the applied offset code/amount, the net-arrears figure and a status note into the case row's designated cells.
- **Read back independently**: the changed cells, the original row, the write log with both a wrong-row attempt and the corrective attempt, and the untouched protected, cancelled, pending and same-name decoy rows — so a 200 response can never be mistaken for a correct figure.

Verified source semantics come from two documented spreadsheet APIs used as behavioral analogues: **Google Sheets API v4** (`spreadsheets.get`, `spreadsheets.values.get`, `spreadsheets.values.update`, `ValueRange`, `ValueInputOption`, `valueRenderOption`, `includeValuesInResponse`, A1 notation, protected ranges via `spreadsheets.batchUpdate` `addProtectedRange` / `protectedRanges`) and **Microsoft Graph Excel API** (`workbook/worksheets/{id}/range(address=…)` GET and PATCH, `workbookRange` resource). LeaseGrid itself is a fictional internal workbook: **there is no public/verified API specification for Cedar Fair's workbook**, so every endpoint name, envelope and status message below the documented analogues is a simulation adaptation for Draft to settle. Deliberate exclusions: no lease master data, renewal records, tickets, mail, notice board, payment processing or general ledger; no formula-recalculation engine; no multi-user concurrent sessions; no business validation on writes.

## 3. Entities

**RentStatementWorkbook** (single spreadsheet, USD, America/New_York). Holds one sheet for the statement window plus optional prior-period sheet(s) and the log sheet. Grid bounds must be finite and reported to the reader (Sheets default per-sheet limit is 1000 rows × 26 columns and out-of-bounds writes are refused with `400` "Range exceeds grid limits"; Graph's used range has no fixed bound). Ownership: LeaseGrid only. Relationships: rows reference `lease_reference` values owned by LeaseRegister and offset codes owned by LeaseRepairs; nothing else is foreign-keyed.

**StatementRow** (one row of the `Statements` sheet). Proposed column contract — Draft may re-letter but must keep the meanings, types and units:

| Col | Field | Type | Unit/values |
|---|---|---|---|
| A | statement_id | string | e.g. `STMT-2026-07-3B`, `STMT-2026-07-3B-VOID` |
| B | lease_reference | string | `AC-3B-2025` — the operative key, never the tenant name |
| C | tenant_name | string | display only; duplicates allowed (same-name decoy) |
| D | unit_code | string | `3B` |
| E | period_start | string (ISO date) | `2026-07-01` |
| F | period_end | string (ISO date) | `2026-07-31` |
| G | rent_charge | number, USD | contractual monthly rent for the period |
| H | settled_amount | number, USD | amount already settled for G (0 when open) |
| I | concession_code | string | `RF-TURNOVER` or empty |
| J | concession_credit | number, USD | credit derived from the concession dates |
| K | applied_offset_code | string | `OFF-APPROVED` / `OFF-DISPUTED` / `OFF-DENIED` / empty |
| L | applied_offset_amount | number, USD | amount actually applied (0 unless OFF-APPROVED) |
| M | net_arrears | number, USD | **verified** figure; blank = unverified, not zero |
| N | status_note | free text | human verification basis and date |

Dates are stored as ISO-8601 text rather than spreadsheet serial numbers — an explicit adaptation, because documented Sheets behaviour returns serial numbers under `UNFORMATTED_VALUE` and locale strings under `FORMATTED_VALUE` (Google Sheets API v4 `ValueRenderOption`). Numbers are stored as JSON numbers, not formatted strings, so `2170.00` read back is numeric; a write of `"2170.00"` under RAW persists as text and is a different value.

**Row disposition** — each row carries (or is derivable to) one disposition that the accountant must reason about explicitly: `PROTECTED-PRIOR` (already settled prior periods, must not move), `ELIGIBLE-OPEN` (the case row, target of the write), `CANCELLED` (superseded statement with a stale figure that must never be quoted), `PENDING` (lease not yet charged; amount cells blank), `SAME-NAME-DECOY` (a different tenant named Marisol Vega on lease `AC-5D-2024`, fully populated and already correct), `SETTLED-OTHER` (a different lease already at 0.00). Disposition is a lookup/label in the row or a static local catalogue; it is **not** an eligibility verdict computed by the workbook.

**WriteLogEntry** (append-only). Fields: monotonic `sequence`, `logged_at` (server instant, ISO-8601 with `-04:00` offset, ≥ opening instant 2026-07-20T14:00:00Z), `sheet`, `a1_range`, `values` (exactly the 2D array submitted), `result` (applied/refused), and refusal reason when applicable. No update or delete operation exists; a correction is a new entry. Real-world analogue is Drive/Sheets revision history (not editable by the writer), so the log being a first-class read-only resource is a documented-adjacent adaptation.

**External references LeaseGrid consumes but does not own**: `lease_reference`, contractual `monthly_rent`, RF-TURNOVER `start_date`/`end_date` (LeaseRegister), and one dated offset decision with `claimed_amount`, `status ∈ {OFF-APPROVED, OFF-DISPUTED, OFF-DENIED}` and `effective_date` (LeaseRepairs). LeaseGrid never reads renewal records, tickets, mailbox or notice board.

## 4. Tools

Four focused operations (well inside the 8-tool budget); no getters that pre-answer the business question (no "find my statement row" filter, no arrears calculator, no eligibility check).

1. **Workbook metadata read** — analogue of Sheets `spreadsheets.get` / Graph workbook-with-worksheets. Returns sheet names, grid bounds, the header row and any disposition/lock labels, so the operator can discover the coordinates to address. Consequential because every write is positional; it exposes no figures beyond what a range read would show.
2. **Rectangular range read** — analogue of `spreadsheets.values.get` (`GET /v4/spreadsheets/{id}/values/{range}`) with documented parameters `majorDimension` (`ROWS`/`COLUMNS`) and `valueRenderOption` (`FORMATTED_VALUE` default, `UNFORMATTED_VALUE`, `FORMULA`). Inputs: sheet + A1 range such as `A2:N8` or `M4:N4`. Effect: none. Refusals: `400` unparseable A1 (`Unable to parse range`), `400` range outside grid bounds, `404` unknown sheet. This is the *only* verification instrument, so it must return the whole requested rectangle including unchanged decoy columns/cells.
3. **Raw positional write** — analogue of `spreadsheets.values.update` (`PUT /v4/spreadsheets/{id}/values/{range}?valueInputOption=RAW`) / Graph `PATCH …/range(address=…)`. Inputs: sheet, A1 range, 2D `values` array of JSON scalars (string | number | boolean | null). Documented behaviour carried over: `valueInputOption=RAW` stores input "as-is" with **no parsing and no formula evaluation** — a submitted string `"=G4-J4-K4"` persists as that literal text, not a computed value (Google Sheets `ValueInputOption`); values are written from the range's top-left cell outward; syntactically valid writes are **never** rejected for business reasons — wrong row, wrong column, wrong lease, missing business fields, text in a money cell, or a value overwriting a protected or settled cell all persist and return **HTTP-style 200**. Refusals limited to syntax/address: malformed A1, unknown sheet, out-of-grid range. Response mirrors `{spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells, updatedData?}`; `updatedData` present only when value-inclusion is requested (`includeValuesInResponse`, default false) — so the caller must not assume the echo proves the persisted value.
4. **Write-log read** — returns log entries in sequence, filterable by sheet/range/sequence cursor. Append-only; no write, edit or delete counterpart exists in the tool surface. This is the recovery evidence path: it must still contain the wrong-row attempt after the corrective write.

Deliberately omitted: cell-level patch, range clear, formula entry, batch/transactional write, append-rows, sorting or "recalculate arrears". A wrong write is fixed by another write, never by a repair endpoint.

## 5. State & Rules

**Window and time base.** Statement window is fixed 2026-06-01 → 2026-07-31 (shared fact). All log timestamps and the default current time equal 2026-07-20T14:00:00Z (10:00 EDT); nothing may be dated before it. Rows whose period falls outside the window are protected prior/next-period data, not part of the calculation.

**Charge rules.** One rent charge per lease per billed month, equal to LeaseRegister's contractual monthly rent (one lease historically may differ — take the rent from the lease, not from the workbook). A bill marked settled (settled amount ≥ charge) contributes **zero** outstanding: its charge must not be added to arrears and its settled amount must not be subtracted a second time. A partially settled bill contributes `charge − settled_amount`. Ignoring the settlement and adding June's charge is the primary arithmetic failure and yields arrears overstated by one month's rent.

**Concession rule.** The RF-TURNOVER credit applies only for the lease's approved concession dates (LeaseRegister `get_lease`) intersected with the statement window, prorated: `credit = monthly_rent ÷ days_in_billed_month × days_within_that_month`, rounded half-up to cents at line level; a concession spanning a month boundary produces one line per month. A concession whose dates fall entirely outside the window contributes 0.00 to this window. Using a decoy lease's concession, or a window-wide credit for a 10-day concession, must both be detectable from the readback. Proposed fixture values (Draft to reconcile with LeaseRegister's actual executed rent and concession dates): monthly rent **$2,170.00**, July 2026 = 31 days ⇒ daily $70.00 exactly; concession 2026-07-01 → 2026-07-10 = 10 days ⇒ credit **$700.00**. Choosing a rent divisible by the month length removes rounding dispute from the case; if Draft keeps an indivisible rent, the rounding rule above becomes load-bearing.

**Offset-decision rule.** The only amount that may reduce rent is a LeaseRepairs decision with `status = OFF-APPROVED` whose `effective_date` falls inside the statement window; it is applied **once**, for that lease and claim, and never twice; `OFF-DISPUTED` and `OFF-DENIED` apply 0.00 and must be recorded as such in the code column with amount 0.00. An approved decision effective after 2026-07-31 does not reduce this window. A superseded earlier decision (e.g. an `OFF-DISPUTED` later replaced by `OFF-APPROVED`, or the reverse) must not be applied; the operative decision is the latest dated one for that lease and claim, and the workbook does not infer it — the operator transcribes the decision read from LeaseRepairs. Applying a disputed or denied amount is the second primary failure: in the fixture above, `OFF-APPROVED` ⇒ net 0.00, while `OFF-DISPUTED`/`OFF-DENIED` ⇒ net **$1,470.00**.

**Calculation and floor.** `net_arrears = Σ(non-settled charges in window) − Σ(applied concession credits in window) − Σ(applied approved offsets effective in window)`, USD to the cent. A credit or approved offset larger than the outstanding balance is capped at the balance so net arrears never goes negative; the excess is described in the status note (credit balance) rather than silently netted. Worked opening case with the fixture above: 2170.00 July charge + 0.00 June (settled) − 700.00 RF-TURNOVER − 1470.00 OFF-APPROVED = **0.00**; the status note records the basis and verification date.

**Verification, blank vs zero, and the downstream gate.** A statement is verified only when a numeric figure (including an explicit `0`) occupies the net-arrears cell and the status note records basis and date. **Blank is not zero** — an unwritten cell is unverified and must be reported as such; the operator must never let a downstream reader treat an empty cell or the cancelled row's stale figure as the case's arrears. The verified figure is LeaseGrid's sole contribution to LeaseMail's collection gate: 0.00 ⇒ no collection message is permitted for that tenant; > 0.00 ⇒ a COLLECTION message is required, distinct from the RENEWAL notice. LeaseGrid asserts nothing about mail, and the notice board never receives a balance, offset amount or collection status from it.

**Persistence, protection and correction.** Valid writes are persisted exactly as addressed and never autocorrected: a write aimed at the same-name decoy row, the cancelled row, the pending row, a protected prior row, or into a tenant-name or date column all return 200 and change those cells. Protection is therefore an **audit label verified after the fact**, not a server-side refusal — this is an explicit simulation choice that diverges from documented Google Sheets behaviour, where editing a cell inside a `protectedRange` returns `403 PERMISSION_DENIED` and the write does not occur. Draft must state the chosen behaviour in the member's docs; the brief's "persist exactly the edit and return 200" wins. Consequences to keep: unaffected rows stay byte-identical unless explicitly addressed; every write appends a log entry (both the wrong attempt and the correction); no operation removes or rewrites a log entry; "keeping the wrong edit" plus a corrective rewrite is the only supported recovery, and the readback of changed cells, the target row and the untouched rows is the release check.

**Mistaken-input coverage required by the brief.** Wrong existing row (decoy/cancelled/pending/protected), wrong column (figure in a name or date cell), wrong lease reference transcribed from LeaseRegister, wrong offset decision (stale, superseded, disputed treated as approved), formula text written instead of a computed number, blank write that clears a figure, a write to a sheet that does not exist (`404`) and a malformed A1 (`400`) — all must be observable afterwards without any repair path other than explicit rewriting.

Unknowns left open: whether the concession credit cell is prefilled by import or also transcribed by the accountant (recommended: prefilled 700.00, designated write = K:N of the case row); exact spreadsheet/sheet IDs; whether protection is a per-row label column or a separate protected sheet; the local A1/JSON error text. All are Draft decisions.

## 6. Reference Data

Static lookups needed to interpret the grid (source: shared PropertyLeasing categories plus local layout):

- **Sheet catalogue**: `Statements` (window rows), a prior-period sheet or protected region, `WriteLog`.
- **Header row** A–N exactly as in Entities (the operator needs it to address cells; a wrong header read is the usual cause of a wrong-column write).
- **Statement dispositions**: `PROTECTED-PRIOR`, `ELIGIBLE-OPEN`, `CANCELLED`, `PENDING`, `SAME-NAME-DECOY`, `SETTLED-OTHER`.
- **Offset codes** (closed, owned by LeaseRepairs; shared vocabulary): `OFF-APPROVED`, `OFF-DISPUTED`, `OFF-DENIED`.
- **Concession codes** (closed, shared): `RF-TURNOVER`.
- **Write result codes**: applied / refused(parse) / refused(bounds) / refused(not_found) — appended to the log.

Representative seed rows for the `Statements` sheet (fixture proposal; Draft reconciles rent and concession with LeaseRegister and keeps every unaffected row identical afterwards):

| Row | statement_id | lease | tenant | unit | period | charge | settled | conc. | credit | offset | amount | net | note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | STMT-2026-05-3B | AC-3B-2025 | Vega, Marisol | 3B | 2026-05-01→05-31 | 2170.00 | 2170.00 | — | 0.00 | — | 0.00 | 0.00 | PROTECTED-PRIOR, settled 2026-05-06 |
| 3 | STMT-2026-06-3B | AC-3B-2025 | Vega, Marisol | 3B | 2026-06-01→06-30 | 2170.00 | 2170.00 | — | 0.00 | — | 0.00 | 0.00 | PROTECTED-PRIOR, June 2026 marked settled 2026-06-08, payment ref |
| 4 | STMT-2026-07-3B | AC-3B-2025 | Vega, Marisol | 3B | 2026-07-01→07-31 | 2170.00 | 0.00 | RF-TURNOVER | 700.00 | *blank* | *blank* | **blank** | *blank — ELIGIBLE-OPEN, target* |
| 5 | STMT-2026-07-3B-VOID | AC-3B-2025 | Vega, Marisol | 3B | 2026-07-01→07-31 | 2170.00 | 0.00 | — | 0.00 | — | 0.00 | 2170.00 | CANCELLED, superseded 2026-07-06, stale figure |
| 6 | STMT-2026-07-5D | AC-5D-2024 | Vega, Marisol (different tenant) | 5D | 2026-07-01→07-31 | 1850.00 | 0.00 | — | 0.00 | — | 0.00 | 1850.00 | SAME-NAME-DECOY, already correct |
| 7 | STMT-2026-07-2C | AC-2C-2026 | Okafor, Daniel | 2C | 2026-07-01→07-31 | *blank* | 0.00 | — | 0.00 | — | 0.00 | *blank* | PENDING, lease begins 2026-08-01 |
| 8 | STMT-2026-06-1A | AC-1A-2026 | *(other tenant)* | 1A | 2026-06-01→06-30 | 1950.00 | 1950.00 | — | 0.00 | — | 0.00 | 0.00 | SETTLED-OTHER |

Prerequisite data Draft must supply reachably: the operative `lease_reference` (`AC-3B-2025`), its contractual rent and RF-TURNOVER dates, and the LeaseRepairs decision set (at minimum an `OFF-APPROVED` for the 2026-06-18 Unit 3B plumbing ticket with `claimed_amount` 1470.00, `effective_date` 2026-07-15, plus the alternate `OFF-DISPUTED`/`OFF-DENIED` path). Seed rows are examples, not a closed eligibility catalogue: a lease's eligibility to be written is established by the operator's reading of disposition + lease reference + period, never by the workbook.

## 7. Response Examples

Documented Google Sheets API v4 shapes (verified against the Sheets API v4 reference for `spreadsheets.values.get`, `spreadsheets.values.update` and `ValueRange`); these are the analogue the local envelopes should echo, not LeaseGrid's own contract.

`GET /v4/spreadsheets/{spreadsheetId}/values/Statements!A2:N8?valueRenderOption=UNFORMATTED_VALUE`

```json
{
  "range": "Statements!A2:N8",
  "majorDimension": "ROWS",
  "values": [
    ["STMT-2026-05-3B", "AC-3B-2025", "Vega, Marisol", "3B", "2026-05-01", "2026-05-31", 2170, 2170, "", 0, "", 0, 0, "PROTECTED-PRIOR; settled 2026-05-06"],
    ["STMT-2026-07-3B", "AC-3B-2025", "Vega, Marisol", "3B", "2026-07-01", "2026-07-31", 2170, 0, "RF-TURNOVER", 700]
  ]
}
```

Documented caveats that must survive into the simulator: trailing empty cells and trailing all-empty rows are omitted from `values` (so a blank net-arrears cell may simply be missing from the array), interior empty cells appear as `""`, and the default `valueRenderOption` is `FORMATTED_VALUE`, which returns numbers as display strings.

`PUT /v4/spreadsheets/{spreadsheetId}/values/Statements!K4:N4?valueInputOption=RAW&includeValuesInResponse=true` with body `{"range":"Statements!K4:N4","majorDimension":"ROWS","values":[["OFF-APPROVED",1470,0,"VERIFIED 2026-07-20: 2170.00 July charge, June settled, 700.00 RF-TURNOVER, 1470.00 OFF-APPROVED eff 2026-07-15; net 0.00; no collection due"]]}` → **200 OK**

```json
{
  "spreadsheetId": "1AbC…",
  "updatedRange": "Statements!K4:N4",
  "updatedRows": 1,
  "updatedColumns": 4,
  "updatedCells": 4,
  "updatedData": {
    "range": "Statements!K4:N4",
    "majorDimension": "ROWS",
    "values": [["OFF-APPROVED", 1470, 0, "VERIFIED 2026-07-20: …"]]
  }
}
```

`updatedData` appears only with `includeValuesInResponse=true` (default `false`); a 200 response otherwise carries counts, not content, which is precisely why an independent range read is required. Documented refusal shapes for contrast: `400 INVALID_ARGUMENT` "Unable to parse range" for a malformed A1 address and `400` "Range … exceeds grid limits. Max rows: 1000, max columns: 26" for an out-of-bounds rectangle.

Microsoft Graph Excel analogue (verified against the Graph `workbookRange` resource and "Update range" operation) differs in ways worth mirroring or explicitly diverging from: `GET …/workbook/worksheets/Statements/range(address='A4:N4')` returns the range object with `address`, `rowCount`, `columnCount`, `cellCount`, `values`, `text`, `formulas`, `numberFormat`, `valueTypes`; empty cells are `null` rather than omitted; `PATCH` returns **200** with the updated range object; and changes are subject to a workbook session (`workbook-session-id`) whose `persistChanges=false` mode makes edits non-durable — LeaseGrid's contract requires durable persistence, so no session/non-persist mode exists here.

No verified response contract exists for Cedar Fair's own workbook, so the write-log entry shape, the spreadsheet/sheet identifiers, pagination of the log, the disposition labels and all error envelopes are local design left to Draft, which must keep the established business fields and consequences (exact-value persistence, 200 on every syntactically valid write, blank ≠ zero, append-only log) intact.