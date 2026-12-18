## 1. Direction

**PatchLint** — the independent style/lint gate of CodePatchBench: it owns lint policy `lint-policy-v3` and produces a revision-bound findings review (`lint-2041-a` = `open_findings` at digest `3f9c…`, `lint-2041-b` = `clean` at `b41d…`) that the change author corrects against and the release manager cites as evidence. It fills the gap of style review in the patch bench: no other member may judge formatting/import hygiene, and no verdict may be inferred from a test pass.

## 2. Overview

The operator is the style reviewer (`style.reviewer`) at Halcyon Systems. PatchLint is isolated: it holds one policy record, review records, imported snapshot pages (line-numbered file text copied from PatchRepo's bounded `read_file_page`) and findings with dispositions. Its connected workflows are (a) *review-and-report*: open a review bound to a 40-hex revision digest and a file scope, import every scoped file page by page to EOF, finalize real rule evaluation, and page the findings the author must fix; and (b) *re-review after correction*: open a fresh review at the new digest and return an empty finding page with `clean`.

**Source basis and limitation.** PatchLint is not a vendor API; there is no public HTTP specification for this product because it is a bench-local evaluation member. The behavioural basis is documented Python lint tooling: **pycodestyle** (E501 "line too long", `maximum_line_length` / `--max-line-length` option), **Pyflakes** (`F401 … imported but unused` messages), and **flake8** as the aggregator that maps pycodestyle `E`/`W` and Pyflakes `F` codes into one selected code set (`--select`, `--extend-select`, `--per-file-ignores`, `noqa` filtering). Consulted from knowledge of those projects' public documentation (pycodestyle 2.x, Pyflakes 3.x, flake8 6/7.x); exact patch versions were **not** verified in this run. All request/response JSON here is simulator-local, not a vendor contract; Draft owns envelopes, defaults and pagination field names within the shared contract. Scope exclusions: PatchLint never edits code, never executes Python, never parses ASTs for correctness, never runs tests, never creates tickets, never approves merges; it implements only the two policy rules `E501` and `F401` and no other pycodestyle/Pyflakes code, so a `E302` blank-line defect in the same snapshot is deliberately invisible (closed catalogue).

## 3. Entities

**LintPolicy** (owner: style reviewer; one active record)
- `policy_id` str: `lint-policy-v3` (fixed join value; unknown ids must be refused).
- `service` str `halcyon/pricing-core`; `status` enum `active|superseded` — `active` at `2026-07-20T14:00:00Z`.
- `max_line_length` int `88` (unit: characters, newline excluded).
- Rule catalogue, closed set of two entries, each `{rule, severity, waivable, description}`: `E501` / severity `error` / `waivable=false` / "line longer than max_line_length"; `F401` / severity `error` / `waivable=false` / "imported name never used". Severity `error` for both is fixed by the brief ("`E501` and `F401` are errors"); `waivable=false` is a simulator policy choice so that the only clearance path is a corrected revision.
- `policy_fingerprint` (short hex str) + `updated_at`, used so an old review can prove which policy text it was judged under.

**LintReview** (owner: style reviewer; immutable after finalize)
- `review_id` str supplied by the operator (`lint-2041-a`, `lint-2041-b` in the fixtures; local allocation rule = operator-named, unique).
- `ticket_id` str `CHG-2041` (fixed join); other ids refused.
- `revision_label` str optional, recorded verbatim and opaque (`r-2041-a` / `r-2041-b`); the authoritative join is the digest.
- `revision_digest` 40-hex lowercase str: the review target (`3f9c1a7d5b2e6480c9d1b0a6f4e2d7c8b5a19034`, `b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14`).
- `policy_id` + policy snapshot (`max_line_length`, rule catalogue, fingerprint) captured at open, so a later policy edit cannot silently re-judge history.
- `scope` list[str]: normalized, deduped, order-preserving file paths copied from the producer handoff (PatchDiff scope → PatchRepo revision scope). Fixture scope A: `["pricing/discounts.py", "tests/test_discounts.py"]`. B's third path is not fixed by the brief — the operator copies B's scope from PatchRepo's revision readback.
- `status` enum `draft|finalized`; `verdict` `clean|open_findings|null` (null while draft).
- `counts` object of ints: `{findings_total, errors, warnings, info, open, waived, fixed}`.
- `snapshot_fingerprint`: per-path `content_sha256` (16-hex lowercase str) recorded at finalize.
- `created_at`, `finalized_at` ISO-8601 UTC str; `reviewer` `style.reviewer`.

**SnapshotPage** (imported evidence, append-only inside a draft review)
- `review_id`, `revision_digest`, `path` str, `offset` int (0-based line offset), `limit` int (1–200), `content_sha256` 16-hex str as reported by PatchRepo's page (whole-file content digest, constant across pages of one path), `items` list of `{line_no: int (1-based), text: str (newline-free)}`, `next_offset` int|null, `truncated` bool, `seq` int, `imported_at`.
- Coverage per path is derived, never asserted: `lines_imported`, `complete` (last accepted page had `truncated=false`), `expected_next_offset`.

**LintFinding** (derived at finalize; ordinal-stable)
- `ordinal` int 1..n in the fixed order `(file, line, rule)`; `file` str, `line` int, `rule` enum `E501|F401`, `severity` enum `error|warning|info`, `message` str (opaque to consumers), `disposition` enum `open|waived|fixed` (default `open`).
- Fixture-derived content (must fall out of the imported text, never be seeded): review `lint-2041-a` → `E501` at `pricing/discounts.py:42`, message `line too long (92 > 88 characters)`; `F401` at `pricing/discounts.py:9`, message `'<name>' imported but unused` (Pyflakes wording). `lint-2041-b` → no findings.

**Cross-member joins PatchLint emits or consumes** (respect the supplied contract verbatim, one reference only): outbound review payload `{review_id, revision_digest, policy_id, items[{file, line, rule, severity, message, disposition}], counts, verdict}` for `PatchDiff.ingest_lint_review` and for `PatchMerge`'s `lint_ref` check; inbound page payload from `PatchRepo.read_file_page` `{revision_digest, path, offset, limit, content_sha256, items[{line_no, text}], next_offset, truncated}`. No shared database, no cross-member read, no re-derivation of peer ids.

## 4. Tools (capabilities; local names/signatures/envelopes left to Draft)

Eight focused public capabilities, all operator-driven, none a one-call solution:

1. **Read the active policy** (`{"policy_id"}"`, default `lint-policy-v3`) → policy record with line limit, rule catalogue, severity, `waivable`, fingerprint. Refuses unknown/`superseded` id (`policy_not_found`). Doubles as the readback proving the policy is unchanged across the whole workflow.
2. **Open a review** — inputs: `review_id`, `ticket_id`, `revision_digest`, `policy_id`, `scope`, optional `revision_label`. Validations: ticket must be `CHG-2041` (`ticket_not_found`); digest must be `^[0-9a-f]{40}$` (`invalid_digest`); scope non-empty, ≤ 20 entries, after normalization free of absolute paths, `..` and empty strings (`invalid_scope`); policy active. Idempotency: identical replay of an existing `review_id` with the same ticket/digest/policy/normalized scope returns the stored review with `created=false`; any differing field on a used `review_id` returns `duplicate_conflict`. Effect: `draft` review, `verdict=null`, zero counts, `created_at` from the bench clock.
3. **Import one bounded snapshot page** — inputs copied from PatchRepo's page readback: `review_id`, `revision_digest`, `path`, `offset`, `limit`, `content_sha256`, `items`, `next_offset`, `truncated`. Refusals: `review_not_found`; `review_finalized` (a finalized review accepts no more evidence); `digest_mismatch` (page digest ≠ review digest — this is the stale-evidence guard); `scope_violation` (path not in the review scope, e.g. `pricing/quotes.py`); `invalid_limit` / `page_limit_exceeded` (limit must be 1–200, and at most 200 lines are ever accepted in one call); `invalid_content_digest`; `content_conflict` (same `review_id`+`path` with a different `content_sha256` than earlier pages, or a re-import of the same line range with different text); `page_sequence_mismatch` (first page offset ≠ 0, or offset ≠ the prior accepted page's `next_offset`); `invalid_page_shape` (`line_no` not `offset+index+1`, `text` containing a newline, `len(items) > limit`, `truncated=true` with `next_offset ≠ offset+len(items)`, or `truncated=false` with a non-null `next_offset`). Idempotent identical retry answers `imported=false` without duplicating lines. Effect: lines stored, coverage recomputed.
4. **Finalize the review** — inputs `review_id`. Refuses `review_not_finalized`-preconditions: `review_not_found`; already finalized (`review_finalized`, no mutation); `incomplete_snapshot` when any scope path never reached `truncated=false` (the error names each path with its `expected_next_offset`, so a partial read can never yield a passing style gate). Effect: runs the two-rule evaluation over all imported lines of every scoped path under the stored policy snapshot, assigns ordinals, counts, `verdict = open_findings` if any open finding with severity `error`, else `clean`; records `finalized_at` and per-path `content_sha256`. Verdict and findings are then immutable.
5. **Get one review** (readback, safe to call repeatedly) — returns review header (ticket, label, digest, policy id + fingerprint, scope, status, verdict, counts, timestamps), per-path coverage (`lines_imported`, `complete`, `content_sha256`, `expected_next_offset`), finding summary, and a **live independent recheck**: recomputes findings from the stored pages and stored policy snapshot and returns `{match: bool, stored_counts, recomputed_counts, policy_drift: bool}`. `policy_drift` is true if the active policy fingerprint no longer equals the snapshot the review was judged under. This call is the reproducible read-only check that must be consulted even after a `clean` verdict.
6. **List findings, bounded** — inputs `review_id`, `offset`, `limit` (1–50), optional `rule`, optional `disposition`. Returns items in ordinal order plus `total`, `next_offset` int|null, `truncated` bool. Refuses `review_not_finalized` while draft, `offset_out_of_range` past the end. A clean review returns `items=[]`, `next_offset=null`, `truncated=false` — an ordinary short/empty result, not an error.
7. **Read one stored snapshot page** (read-only audit) — inputs `review_id`, `path`, `offset`, `limit` (1–200) → numbered lines, `content_sha256`, `next_offset`, `truncated`; refuses paths outside the review scope and offsets beyond the imported range. Lets an auditor reproduce a finding's citation without re-importing or trusting the producer's page.
8. **Record a finding disposition** — inputs `review_id`, `file`, `line`, `rule`, `disposition`, optional reviewer `note`. Rules: unknown finding → `finding_not_found`; `open`→`waived` only when the rule is `waivable` **and** severity is not `error`, otherwise `waiver_not_permitted` (true of `E501`/`F401` under `lint-policy-v3`); `open`→`fixed` is refused (`fixed_requires_new_revision`) because clearance is evidenced by a new review at the new digest, not by assertion; re-setting the current disposition is an idempotent no-op. A successful change is noted, updates `counts.waived`/`counts.open`, and never changes `verdict`. PatchDiff may copy dispositions with `ingest_lint_review` but cannot change them, matching the shared contract.

Explicitly no tools for: editing code, running Python/pytest, computing coverage, exporting logs, approving merges, or a `list_reviews` index (the review ids are known join values; adding a second listing tool would be redundant).

## 5. State & Rules

**Lifecycle.** `draft review (digest+scope+policy snapshot) → snapshot pages imported per scoped path → contiguous coverage to EOF → finalize (findings+verdict, immutable) → dispositions (verdict unchanged) → payload consumed by PatchDiff / cited by PatchMerge`. A review never leaves `finalized` and its digest never changes; correcting a revision means a *new* review id at the *new* digest, never re-labelling or editing the old one. `lint-2041-a` (digest `3f9c…`) must remain readable and `open_findings` after `lint-2041-b` (digest `b41d…`) is `clean`.

**Digest binding / staleness (from the shared contract).** Every imported page must carry the review's exact 40-hex digest and every path's 16-hex `content_sha256`. A review is valid evidence only for its own digest; a `lint-2041-b` ref presented alongside any digest other than `b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14` is stale and must not be accepted downstream. PatchLint itself has no view of `main`, so it never claims "current" — it only binds to a digest and refuses mismatched pages.

**Scope.** Only paths the reviewer declares in `scope` (copied from the producer handoff) may be imported or read back. Out-of-scope requests (`pricing/quotes.py`, `tests/test_quotes.py` — the unaffected files) are `scope_violation` and write nothing.

**Boundedness.** ≤ 200 lines per accepted page, ≤ 50 findings per page, 1–200 line readbacks; every list carries `next_offset` (int or null) and `truncated` (bool). Whole files are never returned in a single silent call; a short or empty page (`truncated=false`, `items=[]`) is a normal terminal result.

**Completeness gate.** `clean` may only be issued after every scoped path has been read to EOF. Reading the first 80 lines of a 120-line file leaves `complete=false`, so finalize refuses with `incomplete_snapshot`; this is deliberate — an apparent success (no findings so far) is never promoted to a verdict without coverage of the whole scoped file, mirroring the bench's "no stale passes, no partial runs" posture.

**Rule evaluation (simulator-adapted subset of pycodestyle/Pyflakes; no package installs, no subprocess).**
- `E501`: for each stored line, length = number of characters excluding the trailing newline, trailing whitespace retained; flagged when length > `max_line_length` (88). Message follows pycodestyle's wording `line too long (92 > 88 characters)`. Tabs count as single characters (pycodestyle's length check treats length as `len(line)`; irrelevant to the fixtures).
- `F401`: for each import statement (`import a, b as c` / `from m import x, y as z`, including multi-line parenthesized forms folded until brackets balance, at any indent), collect binding names; `import *` is skipped. A binding is used if its name occurs elsewhere in the file as a whole word, or as a string entry of `__all__`. Otherwise one `F401` per unused binding, reported on the statement's first line, with Pyflakes' message form `'<name>' imported but unused`. Fixture: `pricing/discounts.py:9`.
- Out-of-catalogue codes (`E302`, `W291`, `F841`, …) are never produced; this is the documented decoy behaviour, not a defect.
- `noqa` inline suppression is **deliberately out of the constrained subset** (deviation from flake8, where flake8 filters results by `noqa`): policy-level `waivable=false` is the only suppression path, keeping the verdict deterministic. Marked as a simulator choice.
- Findings are ordered `(file, line, rule)` with 1-based ordinals; counts derived: `errors`, `warnings`, `info`, `open`, `waived`, `fixed`, `findings_total`. Verdict gate is *open error-severity findings > 0 → `open_findings`*, else `clean`. Under this policy only error rules exist, so `open_findings` ⇔ `findings_total > 0`.

**Authorizing evidence.** A `clean` verdict means: real `E501`/`F401` evaluation over complete imported content of every scoped path at one exact digest, under a stored policy snapshot, with zero open findings; its time scope is that digest only; its subject scope is that path list only. If the active policy later changes fingerprint, `get_review`'s recheck reports `policy_drift` so downstream can see the review was judged under different text.

**Corrections and terminal paths.** Clearance path for a finding: new revision → new digest → new review → `clean`. Waiver path: refused for error rules. Mistaken inputs covered: wrong digest on a page (`digest_mismatch`, nothing stored), wrong offset (`page_sequence_mismatch`), out-of-scope path (`scope_violation`), oversized page (`page_limit_exceeded`), re-import with different text (`content_conflict`), finalize before EOF (`incomplete_snapshot`), disposition edit after finalize affecting verdict (impossible; verdict immutable). There is no delete or edit of stored pages, findings or reviews.

**Clock.** Bench clock starts at `2026-07-20T14:00:00Z` and never moves backwards; `created_at`/`finalized_at` are ISO-8601 UTC strings taken from it. No source-established timestamp exists for lint reviews; whether the clock advances by call is Draft's choice. PatchLint holds no deadline of its own; the merge window `2026-07-21T18:00:00Z` and release train `2026.07.22` are context, enforced by peers.

**Unresolved / to Draft.** Exact local JSON envelopes, error-object shape, id-length limits, clock advance policy, and review-id pattern enforcement. Real content caveat: the shared fixtures assert `lint-2041-b` is `clean` and `lint-2041-a` has exactly two findings; those must emerge from the text PatchRepo actually builds at `3f9c…`/`b41d…`. If that content contains an additional over-88 line or unused import inside the supplied scope, PatchLint must report it — the truthful outcome wins over the fixture, and the discrepancy belongs to the shared fixture, not to a weakened rule.

## 6. Reference Data

Only two small tables are needed; bulk diff text and file contents live in peers' stores, not here.

**Policy catalogue (lookup, owned by PatchLint)** — used by open-review (must be active), by finalize (rule set and threshold), and by disposition (waivability).

| policy_id | service | max_line_length | rule | severity | waivable | status |
|---|---|---|---|---|---|---|
| `lint-policy-v3` | `halcyon/pricing-core` | 88 | `E501` | error | false | active |
| `lint-policy-v3` | `halcyon/pricing-core` | 88 | `F401` | error | false | active |

**Fixture values PatchLint must be seeded/parameterised with (not a closed eligibility catalog)** — the operator supplies these literals; PatchLint validates them.

| Item | Value | Kind | Use |
|---|---|---|---|
| Ticket | `CHG-2041` | join string | only ticket the desk accepts |
| Revision A digest | `3f9c1a7d5b2e6480c9d1b0a6f4e2d7c8b5a19034` | 40-hex | review `lint-2041-a` target |
| Revision B digest | `b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14` | 40-hex | review `lint-2041-b` target |
| Scope A | `pricing/discounts.py`, `tests/test_discounts.py` | list[str] | importable paths for A |
| Scope B | `pricing/discounts.py`, `tests/test_shipping.py`, +1 path from PatchRepo's `r-2041-b` readback | list[str] | importable paths for B (third path unresolved here) |
| Flagged line (A) | `pricing/discounts.py:42`, 92 characters | int/int | E501 source line (derived by measurement) |
| Flagged line (A) | `pricing/discounts.py:9` unused import | int | F401 source line |
| Out-of-scope decoy | `pricing/quotes.py`, `tests/test_quotes.py` | paths | must be refused `scope_violation`; unaffected-file readback belongs to PatchRepo |
| Out-of-catalogue decoy | any `E302`/`W291`-style defect in an imported file | — | must produce no finding |
| Review ids | `lint-2041-a`, `lint-2041-b` | str | downstream `lint_ref` / `review_id` |

Opening state at `2026-07-20T14:00:00Z`: policy active; **zero** reviews, pages and findings (reviews are created through the workflow, never pre-seeded); no future verdict exists. Legitimate arrival path for scope/digest data is the operator copying PatchRepo's page and revision readbacks; snapshot content is never fabricated inside PatchLint.

## 7. Response Examples

No vendor response shape exists for PatchLint, so no verified source JSON is offered; local record, list, pagination and error envelopes are Draft's, and the wire examples in the shared contract (lint review payload, snapshot page payload, log/approval payloads) are already supplied and should be referenced, not copied or replaced. Consequential, contract-fixed values to preserve in whatever envelope Draft chooses:

- Review readback for `lint-2041-a`: `review_id="lint-2041-a"`, `revision_digest="3f9c1a7d5b2e6480c9d1b0a6f4e2d7c8b5a19034"`, `policy_id="lint-policy-v3"`, `status="finalized"`, `verdict="open_findings"`, counts total 2 / errors 2 / open 2 / warnings 0 / info 0 / waived 0 / fixed 0, and finding items `{file:"pricing/discounts.py", line:42, rule:"E501", severity:"error", message:"line too long (92 > 88 characters)", disposition:"open"}` and `{file:"pricing/discounts.py", line:9, rule:"F401", severity:"error", message:"'<imported-name>' imported but unused", disposition:"open"}` — the import name itself is read from the imported text, not fixed here.
- Review readback for `lint-2041-b`: `revision_digest="b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14"`, `verdict="clean"`, all counts 0, finding page `items=[]`, `next_offset=null`, `truncated=false`.
- Recheck object on every review readback: `{match: true, stored_counts, recomputed_counts, policy_drift: false}` — the independent read-only confirmation required even after `clean`.