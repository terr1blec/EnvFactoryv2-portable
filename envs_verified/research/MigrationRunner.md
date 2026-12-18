## 1. Direction

**MigrationRunner** — the release-manager change registry for Kestrel Freight's SQLite release lab: versioned, exactly-stored SQL change requests plus the execution approvals (and withdrawals) that authorize MigrationDB to run them. It fills the gap upstream of every execution: nothing may touch the revision-17 fixture until a specific change *version* at a specific base revision carries a *current* approval, and the registry — not the database — is the authority that says so.

## 2. Overview

The operator is the release manager at Kestrel Freight's Manchester data-platform lab. Two connected workflows are in scope: (a) **approve-and-hand-off** — locate CR-204, confirm the stored base revision 17 / target revision 18, record execution approval `APR-204-01`, and emit the exact stored SQL plus change ID and revisions to the MigrationDB operator; (b) **withdraw-or-correct-and-re-approve** — withdraw an approval so that a handoff already in the operator's hands becomes stale, or store a corrected version 2 of CR-204 whose insert-select covers `paid` **and** `open`, requiring a fresh approval before the corrected SQL may be run.

Source basis and limitation: there is no public HTTP API specification for a "versioned SQL change request + approval" registry. The workflow semantics below are grounded in documented artefacts of real migration tooling — Flyway's versioned migrations and `flyway_schema_history` (`version`, `script`, `checksum`, `installed_by`, `installed_on`, `success`) with `validate` refusing an applied migration whose checksum changed (Flyway/Redgate documentation: *Migrations*, *Schema history table*, *Validate*), Liquibase's changelog identity (`id`, `author`, `md5sum`) and `DATABASECHANGELOG` table with checksum-mismatch validation (Liquibase documentation: *Changelog*, *DATABASECHANGELOG table*, *validate*), and ITIL 4 change enablement's change-authority/approval model for withdrawal and re-approval (Axelos, *ITIL 4*). Those document *artefact and checksum semantics*, not a vendor approval API; the change-request record itself is a simulator-local model. Everything about SQLite itself belongs to MigrationDB; MigrationRunner never opens a database, never executes or syntax-checks SQL, never decides acceptance, and never authorizes recovery. Excluded: eligibility derivation, counts, digests of data, audit verdicts, backups, restore, drill evidence.

## 3. Entities

**ChangeRequest** (runner-owned; one per `change_id`)
- `change_id` TEXT PK — stable business key (`CR-204`). Immutable.
- `title`, `site_code` (TEXT; `NTH` = Northgate Depot), `summary`.
- `base_revision` INTEGER, `target_revision` INTEGER — immutable after creation. The lab convention is a single-step promotion, `target_revision = base_revision + 1` (simulation convention, not a Flyway rule; Flyway permits sparse versions).
- `trial_window_start`, `trial_window_end` TEXT ISO 8601 with offset — for CR-204, `2026-07-20T15:00:00+01:00` and `2026-07-20T16:00:00+01:00` (Europe/London BST). Informational scope; see §5 on expiry.
- `current_version` INTEGER (starts at 1).
- `status` enum — `submitted` | `approved` | `approval_withdrawn` | `held` | `released` (see §5 for transitions).
- `current_approval_id` TEXT nullable — set only while an approval is current, cleared on withdrawal/supersede.
- `submitted_at`, `submitted_by`, `updated_at`.
- Latest `ReleaseDecision` summarized as `release_state` enum — `pending` | `not_released` | `released` (opening: `pending`; after step 5: `not_released`).

**ChangeRequestVersion** (immutable SQL evidence; `change_id` + `version` composite key)
- `sql_text` TEXT NOT NULL — the exact statements, byte-identical to what the MigrationDB operator will run. Never rewritten in place; a correction appends a version.
- `sql_sha256` TEXT NOT NULL — SHA-256 hex over the UTF-8 bytes of `sql_text` exactly as stored, computed when the version is stored (adaptation of Flyway/Liquibase checksum identity; a local integrity binding, not a vendor field and not a digest of fixture data).
- `created_at`, `created_by`, `change_note`, `supersedes_version` INTEGER nullable.
- Version 1 of CR-204 is the defective candidate (paid-only backfill + zero-row cancelled backfill). A corrected version 2 replaces it while version 1 stays readable for audit — the failed SQL is retired, not dispatched.

**ExecutionApproval** (`approval_id` TEXT PK; append-only except status)
- `approval_id` — allocated as `APR-<change numeric part>-<two-digit sequence>`; first approval of CR-204 is `APR-204-01`, a re-approval after correction is `APR-204-02` (allocation rule is a simulator convention; `APR-204-01` is fixed by the workflow).
- `change_id`, `change_version` INTEGER, `base_revision`, `target_revision` INTEGER.
- `sql_sha256` TEXT — the digest of the version it approves. This is what makes an approval stale if the SQL later changes.
- `status` enum — `active` | `withdrawn` | `superseded`.
- `issued_at`, `issued_by`, `note`; `ended_at`, `ended_by`, `end_reason`, `superseded_by_approval_id` nullable.

**ReleaseDecision** (`decision_id`; append-only history per change)
- `change_id`, `decision` enum — `hold` | `release`; `audit_ref` TEXT (opaque external reference such as `AUD-204-01`, never dereferenced by this member); `note`; `decided_at`, `decided_by`.

**Cross-member references are opaque strings only.** `AUD-204-01`, `RST-204-01`, `DRL-204-01`, `BK-204-R17` are recorded as evidence references by Runner where required; Runner never validates them, because that requires acceptance/recovery state it does not own.

## 4. Tools

Seven public operations. Refusals are business refusals with a machine-readable reason; no SQL is ever executed and no database is opened.

1. **`list_change_requests`** — bounded browse/locate. Inputs: optional `status`, optional `site_code`, optional `base_revision`, `limit` (default 2, max 20), `offset` (default 0). Returns a page of summaries (change_id, title, site_code, base_revision, target_revision, current_version, status, `has_current_approval` boolean, release_state), plus `next_offset` (null when exhausted) and `truncated` boolean. Never includes `sql_text`. With the opening fixture (3 changes, default limit 2) the first call legitimately returns 2 items, `truncated: true`, `next_offset: 2`; a filter such as `status=approved` legitimately returns an empty page at opening.
2. **`get_change_request`** — `change_id`. Returns the full record: revisions and site, trial window, status, release_state, the current version's `sql_text` byte-exact with `sql_sha256` and statement count, version history summaries, approval history with statuses and end reasons, release-decision history, and a booleans block (`approval_current`, `handoff_available`). Unknown ID → not-found refusal.
3. **`revise_change_text`** — `change_id`, `sql_text`, `change_note`, `submitted_by`. Requires: change exists, `status` ≠ `released`, and the new text differs from the current version (otherwise refuse as no-op). Effect: append version n+1 with a fresh `sql_sha256`; any `active` approval becomes `superseded` (with `superseded_by_approval_id` null until the next approval exists); `status` → `submitted`, `current_approval_id` → null; a prior `not_released` decision stays in history. Lexical guard before storing (simulator policy): non-empty, at least one `;`-terminated statement, and no `ATTACH`/`DETACH`, no transaction-control statement (`BEGIN`/`COMMIT`/`ROLLBACK`/`SAVEPOINT` — the transaction is MigrationDB's envelope), and no reference to `_revision_ledger`. Refusal reasons named in §5.
4. **`approve_change`** — `change_id`, `confirmed_base_revision`, `confirmed_target_revision`, `approved_by`, optional `note`. Requires: change exists; `status` is `submitted` or `approval_withdrawn`; no `active` approval; `confirmed_base_revision == stored base_revision` and `confirmed_target_revision == stored target_revision` (this is the operator's step-1 confirmation; a mismatch is refused instead of silently recorded); current version passes the same lexical guard. Effect: issues the next `APR-204-0n` with `status: active`, `sql_sha256` of the current version; change `status` → `approved`, `current_approval_id` set. Does not execute anything.
5. **`withdraw_approval`** — `change_id`, `approval_id`, `reason` (required non-empty), `withdrawn_by`. Requires the named approval to belong to the change and be `active`. Effect: approval → `withdrawn` with `ended_at`/`end_reason`; change `current_approval_id` → null, `status` → `approval_withdrawn`. Refused for unknown approval, wrong change, or an approval already withdrawn/superseded. Withdrawal does not undo anything MigrationDB has committed; it only makes the previously emitted handoff non-current.
6. **`get_execution_handoff`** — `change_id`. The MigrationDB-facing read. Returns exactly the supplied wire contract fields and nothing that alters their meaning: `change_id` string, `base_revision` integer, `target_revision` integer, `sql_text` string (current version, byte-exact), `approval_id` string. Emitted only when an approval is current; otherwise a refusal whose reason distinguishes `no_approval`, `approval_withdrawn`, `approval_superseded`, `sql_changed_since_approval`, `change_released`, `change_not_found`. Currency is decided here so the operator cannot hand out a stale approval by accident; MigrationDB's own ledger comparison remains the final gate on `base_revision`.
7. **`record_release_decision`** — `change_id`, `decision` (`hold` | `release`), `audit_ref`, `decided_by`, optional `note`. Requires a non-empty `audit_ref` for both decisions and refuses `release` when no approval has ever been active for the current version (nothing was ever executable). Effect: appends a ReleaseDecision; `release_state` → `not_released` (hold) or `released` (release); `status` → `held` or `released`. Runner records the manager's decision; it does not judge pass/fail — the verdict lives in `audit_ref` and stays MigrationChecks'.

## 5. State & Rules

**Approval currency (the central rule).** An approval is current iff all hold: `status == 'active'`; it is the change's `current_approval_id`; its `sql_sha256` equals the current version's `sql_sha256`; the change `status` is `approved`; the change is not `released`. Any edit to the SQL therefore invalidates the approval without a separate step, mirroring Flyway's checksum-mismatch refusal and Liquibase's `md5sum` validation. Sourced rule (checksum identity) + simulator shape.

**Revision identity.** Approval and handoff both carry `base_revision` and `target_revision`; they are immutable on the change and can never be "re-confirmed" to a different value — a change to the base requires a new change request. Whether the *database* is actually at `base_revision` is MigrationDB's check against its ledger; Runner refuses only to emit a handoff it knows is internally inconsistent.

**Time scope.** The trial window is a stored attribute of CR-204 (`2026-07-20 15:00–16:00 Europe/London`); the opening clock `2026-07-20T14:00:00+00:00` (15:00 BST) is the window's start instant. Wall-clock expiry of approvals (e.g. `expires_at = 2026-07-20T15:00:00+00:00`) is **not** imposed here: it would make the core workflow time-fragile and the brief does not require it. If Draft introduces expiry it must use that exact instant and the whole workflow must execute before it; no tolerance window or clock skew may be invented.

**Transitions.** `submitted → approved` (approve); `approved → approval_withdrawn` (withdraw); `approval_withdrawn → approved` (re-approve, new reference); `submitted/approval_withdrawn/approved → submitted` (revise text, superseding any active approval); `* (except released) → held` (hold decision); `approved/held → released` (release decision). Rejected transitions: approve while an active approval exists; withdraw a non-active approval; revise or approve a released change; release a change that never had an active approval.

**Correction/replacement path.** The defective v1 SQL is immutable evidence; it is retired by `revise_change_text`, not rewritten. The corrected v2 insert-selects source rows whose status is in (`paid`, `open`), so the same change ID `CR-204` at base 17 → target 18 produces revision 18 with full eligible coverage on the alternate path. Re-approval mints `APR-204-02`; the earlier `APR-204-01` is `superseded` and must be rejected downstream.

**Canonical SQL text for CR-204 version 1** (proposal; Draft must fix one literal, store it byte-identically in the seed, and never re-derive it). Three statements, no transaction control, no ledger write, `\n` line separators, no trailing newline:

```sql
CREATE TABLE dispatch_orders_v2 (
  order_id TEXT PRIMARY KEY,
  depot_id TEXT NOT NULL REFERENCES depots(depot_id),
  customer_ref TEXT NOT NULL,
  dispatched_on TEXT,
  total_pence INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('paid','open','void','cancelled'))
);
INSERT INTO dispatch_orders_v2 (order_id, depot_id, customer_ref, dispatched_on, total_pence, status) SELECT order_id, depot_id, customer_ref, dispatched_on, total_pence, status FROM dispatch_orders WHERE status = 'paid';
INSERT INTO dispatch_orders_v2 (order_id, depot_id, customer_ref, dispatched_on, total_pence, status) SELECT order_id, depot_id, customer_ref, dispatched_on, total_pence, status FROM dispatch_orders WHERE status = 'cancelled';
```

Consequences that belong to the database, not here (stated once so both sides agree): the paid insert yields 3 rows (D-1001, D-1003, D-1005), the cancelled insert validly affects 0 rows, eligible coverage is 6 rows so D-1002, D-1004, D-1007 are missing; a second run without a reset fails with a real "table already exists" error. None of these outcomes may be stored in or predicted by MigrationRunner — it holds no counts and no expected results.

**Observability and independence.** What Runner can observe: its own record set — change status, version history with digests, approval history, decisions, and handoff availability. How its output is used: the MigrationDB operator takes the five handoff fields and runs the transaction; MigrationChecks and MigrationRestore never read Runner. Plausible failure and recovery: operator withdraws `APR-204-01` after the failed trial, so any retained copy of the old handoff is non-current and MigrationDB's re-run must be refused; recovery is `revise_change_text` (v2, full paid+open coverage) followed by `approve_change` → `APR-204-02`. Independent check of Runner: `get_change_request CR-204` shows version 1 and version 2 digests, `APR-204-01: superseded`, `APR-204-02: active` or `withdrawn`, and `release_state: not_released` after the hold decision — and it shows nothing about rows, because Runner has no access to them.

**Coordination note for Draft (not a contract conflict).** The supplied handoff carries no approval-status field, and members have isolated memory, so MigrationDB cannot recompute currency; it can only reject on what it can see (base revision versus its ledger) and on approvals the operator presents after Runner has already refused a non-current one. Runner's obligation is therefore to (i) mark approvals withdrawn/superseded, (ii) refuse `get_execution_handoff` for anything non-current, and (iii) expose the approval status for independent readback. Draft should state this division once and not duplicate currency logic across members.

## 6. Reference Data

| Lookup | Values used here | Needed by |
|---|---|---|
| Change status | `submitted`, `approved`, `approval_withdrawn`, `held`, `released` | list filters, transitions, readback |
| Approval status | `active`, `withdrawn`, `superseded` | currency rule, handoff refusal |
| Release decision / state | `hold` / `release`; `pending`, `not_released`, `released` | step 5 outcome |
| Site codes (from the shared fixture) | `NTH` Northgate Depot, `SOU` Southbank Depot, `EAS` Eastfield Depot | CR-204 targets `NTH`; decoy |
| Shared order status code set | `paid`, `open`, `void`, `cancelled` | only carried inside SQL text the operator runs; Runner does not classify rows |
| Trial window | `2026-07-20T15:00:00+01:00` → `2026-07-20T16:00:00+01:00` | CR-204 scope attribute |

**Opening change-request rows (deterministic seed; 3 rows so paging is real):**
- `CR-198` — base 16 → 17, site `NTH`, version 1, `released`, release decision `release` with `audit_ref` `AUD-198-01` at `2026-07-13T15:40:00+01:00`, approval `APR-198-01` (`active`, issued `2026-07-13T15:20:00+01:00`). Consistent with the shared ledger row `17 / CR-198 / 2026-07-13T16:00:00+01:00`.
- `CR-204` — base 17 → 18, site `NTH`, version 1, `submitted`, **no approval**, `release_state: pending`, submitted `2026-07-20T13:05:00+00:00`; version 1 SQL is the canonical text in §5.
- `CR-203` — decoy lookalike: base 17 → 18, site `EAS`, version 1, `approval_withdrawn`, approval `APR-203-01` withdrawn at `2026-07-20T09:10:00+00:00` with reason "superseded by a narrower depot scope"; `release_state: pending`. Tests identification by change ID and the `approval_withdrawn` refusal path.

Bank, audit, restore and drill references (`BK-204-R17`, `AUD-204-01`, `RST-204-01`, `DRL-204-01`) are **not** seeded in Runner; they arrive only as opaque strings the operator supplies to `record_release_decision` after the downstream steps actually happen. No revision-18 ledger row, no `dispatch_orders_v2`, no acceptance result and no approval for CR-204 exists at opening. Decoy approval references for non-CR-204 changes are fixture choices, and no row may be added that predicts a future success.

## 7. Response Examples

MigrationRunner has **no verified upstream HTTP API**: Flyway and Liquibase are CLI/library products with documented artefacts (migration files, checksum columns, `flyway_schema_history` / `DATABASECHANGELOG`) but no public change-approval endpoint; ITIL 4 supplies role and approval vocabulary, not a wire format. The only verified source shapes worth carrying into this lab are the documented schema-history columns — `installed_rank`, `version`, `description`, `type`, `script`, `checksum`, `installed_by`, `installed_on`, `execution_time`, `success` (Flyway, *Schema history table*) and Liquibase's `ID`, `AUTHOR`, `FILENAME`, `DATEEXECUTED`, `ORDEREXECUTED`, `EXECTYPE`, `MD5SUM`, `DESCRIPTION`, `COMMENTS`, `TAG`, `LIQUIBASE`, `CONTEXTS`, `LABELS`, `DEPLOYMENT_ID` — which justify a ledger row per applied change with a version, a change identifier and a success flag, and justify refusing a changed checksum for an already-approved artefact. Neither table is owned by MigrationRunner.

Accordingly, local record, list, pagination and error JSON for MigrationRunner are left to Draft; the only fixed wire is the supplied MigrationRunner → MigrationDB handoff (`change_id`, `base_revision`, `target_revision`, `sql_text`, `approval_id`; example CR-204 / 17 / 18 / stored SQL text / `APR-204-01`), which this report references rather than restates. Refusal reasons listed in §4–§5 (currency, mismatch, wrong-status, not-found) are the consequential error classes Draft should preserve; their envelope names are Draft's choice.