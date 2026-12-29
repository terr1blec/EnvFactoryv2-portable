1. **Direction**
FamilyNotes — the bounded household preference book for the Ellison household at Marigold & Vine Personal Concierge: one actively readable text under a hard 2,800 Unicode code-point cap, with atomic append and whole-text replacement, capacity reporting on every read and write, and every accepted revision retained as immutable history so that "what the book says now" and "what the book used to say" never collapse into one read.

2. **Overview**
The operator is the desk's preference-book editor. Two connected workflows run inside this one environment: (a) **capacity-safe amendment** — read revision 7 (2,742 used / 58 remaining), attempt an append that would total 2,882 code points, watch it be refused whole, then submit a whole-text replacement that measures exactly 2,800 and is accepted as revision 8, after which a one-code-point append is again refused and revision 8 survives untouched; and (b) **independent readback** — a later session, with no prior dialogue, addresses the active book by household reference, lists the revision chain, and reads revision 7 and revision 8 separately, so the revoked Sandpiper paragraph and the superseded 2025 travelogue are demonstrably absent from active text while still present in history.
Scope: this member stores **text and capacity only**. It holds no member identity (FamilyProfiles owns that), no event statuses or expiry dates (FamilyHistory owns `ACTIVE`/`SUPERSEDED`/`EXPIRED`), and no itinerary or verdict (FamilyItinerary owns that). Meaningful exclusions: no household roster, no calendar, no per-member preference objects, no itinerary items, no notifications.
**API limitation, stated up front:** no public vendor API documents a "character-capped, revision-immutable household preference book" — this is a business record, not a vendor endpoint. The operations below are *simulator adaptations*. Two documented anchors are borrowed and named as such: Google Docs API v1 (`documents.get` returning `revisionId`; `documents.batchUpdate` with `writeControl.requiredRevisionId`, which fails with `400 FAILED_PRECONDITION` when the document has moved) for optimistic concurrency, and the Unicode Standard plus RFC 3629 / RFC 8259 for what "one character" means. Everything else — record shape, operation names, refusal codes, metadata — is local and left to Draft.

3. **Entities**

**PreferenceBook** (one per household; the only addressable book in scope)
- `household_reference` — business reference, fixed at `ELL-HH-014`; this is the join key other members use, not an internal id.
- `household_name` — `Ellison family` (display only).
- `cap_code_points` — constant `2800`; the same constant governs every accepted append and replacement (shared fact, not per-write configurable).
- `active_revision_ref` — reference to the revision whose text is the current truth.
- `used_code_points` / `remaining_code_points` — derived from the active revision's text; both are returned on **every** read and **every** write outcome, accepted or refused.
- Relationships: one book → many `BookRevision`; exactly one revision is active; the rest are history.

**BookRevision** (immutable once accepted; never edited, never deleted)
- `revision_ref` / `revision_number` — opening active revision is **7**; the operator's accepted replacement becomes **8**. Older revisions 1–6 exist as history.
- `parent_revision_ref` — chain link; a replacement's parent is the revision it displaced.
- `operation` — local closed set: `APPEND`, `REPLACE`, plus `SEED`/`OPENING` for revisions created before the opening instant.
- `text` — the exact code-point sequence stored, returned verbatim: no trimming, no whitespace collapsing, no Unicode normalization (see §5).
- `code_point_count` — count of `text`; must equal `used_code_points` when this revision is active.
- `delta_vs_parent` — signed difference, so an operator can see 2,742 → 2,800 without recounting.
- `created_at` — ISO-8601 with the desk's offset (`-04:00` in July 2026; `America/Detroit`).
- `recorded_by` — the editor's desk actor label (e.g. `preference-book editor`).
- `change_note` — optional free text explaining what gave way ("dropped superseded 2025 travelogue; kept 2023 restriction verbatim").
- `member_labels` — optional list of caller-supplied **FamilyProfiles member keys** (format `ELL-HH-014-Mnn`; FamilyProfiles' `get_member` already fixes `ELL-HH-014-M02` as Robert "Rob" Ellison Jr., b. 2014-03-09) attached as provenance for which person a passage names. This is a **label carried in from the identity authority, never resolved here** — FamilyNotes does not search names, does not map a key to a birth date, and cannot detect a misattributed key.
- `basis_event_refs` — optional list of FamilyHistory event references the editor consulted before writing. Also provenance only; FamilyNotes does not know or store an event's status or expiry date.
- Both annotation fields are **simulator-local metadata** with no vendor contract; Draft may drop them, but the identity-misattribution recovery in §5 assumes the ability to attach a corrected key on a replacement.

**CapacityReading** (returned inside reads and writes)
`cap_code_points`, `used_code_points`, `remaining_code_points`, and on a refusal also `candidate_code_points` and `over_by`, plus `active_revision_ref` and an explicit `unchanged: true` so a caller can verify nothing moved.

**TextSubmission** (write input, not a stored record)
A single string submitted verbatim. Constraints: must be well-formed Unicode scalar values (no unpaired surrogates, consistent with RFC 3629's UTF-8 encoding rules); may be empty for a replacement (0 code points); counted exactly as submitted. No normalization, no sanitizing, no truncation — truncation would silently corrupt a preference.

4. **Tools**

Six focused capabilities. Names, signatures, defaults and envelopes are Draft's; the *information requirements and effects* are fixed below. All reads and writes take `household_reference` and refuse an unknown household (not-found-style refusal, no book created).

- **Read active book** — returns `active_revision_ref`, `revision_number`, full `text`, and the capacity reading (used / remaining). Must be usable by value in a fresh session: household reference is the only input. This is the *current truth* read; it never returns superseded or revoked passages that a later revision removed.
- **List revisions** — ordered chain (`revision_number`, `created_at`, `operation`, `code_point_count`, `parent_revision_ref`, optional `change_note`), so an operator can prove revision 7 still exists at 2,742 and revision 8 exists at 2,800. Metadata only; no full text — this is what keeps a list cheap and forces an explicit read of a specific revision.
- **Read one revision** — by `revision_ref`/`revision_number`, returning its full `text` and `code_point_count` exactly as accepted. Immutable readback; the recovery path for "what did we remove?".
- **Measure candidate text** — dry-run capacity measurement of a candidate *replacement* body and of a candidate *append* payload against the current active revision, returning candidate total, whether it fits, and `over_by`. This exists because the real task is *selective compression*: the editor must know whether a rewritten book lands at 2,799, 2,800 or 2,801 before committing. It writes nothing and creates no revision. (Not an alias of a write: it cannot accept text.)
- **Append to book** — concatenates the payload to the end of the active `text` **exactly as given** (no separator inserted by the server; if a paragraph break is wanted it must be inside the payload), measures the result, and either accepts (new revision, capacity reading) or refuses whole with `over_by` and the untouched active revision. Requires the expected base revision (see §5). Append is **not idempotent**; the base-revision precondition is what makes a blind retry safe.
- **Replace book text** — whole-body replacement, measured as a single candidate; same accept/refuse semantics. This is the only way to remove revoked or superseded prose, and the only correction path for wording, misattributed identity labels, or a bad compression.

Deliberately omitted: in-place text editing, paragraph-level patch/delete, revision deletion, revision renumbering, rollback-as-mutation (a rollback is a `REPLACE` with older text and produces a *new* revision — history is never rewritten), separate capacity-report and validation aliases (capacity is already on every read and write), and any member/event lookup (those belong to FamilyProfiles and FamilyHistory).

**What this member observes, and how others use it:** FamilyNotes observes text, its code-point count, and its own revision chain — nothing else. Its output consumed downstream is the `active_revision_ref` plus its count, which FamilyItinerary pins on a verdict; if a later `REPLACE` moves the book past that revision, the pinned verdict is stale and must be re-run. FamilyNotes never certifies a trip and has no verdict of its own.

5. **State & Rules**

**Counting rule (source-grounded).** The cap is on **Unicode code points**, not bytes, not UTF-16 code units, not grapheme clusters. Per the Unicode Standard (ch. 3, "Code Points and Code Units") and UAX #15 / UAX #29: precomposed `é` (U+00E9) is 1 code point; `e` + U+0301 is 2 (same grapheme, different count); `👨‍👩‍👧` is 5 code points / 8 UTF-16 code units; a single emoji outside the BMP is 1 code point but 2 UTF-16 units. Implementation note for Code: Python's `len(str)` counts code points, so `len(text)` is the correct measure (and `len(bytes)` / UTF-16 length are both wrong). `used = len(active_text)`, `remaining = 2800 - used`, and both are reported on every read and every write outcome including refusals.

**Normalization divergence, declared.** RFC 5198 ("Unicode Format for Network Interchange") says interchange text *should* be NFC. FamilyNotes deliberately does **not** normalize, because normalizing would change the code-point count of an accepted revision and could turn an accepted 2,800 into 2,799 or vice versa. Stored text is stored exactly as submitted, and counted as stored. Draft should keep this divergence explicit rather than "fixing" it.

**Acceptance boundary.** `candidate = 2800` is accepted (remaining 0). `candidate = 2801` is refused. Refusal is **atomic and total**: no revision is created, no partial text is written, no truncation, no trimming, and the active revision's text and count are bit-identical afterwards. A one-character overflow therefore leaves the last good summary intact — this is the check the brief demands and the simulator must demonstrate.

**Opening state (fixed).** Active revision is **7** with `used = 2742`, `remaining = 58`, `cap = 2800`, at opening instant `2026-07-20T14:00:00Z` (10:00 EDT). Seeded fixture constraints, which Draft must engineer exactly:
- Revision 7's text must measure **exactly 2,742 code points** while containing, at minimum: the still-valid 2023-06-14 restriction for Kathleen (first-floor sleeping room, no stairs after 20:00) that must survive verbatim into revision 8; valid unchanged facts in several categories that give the editor something to preserve; and the two passages that are **stale in current truth** — the superseded 2025 travelogue and the revoked Sandpiper Cottage preference.
- Revision 7's `created_at` must precede `2026-04-12`, because both 2026 amendments (the 2026-04-12 whole-stay extension and the 2026-05-30 own-bed amendment for Rob Jr.) are *absent* from revision 7 and must be folded in by the operator. A revision-7 timestamp after either amendment would contradict the workflow.
- Revisions 1–6 exist as a plausible chain whose stored counts and deltas are internally consistent; only revision 7's exact 2,742 is a shared fixed fact.
- **Do not pre-seed revision 8.** Revision 8 exists only after the operator's replacement; a seeded 2,800-character revision 8 would make the workflow's central step a no-op.

**Workflow arithmetic (fixed by the brief, fixture-engineered).** Appending the two 2026 amendments "as a fresh paragraph" must measure 140 code points including its own leading paragraph break(s), so the candidate totals **2,882** and is refused by **82**. The replacement must measure **exactly 2,800** and be accepted as revision 8 with `remaining = 0`. A subsequent one-code-point append ("." or a single ASCII character) is refused at 2,801, and revision 8 remains the active revision with its exact text.

**Base-revision precondition (optimistic concurrency).** Every write names the revision it was composed against. If the book has moved, the write is refused as a conflict and nothing is written — the documented analogue is Google Docs `writeControl.requiredRevisionId`, which returns `400 FAILED_PRECONDITION` on a stale `revisionId`, and RFC 9110 `If-Match` / `412 Precondition Failed` for conditional requests. This is what prevents a stale 2,742-based replacement from silently discarding a newer accepted revision, and it is also the idempotency guard for appends. Absent or unknown base revision: refuse, do not default to "current".

**Immutability, retrieval, and "current vs history".** Accepted revisions are never edited, relabeled or deleted. Active retrieval returns only the active revision's text; historical retrieval returns a named revision's text. Therefore content removed by a `REPLACE` disappears from active reads while remaining recoverable by revision reference — the exact separation the brief requires ("keep history distinct from current truth"), and the only mechanism by which "remove revoked facts from active retrieval" is achieved here.

**Correction and recovery paths.**
- *Overflow refusal* → recover by measuring, then submitting a smaller whole replacement (dropping superseded/revoked prose, folding in amendments). No repair write is needed; nothing was damaged.
- *Wrong content or wrong wording in the active book* → `REPLACE` with corrected whole text. The bad revision stays in history; it cannot be deleted, and that is a feature, not a gap.
- *Mistaken identity label* (the editor filed the 2026 own-bed amendment against the wrong "Robert") → re-resolve the person through FamilyProfiles, then `REPLACE` with corrected wording and the corrected `member_labels`. FamilyNotes cannot detect this itself: it never resolves names and cannot see birth dates. **Limitation to state plainly in the environment**: a plausible-looking wrong-person sentence is indistinguishable to this member, and only identity authority plus a human correction fixes it.
- *Stale basis evidence* (an `EXPIRED` 2025 curfew exception, or an event later `SUPERSEDED`) → FamilyNotes stores no statuses, so it cannot expire anything. Expiry and revocation are FamilyHistory's determinations; this member's contribution is that a replacement removes the stale prose from active text while the historical revision keeps it for audit. A supplied `basis_event_refs` list is provenance, not a claim about status.
- *Unsent drafts and abandoned appends* → a refused write leaves no draft record; a candidate that only exists in `measure` leaves nothing behind. If the editor wants to keep a candidate, it lives outside the book until it is an accepted revision.
- *Ambiguous write outcome (retry)* → the base-revision precondition converts a duplicate append into a conflict refusal. Callers must not retry with "current revision".
- There is no terminal "closed book" state in this member; a household book remains readable and amendable, and the cap makes the space itself the limiting resource.

**Independent verification of result and unaffected state.** A later session with no prior dialogue must be able to check, using only stored facts: active revision is 8 at 2,800 used / 0 remaining; both 2026 amendments present in active text; Sandpiper paragraph and expired-curfew prose absent from active text; revision 7 still readable at exactly 2,742 with its earlier text and its earlier `created_at`; a one-code-point append refused with 2,801/`over_by` 1 and revision 8 still active and unchanged. Unaffected state is *outside* this member (FamilyHistory still reports the 2025 curfew exception `EXPIRED` with its original expiry date; FamilyProfiles still reports the same four member keys and birth dates) — FamilyNotes must simply not be the place where those facts are duplicated or re-derived.

6. **Reference Data**

| Table | Entries (representative) | Used by |
|---|---|---|
| Cap constant | `2800` code points (single global constant; not per-write) | every read/write capacity reading; acceptance boundary |
| Operation kinds (local closed set) | `APPEND`, `REPLACE`, `SEED` | revision metadata, revision list |
| Refusal reasons (local, Draft may rename) | `CAPACITY_EXCEEDED`, `REVISION_CONFLICT`, `HOUSEHOLD_NOT_FOUND` | write outcomes; each carries the capacity reading so failure is diagnostic, not blind |
| Household prerequisites | `ELL-HH-014` / `Ellison family`; desk `Marigold & Vine Personal Concierge`, Ann Arbor, Michigan; `America/Detroit` (EDT, UTC-4); opening instant `2026-07-20T14:00:00Z` = 10:00 EDT | book addressing, `created_at` rendering, seed timestamps |
| Shared fact categories (closed set, shared across members) | `ROOM`, `DIET`, `SCHEDULE`, `ACTIVITY`, `TRANSFER` | **optional** local annotation of which categories a revision touched, so the itinerary coordinator can map a book revision to its checks. FamilyNotes must not invent a category or classify text automatically; if Draft keeps this field, values come from the caller |
| Shared event statuses | `ACTIVE`, `SUPERSEDED`, `EXPIRED` — **owned by FamilyHistory, never stored or computed here** | referenced only when reading back provenance labels an editor supplied |
| Member keys | peer-owned by FamilyProfiles, e.g. `ELL-HH-014-M02` = Robert "Rob" Ellison Jr., b. 2014-03-09 | `member_labels` on a revision; arrive only as caller-supplied values, mutable only by FamilyProfiles |
| Revision-chain fixture | rev 7 = 2,742 (active at open, created before 2026-04-12); revs 1–6 = consistent earlier chain; rev 8 created only by the operator's replacement | workflow and readback checks |

Peer-owned records (`member_labels`, event references) arrive by the caller's handoff; they are **not** a closed eligibility catalog, and seeding a few keys does not make FamilyNotes an identity store.

7. **Response Examples**

No verified public specification exists for this record type, so **no vendor response envelope is claimed**. Per instruction, local record/list/pagination/error JSON is left to Draft; the established business fields and consequences are fully specified in §3–§5.

The only verified source shapes worth pinning are the two borrowed anchors, cited as analogues, not as endpoints of this product:

- **Google Docs API v1** — `documents.get` returns a document including `documentId` and `revisionId`; `documents.batchUpdate` accepts a `writeControl` object whose `requiredRevisionId` pins the revision the update was composed against, and the call fails with `400 FAILED_PRECONDITION` when the document has advanced. (Exact error message wording is not asserted; the status code and field names are.) FamilyNotes' base-revision precondition mirrors this.
- **Unicode / IETF** — counting and encoding facts: the Unicode Standard ch. 3 for code points vs code units; UAX #15 for normalization forms; UAX #29 for grapheme clusters; RFC 3629 for UTF-8 and the exclusion of surrogate code points; RFC 8259 §7 for JSON strings; RFC 5198 for the NFC interchange recommendation that this member deliberately does not apply; RFC 9110 §13.1.1 / §15.5.5 for `If-Match` / `412`.

Consequential example values (business facts, not wire shapes): active revision 7 at used 2,742 / remaining 58; append candidate 2,882 → refused, `over_by` 82, revision 7 unchanged; replacement candidate 2,800 → accepted as revision 8, remaining 0; append candidate 2,801 → refused, `over_by` 1, revision 8 unchanged.

**Unresolved / left to Draft:** exact tool names and argument names; local JSON envelopes and error object shape; whether `member_labels`, `basis_event_refs` and category annotations are kept at all; the precise seeded wording that sums to 2,742 (must be counted, not estimated); and the internal identifiers behind the business references (household, revision) that the brief says each member keeps privately.