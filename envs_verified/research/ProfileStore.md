## 1. Direction

**ProfileStore** — the client-scoped memory system inside the ClientDesk ecosystem: arbitrary client-scoped core-memory keys with finite capacity, archival notes with source and date, deterministic lexical archive search, a replaceable bounded summary, and a client-requested privacy erasure that strips payloads from every retrievable copy while leaving content-free tombstones and receipt ids.

## 2. Overview

The operator is a Linden Design Studio service lead (Bristol, England; Europe/London; opening 2026-10-06T09:00:00Z) selecting exactly one client scope (CL-104, Alex Morgan at North Quay Books) and maintaining that client's memory: correcting the stale blue-logo core preference to green citing archive note VIS-104-02, erasing the requested old direct phone from VIS-104-03 across core memory, archive, summary, brief versions and any returned history, replacing the bounded summary, and exporting a versioned client brief that the downstream FollowupDesk attaches to FOLLOW-104.

No single vendor product provides this contract. The nearest documented sources give *shape evidence only*: Letta's memory blocks (label / value / character `limit` / description) plus archival-memory passages and the `core_memory_append`, `core_memory_replace`, `archival_memory_insert`, `archival_memory_search` tools (Letta documentation, docs.letta.com: "Memory blocks", "Archival memory", REST API reference for `/v1/agents/{agent_id}/core-memory/blocks` and `/v1/agents/{agent_id}/archival-memory`); and Anthropic's client-implemented memory tool command set `view / create / str_replace / insert / delete / rename` under a `/memories` path with `str_replace` requiring a unique `old_str` match (Claude Developer Platform docs, "Memory tool"). Deterministic lexical ranking is grounded in SQLite FTS5's `bm25()` ranking function (SQLite FTS5 documentation). Erasure is grounded in UK GDPR Article 17 (right to erasure) and ICO right-to-erasure guidance; conditional replace is grounded in HTTP `If-Match` preconditions (RFC 9110 §13.1.1).

**Because this run is offline, treat every endpoint, field name and JSON shape below as simulator-local and unverified against any vendor API.** ProfileStore is a composite business adaptation; it is not a Letta agent, not the Anthropic memory tool, and claims no native fidelity or benchmark coverage.

**Scope / exclusions:** ProfileStore owns memory records, archive notes, summary, brief versions, tombstones and receipts for a selected client only. It does not own identity, organization or project relationships (ContactGraph), it does not own FOLLOW-### cases or drafts (FollowupDesk), it performs no sending, no vector search, no embeddings, no global clear, and no cross-client deletion.

## 3. Entities

| Entity | Purpose / ownership | Consequential fields and constraints |
|---|---|---|
| **ClientScope** | The selectable client partition. ProfileStore owns the partition and its capacity settings; *identity/organization is ContactGraph's authority*, so the labels here are informational only. | `client_id` (pattern `CL-\d{3}`, immutable primary key, e.g. `CL-104`, `CL-208`); `client_label` (display name; **not unique** — both scopes read "Alex Morgan"); `organization_label` (e.g. `North Quay Books`); `core_capacity_chars` (integer, default 2000 per client); `summary_max_chars` (integer, default 800); `created_at`. |
| **CoreMemoryEntry** | Current working memory for one client: arbitrary *string values* under operator-chosen *keys*, finite capacity. | Key `(client_id, key)` unique. `key`: 1–64 chars, `[a-z0-9._-]+`, case-folded before matching (simulator rule); `value`: string, ≤600 chars; `value_version`: integer ≥1, monotonic on every accepted write; `source_ref`: `VIS-\d{3}-\d{2}` of an existing, available note in the *same* client (or an explicit operator-note ref, e.g. `OP-104-01`); `updated_at`; `status`: `active \| erased`; when `erased`, `value` is `null` and `tombstone_ref` is set — no stale text is retained. Total `len(value)` across active entries per client is capped by `core_capacity_chars` (analogue of Letta's per-block character `limit`). |
| **ArchivalNote** | Immutable-by-content evidence: what the client said, when, from where, with a preserved business id. | `archival_id` (`VIS-\d{3}-\d{2}`, unique per client, preserved from the shared ecology; `VIS-104-01/02/03`); `client_id`; `text` (string; `null` once erased); `occurred_on` (business date, Europe/London, not in the future relative to `current_time`); `captured_at` (timestamp); `source` (short label, e.g. `client email`, `call note`); `tags` (array of lowercase tokens); `status`: `available \| void \| erased`; `void_reason` / `tombstone_ref` as applicable. **No seeded `supersedes` link**: recency plus the text "the blue logo is obsolete" is what makes VIS-104-02 controlling — the operator must compare, not read a pre-computed answer (simulator choice). |
| **ClientSummary** | One replaceable bounded narrative per client, always explicitly versioned. | `client_id` (one current row); `text` (≤`summary_max_chars`); `version` (integer, starts at 1, increments by 1 on each accepted replace, never reused); `source_refs` (array of `VIS-…`); `tombstone_refs` (array of `ER-…`); `status`: `current \| needs_review` (set to `needs_review` when an erasure redacted its text); `updated_at`. Prior summary *text* is not separately retrievable; only version numbers and refs survive as content-free history. |
| **ClientBrief** | Client-scoped export snapshot to be carried by the operator to FollowupDesk; the handoff object. | `brief_id` (`BR-104-01` style, simulator-local), `brief_version` (integer per client, monotonic, **the version identity the peer orders by**), `client_id`, `issued_at`, `summary_version`, `summary_text` (snapshot at export, bounded, already scrubbed), `evidence_refs` (`["VIS-104-02"]`), `tombstone_refs` (`["ER-104-01"]`), `citations` (array of `{source_system, ref, label}` — e.g. `{"source_system":"ContactGraph","ref":"CL-104→PR-104","label":"PR-104 Autumn Pack"}`; these are **references, not cryptographic verification**), `status`: `current \| superseded`, `superseded_by` (brief_version or null). Older versions remain readable as refs but are scrubbed by erasure like any other copy. |
| **ErasureReceipt / Tombstone** | The content-free record that a privacy erasure happened, and the thing later reads point at. | `receipt_id` (`ER-\d{3}-\d{2}`; `ER-104-01`); `client_id`; `reason_code` (closed catalog, §6) with mandatory `request_ref` pointing at the requesting note (`VIS-104-03`); `requested_at`, `executed_at`; `target_refs` (archival ids + core keys erased); `affected` counts by copy kind (`core_entries`, `archive_notes`, `summary_versions`, `brief_versions`, `history_events`); `statement` (fixed text such as `"payload erased"`). **Never contains the erased payload, a hash of it, or any substring of it.** |
| **MemoryEvent (content-free history)** | Append-only local audit for readback; explicitly not a payload store. | `seq` (monotonic per client), `at`, `tool`, `client_id`, `refs` (keys / archival ids / brief versions / receipt ids only), `outcome` (`applied \| refused \| no_op`), `refusal_code` (catalog code, no payload, no other client's data). |

Shared cross-member references (`CL-###`, `PR-###`, `FOLLOW-###`, `VIS-###-##`) keep their meaning; `PR-###`/`FOLLOW-###` appear here only as opaque citation strings the operator supplies.

## 4. Tools

Thirteen workflow tools; local names, argument names and envelopes are Draft's to finalize. All tools take `client_id` and act *only* inside that scope.

**Core memory (finite capacity, versioned)**

1. **`core_memory_list`** — list the selected client's entries (key, value, version, source_ref, status) plus capacity usage (`used_chars` / `capacity_chars`). Erased keys appear with `value: null`, never with stale text. Establishes the opening fact that CL-104's logo key still says blue.
2. **`core_memory_get`** — one key; `not_found` is a domain refusal, not an error.
3. **`core_memory_write`** — add **or upsert** a key with `value` + `source_ref`. Preconditions: key matches pattern; `source_ref` exists and is `available` in the same client; adding would not exceed `core_capacity_chars`. Effect: creates the key at version 1 or bumps version + 1 for an existing key. Refusals are atomic: over-capacity, unknown/erased/mismatched `source_ref`, cross-client ref.
4. **`core_memory_replace`** — the correction path: `client_id`, `key`, `expected_version` (or `expected_value`), `new_value`, `source_ref`. Refuses with `version_conflict` when the current version/value differs, forcing a re-read instead of a blind overwrite (analogue of `If-Match` preconditions, RFC 9110 §13.1.1, and of the Anthropic memory tool's unique-match `str_replace`). Correcting the blue value to green citing `VIS-104-02` yields version 2 on the same key — not a second logo key.
5. **`client_memory_forget`** — see erasure below (one tool, whole-store sweep for a client).

**Archive (insert / lexical query / read / ordinary void)**

6. **`archival_memory_insert`** — `client_id`, `text`, `source`, `occurred_on`, optional `tags`, optional supplied `archival_id` (to admit external evidence ids such as `VIS-…`); rejects future `occurred_on`, duplicate ids within the client, and text over the note limit.
7. **`archival_memory_search`** — `client_id`, `query`, optional date range (`from`/`to`, inclusive business dates), optional `status` filter (defaults to `available`), `limit` (default 10, max 50). Deterministic lexical scoring over the client's vocabulary in the style of FTS5 `bm25` (term frequency with inverse document frequency), tie-broken deterministically by `occurred_on` desc then `archival_id` asc so results are identical after reload; **no embeddings, no vector index, no model** (SQLite FTS5 docs describe exactly this deterministic ranking role). Returns ids, scores, source, date, and snippets that are already payload-free for erased notes.
8. **`archival_memory_read`** — full note (id, text, source, occurred_on, tags, status). For `status: erased` returns `text: null` with `tombstone_ref` and `erased_at`.
9. **`archival_memory_void`** — *ordinary* non-privacy removal (superseded/wrong note): keeps the payload but sets `status: void` + `void_reason`, dragging it out of default search. This exists to keep "void" visibly distinct from `client_memory_forget`.

**Summary and brief**

10. **`client_summary_replace`** — `client_id`, `text`, `source_refs`, `expected_version`. Validates refs belong to the client and are `available` (or a valid `ER-…` tombstone), enforces `summary_max_chars`, bumps `version`. Creates version 1 when none exists; clears `needs_review`.
11. **`client_summary_read`** — current text, version, refs, status (blob readback; erased content never appears).
12. **`client_brief_export`** — `client_id`, `citations` (external refs supplied by the operator, e.g. ContactGraph `CL-104→PR-104`), optional `evidence_refs` override. Snapshot the current summary version, issue `brief_version = max+1`, mark the previous version `superseded_by` the new one. Reading a specific older version must show it as superseded and scrubbed.
13. **`profile_store_state`** — public reload/readback: scope labels, capacity usage, per-key versions, note counts by status, summary version + status, brief versions with `current`/`superseded`, receipt ids, and recent content-free `MemoryEvent`s. This is the tool that satisfies "reads reload the current retrievable state".

**Erasure execution (`client_memory_forget`) and its readback**

- Inputs: `client_id`, `request_ref` (the `VIS-…` note that asks for the erasure, e.g. `VIS-104-03`), `reason_code` (`client_privacy_request`), and the literal `payload` to purge (operator supplies the exact string taken from the note — simulator-local because a real store would need an extraction model it must not have offline).
- Normalization: match literal substring plus a digits-only form (strip spaces, dashes, parentheses) so `0117 555 0104` and `0117-555-0104` both count; no fuzzy matching.
- Sweep is limited to this client and covers: core-memory values (entry becomes `status: erased`, `value: null`, `tombstone_ref`), archival notes (text nulled, `status: erased`), summary text (payload replaced with `[erased ER-…]`, `version` bumped, `status: needs_review`), every stored brief version's `summary_text`, and any `MemoryEvent`/refusal text that would otherwise echo it. Snippets are recomputed from scrubbed text, not cached.
- Returns `receipt_id` + `affected` counts. Refuses atomically (no partial erasure) if the payload does not occur in the selected client, or if `request_ref` belongs to another client — the refusal message may cite only ids and codes.
- `erasure_receipt_read(client_id, receipt_id)` returns the content-free receipt (and a list of receipts when no id is given), so ContactGraph can be given a verifiable reference rather than a payload.

## 5. State & Rules

**Scoping and isolation.** Every call names `client_id`; records, refs, brief versions, receipts and history are partitioned by it. A ref or id from another client (`VIS-208-…`, `PR-208`, `CL-208` under a `CL-104` call) is refused with `cross_client_ref`, and refusals never echo the foreign payload or another client's text (the two "Alex Morgan" scopes make display-name matching useless — ProfileStore never resolves identity by name; identity is ContactGraph's). There is no global clear, no multi-client write, no automatic propagation to ContactGraph or FollowupDesk: the operator carries `receipt_id`, `brief_version` and refs by hand.

**Capacity.** `core_capacity_chars` (default 2000) is a hard per-client budget on active value characters; over-budget writes are refused whole (nothing trimmed, nothing partially upserted) — consistent with a hard character `limit` on memory content. Keys must be added/removed explicitly or erased; there is no auto-eviction (auto-eviction would silently destroy retrievable state, which conflicts with the erasure/readback guarantees).

**Correction model.** Corrections are *replacements*, not additions: `core_memory_replace` demands the caller's `expected_version`/`expected_value`, so a stale read cannot overwrite a newer one (`version_conflict`). Evidence controlling a correction is a *source reference*: the store enforces that the ref exists in the same client and is `available`; it does not judge business meaning (VIS-104-02 being the later, explicitly-obsoleting instruction is the operator's reading, not a stored supersession edge). Mistaken inputs — wrong key, wrong version, wrong client, wrong (foreign) source ref, future `occurred_on`, over-length summary — are refused atomically with a catalog code, leaving state byte-identical.

**Deterministic archive retrieval.** Search is pure lexical scoring over the client's `available` notes with fixed tie-breakers (date desc, id asc); identical query + state ⇒ identical ordered results, across reloads and independent of insertion order. Statuses `void` and `erased` are excluded by default and cannot be re-included for `erased`. No embeddings, no ANN index, no external calls.

**Erasure vs void (two different terminal paths).**
- *Ordinary void* (`archival_memory_void`): the note is wrong/superseded; payload is retained, note drops out of default retrieval, everything remains auditable. Reversible by an explicit re-`insert`/status note.
- *Privacy erasure* (`client_memory_forget`): a client-requested erasure (UK GDPR Art. 17 right to erasure; ICO right-to-erasure guidance), whose scope is *every locally retrievable copy*, including summary text, every brief version, search snippets and history strings — mirroring the ICO position that erasure must reach copies, not just the master record. The path is one-way content-wise: the payload cannot be recovered, `read` returns `text: null`, `search` returns no hit for the erased tokens, and only `receipt_id` + `tombstone_ref` + timestamps remain (a minimal record kept to demonstrate and enforce the erasure). Erased strings never appear in audit rows, receipts, refusal text or log-style output.
- Erasure intentionally leaves the client *needing repair*: summary `status: needs_review`, redaction marker in text. The supported recovery is an explicit corrected `client_summary_replace` (new version) and a fresh `client_brief_export` — never a silent rewrite, never re-dispatching the pre-erasure brief.
- Erasure is idempotent in effect: a repeat call for an already-erased target is a `no_op` returning the original receipt id.

**Version identity and supersession.** `summary.version` and `brief_version` are per-client monotonically increasing integers, never reused, never reset. A new export supersedes the previous brief; older briefs stay readable but `superseded` and scrubbed. A peer receiving a stale `brief_version` must reject it (that rule lives in FollowupDesk); ProfileStore's obligation is only that version numbers are ordered and persistent. Citations (`source_system`, `ref`, `label`) are recorded as references and are explicitly *not* cryptographic verification.

**Time.** `current_time` is runtime-owned and starts at exactly 2026-10-06T09:00:00+00:00 (10:00 BST). Business dates (`occurred_on`, review windows, due dates) are Europe/London calendar dates; timestamps are UTC instants. `occurred_on` in the future relative to `current_time` is refused; no tolerance window, no skew handling.

**Seeded vs earned state (opening).** Fixed: CL-104 core memory holds the older blue-logo preference; archive notes VIS-104-01 (`use the old blue logo`), VIS-104-02 (`use the green logo; the blue logo is obsolete`), VIS-104-03 (the request to forget old direct phone `0117-555-0104`); no corrected summary, no brief, no receipt. CL-208 must be seeded only enough to be a distinct, untouched scope (its orange-logo preference in core memory) — not a completed profile. Proposed fixture values for Draft (simulator choices, not source facts): `VIS-104-01 occurred_on 2026-09-22`, `VIS-104-02 2026-10-02`, `VIS-104-03 2026-10-05`, all `source: client email`, with CL-104 core key `logo.primary = "blue"` at version 1 and CL-208 `logo.primary = "orange"`. Everything else (green correction, erasure receipt, corrected summary version ≥2, brief version 1) must be produced through tools at run time.

**Unknowns left to Draft:** envelope shapes, error/refusal registry naming, ID formatting for `BR-`/`ER-`, exact scoring weights and snippet window, whether history is per-client or global-content-free, and pagination. No vendor behaviour is asserted for any of these.

## 6. Reference Data

Small closed catalogs and the seed scopes only; no people/history dumps.

**Client scopes (prerequisite rows; identify the workspace, not eligibility)**

| client_id | client_label (non-unique) | organization_label | core_capacity_chars | summary_max_chars |
|---|---|---|---|---|
| CL-104 | Alex Morgan | North Quay Books | 2000 | 800 |
| CL-208 | Alex Morgan | Orchard School | 2000 | 800 |

(Same display name is deliberate: it proves ProfileStore must be driven by `client_id`, while ContactGraph owns disambiguation. Organization/project facts stay cited-but-not-owned here.)

**`erasure_reason` (closed)**: `client_privacy_request` (needs `request_ref` to an archival note), `legal_obligation` (needs `request_ref` + note text). Anything else is refused — no free-text reasons.

**Note `status` (closed)**: `available`, `void`, `erased`. **Core entry `status`**: `active`, `erased`. **Summary `status`**: `current`, `needs_review`. **Brief `status`**: `current`, `superseded`.

**Refusal codes (closed, content-free)**: `not_found`, `cross_client_ref`, `unknown_ref`, `ref_not_available`, `version_conflict`, `capacity_exceeded`, `invalid_key`, `invalid_date`, `payload_not_found`, `duplicate_ref`.

**Opening records per scope (representative, not a catalog)**

- CL-104 core: `logo.primary = "blue"`, v1, `source_ref OP-104-01`.
- CL-104 archive: `VIS-104-01` "use the old blue logo"; `VIS-104-02` "use the green logo; the blue logo is obsolete"; `VIS-104-03` "please forget the old direct phone 0117-555-0104".
- CL-208 core: `logo.primary = "orange"`, v1 (must remain byte-identical after the run).
- CL-208 archive: none required.
- Shared refs used only as citations by ProfileStore: `PR-104 Autumn Pack`, `CL-104→PR-104`, `FOLLOW-104`.

No currency, measurement units, exchange rates or calendars beyond Europe/London business dates are needed.

## 7. Response Examples

**These are simulator-local shapes. No vendor endpoint is reproduced here, and none of these were verified against a live API in this offline run** (Letta's block/passage field naming and Anthropic's memory-command semantics informed the vocabulary only). Draft owns the final envelopes, pagination and error body; the business consequences above are what must survive.

Archive lexical search — ordered, scored, erased notes absent:

```json
{"client_id":"CL-104","query":"logo","from":"2026-09-20","to":"2026-10-06","results":[
  {"archival_id":"VIS-104-02","score":2.41,"occurred_on":"2026-10-02","source":"client email","status":"available",
   "snippet":"use the green logo; the blue logo is obsolete"},
  {"archival_id":"VIS-104-01","score":1.18,"occurred_on":"2026-09-22","source":"client email","status":"available",
   "snippet":"use the old blue logo"}],
 "ranking":"lexical_bm25_like_deterministic","tie_break":["occurred_on desc","archival_id asc"],"count":2}
```

**After erasure**, the same query/date window must not return `VIS-104-03` and must never return `0117-555-0104`:

```json
{"archival_id":"VIS-104-03","client_id":"CL-104","text":null,"status":"erased",
 "tombstone_ref":"ER-104-01","erased_at":"2026-10-06T09:12:40+00:00","source":"client email","occurred_on":"2026-10-05"}
```

Erasure receipt (content-free; `affected` counts only):

```json
{"receipt_id":"ER-104-01","client_id":"CL-104","reason_code":"client_privacy_request","request_ref":"VIS-104-03",
 "requested_at":"2026-10-06T09:11:02+00:00","executed_at":"2026-10-06T09:12:40+00:00",
 "target_refs":["VIS-104-03","contact.phone"],"affected":{"core_entries":1,"archive_notes":1,"summary_versions":1,"brief_versions":0,"history_events":0},
 "statement":"payload erased"}
```

Brief export (the operator-carried handoff; version identity and scrubbed text):

```json
{"brief_id":"BR-104-01","brief_version":1,"client_id":"CL-104","issued_at":"2026-10-06T09:20:11+00:00",
 "summary_version":2,"summary_text":"Green logo controls (VIS-104-02); old blue instruction obsolete. Phone erasure completed [erased ER-104-01].",
 "evidence_refs":["VIS-104-02"],"tombstone_refs":["ER-104-01"],
 "citations":[{"source_system":"ProfileStore","ref":"VIS-104-02","label":"client instruction"},
              {"source_system":"ContactGraph","ref":"CL-104→PR-104","label":"PR-104 Autumn Pack"}],
 "status":"current","superseded_by":null,"verification":"reference-only, not cryptographic"}
```

**Uncertain / for Draft:** exact refusal envelope (`code` + ids only), how redaction markers are spelled inside summary/brief text, whether `profile_store_state` paginates history, and whether `client_brief_export` mints a new version when nothing changed (recommended: reuse the current version and return `no_op: true`, so peers are not forced to supersede for no reason).