1. **Direction**
Build **CaseNotes**, the dated case-note record and semantic-search member of the Millbrook AdviceLine ecosystem: a handling adviser files a dated note against the CaseLink person and household references they were just given, and later advisers retrieve the relevant dated history with a plain-language query — scoped so notes from another household are never merged into the case.

2. **Overview**
Operator: a handling adviser (paid or volunteer) at Millbrook Community Advice, working a live or just-ended call during the afternoon shift (opening instant 2026-07-20T14:00:00+00:00 = 15:00 BST, shift ends 17:00 BST). Two connected workflows: (a) **file a dated note** for the person/household the case coordinator resolved in CaseLink, optionally tagged to the referral the note relates to; (b) **search the case's dated notes** with a plain-language phrase such as "housing repair escalation" and read the results with their note dates so recent developments can be separated from older history. Corrections (amend text/topics, correct the note date, re-key a misattributed note, void a note that should never have been filed) preserve the filed original as append-only history.

**Source basis and limitation.** No public vendor API specification was verified for this member: CaseNotes is a simulator member with no named vendor product, and this run has no web access, so no endpoint catalogue, response envelope or error schema is asserted for it. The business basis is UK advice-sector case recording and UK data-protection law (UK GDPR/DPA 2018 accuracy and rectification duties; health and social care record-keeping standards requiring entries to be dated, attributable, factual and contemporaneous, with late entries distinguishable). The retrieval behaviour is an explicitly simulator-local adaptation of similarity search as documented by vector-search APIs (ranking score + matched chunk, see §7). Local tool names, JSON envelopes, pagination and error codes are left to Draft.

**Scope exclusions (once).** CaseNotes does not resolve identity, create persons/households, hold consent decisions (CallDesk does), set or read referral status (CaseLink does), hold preferences (PreferenceBook), book appointments (AppointmentDesk), or send messages (ContactHub). It stores no copy of bookings, messages, preferences or referral status — only its own notes plus the opaque references they are keyed by.

3. **Entities**

**CaseNote** — the member's own record of one dated case note about one interaction, keyed by CaseLink references.
- `note_id` — local identifier, allocated when the draft is created.
- `person_reference` — opaque CaseLink person key, required (string, no local format assumptions).
- `household_reference` — opaque CaseLink household key, required.
- `referral_reference` — opaque CaseLink referral key, optional/nullable; describes the context the note was written in and is never validated or interpreted by CaseNotes.
- `note_date` — calendar date in Europe/London of the **interaction described** (not the date of typing). Required.
- `recorded_at` — timestamp with `+01:00` offset, set when the note is filed. Drafts have `created_at` only.
- `late_entry` — boolean, derived: true when the local date of `recorded_at` is later than `note_date`. Record-keeping standards require a late entry to be distinguishable from a contemporaneous one.
- `author` — `{staff_id, display_name, role}` from the staff-role catalog; the adviser who filed it.
- `channel` — closed catalog: how the interaction happened (PHONE, IN_PERSON, LETTER, EMAIL, WEB_FORM).
- `topic_codes` — 1–4 codes from the closed topic catalog; required at filing (drives both browsing and retrieval).
- `headline` — short label, ≤120 chars, required at filing.
- `body` — the note text, 1–4000 chars, required at filing.
- `consent_confirmed` — boolean attestation by the author that the caller's consent to store case information was recorded on the call; must be `true` to file (shared ecosystem rule: callers must consent before case information is stored). CaseNotes keeps only the attestation, not the consent record.
- `status` — `draft` | `filed` | `void` (proposed closed catalog).
- `revision_number` — integer ≥1; 1 at filing, incremented by every correction.
- `created_at`, `updated_at`, `voided_at`, `void_reason`, `voided_by`.
- Optional non-shared audit field the adviser may supply (e.g., a free-text source reference such as a call handle): stored and echoed, never validated, never a dependency.

**NoteRevision** — append-only history; one row per version that became current.
- `revision_id`, `note_id`, `revision_number`, `changed_by`, `changed_at`.
- `change_type` — `filed` | `amended` | `date_corrected` | `reassigned` | `voided`.
- `reason` — required for every change after `filed` (free text, 1–500 chars).
- Snapshot of the version that became current: `headline`, `body`, `topic_codes`, `note_date`, `person_reference`, `household_reference`, `referral_reference`. Revision 1 is the note exactly as filed; earlier wording, dates and keys remain recoverable from earlier revisions even after correction. Notes are never hard-deleted once filed.

**SearchResult** — read-only shape returned by a search (not stored):
`note_id`, `score` (0.0–1.0, higher = closer), `note_date`, `headline`, `excerpt` (short window around the best match, ~240 chars), `topic_codes`, `referral_reference`, `revision_number`, `author.display_name`, `person_reference`, `household_reference`.

4. **Tools**
Proposed capabilities (Draft may rename/reshape; every one below either discovers an identifier, advances state, verifies an effect, or is a required recovery path).

**Discovery / readback**
- **Search dated notes for a case** — inputs: `person_reference` (required), `household_reference` (required), `query` (plain-language phrase, required, 2–200 chars), optional `referral_reference`, `topic_codes`, `date_from`/`date_to`, `order_by` (`relevance` default | `note_date_desc`), `limit` (default 10, max 50), `offset`. Effect: ranked, dated results for that person **within that household only**. Refuses when either reference is missing, when `date_from` > `date_to`, or when `query` is blank. Never returns drafts or voided notes; never returns a note whose current `household_reference` differs, even on a strong textual match. Empty result set is a normal outcome (`total: 0`), not an error.
- **Read one note** — by `note_id`: current version, full metadata, `late_entry`, `revision_number`, `status` and void reason if voided. Filed notes are readable by any adviser (case record); drafts only by their author.
- **List notes for a case** — by `person_reference` + `household_reference` with optional date range, `topic_codes`, `author`, `include_void` (default false); chronological browse when the adviser has no search phrase, and the handover readback.
- **List revisions of a note** — by `note_id`: every revision with `change_type`, `reason`, `changed_by`, `changed_at` and snapshot, so a corrected or re-keyed note can be explained.
- **Reference data** — topic codes with labels and match aliases, channels, staff roles, status/change-type values, order options, plus a short list of example search phrases. No case data.

**Writes**
- **Create note draft** — inputs: `person_reference`, `household_reference`, `note_date`, `headline`, `body`, optional `referral_reference`, `topic_codes`, `channel`, `consent_confirmed`. Effect: a `draft` that is invisible to search, to other advisers and to the timeline. Refuses a future `note_date` (relative to the current instant in Europe/London) and an empty body.
- **Update note draft** — edits any draft field while `status = draft`; author only; refuses once filed.
- **Discard note draft** — deletes an unsubmitted draft without a trace (no revision, no search entry). The recovery path when the caller declines consent or the note was started in error.
- **File case note** — promotes a draft to `filed`: sets `recorded_at`, derives `late_entry`, sets `revision_number = 1`, writes revision 1, and makes the note retrievable. Refuses if `consent_confirmed` is not true, if required fields are missing, if `topic_codes` is empty, or if `note_date` is in the future.
- **Amend note** — correct `headline`, `body` and/or `topic_codes` with a mandatory `reason`; appends the next revision; the previously filed wording is retained in history and is no longer what search matches against. Refuses on a `void` note and on a blank body.
- **Correct note date** — change `note_date` with a mandatory `reason`; appends a revision keeping the original date; recomputes `late_entry`. Refuses a future date. Used when the interaction date was keyed wrongly (e.g., a note typed on 20 July describing a 14 July call).
- **Re-key note** — change `person_reference` and/or `household_reference` (and optionally `referral_reference`) with a mandatory `reason`; appends a revision retaining the old keys. The note immediately disappears from the old person's/household's searches and timeline and appears under the correct one. This is the mistaken-identity path; CaseNotes never resolves identity itself.
- **Void note** — retire a filed note that should not stand (wrong caller's information recorded, note filed without consent, duplicate). Mandatory `reason`; status becomes `void`; the note is excluded from search and default listings but remains readable with its history for audit. Terminal: no un-void; the replacement path is to file a correct note (optionally citing the voided `note_id` in its body).

Excluded deliberately: any person/household/referral creation or status change, consent recording, preference reads, note sharing/messaging, bulk import, and a full CRUD matrix of thin getters.

5. **State & Rules**

**Lifecycle.** `draft → filed → (amended | date_corrected | reassigned)* → void`. `draft → discarded` (no trace). `void` is terminal. Filing is the only transition that makes content retrievable; every later transition appends a revision with author, timestamp and reason.

**Retrieval scoping (hard rules, not ranking preferences).** Search and listing require both `person_reference` and `household_reference` and return only notes whose **current** references match both. A note for another household is never merged into the case even when the text is near-identical — this is the ecosystem's stated protection ("notes from another household are not merged into the case"). Drafts and voided notes are excluded from search and default listings. A re-keyed note follows its current keys only.

**Ranking (simulator-local, must be deterministic).** No external model or network call: retrieval is a local, explainable match over headline, body and topic labels plus the topic alias table, producing a `score` in [0,1] and a matched `excerpt`. Default order is `score` desc, tiebreak `note_date` desc; `order_by=note_date_desc` gives pure recency for handover reading. Ranking is a local design choice, **not** vendor behaviour; it must never override the household/person scoping.

**Dated results.** Every result and every listed note carries `note_date` and `recorded_at`, and `late_entry` marks entries written after the interaction date, so an adviser can separate recent developments from older history and can see that a note was written late.

**Dates and time.** Current instant for the whole build is 2026-07-20T14:00:00+00:00 (15:00 BST, Europe/London). `note_date` is a Europe/London calendar date and may not be later than the current local date; a same-day note for today's call is normal. No clock-skew tolerance: a 2026-07-21 note is refused, not queued. Timestamps are stored with offset `+01:00`.

**Consent gate.** Filing requires the author's `consent_confirmed` attestation, per the ecosystem rule that callers must consent before case information is stored. CaseNotes records the attestation only; the authoritative consent decision remains in CallDesk. A draft whose caller refused consent must be discarded, and a note filed in error without consent must be voided (both paths exist; neither pretends the record was never there).

**Corrections and immutable history.** Filed text, dates and keys are never overwritten in place. Amend/correct-date/re-key each append a revision containing the version that became current plus a mandatory reason and author; the pre-change values stay readable through `list revisions`. Per UK GDPR Art. 5(1)(d) and Art. 16, inaccurate personal data must be rectified without undue delay, but ICO guidance also recognises records of events/opinions that must be annotated rather than deleted — hence amend-in-place is prohibited and void-with-history is the retirement path. Search indexes the current revision only, so superseded wording is not presented as current.

**Referral neutrality.** `referral_reference` is a label on a historical note. CaseNotes never reads, caches or asserts referral status; a note stays readable after CaseLink withdraws the referral, because the note records what happened, not whether the referral is active. Notes must never be used as evidence of booking eligibility — AppointmentDesk reads CaseLink for that.

**Mistaken inputs covered.** Wrong interaction date → correct note date. Wrong person/household (two callers with similar names, shared phone number) → re-key with reason, old keys retained. Wrong wording/topics → amend with reason. Note that should not exist → void. Unsent note → discard (draft) with no trace. No path rewrites filed content silently.

**Authorisation.** Only the author may edit or discard their own draft. Any adviser may read filed notes for a case they are handling. Only the author may amend/void; a supervisor action is out of scope and would be a local extension, not a source rule.

**Unknowns left to Draft.** Whether pagination is offset- or cursor-based, whether search exposes `total`/`has_more`, how the local matcher scores, and whether a `draft` is visible to shift leads — all local design choices, none source-verified.

6. **Reference Data**

*Topic catalog (closed, required for filing; labels and match aliases are simulator-local):*

| code | label | match aliases (retrieval aid only) |
|---|---|---|
| HOUSING_REPAIR | Housing — repairs and conditions | repair, repairs, disrepair, damp, mould, leak, landlord, escalation, complaint |
| HOUSING_EVICTION | Housing — possession and eviction | eviction, notice, section 21, possession, arrears notice, homeless |
| DEBT | Debt and money advice | debt, creditor, bailiff, CCJ, repayment, insolvency |
| BENEFITS | Benefits and welfare rights | benefits, universal credit, PIP, sanction, mandatory reconsideration, appeal |
| EMPLOYMENT | Employment | dismissal, redundancy, wages, employer, tribunal, contract |
| CONSUMER | Consumer and contracts | refund, faulty, trader, guarantee, cancellation |
| IMMIGRATION | Immigration and asylum | visa, asylum, immigration, Home Office, leave to remain |
| FAMILY | Family and relationships | contact, custody, domestic abuse, separation |
| UTILITIES | Utilities and energy | energy, water, supplier, meter, fuel |
| OTHER | Other | (none) |

*Channels (closed):* PHONE, IN_PERSON, LETTER, EMAIL, WEB_FORM.

*Note status (closed):* draft, filed, void. *Change types (closed):* filed, amended, date_corrected, reassigned, voided.

*Staff roles (closed):* PAID_ADVISER, VOLUNTEER_ADVISER, SHIFT_LEAD — used only to label note authorship.

*Order options:* relevance (default), note_date_desc.

**Prerequisite data (not a closed eligibility catalog).** CaseLink references are mutable, peer-owned business keys supplied by the operator; CaseNotes stores them opaquely and creates none. Illustrative opaque values only (CaseLink's real formats are not asserted here): `person_reference` "P-88213", `household_reference` "H-3044", `referral_reference` "R-1170". Reachable seed history for a repeat caller (dates before the 15:00 BST opening instant): e.g. a HOUSING_REPAIR note dated 2026-05-12 ("damp in bathroom reported to landlord; no response"), a follow-up dated 2026-06-03, and a DEBT note dated 2026-07-06; plus at least one note in a **different** household whose body also mentions landlord repairs, so the scoping rule is demonstrable. One draft started but never filed may exist as an unfinished local draft — it must not be retrievable. These seed values are illustrative and instantiate no downstream event.

7. **Response Examples**

No verified source response shapes exist for this member: it has no named vendor product, and no public API specification for an advice-sector "dated case notes with semantic search" product was verifiable without web access. Local note/list/search/revision/error JSON, pagination and status codes are therefore left entirely to Draft, constrained by the fields and rules in §3–§5.

Two **third-party** documented shapes are recorded only as reference for similarity-search ranking semantics (ranked items with a numeric score and a matched text chunk). They are **not** CaseNotes' contract and must not be blended into it:

- OpenAI API reference, `POST /v1/vector_stores/{vector_store_id}/search` (Vector Stores search): response object `vector_store.search_results.page` with `search_query`, `data[]` entries carrying `file_id`, `filename`, `score` (float), `attributes` (object, may be `{}`/null), and `content[]` of `{type: "text", text}`; plus `has_more` and `next_page` (nullable) for pagination.
- Pinecone API reference, `POST /query`: `matches[]` of `{id, score, metadata}`, with `values` returned only when `includeValues` is requested, and a `namespace` echoed in the response.

What CaseNotes takes from these is only the idea that a similarity result is ordered by a descending numeric score and carries the matched text plus stable metadata (here: `note_id`, `note_date`, `topic_codes`, `referral_reference`). The scoping filter (person + household), the draft/void exclusion, the dated-result requirement and the append-only revision history are this member's own rules, not any vendor's.