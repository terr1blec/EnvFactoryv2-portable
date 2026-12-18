## 1. Direction

**NotebookDigest** — the capped, revisioned free-text project journal of the LabNotebookHub ecosystem: one active plain-text note under an immutable 2,500-Unicode-character limit, with pre-write measurement, atomic append/replace/block-removal writes that create immutable numbered revisions, used/remaining capacity on every read and write, and atomic rejection (no truncation, no partial state) of any overflowing write.

## 2. Overview

Operator: Talia Brandt, notebook coordinator at the fictional Halcyon Coatings Lab, 214 Sycamore Street, Bloomington, Indiana, USA. The only journal is `JNL-PRJ-AMBER` for project `PRJ-AMBER`; at `initial_time` 2026-07-20T14:00:00Z (10:00 EDT, America/Indiana/Indianapolis) it is at revision 14 with 2,441 of 2,500 code points used and 59 remaining, and holds stale March prose about the abandoned FORM-AMBER-A line. Connected workflows: (a) **measure → whole-text replacement** — the coordinator compresses the note to a 2,180-character candidate, measures it, replaces the text, and receives revision 15 with 2,180 used / 320 remaining while revision 14 stays readable as history; (b) **boundary refusal** — an append that would reach 2,501 is rejected as a unit and readback returns the untouched revision 14 at 2,441/59; (c) **independent readback** — a later session with no prior context re-reads the active revision and its exact identity (number + content hash) so the NotebookReview desk can confirm that one exact revision.

The member observes only its own journal: the active text, the immutable cap, the revision chain, revision timestamps and per-revision content hashes. It does **not** observe the formulation register, the failure library or any review record, and it must not: content validity (that every valid baseline parameter and every failed-trial lesson survives the compression) is judged by the coordinator and checked through NotebookParams, NotebookLessons and NotebookReview. NotebookDigest enforces only size, atomicity, and separation of current truth from history.

Source grounding and its limits: no public vendor API ships a *code-point-capped, snapshot-versioned plain-text note* as one product, so this environment is an adaptation assembled from four documented precedents — Google Docs API v1 for document read shape and revision-guarded writes (`documents.get`, `documents.batchUpdate` with `writeControl.requiredRevisionId`; Google Docs API reference and the "Write requests and revisions" guide), Google Drive API v3 for revision listing and capacity reporting (`revisions.list`, `about.get` `storageQuota`), Confluence Cloud REST API v2 for monotonic page versioning (`version.number` must be incremented by exactly 1, 409 on mismatch), and Slack Web API for atomic over-length rejection (`chat.postMessage`/`chat.update` fail with `ok: false` / `msg_too_long` and post nothing). The counting unit and the per-revision text snapshot store are simulator choices, explicitly contrasted below with X API v2's *weighted* "Counting characters" rules.

Scope exclusions, stated once: no rich-text formatting, marks, comments, suggestions or attachments (plain text only); no multi-user permissions or workspace administration; no content search; no parameter/lesson/review modelling; no deletion or rewriting of accepted revisions.

## 3. Entities

**Journal (one record, `JNL-PRJ-AMBER`)** — the single active note for the project; owned by the coordinator.
- `journal_id`: `"JNL-PRJ-AMBER"` (stable cross-system reference used by NotebookReview when it pins a digest revision).
- `project_ref`: `"PRJ-AMBER"`; `project_name`: `"Amberline color-swatch family"` (identification only; the digest performs no lookups against peers).
- `character_limit`: integer `2500`, immutable for the lifetime of the journal, counted in Unicode code points by simulator choice (§5).
- `active_revision_number`: integer, currently `14` at opening.
- `active_text`: string, `2441` code points at opening.
- `used_characters`: integer `2441`; `remaining_characters`: integer `59` (= `character_limit − used_characters`); both recomputed and returned on every read and every accepted write.
- `updated_at`: ISO-8601 UTC instant of the active revision's acceptance.
- No verdict, parameter state or lesson state is stored here: the journal holds no field that can assert whether a parameter or lesson is still valid.

**JournalRevision (immutable history record, one per accepted write)** — written only by an accepted append/replace/remove; never edited or deleted.
- `revision_number`: positive integer, strictly `previous + 1`, allocated only on acceptance (14 is the seeded revision; the first accepted write in the workflow is 15). Monotonic numbering follows the Confluence `version.number` precedent (must be incremented by exactly 1) rather than an opaque token.
- `text`: the exact string accepted at that revision, `character_count` code points.
- `character_count`: integer; `≤ character_limit` by construction (the cap is enforced before acceptance, never after).
- `content_sha256`: lowercase hex SHA-256 of the UTF-8 bytes of `text` — the exactness handle a reviewer can compare against a pinned revision. Adaptation: GitHub Contents API returns a blob `sha` and Drive returns `md5Checksum`, but neither exposes a per-revision text hash of a Docs body; Google Drive `revisions` for Google Docs does not return historical body text through the API, which is precisely why this environment keeps its own immutable snapshots.
- `accepted_at`: ISO-8601 instant, `≥ 2026-07-20T14:00:00Z`, strictly later than the previous revision's `accepted_at`.
- `operation`: closed vocabulary `SEED | REPLACE | APPEND | REMOVE_BLOCK` — provenance only.
- `revision_note`: optional short string (≤ 200 code points, local limit) recording why the write happened; analogous to Confluence's `version.message`. Not part of the capped journal text and never counted against `character_limit`.
- `state`: `ACTIVE` or `SUPERSEDED`; exactly one revision is `ACTIVE` at any time and every earlier revision is `SUPERSEDED` but fully readable.

**Capacity report (value object, not stored)** — `{character_limit, used_characters, remaining_characters}` returned by every read and every write; the Drive `storageQuota {limit, usage}` idea transposed from bytes to code points.

**Candidate (never stored)** — a text the coordinator submits to measurement. It has no identity, no revision number, and no row anywhere; if it is rejected or never written, the journal is indistinguishable from before the measurement. This is the environment's representation of an unsent draft.

Ownership/relationship summary: Journal 1—* JournalRevision (the active one *is* the current truth); revisions reference nothing outside the journal, and their text may quote peer-owned codes (`FORM-AMBER-B`, `LSN-2604-B-01`, `pigment_load_pct`) as opaque characters the digest never interprets.

## 4. Tools

Six focused public operations. Local names, argument names and success envelopes are Draft's to settle; the required information content, preconditions, effects and refusals are below. Every write carries the revision the operator read (optimistic concurrency); a mismatch refuses with no state change (Google Docs `writeControl.requiredRevisionId` → HTTP 400 `FAILED_PRECONDITION`; Confluence version mismatch → 409; GitHub Contents `sha` mismatch → 409).

1. **Read active journal** — no inputs beyond the journal identity (single-journal environment may default it). Returns `active_text`, `active_revision_number`, `used_characters`, `remaining_characters`, `character_limit`, `content_sha256`, `updated_at`, plus a newest-first history summary of superseded revisions (`revision_number`, `character_count`, `accepted_at`, `operation`, `revision_note`), capped by a local `history_limit` (default 10, max 50) because the chain is short (~15 entries at opening and never more than a few dozen in this workflow). Effects: none. This is the readback that must work in a later session with no prior dialogue.
2. **Measure candidate** — inputs: `mode` (`REPLACE | APPEND | REMOVE_BLOCK`) and that mode's text input, evaluated against the *current* active text; no `expected_revision` is required because nothing is written. Returns `candidate_character_count`, `character_limit`, `used_characters`, `remaining_characters`, `fits` (boolean), `over_by` (integer, `0` when it fits), and `delta_characters` versus the active text. Effects: none — expressly a `validateOnly`-style dry run (the `validateOnly` request flag used across Google Cloud APIs is the precedent for measurement that cannot mutate). Measurement and writing must share one counting function and one composition rule, or the guarantee is worthless.
3. **Append entry** — inputs: `expected_revision`, `text` (the appended string, verbatim), optional `revision_note`. Effect on acceptance: `new_text = active_text + text` **with no implicit separator, newline, trimming, whitespace collapsing or Unicode normalization**; the caller includes any newline in `text`. Consequence: appending a 60-code-point dated sentence to the opening text yields exactly 2,501 and must be refused; `used + append_length` is the only arithmetic. Refusals: over cap (`CHARACTER_LIMIT_EXCEEDED` with `limit`, `used`, `would_be`, `over_by`), stale `expected_revision` (`REVISION_CONFLICT`), empty `text` (`EMPTY_INPUT`).
4. **Replace whole text** — inputs: `expected_revision`, `text` (the complete new body), optional `revision_note`. Effect on acceptance: the active text is swapped wholesale for `text`; the previous revision becomes `SUPERSEDED` and stays readable. Refusals: over cap, stale revision, empty replacement (the note is never allowed to become empty — an empty note would silently destroy a six-month record; this guard is a simulator rule, not a vendor rule). This is the operation that produces revision 15 from the 2,180-code-point candidate.
5. **Remove block** — inputs: `expected_revision`, `exact_text` (the literal span to delete), optional `occurrence` (1-based, default 1 — or refuse unless exactly one match). Effect on acceptance: exactly that literal occurrence is deleted; the result becomes a new revision (number `+1`, `operation: REMOVE_BLOCK`), the text before and after the deleted span is preserved byte-for-byte, and `character_count` is recomputed. Refusals: zero matches (`BLOCK_NOT_FOUND`), more than one match when `occurrence` is not supplied (`AMBIGUOUS_BLOCK_MATCH` with `match_count`), empty result (`EMPTY_NOTE`), stale revision. Literal matching — not indices — is deliberate: Google Docs API structural indices are measured in UTF-16 code units and shift after every edit, so index-addressed deletion is the wrong primitive for a cap-sensitive, code-point-counted note.
6. **Read a specific revision** — input: `revision_number`. Returns that revision's `text`, `character_count`, `content_sha256`, `accepted_at`, `operation`, `revision_note` and `state` (`SUPERSEDED` for every revision other than the active one). Refusal: unknown revision (`REVISION_NOT_FOUND`). Needed so revision 14 remains readable as superseded history and so an operator can re-verify exactly which text a review pinned, without touching the active note.

Deliberately omitted: create/delete journal, revision deletion or renumbering, undo/rollback that rewrites history, search, formatting/markup endpoints, per-revision export, and any status field expressing parameter or lesson validity.

## 5. State & Rules

**Cap and counting unit (simulator choice, stated because sources differ).** The limit is 2,500 Unicode **code points** of the exact stored string (`len()` on a Unicode string). It is not UTF-8 bytes, not UTF-16 code units (JavaScript `String.prototype.length` would under-count astral characters and is forbidden here), not grapheme clusters, and not X API v2's weighted counts (X assigns weight 2 to CJK/emoji ranges and 23 to URLs per its "Counting characters" fundamentals page — a documented rule that this environment explicitly does **not** adopt, because the brief fixes "Unicode characters"). No NFC/NFD normalization is applied on write or count: normalizing would change the coordinator's text and could silently alter a citation. Consequence to keep in the fixtures: every fixture is ASCII-safe synthetic color-swatch prose, so code points, UTF-16 units and bytes-by-ASCII coincide except in deliberately authored boundary tests; the builder must count code points in the implementation language, not bytes.

**R1 — Measurement is not a reservation.** `measure_candidate` returns counts for a candidate against the current active text and writes nothing. Because a later accepted write changes the headroom, the authoritative decision is made again inside the write using the current active text and the supplied `expected_revision`. Both paths use the identical counting and composition functions — in particular no implicit separator on append.

**R2 — Overflow is refused atomically.** If the composed result exceeds 2,500 code points, no revision is created, no text changes, no revision number is consumed, `updated_at` and `content_sha256` are unchanged, and the error reports `limit`, `used`, `would_be` and `over_by` (Slack's `msg_too_long` precedent: the call fails and nothing is posted — no truncation, no partial message). Truncating to fit, or writing a prefix and reporting the remainder, is forbidden.

**R3 — Exact fit is accepted.** A composed result of exactly 2,500 code points is written; `remaining_characters` becomes `0`. The boundary is `≤ 2500`.

**R4 — Every accepted write is one new immutable revision.** `revision_number = active + 1`; the previous active revision becomes `SUPERSEDED` and remains readable forever with its original text, count, hash and timestamp. Rejected writes and abandoned candidates create no revision and no numbering gap. There is no delete, no rollback-in-place and no revision renumbering; a mistake is corrected only by a further accepted write.

**R5 — History versus current truth.** All default reads return the active revision and its capacity; superseded revisions are returned only on explicit request (specific revision read, or the labelled history summary) and are always marked `SUPERSEDED`. The active text — not the latest prose the coordinator happens to remember — is the current truth.

**R6 — Concurrency guard.** Every write requires the revision the operator read. A stale value refuses with `REVISION_CONFLICT` and no state change, mirroring Docs `requiredRevisionId` (400 `FAILED_PRECONDITION`), Confluence's "version number must be incremented by 1" 409, and GitHub Contents' `sha` 409.

**R7 — Opening state and dated evidence.** At `2026-07-20T14:00:00Z` the journal is at revision 14 (`operation: SEED`, `2441` code points) with 59 characters of headroom. Its text is March-era prose about FORM-AMBER-A and swatch Amberline 04 (#C9822E) plus the durable facts, authored to **exactly 2,441 code points**. The compression candidate is authored to **exactly 2,180 code points**; the boundary-test sentence is authored to **exactly 60 code points** so that `2441 + 60 = 2501`. These exact lengths are build-time invariants and must be asserted by the seed script, not approximated.

**R8 — Resolution of the boundary-test ordering (model correction, not a rule change).** The workflow states the overflow append "would take the text to 2,501" while readback must still show revision 14 at 2,441. Appending to a 2,180-character *candidate* is infeasible, because the digest stores no drafts and the replacement has not happened yet; the only coherent composition is `2441 + 60 = 2501` against the active revision 14. The alternative reading (`2180 + 321 = 2501`) would require a draft-carrying store, which this member deliberately does not have. Draft should keep the append against revision 14.

**R9 — No verdicts, no peer authority.** The digest never evaluates whether `FORM-AMBER-B` is still ACTIVE, whether `LSN-2604-B-01` is retired, or whether a cited key/unit is current, and it stores no review status, no MATCH/MISMATCH field and no copy of a peer's state. Consequently the digest cannot itself guarantee that the compressed note "preserves every valid baseline parameter and every lesson"; that guarantee is produced by the coordinator's reading of NotebookParams and NotebookLessons plus NotebookReview's confirmation. The digest's contribution to that guarantee is exactness: it exposes `(journal_id, revision_number, content_sha256, updated_at)` so a reviewer can pin one exact revision and later compare.

**R10 — Accepted writes invalidate a pin by construction, not by judgment.** Because any accepted write advances `revision_number` and changes `content_sha256`, a review record that pinned revision 15 no longer matches the active journal once revisions 16+ exist; the operator detects the divergence by comparing the pinned identity with the readback, and revision 15 remains readable as history. If a parameter amendment later turns a review to MISMATCH, the journal is unaffected until the coordinator performs a new compressing write and the review desk confirms it — the digest does not pre-emptively un-verify anything and does not edit text on a peer's behalf.

**R11 — Unsent and rejected work leaves no trace.** Measurement persists nothing; a rejected append leaves no shadow copy, no reservation of characters, no pending-row and no revision; a mistaken accepted write leaves an immutable wrong revision that is corrected by a subsequent replacing revision, which the history then shows as a pair (wrong → corrected) rather than as a silent rewrite. Stale measurement followed by another accepted write yields a write refused by R6, not a silently different result.

**R12 — Time.** All timestamps are UTC ISO-8601 with offset; opening instant is 2026-07-20T14:00:00Z = 10:00 local (EDT, UTC-4) for the Bloomington lab. `accepted_at` of a new revision must be ≥ the opening instant and strictly greater than the active revision's `accepted_at`. No clock-skew tolerance and no future-dated acceptance are invented.

**R13 — Refusal vocabulary (local, closed).** `CHARACTER_LIMIT_EXCEEDED`, `REVISION_CONFLICT`, `REVISION_NOT_FOUND`, `EMPTY_INPUT`, `EMPTY_NOTE`, `BLOCK_NOT_FOUND`, `AMBIGUOUS_BLOCK_MATCH`. Naming and HTTP-vs-envelope style are Draft's; the invariant is that each refusal leaves readback byte-identical to the prior state.

## 6. Reference Data

NotebookDigest needs almost no lookup data: it validates size, not semantics. Required prerequisites are the immutable journal constants below; everything else appears inside free text as opaque strings owned by peers and must **not** be validated, expanded, unit-converted or cross-checked here.

| Constant (digest-owned, immutable) | Value | Needed by |
|---|---|---|
| journal_id | `JNL-PRJ-AMBER` | every read; the reference NotebookReview pins |
| project_ref / project_name | `PRJ-AMBER` / `Amberline color-swatch family` | case identification in readback |
| character_limit | `2500` code points | measurement, every write, capacity report |
| opening revision (seed) | `14`, 2,441 code points, 2026-07-20T14:00:00Z | starting point of the workflow |

Citation tokens that appear **only** as text inside the note (owned by peers; the digest treats them as characters, never as keys to resolve):

| Token | Owner (not NotebookDigest) | Why it appears in digest text |
|---|---|---|
| `FORM-AMBER-B` (ACTIVE since 2026-04-22, amended 2026-06-11) | NotebookParams | the compressed note names the baseline it is written about |
| `FORM-AMBER-A`, swatch `Amberline 04` `#C9822E` | NotebookParams | the abandoned line whose March prose is being compressed out |
| `pigment_load_pct` 18.5 percent by mass; `dispersant_dosage_phr` 1.2 parts per hundred resin; `cure_temp_c` 145 degrees Celsius; `cure_min` 25; `gloss_60` 62 gloss units | NotebookParams | values copied verbatim into the compressed text |
| `LSN-2604-B-01` (ORANGE_PEEL, TRL-2604-B, 2026-04-19); `LSN-2606-C-01` (CRACKING, TRL-2606-C, 2026-06-11) | NotebookLessons | cited by reference instead of restating trial narratives, which is what frees the characters |
| swatches `Amberline 05` `#C77F2A`, `Mistgrey 12` `#9AA6A0`, `Olive Drift 03` `#7E8C4A`; trials `TRL-2603-A`, `TRL-2604-B`, `TRL-2606-C`, `TRL-2607-D` | NotebookParams / NotebookLessons | benign synthetic context in fixture prose |

Legitimate arrival path: peer facts reach the journal **only** as characters typed by the coordinator into an accepted write; there is no import, sync, webhook or seeded mirror of a peer record inside NotebookDigest. A seeded copy of a parameter value in the opening text is historical prose, not a live mirror, and it can go stale — which is exactly why the review desk re-reads NotebookParams rather than trusting the journal.

## 7. Response Examples

No public vendor documents a code-point-capped journal with per-revision text snapshots, so **local envelope JSON is left to Draft**; only the precedent shapes that establish the sourced behaviors are recorded here, minimized, with the consequential differences marked.

Google Docs API v1 `documents.get` (structure and identity; note indices are UTF-16 units and there is no character cap or historical body):

```json
{
  "documentId": "1AbC…",
  "title": "PRJ-AMBER notebook",
  "revisionId": "ALm37BX…",
  "body": {
    "content": [
      {"endIndex": 1, "sectionBreak": {}},
      {"startIndex": 1, "endIndex": 28,
       "paragraph": {"elements": [
         {"startIndex": 1, "endIndex": 27, "textRun": {"content": "2026-03-02 TRL-2603-A …\n"}}]}}
    ]
  }
}
```

Docs `documents.batchUpdate` with `writeControl.requiredRevisionId` that no longer matches the live revision: HTTP 400 with status `FAILED_PRECONDITION` ("The provided revision ID does not match…"), nothing applied. Confluence Cloud REST v2 `PUT /wiki/api/v2/pages/{id}` requires `version.number` = current + 1 and answers 409 on a stale number; the page object carries `status` of `current`/`draft`/`historical`, which is the precedent for keeping accepted text apart from history. Slack `chat.postMessage`/`chat.update` over the length limit returns `{"ok": false, "error": "msg_too_long"}` and posts nothing — the atomic-rejection precedent. Google Drive `revisions.list` returns an unpaged-by-default `{"kind": "drive#revisionList", "revisions": [{"id": "0B…", "revisionId": "0B…", "modifiedTime": "2026-07-20T14:00:00.000Z", "mimeType": "application/vnd.google-apps.document", "published": false}]}`; for Google Docs these entries do **not** yield the old body text through the API, which is why immutable revision *text* is a simulator-owned store here.

Adaptations to label as local, not vendor behavior: the 2,500-code-point cap and its `used`/`remaining` report; per-revision `content_sha256`; `operation`/`revision_note` provenance; literal-match block removal; and the closed refusal vocabulary of §5.