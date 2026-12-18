## 1. Direction

**CareDigest** — the capped clinical-summary console that a Ridgeway Community Clinic records coordinator uses to bring Nora Whitfield's spring 2026 follow-up summary from 2,468 to 2,464 of 2,500 Unicode characters through compression, amendment, an exact-fit append, an atomically rejected overflow, and a later cold readback. It fills the "bounded, transcribed narrative document with hard capacity" slot that the keyed fact store (CareFacts) and the reconciliation ledger (CareFollowup) cannot occupy.

Member name, responsibility and one-operator scope are fixed by the ecosystem; no gap discovery was performed. This run had no search/extract tools, so all sourcing below is from knowledge of the named public specifications, identified by document name rather than link. No single vendor product publishes this exact "caps a summary at 2,500 characters and refuses overflow atomically" API; the real-world contract used here is HL7 FHIR R4 (v4.0.1) narrative, validation, versioning and outcome conventions, adapted.

## 2. Overview

CareDigest is a single-document console owned by one clinic records coordinator authorized for the Whitfield spring 2026 episode (2026-03-01 → 2026-07-15, worked at 2026-07-20T14:00:00Z). Two connected workflows: (a) **capacity-bounded authoring** — append, replace and remove addressable text blocks in an *active* section and a *dated history* section, where the whole stored body is capped at 2,500 Unicode code points and every write is accepted or refused as one unit with a used/remaining capacity report; (b) **conformance read** — compare the stored text against an operator-supplied snapshot of keyed allergy/medication facts (labels, values, states, effective dates) plus the reconciliation lines handed over by CareFollowup, and report stale, outdated, withdrawn-in-active, missing, extra and duplicated items without reading either peer system.

Scope and exclusions: exactly one seeded document (Nora Whitfield / spring 2026 follow-up). No patient registry, no multi-patient browsing, no fetching or writing of CareFacts or CareFollowup, no clinical decision support or recommendations, no document-revision audit trail beyond a monotonic revision counter, no export/printing, no notification or scheduling. CareDigest is terminal in the chain: its outputs are consumed by the coordinator's next write decision and by the independent later-session readback, not by another member's state.

**Sourcing status.** Documented conventions used: HL7 FHIR R4 `Narrative` datatype and `Composition.section.text` (narrative status + xhtml `div`), `Composition.status` (`preliminary | final | amended | entered-in-error`), `OperationOutcome` / `issue` (`severity`, `code` drawn from the issue-type value set, `details`, `diagnostics`, `expression`), the FHIR REST versioning rules (`meta.versionId`, `ETag`/`If-Match`, `412 Precondition Failed` on precondition failure), the `$validate` operation returning an `OperationOutcome`, and `AllergyIntolerance` / `MedicationStatement` / `MedicationRequest` status-and-date semantics with `Provenance` as the amendment record. Character counting follows the XML Schema `length`/`maxLength` facet convention (counts characters, not bytes) and the Unicode Standard's distinction between code points, UTF-16 code units and extended grapheme clusters (UAX #15, UAX #29). **Everything CareDigest-specific — the 2,500 cap, the block model, the capacity report fields, the conformance finding classes — is a simulator adaptation, not a vendor or HL7 contract.**

## 3. Entities

### 3.1 Summary document (one record, owned by CareDigest)
Purpose: the single capped follow-up summary for one chart + episode. Relationships: contains ordered text blocks (3.2); its identity is echoed on every read so the operator can confirm downstream that this is the same case.
Consequential fields (local names; Draft finalizes):
- `patient_display_name` = "Nora Whitfield"; `episode_label` = "spring 2026 follow-up"; `episode_start` = 2026-03-01; `episode_end` = 2026-07-15; `clinic` = "Ridgeway Community Clinic" (Portland, Oregon, USA; America/Los_Angeles).
- `character_limit` = 2500 (fixed; not operator-settable).
- `revision` — monotonically increasing integer, incremented **only** by an accepted write; used as the optimistic-concurrency and retry token (FHIR analogue: `meta.versionId` + `ETag`/`If-Match`).
- `used_characters`, `remaining_characters` — derived report values, never stored independently of the text (see §5 R1); `used + remaining = 2500`.
- `last_written_at`, `last_written_by_role` ("clinic records coordinator") — plain metadata, not a permission system.
- Document-level qualifier analogous to `Composition.status`: a document that has been edited since seeding is "amended" rather than "final"; treated as informational display only, not a workflow gate.

### 3.2 Text block (addressable unit of the document)
Purpose: the only writable unit; makes exact-length edits possible and makes block-level discovery possible on a cold read.
Fields: `block_id` (local, opaque, stable for the life of the block; not a CareFacts or CareFollowup identifier), `section` ∈ {`active`, `history`} (local vocabulary, §6), `order` (display sequence within section), `text` (stored verbatim; no system-added separators, bullets, timestamps or Markdown), `length_characters` (code points of `text`), and — local adaptation for conformance matching — optional `subject_key_label` (a plain operator-supplied label such as "amlodipine" or "penicillin allergy") and optional `effective_date` (ISO date for history lines). `text` is required and non-empty; empty-after-trim writes are refused.
Notes: the "current truth" of the document is its `active` blocks; the `history` section holds dated statements about past changes (e.g. a 2026-06-10 dose change, a 2026-07-02 withdrawal). History blocks are *not* an audit log of document revisions and are not a copy of CareFacts history.

### 3.3 Capacity report (computed, returned by every read and every write)
`character_limit`, `used_characters`, `remaining_characters`, and on refusals the rejected candidate's size plus an error indicator. This is the object the operator quotes when checking results independently.

### 3.4 Keyed fact snapshot (operator-supplied input, not stored)
Per item: `key_label` (string), `value_text` (string, e.g. "10 mg daily"), `state` ∈ {Active, Amended, Withdrawn} (shared closed vocabulary), `effective_date` (ISO date), optional `superseded_value_text` / `superseded_effective_date` for readability. CareDigest treats this as **caller-supplied evidence of the moment**; it is not persisted as truth and never overwrites the document. Labels are peer-owned and open — CareDigest must not hold a closed medication catalog and must not reject an unfamiliar label (FHIR analogue: `AllergyIntolerance`/`MedicationStatement`/`MedicationRequest` values are coded, but the codes are not CareDigest's to curate).

### 3.5 Reconciliation handover (operator-supplied input, not stored)
Per line: `visit_date` (2026-04-08 / 2026-05-06 / 2026-06-10 / 2026-07-08), `source_month`, `follow_up_outcome` ∈ {Completed, Rescheduled, Not attended} (shared closed vocabulary), `prescription_line_status` ∈ {Continued, Amended, Withdrawn} where applicable, `effective_date`, and optional `flag` text (e.g. "June printout shows 5 mg"). CareFollowup owns and confirms this; CareDigest only reads it and never writes back.

## 4. Tools

Five capabilities are needed; Draft fixes names, argument names, defaults and envelopes. No operation fetches a peer system, and none performs clinical inference.

1. **Read the document.** Returns identity (3.1), `revision`, capacity report, and all blocks with `section`, `order`, `block_id`, `text`, `length_characters`, and any `subject_key_label`/`effective_date`. Must work with no prior conversation and no operator-supplied context (this is the "independent readback" tool). Refuses only if the single document is somehow absent (not-found), never requires an identity argument to succeed but echoes one so the caller can assert sameness.
2. **Append a block.** Inputs: target `section`, `text`, optional `subject_key_label`, optional `effective_date`, and an `expected_revision`. Effect: creates a block at the end of that section, increments `revision`, returns capacity report. Refusals: candidate body > 2500 (see §5 R2); `expected_revision` mismatch (§5 R3); empty text; unknown section.
3. **Replace a block.** Inputs: `block_id`, new `text` (and optionally revised label/date), `expected_revision`. Effect: substitutes the text in place, preserving section and order; the whole post-write body is measured as one unit, so a compression-plus-expansion edit cannot overflow mid-way. Refusals: unknown/retired `block_id` (not-found, no change); overflow; revision mismatch.
4. **Remove a block.** Inputs: `block_id`, `expected_revision`. Effect: deletes the block, decrements the body, increments `revision`, returns capacity report. Refusals: unknown `block_id`; revision mismatch. Removal is never refused for capacity reasons.
5. **Conformance check.** Inputs: the keyed fact snapshot (3.4) and optionally the reconciliation handover (3.5); no document id needed if the console is single-document, but the response echoes document identity and the check time. Effect: **read-only** — returns the capacity report plus a per-item finding list and, where supplied, which follow-up lines the active text does and does not account for. It does not change `revision`, blocks, or state, and a re-run after a fresh CareFacts read is always possible. It must never emit recommendations; findings are descriptive (label, finding class, what the text currently says, what the supplied snapshot says, dates).

Optional and not required (Draft may add within the 8-tool budget only if the workflow demonstrably needs it): a pre-write capacity preview. The brief's overflow test is about an *actual* refusal, so a preview must not replace it, and a separate capacity-only getter would duplicate tool 1.

## 5. State & Rules

**R1 — Capacity accounting (simulator policy, grounded in the supplied figures).** The metric is the number of Unicode code points in the stored body, where the body is the concatenation of all block `text` values with **no implicit separators or formatting**, measured as characters (not UTF-8 bytes, not UTF-16 code units, not extended grapheme clusters). `used` = Σ `length_characters`; `remaining = 2500 − used`. Every read and every write response carries all three. Two cautions to encode: (i) byte-length enforcement would give a different answer for non-ASCII text, and UTF-16 counting differs for astral characters — the rule must be stated in the tool description, not left implicit; (ii) all shared fixtures are ASCII, so every counting interpretation agrees on the briefed numbers, which is exactly why the exact-fit test is meaningful. Whether a trailing newline or paragraph separator is allowed inside a `text` value is an operator choice that consumes capacity like any other character.

**R2 — Atomic hard limit.** Evaluate the complete post-write body before touching state. If `used > 2500`, refuse the entire write: no text change, no block added/replaced/removed, no revision increment, no history entry, no partially applied prefix. Return the refused candidate size (e.g. 2501), the current `used`/`remaining`, and a length-violation error code (FHIR analogue: `OperationOutcome.issue.code = too-long`, severity `error`, `expression` naming the field — the exact wording of that issue-type definition should be treated as approximate). `used == 2500` is **accepted** (the brief's exact fit). Truncation is never permitted as a fallback, and no "save what fits" option exists. Verifiable consequence: a read immediately after a refusal returns the identical `revision`, identical block list, and identical capacity report.

**R3 — Precondition/versioning and retry safety.** Each accepted write increments `revision` exactly once; each write requires the caller's `expected_revision`. On mismatch, refuse with a conflict error and no state change (FHIR analogue: version-aware update with `If-Match`, `412 Precondition Failed`, or `409` where a real conflict exists). This covers the two realistic failure modes: a retried write after an ambiguous network outcome must not double-append, and a second coordinator working the same document must not silently clobber the first. Recovery is always re-read → decide → resubmit.

**R4 — Case identity.** The document is bound to Nora Whitfield + "spring 2026 follow-up" + 2026-03-01…2026-07-15 + Ridgeway Community Clinic. Reads echo all of it so a later session can assert it is the same case. If a write or check supplies a different patient name or episode label, refuse (no state change) rather than writing into the wrong chart. CareFacts and CareFollowup internal identifiers are never accepted or echoed.

**R5 — Conformance check semantics (read-only, snapshot-driven, heuristic).** Findings compare stored text with the supplied snapshot; nothing is fetched and nothing is written.
- *outdated* — an `active` block annotated with a key label whose text does not carry the snapshot's current `value_text` (the opening case: active text says amlodipine 5 mg while the snapshot says 10 mg daily as of 2026-06-10).
- *withdrawn-in-active* — a key label with snapshot `state = Withdrawn` still appearing in `active` (the opening case: omeprazole, withdrawn 2026-07-02).
- *missing* — a snapshot item whose state is Active or Amended with no corresponding `active` block (this is what makes capacity-driven omission visible instead of silent).
- *extra* — an `active` block annotated with a label absent from the snapshot. Detection is restricted to declared labels, deliberately avoiding keyword scanning of free narrative, so unrelated clinical words cannot create false findings; this scoping is an adaptation, not a standard.
- *duplicate* — two blocks in the same section with identical or near-identical text, or a repeated sentence of a stated minimum length (the opening case: a duplicated 140-character historical paragraph; later, a duplicated 52-character clause).
- Not-a-finding: unchanged Active items correctly represented (metformin), and correctly worded allergy text (the opening penicillin note already reflects the 2026-07-08 rewording, so it must **not** be flagged — the brief enumerates only three opening findings).
- The check echoes the snapshot values and effective dates it was given plus the check time (2026-07-20T14:00:00Z default). **CareDigest cannot verify snapshot freshness**; a stale snapshot yields a stale report. This is the documented, plausible failure: passing a May-era snapshot makes the current 10 mg text look outdated. Recovery is free — the check wrote nothing, so re-read CareFacts and re-run.
- *Current* is defined only by date arithmetic on supplied evidence: Active or Amended with `effective_date` ≤ 2026-07-20; history means superseded or withdrawn. CareDigest never re-derives a fact's state from its own text.

**R6 — No medical recommendations.** All block text is operator transcription. Tools never generate, summarize, rewrite, dose-correct or advise; a correct fact is fixed in CareFacts by its steward and then re-transcribed. The check's output is descriptive counts/labels/dates only. Withdrawn items leave the *active view* only through an explicit operator write (remove or replace) — CareDigest never deletes text on its own because it does not know a withdrawal except through the snapshot.

**R7 — Correction and replacement path.** History lines are the coordinator's dated statements, not immutable source evidence; a mis-dated or mis-worded history line is corrected by `replace_block` producing a corrected dated line, and the superseded CareDigest wording is not retained (CareDigest keeps one current document, matching the brief's intent that history = dated statements about earlier changes, not a document audit log). The upstream record of earlier values lives in CareFacts history and must not be duplicated here. Unchanged facts (metformin, current allergy wording) are preserved by simply not editing them; if capacity forces a trade-off, dropping a current fact is allowed only as an explicit write and remains visible as a *missing* finding.

**R8 — Time and dates.** Default `current_time` = 2026-07-20T14:00:00+00:00 (07:00 America/Los_Angeles). Effective dates on history lines are ISO calendar dates transcribed from CareFacts/CareFollowup; a supplied effective date after 2026-07-20 should be refused or flagged rather than silently accepted (a future effective date cannot describe a change already made). No clocks are skewed to make a future event processable.

**R9 — Unaffected state must be observable.** After any refused write the document's blocks, order, `revision` and capacity are byte-identical; after the accepted final write only the intended blocks changed. Independent verification is: cold `read` → identity + 2,464/2,500 + 36 remaining + all active keyed facts present once + omeprazole only in `history` + amlodipine at the 2026-06-10 value; then a fresh CareFacts/CareFollowup read by the other consoles (outside CareDigest) for the 5 mg history, the prior allergy wording and the May reconciliation.

**Opening-fixture constraints derived from the fixed brief numbers (for Draft/Code).** Because 140 / 95 / 77 / 52 / 16 characters and the totals 2,468 → 2,423 → 2,500 → 2,448 → 2,464 are fixed and mutually arithmetic (`2468−140+95=2423`; `2423+77=2500`; `2500−52=2448`; `2448+16=2464`), the seeded body must be authored to satisfy all of:
- opening body totals **exactly 2,468** code points, with the active section carrying May-era amlodipine 5 mg and an omeprazole entry whose state is in fact Withdrawn since 2026-07-02;
- a **140-character duplicated historical paragraph** and a separate **52-character duplicated clause** both present at open, each an individually addressable block (the 52-character clause must survive the step-4 edits untouched so its later removal deducts exactly 52);
- the replacement text for the duplicated paragraph is **exactly 95** characters and carries both the 2026-06-10 dose correction and the 2026-07-02 withdrawal date;
- since that replacement already accounts for the whole −45 net, the step-4 active-section corrections (dose 5 mg → 10 mg, withdrawal of the omeprazole entry) must **net zero** in aggregate — size those blocks so the dose-edit delta equals the removed entry's length;
- the July 8 follow-up line is **exactly 77** characters and the one-character clarification candidate is a real post-write body of **2,501**; the final clarification is **exactly 16** characters;
- count only block text with no implicit separators, so the reported lengths are auditable and the arithmetic above is reproducible by an operator.
Reconcile only supplied fictional records: the April 8 and May 6 lines are already reconciled and must not change; June 10 and July 8 are the only unreconciled lines (their `follow_up_outcome` values are not fixed by shared facts — Draft picks within the shared vocabulary).

## 6. Reference Data

**Shared closed vocabularies (defined once, used by CareDigest and peers):** entry states `Active | Amended | Withdrawn`; follow-up outcomes `Completed | Rescheduled | Not attended`; `current` = Active or Amended as of 2026-07-20; `history` = superseded or withdrawn.

**Local vocabulary needed by CareDigest:** section `active` (current allergies, current medications, follow-up narrative) and `history` (dated change statements — dose changes, withdrawals, allergy-note rewordings). Reconciliation line status `Continued | Amended | Withdrawn` is peer-owned vocabulary echoed on input, not curated here.

**Static values used by the workflows:** `character_limit = 2500`; opening `used = 2468`, `remaining = 32`; episode window 2026-03-01 → 2026-07-15; work instant 2026-07-20T14:00:00Z.

**Prerequisite data in scope for the opening document** (a few representative entries; the near-full narrative text itself is a fixture Draft authors to the constraint list in §5, not a lookup table):

| item | kind | state at 2026-07-20 | effective date | value carried |
|---|---|---|---|---|
| metformin | medication, unchanged | Active | unchanged | current dose text, retained in active |
| amlodipine | medication, amended | Amended | 2026-06-10 | 10 mg daily (5 mg daily superseded; summary still says 5 mg) |
| omeprazole | medication, withdrawn | Withdrawn | 2026-07-02 | must leave active, appear once in history |
| penicillin allergy | allergy note, reworded | Amended | 2026-07-08 | current wording already present in the summary |
| follow-up visits | 2026-04-08, 2026-05-06, 2026-06-10, 2026-07-08 | — | — | April/May reconciled and unchanged; June/July lines reconciled during the episode |

**Important:** this table is the *opening fixture*, not a closed eligibility catalog. Medication and allergy labels arrive from CareFacts by operator transcription; CareDigest must accept unknown labels, must not invent a classification, coding or unit conversion, and must not treat the absence of a seeded label as invalid. Do not seed a patient list, other episodes, or other patients.

## 7. Response Examples

No vendor or standards body publishes CareDigest's document/list/capacity/error envelopes, because the capped block document and the finding classes are simulator-local. Per the no-invention rule, local JSON shapes, pagination (not needed: one document, bounded block list), and error envelopes are left to Draft; the consequential business fields and consequences are fixed in §3–§6.

The only verified shapes worth anchoring on are the FHIR R4 ones CareDigest adapts (documented in the FHIR R4 `Narrative`, `OperationOutcome` and "Managing Resource Contention" pages of the R4 specification):

```json
{ "status": "generated",
  "div": "<div xmlns=\"http://www.w3.org/1999/xhtml\">Amlodipine 10 mg daily (as of 2026-06-10)…</div>" }
```
`Narrative.status` is required and bound to `generated | extensions | additional | empty`; `div` is required xhtml narrative. The base specification places **no** character cap on narrative — a cap is expressed as a profile/element string constraint whose length facet counts characters. CareDigest's 2,500 cap is therefore its own policy, not an inherited FHIR rule.

```json
{ "resourceType": "OperationOutcome",
  "issue": [ { "severity": "error",
               "code": "too-long",
               "diagnostics": "Candidate summary body is 2501 characters; the 2500-character cap is exceeded. Nothing was saved.",
               "expression": ["<summary body>"] } ] }
```

```json
{ "resourceType": "OperationOutcome",
  "issue": [ { "severity": "error",
               "code": "conflict",
               "diagnostics": "Expected revision 7 but the document is at revision 8; re-read and resubmit." } ] }
```
`issue.severity` is required (`fatal | error | warning | information`); `code` is required from the issue-type value set (the length and conflict entries above are the relevant members; their exact published wording should be treated as approximate); `details`, `diagnostics` and `expression` are optional in R4. HTTP-level analogues are `422`/`400` for content rejection and `412`/`409` for precondition failure — CareDigest may express the same distinction in whatever envelope Draft chooses.

**Unresolved / for Draft:** (a) final tool and argument names, error codes and envelope shape; (b) whether `subject_key_label` annotation is mandatory for blocks that must participate in conformance matching; (c) whether a check run is recorded anywhere (recommended: not persisted, so the report is always a pure function of current text + supplied snapshot); (d) exact wording of the 95-, 77-, 52- and 16-character fixture strings and the three opening findings, subject to the arithmetic constraints in §5.