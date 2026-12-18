## 1. Direction

**PatchDiff** — the change-author store in CodePatchBench: it owns ticket `CHG-2041`, the bounded diff texts (`proposals/CHG-2041.patch` and its corrective), their content identity (64-hex `diff_sha256`), base digest, file scope, scope notes against `inv-2041-v1`, and the review evidence it receives back from `PatchLint`/`PatchTests`. It fills the "author-and-correct" gap: without it there is nothing for the bench engineer to apply, and no record of *why* `r-2041-a` was abandoned in favour of `r-2041-b`.

## 2. Overview

There is **no public vendor API** to verify here: CodePatchBench is an internal bench, and the only wire contract is the supplied ecosystem brief. The business basis is a normal change-management loop (raise a change, attach a diff, get rejected by QA and style review, submit a corrected diff) and the diff/lint/test vocabulary is grounded in standard tooling rather than a vendor product: unified-diff hunk format (GNU diffutils / `git diff`), SHA-256 digests (FIPS 180-4), pytest node IDs of the form `path::test_name` and pytest's `test_*`-function collection rule (pytest documentation, "Node IDs" and "Test discovery"), pycodestyle codes `E501` (line too long) and `F401` (module imported but unused), and Python 3.11 syntax. Treat every endpoint, argument name and JSON envelope below as a **simulator adaptation**; nothing here is a documented external endpoint.

Operator: `change.author`. Two connected workflows run entirely inside PatchDiff plus immutable review evidence that arrives by explicit ingest: (a) read `CHG-2041`, page the stored diff, submit `r-2041-a` with base digest, attested sha256, scope and a scope note against `inv-2041-v1`; (b) after ingesting `lint-2041-a` (`open_findings`) and `inv-review-2041-002` (`rejected`), author and submit the corrective `r-2041-b`, then read back that `r-2041-a` is superseded and its texts unchanged.

Scope boundary once: PatchDiff never applies a patch, never parses Python ASTs, never runs pytest, never computes coverage, never assigns a lint verdict and never approves or merges. It performs only static text facts over its own stored diffs (paths touched, added/removed line counts, added/removed `def test_*` functions), and it never asserts a revision digest — it only records digests reported by reviews. Excluded: other tickets, other repositories, editing submitted text, ticket approval/merge.

## 3. Entities

### Ticket `CHG-2041` (single record, owned by `change.author`)

| Field | Type | Value / constraint |
|---|---|---|
| `ticket_id` | str | `CHG-2041` (join key with PatchRepo, PatchTests, PatchMerge) |
| `title` | str | short English summary, e.g. "Reject out-of-range discount_rate at quote time" |
| `request` | str | reject negative and over-one `discount_rate` at quote time |
| `requester_team` | str | `Quote Platform` |
| `repo` / `branch` | str | `halcyon/pricing-core` / `main` |
| `base_label` | str | `8e5a2f0` |
| `base_digest` | str | `8e5a2f0c1d7b4a6f9e3c2d8b1f0a7c6e5d4b3a21` (40-hex lowercase) |
| `inventory_id` | str | `inv-2041-v1` |
| `status` | str | `review` (fixed supplied value; PatchDiff never changes it) |
| `merge_window_ends_at` | str | `2026-07-21T18:00:00Z` |
| `release_train` | str | `2026.07.22` |
| `opened_at` | str | `2026-07-20T14:00:00Z` |
| `owner` | str | `change.author` |
| `updated_at` | str | member clock, ISO-8601 UTC |

Domain constants that belong to the request, not to PatchDiff's code: money is integer cents, `discount_rate` is a decimal fraction `0.0 ≤ rate ≤ 1.0` inclusive, no currency conversion. PatchDiff may restate these in a scope note but must not test them.

### Revision (proposal) — two records over the bench

Owned by PatchDiff: the text, its content identity, base, scope, scope note, lifecycle and received review refs. Not owned/present at opening: candidate B.

| Field | Type | Constraint |
|---|---|---|
| `ticket_id` | str | `CHG-2041` |
| `revision_label` | str | `r-2041-a` (seeded draft) / `r-2041-b` (authored during workflow). Immutable, unique per ticket, never reused for different content |
| `diff_path` | str | `proposals/CHG-2041.patch` for A; a distinct path for B (e.g. `proposals/CHG-2041-b.patch`); unique per revision |
| `diff_text` | stored bulk text | UTF-8, LF, ≤ 400 lines and ≤ 40 000 chars; returned only through bounded pages |
| `diff_sha256` | str, 64-hex lowercase | content identity of the text; A = `9a0c4e7b1d2f8365a0c9e4b7d1f2a8365c0e9b7d4a1f2c6e8b0d3a5f7c9e1b42`, B = `c7e1a9b3d5f702468ace13579bdf2468c0e1a3b5d7f902468acebdf13579bdf2`. Unique per ticket (a second label with an existing `diff_sha256` is refused) |
| `text_sha256_16` | str, 16-hex | locally computed SHA-256 over the stored bytes, truncated to 16 hex; tamper/readback key, recomputed on every read |
| `base_digest` | str, 40-hex | must equal the ticket's `base_digest`; A and B are both **base-relative** (B is a full replacement diff against base, not a stack on A) |
| `scope` | list[str] | sorted, unique repo-relative paths; must equal the set of paths in the diff's own file headers |
| `files_changed` | int | **computed** from file headers, not stored constant. A → 2, B → 3 |
| `lines_added` / `lines_removed` | int | **computed** by counting `+`/`-` lines excluding `+++`/`---` headers. A → 26 / 4, B → 34 / 6 |
| `node_set_change` | bool | declared, must equal derived (`def test_<name>(` added or removed under `tests/`) |
| `proposed_inventory_id` | str or null | required when `node_set_change` is true, must be a new id; must be null otherwise |
| `scope_note` | str | English note, 1–2000 chars; must reference `inv-2041-v1` and the ticket |
| `addresses` | list[str] | optional review ids the revision claims to fix (local metadata; not part of the PatchRepo handoff) |
| `state` | str | draft / submitted / superseded (local catalogue; Draft may rename) |
| `authored_at`, `submitted_at` | str or null | `submitted_at` null while draft |
| `superseded_by` | str or null | label of the revision that superseded it |
| `revision_digest` | str or null, 40-hex | **null until a review binds it**; never author-supplied, never derived by PatchDiff |
| `reviews` | list of review refs | ids + kinds + verdicts |

Opening fixture: exactly one draft revision, `r-2041-a`, `state=draft`, `submitted_at=null`, text at `proposals/CHG-2041.patch`, `diff_sha256=9a0c…`, `files_changed=2`, `lines_added=26`, `lines_removed=4`, `scope=["pricing/discounts.py","tests/test_discounts.py"]`, `node_set_change=false`, `scope_note` referencing `CHG-2041` and `inv-2041-v1`, `revision_digest=null`. `r-2041-b` does not exist at opening, and no review records exist.

Diff-content invariants shared with PatchRepo's source fixture (hard requirements, not suggestions):

- The stored text must be a real unified diff whose context lines byte-match PatchRepo's base file contents, so applying it to `8e5a…` yields `3f9c…` (A) / `b41d…` (B). PatchDiff does not verify applicability; a text that does not apply must surface as PatchRepo's apply failure, never as a PatchDiff success.
- Neither A nor B touches `pricing/quotes.py` or `tests/test_quotes.py` (their content digests must stay identical to base).
- Neither A nor B adds or removes a collected `def test_*`; A's test-side change edits assertion bodies inside existing tests in `tests/test_discounts.py` (e.g. boundary cases 0.0 and 1.0). The `@pytest.mark.skip(reason="zone table fixture pending")` on `tests/test_shipping.py::test_zone_matrix` exists in base (A does not touch that file) and is removed by B.
- In candidate A, `pricing/discounts.py` line 9 is an added unused import (F401) and line 42 is an added line of exactly 92 characters — the `ValueError` message line (E501). B wraps that line and deletes the import. Code must lay out base content plus hunk offsets so those candidate line numbers land exactly there.
- B's third file is `tests/test_shipping.py` (fixture defined in that module — e.g. a module-level table or a `@pytest.fixture` helper, which pytest does not collect as a test). Whether a separate fixture module is used instead is Draft's choice, but it must not create or remove a node ID.

### Received lint review (from PatchLint)

`review_id` str; `revision_digest` 40-hex; `policy_id` str (`lint-policy-v3`); `items` list of `{file: str, line: int, rule: "E501"|"F401", severity: "error"|"warning"|"info", message: str, disposition: "open"|"waived"|"fixed"}`; `counts` object of ints; `verdict` `clean|open_findings`; `received_at` (PatchDiff's own clock). PatchDiff stores findings **as received** and has no tool to change a disposition — dispositions belong to PatchLint.

### Received test review (from PatchTests)

`review_id` str; `inventory_id` str; `revision_digest` 40-hex; `required_count` int; `observed_count` int; `missing` list[str]; `extra` list[str]; `skipped` list[str]; `verdict` `approved|rejected`; `reason_code` str; `received_at`.

## 4. Tools (8 public tools)

All are local store operations. Every read is bounded (≤ 50 records or ≤ 200 lines per page) and returns `offset`, `limit`, `next_offset: int|null`, `truncated: bool`. Records/errors/JSON envelopes are Draft's to shape; effects and refusals below are binding.

1. **`get_ticket(ticket_id: str)`** — returns the ticket record plus a compact summary of its revisions (label, state, attested sha, submitted_at, superseded_by). Read-only, no state change. Refusal: `not_found`.
2. **`read_proposal(ticket_id: str, revision_label: str, offset: int = 0, limit: int = 80)`** — pages the stored diff text with `diff_path`, `diff_sha256`, recomputed `text_sha256_16`, `base_digest`, `total_lines`, and `items:[{line_no:int, kind:"header"|"hunk"|"context"|"added"|"removed", text:str}]`; `limit` clamped to 1–200. Reading a page beyond the end returns `items: []`, `next_offset: null`, `truncated: false` — a legitimate silently-empty result, not an error. This is also the only channel by which downstream members can obtain the exact bytes of a newly authored revision (see State & Rules §12). Refusal: `not_found` for an unknown label.
3. **`create_draft_revision(ticket_id: str, revision_label: str, diff_text: str, diff_sha256: str)`** — stores immutable text, derives `diff_path` if not passed, computes `files_changed`, `lines_added`, `lines_removed`, touched-path set, derived `node_set_change`, and `text_sha256_16`. Refusals: `label_conflict` (label exists with different content), `unchanged_diff` (`diff_sha256` already used by another label on this ticket), `malformed_diff` (no file section, no hunk, rename/delete/binary/submodule hunks, or exceeds the size bound), `size_exceeded`.
4. **`submit_revision(ticket_id, revision_label, diff_sha256, base_digest, scope: list[str], inventory_id, node_set_change: bool, scope_note: str, proposed_inventory_id: str|null = null, addresses: list[str] = [])`** — the advancing operation and the producer of the PatchRepo handoff. Validates the declared values against stored facts, marks the revision `submitted`, writes the scope note, supersedes the previously latest submitted revision, and returns the handoff record `{ticket_id, revision_label, diff_path, diff_sha256, base_digest, scope}` plus `submitted_at`. Refusals: `not_found`; `already_submitted` (same label + same attested sha → idempotent, returns the existing record, writes nothing, produces no new downstream expectation); `label_immutable` (same label, different sha); `diff_digest_mismatch` (declared sha ≠ stored attested sha); `base_mismatch` (not 40-hex or ≠ ticket base); `scope_mismatch` (`scope` set ≠ derived touched-path set); `empty_scope`; `inventory_unknown` (`inventory_id` ≠ ticket's `inv-2041-v1`); `inventory_change_undeclared` (derived node change but `node_set_change=false`, or `node_set_change=true` without a new `proposed_inventory_id`); `inventory_change_unnecessary` (`node_set_change=true`, `proposed_inventory_id` null/equal to current); `finding_not_addressed` / `skip_not_addressed` (see §7); `content_tampered` (recomputed `text_sha256_16` differs from the stored value); `addresses_unknown` (an `addresses` id is not a stored review of this ticket).
5. **`list_revisions(ticket_id: str, offset: int = 0, limit: int = 20, revision_label: str|null = null)`** — bounded list, or single-record detail when `revision_label` is given: label, path, attested sha, `text_sha256_16`, base, scope, files/±, `node_set_change`, scope note, `addresses`, state, timestamps, `superseded_by`, bound `revision_digest`, and per-review kind/id/verdict. Read-only.
6. **`list_reviews(ticket_id: str, revision_label: str|null = null, review_id: str|null = null, offset: int = 0, limit: int = 20, findings_offset: int = 0)`** — bounded review feed. Each review carries `kind` (`lint`|`test`), ids, digest, verdict, summary counts, and either a findings page (≤ 50, `findings_truncated`, `findings_next_offset`) or the bounded `missing`/`extra`/`skipped` lists. At opening this returns `items: []`, `next_offset: null`, `truncated: false`. After `lint-2041-b` is ingested it returns an empty findings page — the short-result case.
7. **`ingest_lint_review(review_id, revision_digest, policy_id, items, counts, verdict)`** — records the PatchLint handoff against the submitted revision whose digest matches. Binds `revision_digest` on first ingest. Refusals: `not_found` (no submitted revision with that digest — prevents evidence arriving before a submission exists), `duplicate_review` (same `review_id` already stored; same id with different content → `duplicate_conflict`), `digest_conflict` (revision already bound to a different digest), `invalid_digest` (not 40 lowercase hex), `inconsistent_review` (`clean` with an `open` item, or `open_findings` with no open item), `too_many_items` (> 200 findings).
8. **`ingest_test_review(review_id, inventory_id, revision_digest, required_count, observed_count, missing, extra, skipped, verdict, reason_code)`** — records the PatchTests handoff. Refusals: `not_found`, `duplicate_review` / `duplicate_conflict`, `digest_conflict`, `invalid_digest`, `stale_review` (`inventory_id` ≠ the revision's scope-note inventory id — e.g. a review against an old or hypothetical inventory), `inconsistent_review` (`approved` with non-empty `skipped` or `missing`, or `observed_count ≠ required_count`).

Deliberately absent: any apply/parse/test/coverage/lint/approve/merge operation, any ticket-status transition, any draft-edit tool (corrections use new labels), and any alias for the two ingests.

## 5. State & Rules

1. **Immutability.** A stored revision's text, `diff_sha256`, path and label are frozen at `create_draft_revision`. Corrections are new labels with new content. There is no re-label and no in-place text edit: the *only* recovery from a rejection is a new upstream revision (supplied workflow: "Recovery is a new upstream revision, never a re-label").
2. **Opening state.** At `2026-07-20T14:00:00Z` the ticket is `review`; `r-2041-a` is an **unsent draft**; `main` state, test runs, coverage, lint reviews, logs, approvals and merges are absent from PatchDiff and must not be pre-seeded here. Other members therefore see nothing from PatchDiff until `submit_revision` succeeds.
3. **Base authority.** PatchDiff only checks that `base_digest` is 40-hex and equals the digest recorded on its ticket. Currentness of `main` is **PatchRepo's** check (`stale_base`); PatchDiff must never claim the base is current, and a stale submission may legitimately be accepted here only to be refused there. After a promotion PatchDiff has no channel to learn the move, so its ticket base remains `8e5a…` by design — record the limitation, do not invent a handoff.
4. **Static facts only.** `files_changed`, `lines_added`, `lines_removed`, touched paths and the derived node-set delta are computed from the stored text on each read; never constants. Unified-diff semantics: a file section is opened by `diff --git a/<p> b/<p>` and/or the `--- a/<p>` / `+++ b/<p>` pair; hunk lines start `+`, `-` or ` `; header lines `+++`/`---` are not counted as additions/removals.
5. **Bounded patch policy (simulator choice).** Reject rename (`rename from/to`), delete (`deleted file mode`), binary (`GIT binary patch`) and submodule hunks; allow `new file mode`; cap at 400 lines / 40 000 chars, 20 scope paths. PatchDiff does not judge style (line length is PatchLint's) and does not judge applicability, syntax or imports (PatchRepo/PatchLint own those) — it must not pre-empt or duplicate their verdicts.
6. **Inventory change rule (the rule the ecosystem asks for).** Derived `node_set_change` = the diff contains an added or removed line matching a collected test function definition (`def test_<name>(`) under a `tests/` path (pytest documentation: collection is by `test_*` names in `test_*.py` files; fixtures and helpers are not nodes). If derived is true, the author must declare `node_set_change=true` **and** a new `proposed_inventory_id`; the note must state that a node-set change requires a new manifest id and a PatchTests review. If derived is false the declaration must be false and `proposed_inventory_id` null. For `r-2041-b`: the skip marker removal and the inline zone fixture add/remove no `def test_*`, so `node_set_change=false`, `proposed_inventory_id=null`, and the scope note points at `inv-2041-v1` unchanged.
7. **Correction coverage (simulator choice, derived from received evidence).** When `submit_revision` lists `addresses`:
   - every `open` finding in each addressed lint review must have its `file` inside the new revision's `scope` (a finding at `pricing/discounts.py:42` can only be fixed by touching that file), else `finding_not_addressed`;
   - every node id in an addressed rejected test review's `skipped` list must have its file component (text before `::`) inside the new scope, else `skip_not_addressed`. Known limitation: a legitimate fix that clears a skip from a shared `tests/conftest.py` would not touch the node's own file; treat conftest/sibling-fixture touches as in-scope for this check or mark the check advisory — Draft decides, but state which.
   These are refusals, not verdicts: PatchDiff still cannot claim the findings are fixed; only the next lint review can.
8. **Digest binding and stale evidence.** A revision's `revision_digest` is written only by the first ingested review. Any later review reporting a different digest is `digest_conflict` and credits nothing. Reviews bound to a superseded revision stay readable but never satisfy the newer revision: `lint-2041-a` (`3f9c…`) and `inv-review-2041-002` (`3f9c…`) cannot satisfy `r-2041-b` (`b41d…`).
9. **Review-complete state is not approval.** PatchDiff's readback may show "latest revision has an approved test review at the bound digest + a clean lint review at the same digest", but it must also state that it cannot prove PatchLint scanned every scope path (the supplied review payload carries findings, not reviewed paths) and that merge authority rests with PatchMerge's five references. This is the independent double-check after apparent success.
10. **Ordering.** A review cannot be ingested before its revision is submitted (`not_found`), and a draft produces no downstream record. Duplicate ingests are refused rather than silently overwriting; re-reading is idempotent and returns identical bytes and `text_sha256_16`.
11. **Time.** Member clock starts at `2026-07-20T14:00:00Z`. Every accepted state change (`create_draft_revision`, `submit_revision`, `ingest_*`) records the current instant and advances the clock deterministically (suggested: +1 minute per accepted change) so ordering is reproducible and every PatchDiff timestamp stays well before the fixed approval instant `2026-07-20T15:40:00Z` and the window end `2026-07-21T18:00:00Z`. `received_at` is PatchDiff's storage time, never a fabricated reviewer decision time (the supplied review payloads carry no timestamp). Simulator choice.
12. **Digest-attestation constraint (important for Code).** The canonical `diff_sha256` literals (`9a0c…`, `c7e1…`) are fixed shared facts and cannot be derived from seed text at build time. Therefore `diff_sha256` is stored as the revision's **attested content identity** supplied with the text (author/git style), and integrity of the stored bytes is checked with the locally computed 16-hex `text_sha256_16` (`content_tampered` on mismatch). Do **not** attempt to find text hashing to the literal, and do **not** silently replace the literal with a computed hash; do not confuse `text_sha256_16` with PatchRepo's per-file `content_sha256`.
13. **Integration note (not a conflict).** The supplied PatchDiff→PatchRepo handoff carries `diff_path` + `diff_sha256`, not the text, while PatchRepo re-reads the text. PatchDiff's obligation is to keep the text retrievable page-by-page with a verifiable digest through `read_proposal`, and to treat its handoff record as identifier-only. Whether PatchRepo seeds a copy, receives paged text, or applies by path is that member's design.
14. **Failure/recovery paths to expose.** (a) Same label resubmitted unchanged after rejection → `already_submitted`, no new evidence, `main` untouched, PatchTests stays rejected; (b) new label with the old text → `unchanged_diff`; (c) corrective revision that leaves `tests/test_shipping.py` untouched while claiming to address `inv-review-2041-002` → `skip_not_addressed`; (d) corrective revision that leaves `pricing/discounts.py` untouched while claiming to address `lint-2041-a` → `finding_not_addressed`; (e) an `approved` test review naming skipped nodes → `inconsistent_review`; (f) a review for the wrong inventory id → `stale_review`.

## 6. Reference Data

Only lookup-style data plus the ticket/seed rows PatchDiff cannot compute. All ids, labels, digests, refs are strings; counts/lines ints; rates/ratios decimal fractions; flags bool; timestamps ISO-8601 UTC.

**Ticket / seed rows (1 of each at opening)**

| Record | Key fields |
|---|---|
| Ticket | `CHG-2041`, base `8e5a2f0` / `8e5a2f0c1d7b4a6f9e3c2d8b1f0a7c6e5d4b3a21`, `inv-2041-v1`, `review`, window `2026-07-21T18:00:00Z`, train `2026.07.22` |
| Draft revision A | `r-2041-a`, `proposals/CHG-2041.patch`, `9a0c4e7b1d2f8365a0c9e4b7d1f2a8365c0e9b7d4a1f2c6e8b0d3a5f7c9e1b42`, 2 files, +26/−4, scope `[pricing/discounts.py, tests/test_discounts.py]`, state `draft` |
| Draft revision B | absent at opening; later `r-2041-b`, `c7e1a9b3d5f702468ace13579bdf2468c0e1a3b5d7f902468acebdf13579bdf2`, 3 files, +34/−6, scope `[pricing/discounts.py, tests/test_discounts.py, tests/test_shipping.py]` |

**Required inventory `inv-2041-v1`** (needed by the node-set rule and the scope note; PatchTests owns the authoritative copy — this is the id and node strings PatchDiff must match exactly):

| # | Node ID |
|---|---|
| 1 | `tests/test_discounts.py::test_flat_discount` |
| 2 | `tests/test_discounts.py::test_negative_rate_rejected` |
| 3 | `tests/test_discounts.py::test_rate_above_one_rejected` |
| 4 | `tests/test_quotes.py::test_quote_total_rounding` |
| 5 | `tests/test_quotes.py::test_currency_pair` |
| 6 | `tests/test_shipping.py::test_zone_matrix` |

**Lint policy `lint-policy-v3`** (needed to display the addressed findings; PatchLint owns it): max line length 88 characters, rules at `error` severity `E501`, `F401`. Representative received findings for `lint-2041-a`: `pricing/discounts.py:42 E501 error` ("line is 92 columns > 88", disposition `open`), `pricing/discounts.py:9 F401 error` (unused import, disposition `open`); `lint-2041-b`: 0 findings.

**Closed vocabularies inherited from the supplied contract** — lint rule `E501|F401`; severity `error|warning|info`; disposition `open|waived|fixed`; lint verdict `clean|open_findings`; test verdict `approved|rejected`. **Reason codes:** `required_case_skipped` is documented (supplied example); `partial_run`, `missing_required_case`, `extra_case`, `inventory_mismatch` are simulator-local and should be marked as such.

**Other prerequisite strings used by rules:** package `pricing` (portable imports, run from repo root), Python 3.11, affected file `pricing/discounts.py`, skip-marker file `tests/test_shipping.py`, unaffected files `pricing/quotes.py` / `tests/test_quotes.py`.

## 7. Response Examples

**Limitation:** PatchDiff has no public/vendor API to quote. The ingest payload shapes are already fixed by the supplied ecosystem contract (the `PatchLint → PatchDiff` example with `review_id=lint-2041-a`, `revision_digest=3f9c…`, `items=[{file: pricing/discounts.py, line: 42, rule: E501, severity: error, message: "line is 92 > 88", disposition: open}]`, `verdict=open_findings`, and the `PatchTests → PatchDiff` example with `review_id=inv-review-2041-002`, `inventory_id=inv-2041-v1`, `revision_digest=3f9c…`, `skipped=[tests/test_shipping.py::test_zone_matrix]`, `verdict=rejected`, `reason_code=required_case_skipped`); refer to those rather than restating them, and preserve their key names, JSON types and nullability exactly. Do **not** add fields to those payloads.

PatchDiff's own read/list/envelope JSON is Draft's to design, subject to: page envelopes with `offset`, `limit`, `next_offset: int|null`, `truncated: bool`; diff pages carry `line_no`/`text`/line kind plus `diff_sha256` and `text_sha256_16`; the empty feed at opening and the empty findings page for a clean review are returned as `items: []` with `next_offset: null`, `truncated: false` and **no error**; every refusal is a named error code from §4 with no partial state written. No response may embed the full diff text or the review history by default.

Sources relied on (no links available in this run): pytest documentation on node IDs and test discovery; GNU diffutils / `git diff` unified-diff format; FIPS 180-4 (SHA-256); pycodestyle error codes E501/F401; PEP 8 line-length guidance; Python 3.11 language reference. All product-specific names, endpoints and envelopes here are simulator adaptations of the supplied CodePatchBench brief, not vendor endpoints.