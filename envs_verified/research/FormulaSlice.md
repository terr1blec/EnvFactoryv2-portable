## 1. Direction

**FormulaSlice** — the coverage-review workbench a Harborline Mutual reviewer uses to prove that a set of *saved filter definitions* selects **every** known exception cell of a specific workbook revision, and to catch the case where a filter query looks successful but silently returns a short or empty cell set.

Gap filled: FormulaBook proves what the workbook *now contains* and FormulaCalc publishes *what is wrong*; neither answers "did our diagnosis actually look at all of it, at the current revision?" FormulaSlice owns filter definitions as versioned objects, coverage evaluation over revision-bound fingerprint evidence, and the short-result recovery, and it is the only member that can turn a silent one-row query into a recorded `SHORT` coverage finding.

## 2. Overview

**Operator.** The coverage reviewer on Harborline Mutual's Boston model-governance team (period-end 2026-06-30, workbook Q2R26, opening clock `2026-07-20T14:00:00Z`, America/New_York). One signed-in operator; FormulaCalc's analyst and FormulaBook's steward are *counterparties whose receipts the reviewer imports*, not callers.

**Two connected workflows.**
1. **R1043 exception coverage with short-result recovery.** Import triage receipt `FC-TR-0720-03` (four exception cells at R1043), import FormulaBook fingerprint pages for R1043, run the saved filters (`CycleWatch` at filter version 1 selects `Reserve!D812` only), run coverage against the triage exception set → `3 of 4`, missing `Reserve!E812`, state `SHORT`, receipt `FS-CV-1043`. Widen `CycleWatch` to the `Reserve!D812:E812` span (version 2), rerun coverage at the same revision and digest → `4 of 4` `COMPLETE`. The earlier `SHORT` receipt is immutable and is not overwritten by the recovery.
2. **R1044 target coverage before release.** After FormulaBook's `ES-2026-0720-B` recalculation, import the R1044 fingerprint page for `Summary!F15:F20`, run coverage in range mode → `target_count 6`, `covered_count 6`, `exception_count 0`, `COMPLETE`, receipt `FS-CV-1044` at the final digest, which FormulaDelivery consumes as one of its three release inputs.

**Source basis and limitation.** FormulaSlice is an internal Harborline tool; there is **no vendor API to reproduce**. Only the *spreadsheet semantics* it exposes are sourced: A1 range notation and sheet-qualified range strings, the cell model of a stored formula plus a stored (cached) value plus a closed cell-type set, spreadsheet error values such as `#REF!`, and the circular-reference/dirty-calculation behaviour that gives rise to the local `CYCLE` and `STALE_CACHE` classifications. Two local conventions have **no** spreadsheet-source counterpart and are marked as adaptations below: cell **fingerprint digests** (`value_digest`) and **offset/limit pagination with `next_offset`**.

**Scope and exclusions.** FormulaSlice holds: saved filter definitions, imported revision-bound evidence (triage copy, fingerprint pages), and coverage receipts. It does **not** hold formulas it can evaluate, cached monetary values, edit capability, recalculation, dependency graphs, edit audit, or release authority. It never re-seeds workbook data: the only cell-level facts it stores are fingerprints (`formula_present`, `cached_type`, `error_code`, `value_digest`) — never a value, never a formula text.

## 3. Entities

### 3.1 `SavedFilter` — owned definition, mutable by version (never evidence)
Purpose: the reviewer's reusable selection rule; the object whose narrow span causes the silent short result.
- `filter_id` string, stable across versions (e.g. `FLT-CYCLE-01`).
- `name` string (`CycleWatch`).
- `version` integer ≥ 1; increments on every definition change; old versions are retained and citable as `filter_id@version`.
- `sheet` string — single-sheet scope; a filter never spans sheets.
- `span_start`, `span_end` — A1 cell strings forming an **inclusive rectangle** in `sheet`. Source grounding: a sheet-qualified range `Sheet!StartCell:EndCell` whose two endpoints bound an inclusive rectangle is the documented A1 range convention ([Google Sheets API, "A1 notation"](https://developers.google.com/sheets/api/guides/concepts#a1_notation); Microsoft *Refer to cells and ranges*), and the endpoints are ordinary A1 cell addresses, not formula text — no `$` markers and no relative-offset semantics inside a range string.
- `selected_error_codes` list of `error_code` enum; **empty list = match any cached type** (this is how `TargetScan` selects all six target cells).
- `updated_at` datetime, `updated_by` string, `supersedes_version` integer|null.

The seeded catalog (Reference Data §6) is four filters. `CycleWatch` v1 span `Reserve!D812:D812` is deliberate: a one-cell span is a *legal, fully matched* selection, so the query cannot fail — it simply covers less than the reviewer assumes.

### 3.2 `FingerprintPage` — imported evidence, immutable
Purpose: the only cell-level evidence FormulaSlice is allowed to reason about, imported from FormulaBook's bounded fingerprint page payload (contract `FormulaBook -> FormulaSlice`).
- local `page_id` string (FormulaSlice-local; the contract payload carries no receipt id for pages — joins are `workbook_id` + `revision` + `revision_digest`).
- `workbook_id` string (`Q2R26`), `revision` string, `revision_digest` string — all three required together; a revision id without its matching digest is unusable (shared rule).
- `range` string (sheet-qualified A1, e.g. `Reserve!D806:E818`), `page_offset` integer ≥ 0, `page_limit` integer 1–200.
- `rows`: list of `FingerprintRow`.
- `row_count` integer (rows in this page), `truncated` boolean, `next_offset` integer|null.
- `imported_at` datetime; `observed_at` datetime|null when the producer supplied it.
- `superseded_by` page_id|null; `conflict_digests` list of string (set when a second, different digest is imported for the same revision).

`FingerprintRow`: `sheet` string, `cell` A1 string, `formula_present` boolean, `cached_type` enum `NUMBER|TEXT|ERROR`, `error_code` enum `#REF!|CYCLE|STALE_CACHE|OK`, `value_digest` string.
Pairing constraints that follow from the fixture table and must be validated on import: `OK` ⇒ `cached_type ∈ {NUMBER, TEXT}`; `#REF!` or `CYCLE` ⇒ `cached_type = ERROR`; `STALE_CACHE` ⇒ `cached_type ∈ {NUMBER, TEXT}` **and** the row still had a plausible cached value — this is exactly `Summary!F18` (cached 496320 USD, `STALE_CACHE`), the "plausible stale cached value" case, which is why `STALE_CACHE` may never be folded into `ERROR`. `value_digest` is producer-owned (FormulaBook's `Cell.value_digest`) — FormulaSlice compares it but never recomputes it (adaptation: no spreadsheet source exposes cell-level digests).

### 3.3 `TriageImport` — local immutable copy of `FC-TR-0720-03`
Purpose: defines the R1043 coverage target set and carries the R1043 digest FormulaSlice will require all R1043 evidence to match.
- `triage_receipt_id` (`FC-TR-0720-03`), `workbook_id`, `base_revision` (`R1043`), `base_digest`, `revision_digest`.
- `request_id` (`CR-2026-0720-14`), `target_range` (`Summary!F15:F20`).
- `exception_cells`: list of `{sheet, cell, error_code, materiality integer USD}` — for R1043 exactly four: `Summary!F17` `#REF!`, `Reserve!D812` `CYCLE`, `Reserve!E812` `CYCLE`, `Summary!F18` `STALE_CACHE`, each with `materiality` 475000.
- `repair_instructions`: list of `{sheet, cell, new_formula, reason_code}` — stored **read-only**; FormulaSlice has no tool that applies them and they are never emitted in a coverage receipt (the contract payload has no repair fields).
- `truncated` boolean, `next_offset` integer|null, `imported_at`, `status` enum `ACCEPTED|STALE_DIGEST|REJECTED_FORMAT`.

### 3.4 `CoverageReview` — the emitted receipt (`FS-CV-1043`, `FS-CV-1044`)
Purpose: revision-bound proof of what the filter set did and did not cover; consumed by FormulaDelivery.
- `receipt_id` string, `workbook_id`, `revision`, `revision_digest`.
- `filter_ids` list of string — entries carry `filter_id@version` (e.g. `FLT-CYCLE-01@1`) so the receipt names the exact definition used; the contract types this as `list of string`, and the internal entry format is a local choice recorded here once.
- `target_mode` enum `TRIAGE_EXCEPTIONS|RANGE` — R1043 uses `TRIAGE_EXCEPTIONS` (target = the four triage cells), R1044 uses `RANGE` (target = all cells of `Summary!F15:F20` = 6).
- `target_cells` list of `{sheet, cell}`; `target_count` integer; `covered_count` integer; `exception_count` integer; `missing_cells` list of `{sheet, cell}`; `coverage_state` enum `COMPLETE|SHORT|EMPTY`.
- `evidence_page_ids` list (local), `truncated` boolean, `next_offset` integer|null, `created_at` datetime, `actor_id` string.
- `run_status` `OK|STALE` and `stale_reason` string|null — **local** run-level status kept *outside* the wire payload, because the closed `coverage_state` catalog is `COMPLETE|SHORT|EMPTY` and the brief additionally says a mismatched digest makes coverage "STALE". A stale attempt produces no receipt; it is recorded as a rejected run only.

Opening values: `FS-CV-1043` = `R1043`, target 4, covered 3, exception_count 3, missing `[{Reserve, E812}]`, `SHORT`, filters `FLT-CYCLE-01@1 / FLT-REF-01@1 / FLT-STALE-01@1`. `FS-CV-1044` = `R1044`, target 6, covered 6, exception_count 0, missing `[]`, `COMPLETE`, filters `FLT-TARG-01@1 / FLT-REF-01@1 / FLT-STALE-01@1`. Neither digest is a fixture: both are whatever FormulaBook emitted and arrived with the imported evidence.

### 3.5 Revision evidence index — derived, not a wire record
`(workbook_id, revision) → {bound_revision_digest, source_receipts[], page_ids[]}` built from accepted imports. It is how FormulaSlice enforces "a revision ID without the matching digest is stale": as evidence arrives it learns the digest for `R1043` and `R1044`; it may never assume one.

## 4. Tools (7 public)

Siblings' conventions are already set (FormulaBook `list_range_cells(revision, revision_digest, range, page_offset, page_limit)`, `get_receipt(receipt_id)`, `verify_range_fresh`; FormulaCalc `read_triage(expected_revision_digest, receipt_id, request_id)`, `import_edit_receipt`, `publish_triage`); FormulaSlice follows the same shapes. Signatures here are indicative — Draft fixes them; every bulk return is bounded and explicitly truncated.

1. **`list_filters(page_offset=0, page_limit=50, query=null)`** — bounded page of saved definitions with `filter_id`, `name`, `version`, `sheet`, span endpoints, `selected_error_codes`, `updated_at`; returns `next_offset`|null and `truncated`. Needed so the reviewer discovers `CycleWatch` and its current version before running or widening it. Default page must not return whole history: version history is a separate bounded read only if Draft needs it.
2. **`update_filter_span(filter_id, expected_version, span_start, span_end, note)`** — widens/changes the span of a saved filter in the same sheet, minting `version = expected_version + 1` and keeping the prior version intact. Refuses on `expected_version` mismatch (concurrent change), on a sheet change, and on a non-canonical A1 endpoint. Effects: `CycleWatch` `D812:D812 → D812:E812`. This is the recovery action; it changes **definitions only**, never evidence, cells or workbooks.
3. **`import_triage_receipt(payload)`** — takes the FormulaCalc `FC-TR-0720-03` payload (`workbook_id`, `revision`, `revision_digest`, `request_id`, `exception_cells` with `error_code` + `materiality`, `truncated`, `next_offset`) as an immutable local copy. Refuses: missing/invalid 64-hex digest body, `workbook_id` other than `Q2R26`, `target_range` other than `Summary!F15:F20`, and — when a digest is already bound to that revision — a different digest (`status STALE_DIGEST`, nothing bound). Returns the stored exception cells and the advertised `exception_count` so the reviewer can see 4 before any query.
4. **`import_fingerprint_page(payload)`** — takes the FormulaBook fingerprint page (`workbook_id`, `revision`, `revision_digest`, `range`, `page_offset`, `page_limit` 1–200, `rows` of the §3.2 shape, `row_count`, `truncated`, `next_offset`). Validates: every row cell lies inside `range`, no duplicate cells within a page, `row_count` equals `rows` length, §3.2 error/type pairing, `cached_type=ERROR` iff `error_code ∈ {#REF!, CYCLE}`. Effects: stores the page, binds the revision digest, marks a page superseded when a corrected import for the same `(revision, range, offset, limit)` arrives, and flags `conflict_digests` if a second digest shows up for the same revision. Refuses malformed rows; accepts an *empty* page (that is a legitimate, silently empty read).
5. **`run_filter(filter_id, workbook_id, revision, revision_digest, page_offset=0, page_limit=50)`** — resolves the filter definition against imported fingerprint rows for that revision/digest and returns a bounded page of matched `{sheet, cell, formula_present, cached_type, error_code, value_digest}`, plus `filter_version`, `matched_total` (count only), `evidence_page_ids`, `truncated`, `next_offset`. Refuses an unknown filter, a revision with no bound digest, and a digest that differs from the bound one (`run_status STALE`). **Deliberately does not warn** when the selection is smaller than any coverage target — that is the silent short result.
6. **`evaluate_coverage(workbook_id, revision, revision_digest, target_mode, filter_ids, triage_receipt_id=null, target_range=null, receipt_id=null)`** — the coverage check. Builds the target set (`TRIAGE_EXCEPTIONS` → the imported triage's exception cells; `RANGE` → every cell of `target_range`, capped at 200 cells per run), unions the rows selected by the cited filters from evidence pages bound to the same digest, and computes `covered_count`, `target_count`, `exception_count` (covered target cells whose `error_code ≠ OK`), `missing_cells`, `coverage_state` (`COMPLETE` iff `missing_cells` empty and `covered_count > 0`; `SHORT` iff `0 < covered_count < target_count`; `EMPTY` iff `covered_count = 0`). Refuses (`STALE`, no receipt minted) if any cited page or the triage copy carries a digest other than the argument, if the revision has no bound digest, or if a cited filter version no longer exists. Effects: persists an immutable `CoverageReview`; re-running creates a **new** record and never edits an old one.
7. **`get_coverage(receipt_id=null, workbook_id=null, revision=null, revision_digest=null)`** — readback in two parts: (a) the receipt exactly as recorded, and (b) a **live recomputation** from the stored pages (`recomputed_state`, `recomputed_covered/target/exception`, `matches_recorded` boolean, `evidence_digests`). This is the reproducible read-only check that is independent of the operation's own status, and it is what Delivery's "coverage status by receipt_id and target range" resolves to. Also exposes the still-standing `FS-CV-1043` `SHORT` after `FS-CV-1044` exists (unaffected-state evidence).

Not included, deliberately: any cell edit, formula submission, recalculation, dependency trace, value read, materiality-driven filtering, or email/notification alias.

## 5. State & Rules

**A1 range and cell identity (sourced conventions).** Ranges are `Sheet!Start:End` with inclusive endpoints and A1 cell addresses; `Summary!F15:F20` is six cells (`F15, F16, F17, F18, F19, F20`), `Reserve!D812:E812` is two. A cell is identified by the pair `(sheet, cell)`; `Sheet!Cell` strings are only a display form — matching is on the pair, never on string equality of the whole range.

**Coverage algebra (local policy, grounded in the fixture).** Coverage answers *did the filter set select every target cell*, not *are there no errors*. Hence R1043 reaches `COMPLETE` coverage while four cells are still error cells — `exception_count` 4 there, `0` at R1044. Consequences:
- `FS-CV-1043` = 3/4 `SHORT`, `exception_count 3`, missing `Reserve!E812`.
- R1043 rerun after widening `CycleWatch` to `D812:E812` = 4/4 `COMPLETE`, `exception_count 4`; issued as a **separate** record (identifier left to Draft, e.g. `FS-CV-1043R`), never as a mutation of `FS-CV-1043`.
- `FS-CV-1044` (range mode) = 6/6 `COMPLETE`, `exception_count 0`.

**Silent short and silent empty results.** A successful `run_filter` proves nothing. `CycleWatch@1` at R1043 returns exactly one row (`Reserve!D812`), `truncated=false`, `next_offset=null`, no warning — while the correct span selects two. Likewise a filter whose `selected_error_codes` matches nothing returns an empty page with no error (`StaleWatch` at R1044). Rule: the reviewer must run `evaluate_coverage` against the target set; a short/empty filter page can never be reported as coverage, and a later `COMPLETE` does not retroactively clear the earlier `SHORT` receipt.

**Digest staleness (shared rule, enforced locally).** Every coverage run requires `workbook_id` + `revision` + `revision_digest` from the same evidence chain. A revision id alone, a digest that differs from the digest already bound to that revision, or a union mixing two digests ⇒ rejected run (`STALE`), no receipt, and the offending page id / receipt id named in `stale_reason`. Digests are compared as exact opaque strings — no prefix stripping, no case folding (see §5 conflicts). FormulaSlice validates *internal consistency*; it cannot independently recompute a workbook digest, and it must say so rather than pretending to verify FormulaBook.

**Immutability, supersession and correction.** Imported pages and issued coverage receipts are immutable. Correction paths: (i) a page with the wrong range (`Reserve!D812:D813` instead of `D812:E812`) is superseded by a corrected import and stays visible as superseded — the coverage run that cited it is not rewritten, only superseded by a later run; (ii) a page arriving at a conflicting digest is retained but quarantined and can never enter a coverage union; (iii) a receipt that was already consumed by FormulaDelivery can only be superseded, never withdrawn — Delivery's own digest comparison is the guard. No path exists for FormulaSlice to "fix" a workbook or an upstream receipt.

**Authority boundaries.** FormulaSlice never edits, recalculates, triages or releases: `repair_instructions` from the triage copy are stored read-only and never applied; there is no tool accepting a formula; `update_filter_span` is the only write, and it writes filter *definitions*. Materiality (475000 USD) is carried through untouched and never used to drop an exception cell from coverage — inventing a materiality filter would silently narrow the target set.

**Bounded reads.** `page_limit` 1–200 (default 50) for pages, filters and filter-run pages; every paged response carries `truncated` and `next_offset` (null when complete); total counts may be reported as integers but bulk rows never returned unbounded. Reads are reproducible: the same `(revision, digest, range, offset, limit)` selects the same cell set, which is what makes the readback check meaningful.

**Time.** Default `current_time` is exactly `2026-07-20T14:00:00Z`. Receipts and imports are stamped with the supplied/observed time (`datetime`); no clock-skew or future-event tolerance is invented, and no receipt is created before its evidence arrives. `R1043`/`R1044` do not exist at opening; nothing may be pre-imported or pre-evaluated for them.

**Plausible failure and recovery (for the operator instruction text).**
- *Short result*: `CycleWatch@1` selects 1 of the cycle cells, no error marker → coverage `SHORT`, missing `Reserve!E812` → widen span to `D812:E812` (version 2) → rerun coverage → `COMPLETE`; `FS-CV-1043` remains `SHORT`.
- *Stale evidence*: a page imported at a digest other than `FC-TR-0720-03`'s R1043 digest → run `STALE`, no receipt → obtain a fresh bounded FormulaBook readback at the current digest and re-import; coverage cannot be forced.
- *Unsent/unimported draft*: a triage copy present but no pages ⇒ coverage `EMPTY` (`covered 0`), which is a finding, not a crash.
- *Guard*: even after `FS-CV-1044` looks good, the reviewer reruns coverage against the **current** digest; a changed digest invalidates the earlier coverage for release purposes.

**Fixture gaps and brief-level conflicts (reported, not silently patched).**
1. **`Summary!F19` is unspecified.** The target `Summary!F15:F20` is six cells, but the shared fixture table defines only `F15, F16, F17, F18, F20`. For `target_count 6` / `exception_count 0` to be reachable, Draft must fix `F19` as a plain non-formula numeric cell with `error_code OK` (present in every imported `Summary!F15:F20` page) and record it as a local fixture completion — not as a sourced value. Without it, 6/6 is not attainable.
2. **Digest representation.** Shared facts render the canonical digest as `sha256:5b7a…f2a7` (71 chars, 64-hex body), while the wire contract calls `revision_digest` a "64-hex string". This is a formatting ambiguity, not a behavioural conflict: FormulaSlice treats digests as **opaque strings compared for exact equality**, accepts a 64-hex body with or without an algorithm prefix, and never normalises. Draft must fix one representation in the seed data and require the identical string on every receipt.
3. **`CYCLE` / `STALE_CACHE` are not spreadsheet error values** (see §7). They are local classifications of real spreadsheet conditions; FormulaSlice must not document them as Excel/Sheets values.

## 6. Reference Data

**Saved filter catalog (FormulaSlice-owned, seeded at opening; 4 rows).**

| filter_id | name | version | sheet | span | selected_error_codes | used by |
|---|---|---|---|---|---|---|
| FLT-CYCLE-01 | CycleWatch | 1 | Reserve | `D812:D812` | [] (any) | R1043 short result; widened to v2 `D812:E812` in recovery |
| FLT-REF-01 | RefWatch | 1 | Summary | `F15:F20` | [`#REF!`] | R1043 (`Summary!F17`), R1044 (0 rows) |
| FLT-STALE-01 | StaleWatch | 1 | Summary | `F15:F20` | [`STALE_CACHE`] | R1043 (`Summary!F18`), R1044 (0 rows) |
| FLT-TARG-01 | TargetScan | 1 | Summary | `F15:F20` | [] (any) | R1044 range-mode coverage of all six target cells |

**Closed enums (shared contract, copied verbatim).** `error_code = #REF! | CYCLE | STALE_CACHE | OK`; `coverage_state = COMPLETE | SHORT | EMPTY`; `cached_type = NUMBER | TEXT | ERROR` (fingerprint page only); `target_mode = TRIAGE_EXCEPTIONS | RANGE` (local).

**Prerequisite evidence that must arrive through imports, not seeding** (`R1043`/`R1044` do not exist at opening):
- `FC-TR-0720-03` triage copy — R1043 revision + digest, four exception cells with `materiality` 475000, `target_range Summary!F15:F20`.
- R1043 pages: `Reserve!D806:E818` (contains the cycle pair `D812:E812` **and** the adjacent no-cycle decoy `D813:E813` as `NUMBER/OK`, so a wrong span is visibly wrong), and `Summary!F15:F20` (contains `F17 #REF!`, `F18 STALE_CACHE`).
- R1044 pages: `Summary!F15:F20` (all six cells `OK`, `F17`/`F18` now numeric, `F20` still the unaffected decoy 475000).
Opening-state evidence FormulaSlice may legitimately hold (arrived before 14:00Z): bounded R1042 fingerprint pages at the fixed digest `sha256:5b7a…f2a7` for the same two ranges, so the reviewer can run `CycleWatch` at opening and observe the same silent one-row behaviour.

**Units.** Currency USD, integer dollars (`materiality` 475000); rates are decimal fractions with 6 dp (not used by FormulaSlice); counts are integers; `page_limit` 1–200.

## 7. Response Examples

No FormulaSlice wire response is verified against a vendor specification — FormulaSlice is an internal tool, and its receipt JSON is left to Draft within the supplied contract payloads. What *is* sourced is the spreadsheet evidence model that the fingerprints stand in for; FormulaBook and FormulaCalc already define the surrounding shapes (see their sketches and the contract in the brief), which are referenced here rather than restated.

**(a) A1 range read (Google Sheets API v4, `spreadsheets.values.get`, `ValueRenderOption`).** Documented request parameters `majorDimension` (`ROWS|COLUMNS`), `valueRenderOption` (`FORMATTED_VALUE|UNFORMATTED_VALUE|FORMULA`), `dateTimeRenderOption`; documented response is a `ValueRange` of exactly `{range, majorDimension, values}`:

```json
{
  "range": "Reserve!D812:E812",
  "majorDimension": "ROWS",
  "values": [["#REF!", "#REF!"]]
}
```

Two consequences FormulaSlice must respect: (i) `values.get` returns **untyped primitives** — with `FORMATTED_VALUE` an error cell arrives as its error string and a stale cached number arrives as a number, so the API alone cannot distinguish "stale cache" from "current" — which is exactly why FormulaSlice consumes a producer-classified fingerprint (`cached_type` + `error_code`) instead of raw values; (ii) with `valueRenderOption=FORMULA`, cells containing formulas return the formula text and other cells return their value, so a "formula present" flag is obtainable but only by a second render option — grounding `formula_present` as a separate field from the value digest.

**(b) Cached value versus formula (ECMA-376 / ISO 29500-1 SpreadsheetML).** A cell part carries an optional `<f>` (formula) and an optional `<v>` (last calculated value), with the `t` attribute (`ST_CellType`: `b`, `d`, `e`, `inlineStr`, `n`, `s`, `str`) selecting the value type — so `t="e"` with `<v>#REF!</v>` is the documented way an error cell is stored, and formula-plus-cached-value is the documented reason `Summary!F18` can simultaneously "have" 496320 and be stale. Workbook-level recalculation state lives in `calcPr` (`calcId`, `fullCalcOnLoad`) and the `xl/calcChain.xml` calculation chain (ECMA-376 Part 1 §18.2–18.3), which is the real mechanism behind a dirty cache.

**(c) Source vs adaptation labels.**
- Verified source semantics: A1 range notation and sheet-qualified ranges; inclusive endpoints; formula vs cached value; `#REF!` as a real error value; circular references and dirty-calculation state as real spreadsheet conditions (Microsoft Support: *How to correct a #REF! error*, *Detect errors in formulas*, and Excel's circular-reference handling, which Excel surfaces as a warning rather than as the error value `#REF!` — so `CYCLE` is **not** an Excel error value).
- Simulation adaptations, no vendor counterpart: `CYCLE` and `STALE_CACHE` as members of a four-value `error_code` enum; per-cell `value_digest`; `page_offset`/`page_limit`/`next_offset` truncation (the Sheets API paginates by range, not by offset, and returns no `truncated` flag); digest-bound `CoverageReview` records; `filter_id@version` citation format; `run_status STALE` as a run-level field distinct from the closed `coverage_state` enum.
- Unresolved: whether any typed error object would expose a `CYCLE` classification (Sheets' `CellData.effectiveValue` does carry a typed error object with a type and message when grid data is requested, but the exact message/type for a circular dependency is not something I will assert); the exact local JSON envelope for rejected runs and pagination; and the fixture completion for `Summary!F19` (§5). These are left to Draft and Code, not to be presented as source behaviour.