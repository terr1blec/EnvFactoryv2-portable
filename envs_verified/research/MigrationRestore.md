## 1. Direction

MigrationRestore is the recovery-governance console for Kestrel Freight's SQLite release lab: it imports the failed acceptance audit and the revision-17 backup, issues one restore authorization, and records drill evidence only after a post-restore readback matches the authorization. It fills the gap between "the trial failed" (MigrationChecks) and "the lab is safely back at revision 17 with proof" (MigrationDB executes; nobody but this desk can authorize or certify it).

## 2. Overview

The operator is the recovery lead at Kestrel Freight's Manchester data-platform lab (Europe/London, clock 2026-07-20T14:00:00Z, GBP pence). Two connected workflows: (a) *authorize* — import AUD-204-01 (verdict `fail`, revision 18, digest from the current database readback), import the backup registration BK-204-R17 (revision 17), re-check that audit revision/digest still match the current database readback, then issue RST-204-01 naming backup, expected restored revision 17, failure audit and reason; (b) *certify the drill* — import MigrationDB's post-restore readback (BK-204-R17, restored_revision 17, source_count 7, target_present false, fk_violations 0, digest equal to the backup digest) and only then record DRL-204-01, exposing failed audit + authorization + drill evidence for independent readback.

Scope: one change (CR-204) and one logical in-memory database; the desk holds *references and evidence*, never data. Meaningful exclusions: it never opens SQLite, never rewrites SQL or edits the acceptance verdict, never runs backups (MigrationDB takes them), does not schedule future drills, and does not maintain a multi-change DR runbook.

Source status: the supplied ecosystem is a business workflow, not a vendor API, and no public API specification exists for a "recovery authorization / drill evidence" service. The evidence basis is control literature, applied as simulation policy (labelled below): backup copies must be tested, restores must be exercised and evidenced (ISO/IEC 27001:2022 Annex A 8.13 Information backup), continuity arrangements must be exercised on a planned programme (ISO 22301:2019, clause 8.5 Exercise programmes), impact tolerances must be demonstrated through severe-but-plausible scenario testing (PRA Supervisory Statement SS1/21, *Building operational resilience: impact tolerances for important business services*), and authorization is separated from execution as in ITIL 4 change enablement / four-eyes release control. The physical facts this desk must judge — that a restore overwrites the destination database, that a foreign-key check returns rows only for violations, and that `PRAGMA integrity_check` returns `ok` — come from the SQLite documentation (Backup API `sqlite3_backup_init/step/finish`; `PRAGMA foreign_key_check`; `PRAGMA integrity_check`). Those facts constrain the readback values the desk accepts; they are not operations the desk performs. Response shapes for this member are therefore simulator-local (Section 7).

## 3. Entities

All records are local to MigrationRestore's isolated memory. Card keys marked *(portable)* are fixed by the shared contract and must keep those names/types.

**AuditEvidenceImport** — verbatim copy of one MigrationChecks audit; the only acceptance evidence the desk may reason from.
`import_local_id` TEXT; `audit_id` TEXT *(portable, e.g. AUD-204-01)*; `change_id` TEXT *(portable, CR-204)*; `verdict` enum {pass, fail, inconclusive} *(portable)*; `observed_revision` INTEGER *(portable, e.g. 18)*; `evidence_digest` TEXT *(portable; opaque digest exactly as produced by MigrationDB — never recomputed here)*; `missing_keys` list[TEXT] *(portable; order IDs such as D-1002; may be a partial page)*; `missing_next_offset` INTEGER|null and `missing_truncated` BOOLEAN (local page metadata from the audit readback); `failure_codes` list[TEXT] *(portable; opaque, e.g. SHORT_COPY)*; `audit_created_at` TEXT ISO 8601 (source timestamp from MigrationChecks, used only for ordering); `imported_at` TEXT ISO 8601; `is_current` BOOLEAN (newest import for that change).

**BackupReference** — the desk's copy of MigrationDB's registered snapshot; proves which revision was captured. `backup_id` TEXT *(portable, BK-204-R17)*; `change_id` TEXT; `revision` INTEGER (17); `source_count` INTEGER (7); `digest` TEXT (as registered by MigrationDB); `taken_at` TEXT ISO 8601; `recorded_at` TEXT ISO 8601. Immutable per `backup_id`.

**PreAuthorizationReadback** — the current database readback used to test staleness before authorizing. `readback_id` TEXT; `change_id` TEXT; `revision` INTEGER; `target_present` BOOLEAN; `source_count` INTEGER; `fk_violations` INTEGER; `digest` TEXT; `observed_at` TEXT ISO 8601; `imported_at` TEXT ISO 8601; `is_current` BOOLEAN.

**RecoveryAuthorization** — the artifact handed to MigrationDB (RST-204-01). `authorization_id` TEXT *(portable)*; `change_id` TEXT; `backup_id` TEXT; `expected_restore_revision` INTEGER *(portable, 17)*; `failure_audit_id` TEXT *(portable, AUD-204-01)*; `reason` TEXT *(portable, human rationale, e.g. "short key coverage")*; frozen copies of the evidence it was issued on: `audit_verdict`, `audit_observed_revision`, `audit_digest`, `backup_revision`, `backup_digest`, `readback_revision`, `readback_digest`; `status` enum {issued, used, superseded}; `issued_at` TEXT; `superseded_by_authorization_id` TEXT|null; `superseded_reason` TEXT|null.

**RestoreReadback** — MigrationDB's post-restore observation attached to one authorization. `readback_local_id` TEXT; `authorization_id` TEXT; `backup_id` TEXT *(portable)*; `restored_revision` INTEGER *(portable)*; `source_count` INTEGER; `target_present` BOOLEAN; `fk_violations` INTEGER; `digest` TEXT *(portable)*; `received_at` TEXT; `is_current` BOOLEAN; computed `matches` map (see R3). Repeat attempts create new readbacks; earlier ones become not current but are retained.

**DrillEvidence** — the terminal certification (DRL-204-01). `drill_id` TEXT; `authorization_id` TEXT; `change_id` TEXT; `backup_id` TEXT; `expected_restore_revision` INTEGER; `restored_revision` INTEGER; `source_count` INTEGER; `target_present` BOOLEAN; `fk_violations` INTEGER; `digest` TEXT; `backup_digest` TEXT; `readback_local_id` TEXT; `recorded_at` TEXT ISO 8601. One drill per authorization; immutable.

No `total_pence`, order or depot row is stored here: those live in MigrationDB and arrive only as counts/digests (SQLite foreign-key semantics: `PRAGMA foreign_key_check` yields rows only for violations, so "0" is the clean state — SQLite docs).

## 4. Tools

Capability-level only; local names/signatures/envelopes are Draft's. Nine focused tools, none of which executes SQL or contacts a database.

1. **Import audit evidence** (MigrationChecks → here). Inputs: `audit_id`, `change_id`, `verdict`, `observed_revision`, `evidence_digest`, `missing_keys`, `missing_next_offset`, `missing_truncated`, `failure_codes`, `audit_created_at`, plus the member clock. Effect: stores a verbatim import; sets `is_current=false` on prior imports for the change and marks any still-`issued` authorization built on an older audit as `superseded` (retirement path, not deletion). Refusals: duplicate `audit_id` with different payload (`AUDIT_IMPORT_CONFLICT`); timestamp before 2026-07-20T14:00:00Z; empty `audit_id`/`change_id`. A `pass` verdict **is** accepted as evidence — the refusal to recover belongs one step later, so the operator can see why nothing was authorized.

2. **Import backup reference** (from MigrationDB `list_backups` readback). Inputs: `backup_id`, `change_id`, `revision`, `source_count`, `digest`, `taken_at`. Effect: registers the snapshot reference that later supplies `expected_restore_revision = revision`. Refusals: same `backup_id` with different revision/digest/change (`BACKUP_REFERENCE_CONFLICT`) — a reference is never rewritten; register the other snapshot under its own ID instead.

3. **Import current database readback** (from MigrationDB `read_state`). Inputs: `change_id`, `revision`, `target_present`, `source_count`, `fk_violations`, `digest`, `observed_at`. Effect: stores a `PreAuthorizationReadback`, marking older ones not current. This is the value the staleness comparison uses; the desk never derives it.

4. **Assess recovery** (read-only, no writes). Inputs: `change_id`, `audit_id`, optional `backup_id` (default: latest reference for the change), optional `readback_id` (default: current one). Effect: returns `eligible` boolean, ordered `blockers` list (R1/R2 codes), the evidence values compared, and a **preview** of the wire that would be issued. Safe to call repeatedly — that is how the operator reproduces the decision independently of any earlier run.

5. **Issue authorization** (here → MigrationDB). Inputs: `change_id`, `audit_id`, `backup_id`, `reason`, optional `authorization_id`, clock. Effect: re-runs the assessment; on success stores status `issued`, supersedes any other outstanding `issued` authorization for the same change, and returns exactly the consumer's wire: `authorization_id` (RST-204-01), `change_id` (CR-204), `backup_id` (BK-204-R17), `expected_restore_revision` (17), `failure_audit_id` (AUD-204-01), `reason`. Refusals: any blocker from the assessment (notably verdict `pass` → `VERDICT_NOT_RECOVERABLE`, and audit/readback digest or revision disagreement); unknown audit or backup; duplicate `authorization_id`.

6. **Record restore readback** (MigrationDB → here). Inputs: `authorization_id`, `backup_id`, `restored_revision`, `source_count`, `target_present`, `fk_violations`, `digest`, clock. Effect: stores a `RestoreReadback` and the `matches` map (R3). Refusals: unknown or `superseded` authorization (stale authorization — re-assess and re-issue first); readback naming a different `backup_id` than the authorization (`READBACK_BACKUP_MISMATCH`, stored as a non-matching readback only if the authorization is valid, never silently dropped). A refused restore in MigrationDB produces no readback; that is visible as an authorization still `issued` in the case readback.

7. **Record drill evidence**. Inputs: `authorization_id`, `readback_local_id`, clock. Effect: only when every R3 check is true, writes DRL-204-01 and marks the authorization `used`; a repeat call on a used authorization returns the existing drill unchanged (idempotent, immutable). Refusals, each named: `REVISION_MISMATCH`, `DIGEST_MISMATCH`, `SOURCE_COUNT_MISMATCH`, `TARGET_PRESENT_AFTER_RESTORE`, `FK_VIOLATIONS_PRESENT`, `READBACK_NOT_CURRENT`, `AUTHORIZATION_NOT_ISSUED`. Nothing is recorded on refusal.

8. **Get recovery case**. Inputs: `change_id` plus `missing_limit`/`missing_offset` for the missing-key page. Effect: the full readback the release manager and auditor use — current and historical audits with verdicts and digests, backup references, readbacks, the **authorization list** with statuses, the drill evidence, computed cross-checks (audit digest vs current readback digest, restored_revision vs expected, digest vs backup digest), and a case state summary (`no_audit`, `awaiting_backup`, `awaiting_readback`, `blocked`, `authorized`, `awaiting_restore_readback`, `drill_recorded`, `recovery_refused_pass`).

9. **List authorizations**. Inputs: optional `change_id`, optional `status`, `limit`, `offset`. Effect: bounded discovery page newest-first with `next_offset` and explicit `truncated`; lets an operator see the superseded RST alongside its replacement.

Deliberately omitted: any tool that computes a digest, runs SQL, edits audit fields, deletes evidence, or authorizes in the same call that imports the audit.

## 5. State & Rules

**R1 — Authorization eligibility (all must hold; first failure wins the blocker order).**
- `AUD-204-01` imported and `is_current` for CR-204 (`AUDIT_NOT_CURRENT` / `AUDIT_NOT_IMPORTED`).
- Verdict is `fail` or `inconclusive`; a `pass` is never recoverable (`VERDICT_NOT_RECOVERABLE`) — the desk does not "un-pass" or re-judge the audit, per the shared authority split.
- Audit `observed_revision` equals the backup's… no: it must **exceed** nothing by arithmetic except that the backup must be strictly older: `backup.revision < audit.observed_revision` (`BACKUP_NOT_PRIOR`). The backup is the pre-change good state.
- Audit `evidence_digest` equals the current `PreAuthorizationReadback.digest` and audit `observed_revision` equals its `revision` (`DIGEST_MISMATCH` / `REVISION_MISMATCH`) — this is the "digest matches the database readback" confirmation and the stale-evidence gate.
- `backup.change_id == audit.change_id` (`BACKUP_CHANGE_MISMATCH`) and the backup is registered (`BACKUP_UNKNOWN`).
- `expected_restore_revision` is **not** supplied by the caller as a free number: it is taken from `backup.revision` (17) at issue time, which is how the shared example "BK-204-R17, expected_restore_revision 17" is reached without inventing a base-revision field that the audit wire does not carry.

**R2 — Staleness and invalidation.** Digests are opaque, exact, case-sensitive strings; never normalised, truncated or recomputed (`RELATED: SQLite has no built-in digest function used here — the hash is MigrationDB's application-level value for the restored page image`). A newer audit import for the same change supersedes still-unused authorizations for older audits. A newer database readback that moves revision or digest makes the earlier assessment non-reproducible: `assess_recovery` reports the mismatch and MigrationDB would reject the stale authorization (its own rule: the authorization's audit must match the current failed revision). The desk's recovery path is to import the fresh readback and issue a replacement authorization, which occupies `RST-<nnn>-02`-style IDs and leaves RST-204-01 visibly `superseded` — evidence is retired, never rewritten. Corollary: the desk cannot force a known-wrong authorization onto the database; it can only re-issue.

**R3 — Drill evidence match matrix** (all true to record DRL-204-01): `readback.authorization_id` = the authorization; `readback.backup_id == authorization.backup_id`; `restored_revision == expected_restore_revision == backup.revision` (17); `source_count == backup.source_count` (7); `target_present == false` (the restored page image has no `dispatch_orders_v2` — a consequence of restoring revision-17 pages, not of running down-SQL); `fk_violations == 0` (the retained staging decoy S-9002/ZZZ raises no violation because `intake_staging` carries no declared foreign key in this fixture); `digest == backup.digest` exactly; readback is the current one for that authorization.

**R4 — Immutability and corrections.** Audit imports, backup references, restore readbacks and drill evidence are append-only; corrections happen by superseding (new audit import, new readback, new authorization) and the superseded item stays readable. Wrong-reference mistakes covered: importing an audit that is actually the *passed* corrected run (→ recovery refused, `recovery_refused_pass`); importing BK for the wrong change (`BACKUP_CHANGE_MISMATCH`); importing a readback from a different backup; issuing an authorization whose `authorization_id` is already used. Wrong-time inputs: an event timestamp earlier than 2026-07-20T14:00:00Z, or an authorization issued before the audit import it rests on, is refused rather than back-dated. A caller assertion cannot override stored predecessor facts: a readback claiming revision 17 for a different backup, or a drill request citing a readback that failed one check, is rejected with that specific code.

**R5 — Bounded reads and honest short results.** Missing-key pages: `limit` 1–200, default 50; a response carries `missing_keys`, `missing_next_offset` (null at the end) and `truncated`. A fail audit whose missing list is legitimately empty (e.g. coverage complete but a foreign-key or schema check failed) must be displayable as an empty page with `truncated=false` — an empty missing-key list is *not* evidence of a pass, and only MigrationChecks decides verdict. When `missing_truncated` is true on import, the desk records the partial page and a note that keys continue at the offset; it never summarises a truncated list as "no further gaps". The worked fixture produces three missing keys (D-1002, D-1004, D-1007) for the paid-only backfill, so a `limit=1` page is silently short by design and must show `truncated=true, next_offset=1`.

**R6 — Time.** `current_time` defaults to 2026-07-20T14:00:00+00:00 for every tool; recorded stamps are ISO 8601 with offset (+01:00 during BST). Ordering is enforced forward only (import → assess → issue → readback → drill). The trial window 2026-07-20 15:00–16:00 Europe/London (=14:00–15:00Z) is *context*; the window and its deadline belong to the change record in MigrationRunner and are not on this member's wire, so **simulator choice**: the desk records and orders timestamps but does not refuse work because the clock has passed 15:00Z. No clock skew or future tolerance is introduced.

**R7 — Authority separation.** Only MigrationRestore authorizes recovery and records drill evidence; it does not decide acceptance, execute SQL, take backups, or release the change. "Cancelled" in `dispatch_orders.status` is source data and never a recovery trigger; `CR-204` is a failed trial, not a cancelled migration.

**Unresolved / left to Draft.** The complete failure-code vocabulary emitted by MigrationChecks is opaque here (the desk preserves codes verbatim and validates none); the digest's internal algorithm and row ordering are MigrationDB's; the local status catalogs (`issued/used/superseded`, blocker codes) are simulator choices, not source facts.

## 6. Reference Data

| Lookup | Representative values | Needed by |
|---|---|---|
| Audit verdict (closed) | `pass`, `fail`, `inconclusive` | R1: only fail/inconclusive is recoverable |
| Authorization status (local, closed) | `issued`, `used`, `superseded` | case readback, list filter, R2 retirement |
| Blocker codes (local, closed) | `AUDIT_NOT_IMPORTED`, `AUDIT_NOT_CURRENT`, `VERDICT_NOT_RECOVERABLE`, `REVISION_MISMATCH`, `DIGEST_MISMATCH`, `BACKUP_UNKNOWN`, `BACKUP_CHANGE_MISMATCH`, `BACKUP_NOT_PRIOR`, `READBACK_MISSING`, `SOURCE_COUNT_MISMATCH`, `TARGET_PRESENT_AFTER_RESTORE`, `FK_VIOLATIONS_PRESENT`, `READBACK_NOT_CURRENT`, `AUTHORIZATION_NOT_ISSUED` | assessment and refusal messages |
| Failure codes (peer-owned, open list — opaque) | `SHORT_COPY` (representative only) | carried through in evidence; never interpreted |
| Case identifiers | change `CR-204`, backup `BK-204-R17`, audit `AUD-204-01`, authorization `RST-204-01`, drill `DRL-204-01` | all workflows; drill/authorization defaults |
| Revision facts | opening 17, target 18, expected_restore_revision 17 (= BK-204-R17 revision) | R1, R3 |
| Fixture counts at revision 17 | `dispatch_orders` 7 rows; eligible (paid|open) 6; statuses present: paid 3, open 3, void 1, cancelled 0; staging rows 2 (S-9001 NTH valid, S-9002 ZZZ decoy) | sanity of readbacks; `source_count` match |
| Money/units/zone | integer pence in `total_pence`, GBP; dates ISO text; Europe/London (+01:00 BST) | context only — the desk stores no amounts or conversions |

No digest, expected count or drill result is preseeded: every digest is MigrationDB's derived value for the current page image, and `source_count` 7 is a consequence of the fixture, not a stored expectation the desk may enforce ahead of the readback.

## 7. Response Examples

No public API specification exists for this member's responsibility, so there are **no verified vendor response shapes** to reproduce; a source-response example here would be fabrication. What follows are the simulator-local handoff shapes the shared contract already fixes (referenced, not redesigned) and the local readbacks Draft must design.

Audit evidence in (audit_id, change_id, verdict, observed_revision, digest, missing_keys, failure_codes):
`AUD-204-01, CR-204, fail, 18, <digest from MigrationDB>, [D-1002], [SHORT_COPY]` — the single-key list is one bounded page of the three actually missing.

Authorization out (the exact MigrationDB `restore_backup` inputs):
`authorization_id=RST-204-01, change_id=CR-204, backup_id=BK-204-R17, expected_restore_revision=17, failure_audit_id=AUD-204-01, reason="short key coverage"`.

Post-restore readback in (backup_id, restored_revision, source_count, target_present, fk_violations, digest):
`BK-204-R17, 17, 7, false, 0, <digest equal to the backup's>` — the values that permit DRL-204-01.

Local shapes Draft owns: the case readback, the blocked assessment (`eligible=false`, `blockers=["VERDICT_NOT_RECOVERABLE"]` for a pass), the bounded authorization page (`items`, `next_offset`, `truncated`), and error envelopes. Documented consequences, not shapes: a committed-but-partial revision 18 result is auditable and recoverable; a rolled-back attempt leaves nothing to restore and is likewise a failed-audit case; a restore that MigrationDB rejects for a stale authorization yields no readback, so the desk shows the authorization still `issued` and no drill evidence.