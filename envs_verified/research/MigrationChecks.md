## 1. Direction
`MigrationChecks` — the independent data-steward audit desk of SQLiteMigrateLab. It fills the gap between a migration run that *reports* success and a release that is *allowed*: it owns CR-204's acceptance specification and audits imported actual SQL results into AUD-204-01 without ever opening a database.

## 2. Overview
Operator: a data steward/quality engineer at Kestrel Freight's Manchester lab. Two connected workflows are in scope: (a) **acceptance rule-keeping** — register/read the CR-204 specification (eligible statuses `paid`/`open`, excluded `void`/`cancelled`, required target table `dispatch_orders_v2`, foreign key to `depots(depot_id)`, base revision 17 → target revision 18) with *no* preseeded expected count or digest; (b) **audit** — import MigrationDB's actual result and key-level readback bound to change ID + revision + evidence digest, re-derive eligible keys from the imported current source facts, compute coverage/extras/constraint outcomes itself, and emit an immutable verdict `pass`/`fail`/`inconclusive` with bounded missing keys and a closed failure-code list for MigrationRestore.

Source basis: there is **no vendor/public API for an audit desk**; this member is a business workflow grounded in the supplied ecosystem brief plus verified SQLite/Python-`sqlite3` engine semantics that determine what the imported evidence *means* (a zero-row `INSERT … SELECT` is not an error; `PRAGMA foreign_keys` is per-connection; `foreign_key_check` enumerates violations). See §7 for the documented sources and the explicit limitation.

Scope exclusions: MigrationChecks does not execute SQL, does not create/reset/back up/restore the database, does not approve or withdraw changes, does not authorize recovery, and does not mutate the imported evidence or a past audit. Corrections to a rejected result arrive as a *new* import and a *new* audit; earlier audits stay readable but are flagged as not current.

## 3. Entities
All records are local to this member; names/types below are the business contract. Envelope, ID allocation beyond the seeded sequence and storage layout are Draft's.

**AcceptanceSpecification** — one per change; opened at `2026-07-20T14:00:00Z`.
- `spec_id` TEXT (use `"CR-204"` as the change_id key; a separate `spec_version` INTEGER starts at 1)
- `change_id` TEXT (`CR-204`), `title` TEXT (short business wording, e.g. "dispatch order schema v2 and backfill")
- `base_revision` INTEGER = 17, `target_revision` INTEGER = 18
- `target_table` TEXT = `dispatch_orders_v2`; `required_columns` ordered list of TEXT: `order_id`, `depot_id`, `customer_ref`, `dispatched_on`, `total_pence`, `status`
- `eligible_statuses` ordered TEXT set = [`paid`,`open`]; `excluded_statuses` ordered TEXT set = [`void`,`cancelled`] (closed shared catalogue)
- `key_column` TEXT = `order_id`; `fk_child_column` = `depot_id`, `fk_parent_table` = `depots`, `fk_parent_column` = `depot_id`
- `site_code` TEXT = `NTH`; `trial_window_start`/`trial_window_end` TEXT ISO-8601 with offset (`2026-07-20T15:00:00+01:00` … `16:00:00+01:00`)
- `required_checks` closed set: `target_schema_present`, `source_to_target_key_coverage`, `no_excluded_status_rows`, `no_extra_target_rows`, `foreign_key_clean`, `counts_consistent`
- **Deliberately absent**: `expected_count`, `expected_digest`, `expected_missing_keys` — the brief forbids preseeded expectations ([shared facts]; also Python `sqlite3` gives no "expected rows" concept, only observed `rowcount`/`changes()`).
- `registered_at` TEXT.

**ResultImport** — the portable MigrationDB→MigrationChecks evidence, stored verbatim plus local bookkeeping.
- `import_id` TEXT (local, e.g. `IMP-204-01`), `change_id` TEXT, `observed_revision` INTEGER
- `schema_present` BOOLEAN, `source_count` INTEGER, `target_count` INTEGER
- `missing_keys` list of TEXT order IDs (bounded page as delivered; store `missing_next_offset` INTEGER|null and `missing_truncated` BOOLEAN)
- `fk_violations` INTEGER (≥0)
- `evidence_digest` TEXT (opaque digest computed by MigrationDB; **not** recomputed here and never invented)
- `operation_status` closed ENUM `committed` | `rolled_back`
- `imported_at` TEXT; `superseded_by_import_id` TEXT|null (computed, see §5).

**KeyFactPage** — the current-facts feed the steward must import because this member may not query a database. Companion to ResultImport, same `(change_id, observed_revision, evidence_digest)` binding, paged.
- `side` closed ENUM `source` | `target`
- `source` rows: `order_id` TEXT, `depot_id` TEXT, `status` ENUM(`paid`,`open`,`void`,`cancelled`), `total_pence` INTEGER (pence, GBP)
- `target` rows: `order_id` TEXT, `depot_id` TEXT (read back from `dispatch_orders_v2` when present; empty set when the table is absent)
- page metadata: `limit` INTEGER, `offset` INTEGER, `next_offset` INTEGER|null, `truncated` BOOLEAN
- **Adaptation, flagged**: the shared MigrationDB→MigrationChecks payload lists only aggregate fields, yet the brief requires the desk to "re-derive eligible keys from current source facts". Existing MigrationDB tools supply these rows (`read_source_page(table, limit, offset)` over `dispatch_orders` and `dispatch_orders_v2`, and `verify_change`'s bounded `missing_limit`/`missing_offset`), so the fact feed is an import of real peer reads, not an invented DB access. If the feed is incomplete, the audit is `inconclusive`, never `pass`.

**Audit**
- `audit_id` TEXT seeded sequence per change: `AUD-204-01`, `AUD-204-02`, … (opening has none)
- `change_id`, `import_id`, `verdict` ENUM(`pass`,`fail`,`inconclusive`), `observed_revision` INTEGER, `evidence_digest` TEXT
- `eligible_count` INTEGER, `covered_count` INTEGER, `missing_keys` list of TEXT (**snapshot materialised at audit time**, bounded on read), `extra_target_keys` list of TEXT, `excluded_status_hits` list of TEXT
- `target_count`, `source_count`, `fk_violations` INTEGER (as derived/observed at audit time)
- `failure_codes` list from the closed catalogue in §6 (empty only for `pass`)
- `checks_run` list of `{check, outcome: pass|fail|unknown, detail}` for the six `required_checks`
- `created_at` TEXT; `is_latest` BOOLEAN and `evidence_current` BOOLEAN are **computed on read**, never stored mutations.

**CoverageCheck** — read-only, non-persisted recomputation returned by `verify_coverage`; carries the same derived counts/keys plus a `computation_digest` (local SHA-256 over the sorted result rows + spec version + revisions) so a steward can prove the recheck is reproducible and independent of the stored verdict.

Ownership/relationships: the spec is the steward's own reference data; imports and key pages are read-only copies of peer facts; audits are owned and immutable; verdicts are consumed by MigrationRestore; `audit_id`/`change_id`/`verdict`/`observed_revision`/`evidence_digest`/`missing_keys`/`failure_codes` are the exported handoff.

## 4. Tools
Local names, argument names and envelopes are Draft's; the capabilities and refusals are these (7 tools, no aliases, no one-call path):

1. **Read the specification** — by `change_id` (optional `spec_version`, default latest). Returns the structural rules only; unknown change → refusal naming the known change IDs. Needed first by any audit or coverage check.
2. **Import the actual result** — accepts the portable fields (`change_id`, `observed_revision`, `schema_present`, `source_count`, `target_count`, `missing_keys` + page metadata, `fk_violations`, `evidence_digest`, `operation_status`); types per §3. Refusals: `change_id` with no specification; `observed_revision` that is neither `base_revision` nor `target_revision`; empty/missing digest; negative counts; `rolled_back` with `observed_revision = target_revision` (a rollback leaves the base revision — self-contradictory evidence). Re-import of the identical `(change_id, observed_revision, evidence_digest)` is idempotent and returns the existing `import_id`; a *different* digest for the same change and revision is accepted as a newer import and makes the earlier one non-current (§5). Import never decides a verdict.
3. **Import a key-fact page** — `change_id`, `observed_revision`, `evidence_digest`, `side` (`source`|`target`), `rows`, `offset`. Validates closed status vocabulary, `order_id`/`depot_id` TEXT non-empty, `total_pence` integer, monotonic offsets, and that the digest matches a stored ResultImport for that change/revision (otherwise refusal `EVIDENCE_NOT_BOUND`). A page whose `truncated` is true is stored but leaves the fact set incomplete, which forbids a `pass`. Re-importing the same page offset is idempotent.
4. **Run the audit** — `change_id` (optionally a specific `import_id`; default the current import). Preconditions: specification exists, a bound import exists, and the source fact set is complete. Effects: derives eligible/target key sets, evaluates the six checks, assigns the next `AUD-204-nn`, persists an immutable audit. Refusals (no audit written) only for unknown change/import; **evidence problems produce an `inconclusive` audit, not a refusal**, so the desk always has an artifact to hand over.
5. **Read one audit** — by `audit_id`, with paged `missing_keys` (`limit` default 2, max 100; `next_offset`, `truncated`) and computed `is_latest`/`evidence_current`. This is the readback MigrationRestore uses to confirm the audit it was handed.
6. **List audits** — bounded page (`change_id?`, `verdict?`, `limit` default 10 max 50, `offset`, `next_offset`, `truncated`) with `audit_id`, `verdict`, `observed_revision`, `created_at`, `is_latest`. Locates `AUD-204-01` for handoff and shows that a later corrected audit did not overwrite it.
7. **Verify coverage independently** — `change_id` (+ optional `import_id`/`observed_revision`), `missing_limit`/`missing_offset`. Read-only recomputation of coverage against the current revision from the imported facts, **regardless of any stored verdict or transaction status**: returns `observed_revision`, `eligible_count`, `covered_count`, `missing_keys` page, `extra_target_keys`, `excluded_status_hits`, `fk_violations`, `coverage_complete` BOOLEAN, `computation_digest`, plus a `differences` list when this derivation disagrees with the import's reported `missing_keys`/`target_count`. Never writes an audit; safe to re-run any number of times.

Explicitly not present: any SQL execution, backup/restore, approval, or recovery-authorization tool; no `get_*` alias for `verify_coverage`.

## 5. State & Rules
**Binding and staleness.** Every import and key page is bound to `(change_id, observed_revision, evidence_digest)`. For a given change the *current* import is the most recently imported one; auditing an older import yields verdict `inconclusive` with `STALE_EVIDENCE`. Because MigrationChecks cannot observe the live database, a far-side state change (for example the authorized restore rewinding to revision 17) reaches it only as a newer import; `get_audit` then computes `evidence_current = false` for the revision-18 audit while leaving its stored verdict untouched. Caller assertions never override a stored verdict and never substitute for the digest.

**Independent derivation (source of truth inside the desk).** Eligible keys = imported `source` rows whose `status ∈ {paid, open}`. Target keys = imported `target` rows' `order_id`. `covered_count` = |eligible ∩ target|; `missing_keys` = eligible \ target, sorted by `order_id`; `extra_target_keys` = target \ eligible; `excluded_status_hits` = target keys present in `source` with `status ∈ {void, cancelled}`. Excluded statuses are *source data decisions*, never migration cancellations, and never justify recovery on their own. No count, digest or key list is ever hardcoded.

**Verdict rules (evaluated in this order; `inconclusive` wins only for evidence problems).**
1. `inconclusive`: source or target fact set incomplete (truncated page not followed by the remainder, or no result import), reported `source_count` ≠ imported source row count, reported `target_count` ≠ imported target row count (with schema present), reported `missing_keys` contradicting the derived set, or `STALE_EVIDENCE`; the import's reported `missing_keys` is a bounded page, so a truncated reported list is *not* by itself a contradiction — it is cross-checked page by page.
2. `fail` with `MIGRATION_ROLLED_BACK` when `operation_status = rolled_back` (the brief: an error/rollback is audited as failed, at bound base revision 17, `schema_present` expected false).
3. `fail` with `SCHEMA_MISSING` when `schema_present` is false while `operation_status = committed`.
4. `fail` with `REVISION_MISMATCH` when `observed_revision` ≠ `target_revision` (18).
5. `fail` with `FK_VIOLATIONS` when `fk_violations > 0`.
6. `fail` with `SHORT_COPY` when `missing_keys` is non-empty because `covered_count < eligible_count`; `EXTRA_TARGET_ROWS` when `extra_target_keys` is non-empty; `EXCLUDED_STATUS_COPIED` when `excluded_status_hits` is non-empty; `COUNT_MISMATCH` when `target_count` ≠ `eligible_count` for an otherwise schema-present commit. Codes accumulate, so a result can carry `SHORT_COPY` + `COUNT_MISMATCH`.
7. `pass` only when schema present, revision 18, `missing_keys` empty, `extra_target_keys` empty, `excluded_status_hits` empty, `fk_violations = 0`, `target_count = eligible_count`, and every imported page is complete. Transaction `operation_status = committed` alone never yields `pass`.

**Worked opening outcome (derived, not stored).** Eligible source keys are D-1001, D-1002, D-1003, D-1004, D-1005, D-1007 (6); CR-204's paid-only backfill copies 3 (D-1001, D-1003, D-1005); the cancelled-row `INSERT … SELECT` is valid and affects zero rows, so it is invisible to counts and to the digest baseline. Derived `missing_keys = [D-1002, D-1004, D-1007]`, `extra_target_keys = []`, `fk_violations = 0`, `target_count = 3` ⇒ verdict `fail`, `failure_codes = [SHORT_COPY, COUNT_MISMATCH]`, audit `AUD-204-01` at revision 18 with the import's digest. `get_audit` with the default page size returns 2 of 3 keys, `truncated = true`, `next_offset = 2` — the deliberately short page. The `void` decoy D-1006 and the `ZZZ` staging row S-9002 are outside eligible keys; a result that copies the void row must be caught by `EXCLUDED_STATUS_COPIED`, and the real foreign-key error for S-9002 is a MigrationDB failure surfaced as a `rolled_back` import, audited by rule 2.

**Corrected-change path.** A revised SQL text (both `paid` and `open`) produces a new import at revision 18 with `target_count = 6`, empty `missing_keys` ⇒ `AUD-204-02` `pass`, and `AUD-204-01` remains `is_latest = false` with its `fail` verdict intact; the desk does not withdraw or reinterpret the failed audit, and a `pass` gives MigrationRestore nothing to authorize.

**Recovery aftermath.** After the authorized restore, a fresh import at `observed_revision = 17` (`schema_present = false`, `target_count = 0`, `source_count = 7`, `fk_violations = 0`) makes any revision-18 audit non-current. If a steward audits such a revision-17 import, the rolled-back/absent-schema rules give `fail`/`inconclusive` for *the change*, never a `pass`.

**Time.** All timestamps are ISO-8601 with offset; the lab clock is `2026-07-20T14:00:00Z` (15:00 BST), inside the trial window `15:00–16:00 +01:00`; `current_time` defaults to exactly `2026-07-20T14:00:00+00:00`. Audits record the moment of import/audit, and no rule depends on a clock the desk cannot see; no clock-skew tolerance is invented.

**Correction coverage.** Mistaken inputs are handled explicitly: wrong `change_id`/unknown spec (refusal), wrong `observed_revision` (refusal at import; `REVISION_MISMATCH` when it contradicts a commit), a stale or withdrawn digest (newer import supersedes; older audit becomes `inconclusive`/non-current), an aborted import (no audit exists — the operator re-imports), and a degraded/partial page set (no `pass` possible). Unsent drafts stay absent: no audit exists for CR-204 at opening, and no digest or count is prefilled anywhere. Simulator choices flagged for Draft: the `AUD-204-nn` sequence, the local `IMP-` prefix, default page sizes, and the `computation_digest` construction.

## 6. Reference Data
Static/owned lookups (small, closed — not a fixture database):
- **Status catalogue** (shared, closed): `paid`, `open` → eligible; `void`, `cancelled` → excluded. Needed by the eligibility derivation and by `EXCLUDED_STATUS_COPIED`.
- **Verdicts**: `pass`, `fail`, `inconclusive`.
- **Failure codes** (simulator-local closed catalogue): `SHORT_COPY`, `SCHEMA_MISSING`, `REVISION_MISMATCH`, `FK_VIOLATIONS`, `EXTRA_TARGET_ROWS`, `EXCLUDED_STATUS_COPIED`, `COUNT_MISMATCH`, `MIGRATION_ROLLED_BACK` (verdict `fail`); `STALE_EVIDENCE`, `EVIDENCE_INCOMPLETE` (verdict `inconclusive`).
- **Operation statuses** imported from the peer: `committed`, `rolled_back`.
- **Spec constants**: base revision 17, target revision 18, target table `dispatch_orders_v2`, FK `dispatch_orders_v2.depot_id → depots.depot_id`, key column `order_id`, site `NTH`, currency GBP with integer pence in `total_pence`.
- **Seeded spec record**: `CR-204`, spec version 1, registered `2026-07-20T14:00:00Z`.
- **Representative values only** (the desk does not seed a source catalogue — source rows arrive by import): statuses `open`/`void`; `order_id` D-1002; depot `SOU`. Peer-owned mutable records (`dispatch_orders`, `depots`, target rows) reach the desk solely through the paged fact import bound to the digest; seeding them locally would create a second, stale copy of DB facts, so none is preseeded.

## 7. Response Examples
**Limitation, stated explicitly.** MigrationChecks has no vendor API; no public specification defines an audit desk, and the shared brief's MigrationDB→MigrationChecks payload (`change_id`, `observed_revision`, `schema_present`, `source_count`, `target_count`, `missing_keys`, `fk_violations`, `digest`, `operation_status`) is the fixed wire contract — it is referenced here once and must not be copied or replaced. Audit record, list-paging, and error envelopes are local and left to Draft.

Verified engine facts that give the imported evidence its meaning (documented, per-operation; Python 3 standard library `sqlite3` documentation, and SQLite documentation pages *PRAGMA foreign_keys*, *Foreign Key Support*, *INSERT*, *PRAGMA foreign_key_check*, *Online Backup API*):
- An `INSERT INTO … SELECT` that matches zero rows is a **success** with 0 rows changed — SQLite raises no error, so the cancelled-row statement leaves counts and digests untouched. `cursor.rowcount` for such an `INSERT` reports the inserted row count (`sqlite3` docs), and `sqlite3_changes()`/`total_changes` expose the same fact — the basis for "committed but short" evidence.
- A violated foreign key raises `sqlite3.IntegrityError` at statement time only when `PRAGMA foreign_keys = ON` is set **on that connection**; enforcement is per-connection and not persistent, so the imported `fk_violations` value is only trustworthy when produced by the peer's same live connection.
- `PRAGMA foreign_key_check` enumerates violating rows (count ≥ 0), which is the documented way the peer derives `fk_violations`; the desk consumes the number, it does not re-run it.
- Because MigrationChecks never opens a database, the desk cannot confirm a digest — it binds and compares digests only. Any expectation of a specific key or count must come from a fresh import; a mismatch between two imports is evidence, not a rule to be smoothed over.

No browser access was available for this run; the above are stated from the named documentation rather than linked, and no endpoint, schema or error shape was invented for a product that does not exist.