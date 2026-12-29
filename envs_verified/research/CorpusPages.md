1. **Direction**
CorpusPages: the sole, offline, versioned edition archive for the Harborline Tenant Relocation Handbook — one archivist materializes two editions as canonical line text, rebuilds a real term index, serves bounded page/search reads with continuation offsets, and issues exact-slice receipts with a runtime SHA-256 digest that downstream citation work must re-verify. It fills the "single authoritative source of bulk document text + exact slice evidence" gap for DocCorpusMiner.

2. **Overview**
The operator is a records archivist in an offline municipal records office. Two connected workflows run in this member: (a) *index maintenance* — confirm the live revision of an edition, rebuild the term index from canonical source lines, and read back the revision/digest to prove nothing changed; (b) *evidence retrieval* — run bounded searches and bounded page reads that never return more than a page, then obtain one complete exact-slice receipt (text + digest + effective window + read timestamp) for a requested line range, and independently re-verify a slice read-only.

No vendor product publishes this municipal archive, so there is no source API to copy. The business contract is grounded in four public specifications and products whose semantics I rely on: the **eCFR Versioner API** (ecfr.gov developer documentation, `versioner/v1/versions/{title}`, `versioner/v1/full/{date}/title-{title}`) for editioned regulation text addressed by an effective date and tracked by amendment versions; **Internet Archive Advanced Search** (`advancedsearch.php` returning `response.numFound`, `response.start`, `response.docs` under `rows`/`page`) and **Meilisearch's** `hits`/`offset`/`limit`/`estimatedTotalHits` envelope for bounded result paging; **RFC 9110 §14/§15.3.7/§15.5.17** for range reads (`Range`, `206 Partial Content`, `Content-Range: <unit> first-last/complete-length`, `416 Range Not Satisfiable` with `Content-Range: <unit> */complete-length`); and **FIPS 180-4** SHA-256 (256-bit digest, rendered lowercase base16 per RFC 4648 §8) for the slice digest. All request/response envelopes below are **simulator-local adaptations**, not vendor endpoints.

Scope exclusions: no publishing of new editions, no OCR/ingest of external files, no permissions model beyond the single signed-in archivist, no cross-corpus search, no text-to-CorpusSearch or CorpusQuotes storage (they receive payloads, not copies).

3. **Entities**

**Corpus/document** — `corpus_id` string `TRH`; `document_id` string `TRH-HANDBOOK`; title "Harborline Tenant Relocation Handbook"; `page_size` int 120; language `en`. One document per corpus in this environment; the document is the scope for edition lookup.

**Edition** — one immutable content revision of the document: `edition_id` string, `revision_id` string, `edition_status` enum (`current`, `superseded`, `draft`), `effective_from` ISO date, `effective_to` ISO date or null, `line_count` int, `page_count` int, `page_size` int 120. Opening rows are fixed:
- `TRH-2026.1` / `r7`, `current`, effective_from 2026-02-01, effective_to null, 1380 lines, 12 pages.
- `TRH-2024.2` / `r4`, `superseded`, effective_from 2024-07-01, effective_to 2026-01-31, 1260 lines, 11 pages.

`line_count`, `page_count` and `page_size` are independent stored facts; page count must equal `ceil(line_count / page_size)` (1380/120 = 11.5 → 12; 1260/120 = 10.5 → 11). Effective windows are stored, not derived; `effective_to` for the current edition is null, which means open-ended, not "no window". Which edition is `current` is stored, not inferred from dates alone — a superseded edition can share dates with nothing else here, but consumers must still check both the status and the window (the brief's stale-edition failure is detected from `effective_to`).

**Line (canonical text)** — the single stored copy of document text: key (`edition_id`, `revision_id`, `line_no` int 1..`line_count`), value `text` string with **no trailing line feed** and no embedded line feeds. Lines are immutable within a revision. Every page read, slice read, digest and index posting derives from these rows; no second text array, page blob, or excerpt cache may exist.

**Passage (section annotation)** — the archive's own section boundaries, which define what a search hit covers: `passage_id` string, `edition_id`, `revision_id`, `document_id`, `topic_code` (closed set `RELOC-EMERG`, `RELOC-TEMP`, `RELOC-APPEAL`), `line_start` and `line_end` ints (1-based inclusive), `page_start` and `page_end` ints. Opening rows, text fixed verbatim by the shared facts:
- `TRH-2026.1`/`r7`, `RELOC-EMERG`, lines 1195-1201, pages 10-11, seven lines: 1195 `(c) Emergency Closure Relocation Payment.` / 1196 `A household displaced by a documented emergency closure of its` / 1197 `primary residence is eligible for a relocation payment under` / 1198 `category RELOC-EMERG when the Housing Stability Office confirms` / 1199 `the closure and the household's income is at or below 80 percent` / 1200 `of area median income. The payment must be issued within` / 1201 `ten business days after the relocation agreement is signed.`
- `TRH-2024.2`/`r4`, `RELOC-TEMP`, lines 1189-1195, page 10, seven lines: 1189 `(c) Temporary Emergency Closure Relocation Payment.` / 1190 `A household displaced by an emergency closure may receive a` / 1191 `temporary relocation payment under category RELOC-TEMP if the` / 1192 `Housing Stability Office confirms the closure. The payment` / 1193 `is discretionary and is limited to three months of interim` / 1194 `lodging. An appeal must be filed under RELOC-APPEAL within` / 1195 `five business days.`
Passages are why a hit's `line_end` (1201) can exceed the last line containing a query term (1199): hits expand to the enclosing section. This is a **simulation choice**, stated so Draft does not try to compute term-covering spans.

**Index build** — `build_id` (fresh per build), `edition_id`, `revision_id`, `built_at` UTC timestamp, `line_count`, `term_count`, `content_digest` (digest of the whole edition, computed by the same canonical function). The index stores term → line-number postings only; it never stores line text.

**Slice receipt** (emitted, not stored) — `corpus_id`, `edition_id`, `revision_id`, `document_id`, `line_start`, `line_end`, `page_start`, `page_end`, `effective_from`, `effective_to`, `text`, `digest`, `read_at`, `receipt_ref`.

**Page/line read result** (emitted, not stored) — `edition_id`, `revision_id`, `document_id`, `page_number`, `line_start`, `line_end`, `lines` (bounded array of line numbers + text), `next_offset`, `truncated`.

**Search match descriptor** — `corpus_id`, `edition_id`, `revision_id`, `document_id`, `line_start`, `line_end`, `page_number` (= page of `line_start`), plus the enclosing passage's `page_start`/`page_end` and `topic_code` so a cross-page hit (10→11) is not misreported as a single page; and page-level `next_offset`, `truncated`, `match_count` for the returned page.

4. **Tools**
Capability set (mapping of public values is the operator's job; local names/signatures/envelopes are Draft's):
- **Edition status/revision readback** — given `corpus_id`/`document_id` (or `edition_id`), return edition rows with status, effective window, line/page counts, page size, latest `build_id` and `content_digest`, and the current clock. This is the discovery step that yields `r7` and the superseded `r4` without hardcoding.
- **Rebuild index** — given `edition_id`, rebuild postings from canonical lines, emit a new `build_id` with `revision_id`, `line_count`, `term_count`, `content_digest` and `built_at`. Must be deterministic: rebuilding twice must yield the same `revision_id`, `line_count` and `content_digest` (only `build_id`/`built_at` differ). Refuses with a content-mismatch error if source lines no longer hash to the stored revision digest, rather than silently swapping content under the same revision id.
- **Bounded page read** — given `edition_id` and `page_number`, return that page's lines (≤120; page 12 of the current edition legitimately returns a short 60-line page). If a caller asks for a longer span than one page, return at most `page_size` lines with `truncated=true` and `next_offset` = 1-based line number of the next unread line. Compute the page window from stored `page_size`, not from a hardcoded page table.
- **Bounded search** — given `query_text`, an edition scope (`TRH-2026.1` or all editions) and an `offset`, return at most **2** match descriptors per page plus `next_offset` and `truncated`. Zero hits returns an empty list, `match_count: 0`, `truncated: false`, no error — the required silent-empty case. Offsets are positional into the ordered match list (`next_offset` = number of descriptors already delivered, 0 when nothing was delivered), matching the `start`/`offset` paging convention of Internet Archive Advanced Search and Meilisearch.
- **Exact-slice read (receipt issuance)** — given `edition_id`, `document_id`, `line_start`, `line_end` (optionally `expected_revision_id`), return the complete receipt of §3: exact text as the source lines joined by a single LF with no trailing LF, runtime-computed lowercase 64-hex SHA-256 `digest`, `page_start`/`page_end`, `effective_from`/`effective_to`, `read_at` from the member clock in UTC ISO 8601 with `Z`, and a fresh unique `receipt_ref`. A request spanning more than 120 lines is a **partial success**: return the first 120 lines with `truncated=true`, `next_offset`, and no receipt (a receipt must cover the full requested bounds). Refuse (do not clamp) bounds outside `1..line_count` or with `line_start > line_end`.
- **Read-only slice verification** — given the same bounds plus a supplied `digest` and `revision_id`, recompute from the current source and report `digest_matches`, `revision_matches`, the archive's current `revision_id` and `edition_status`, and the recomputed digest. Performs no writes, consumes no receipt, advances no state; it must be answerable before/after/independently of any receipt or downstream packet status.

Reads must never default to full documents: no tool may return 1380 lines, the whole index, or an unbounded match list.

5. **State & Rules**
- **Digest (authoritative).** `digest = lowercase_hex(SHA-256(bytes(join(lines[line_start..line_end], "\n"))))` over UTF-8 with exactly one LF between consecutive source lines and **no trailing LF**. Any trailing newline, CRLF, or per-line encoding difference changes the digest. This follows FIPS 180-4 SHA-256 and RFC 4648 §8 lowercase base16; note that RFC 9530 `Content-Digest` renders SHA-256 in base64 — that is *not* this field, and the brief's fixed lowercase-hex form wins. Digests are always computed at call time from current lines; the environment must not carry a literal expected digest for the fixture slice.
- **Units and bounds.** Lines and pages are 1-based inclusive everywhere. Page `p` covers lines `(p-1)*page_size+1 .. min(p*page_size, line_count)`: current page 10 = 1081-1200, page 11 = 1201-1320, page 12 = 1321-1380; superseded page 10 = 1081-1200, page 11 = 1201-1260. `page_start = floor((line_start-1)/120)+1`, `page_end = floor((line_end-1)/120)+1`; the fixture slice therefore yields 10 and 11 from the data, not from a constant. This mirrors RFC 9110 `Content-Range: lines 1195-1201/1380` semantics and the `416`+`*/1380` form for out-of-range requests. **Do not import Web Annotation `TextPositionSelector` start/end, which are 0-based and end-exclusive** — that convention must not leak into this contract (WA selectors are the reference model for position selectors only).
- **Search semantics (simulation choice, consequential).** A query is analyzed into case-insensitive whole-token terms; a passage is a hit when **every** term occurs somewhere within the passage's line range (conjunctive, Meilisearch-style default), with no phrase-adjacency and no stemming across word forms. This is what makes the superseded lookalike (which never contains the contiguous phrase "emergency closure relocation payment") a legitimate hit at 1189-1195, and it is what bounds the hit set. Hits are ordered by (`edition_id`, `line_start`); all-edition scope returns both passages (2 descriptors, one page), current-only scope returns 1. Because the current passage's terms all occur in 1195-1199 while the descriptor reports 1195-1201, the descriptor bounds come from the passage record. Filler lines must contain none of the fixture term sets and none of the probe text.
- **Probe.** `interim lodging exception` occurs in neither edition: search must return zero descriptors with `truncated=false` and no error. Only "exception" alone would match; the conjunctive rule keeps the probe empty even though `interim lodging` appears in the superseded passage (lines 1193-1194).
- **Truncation/continuation.** Every read path has a fixed cap and an explicit `truncated` flag. `truncated=true` always carries a `next_offset`; `truncated=false` means the caller has seen the whole result and must not be asked to fetch more. A caller that stops at `truncated=true` has seen a partial result — it must not be reported, in this member's terms, as a complete result.
- **Revision identity and staleness.** `revision_id` is part of every receipt, descriptor and verification answer. A receipt naming `TRH-2024.2/r4` is well-formed and readable (superseded editions stay readable for research), but its `effective_to` 2026-01-31 makes it non-current for an evaluation date of 2026-07-20 — the archive reports the facts and the consumer rejects; the archive does not hide superseded editions. If a rebuild or a revision change ever moves the current revision to a new `revision_id`, an older receipt is stale even when the text is byte-identical, and read-only verification must show the `revision_matches=false` on the older revision id.
- **Correction/error paths (all locatable without mutating state).** Unknown `edition_id`/`document_id`; `line_start < 1`, `line_end > line_count` or `line_start > line_end` (refusal, not clamping — the RFC 9110 `416` analogue); slice > 120 lines (partial with `next_offset`, no receipt); oversize search page (partial with `next_offset`); rebuild content mismatch (refusal). A failed or refused operation changes no edition, line, passage or index state, and the read-only verification tool must still answer afterwards. Unsent/absent downstream artifacts (no packet, no discovery note) are simply not this member's state.
- **Clock.** `read_at` and `built_at` come from the member clock, default `2026-07-20T14:00:00Z`. The brief's `2026-07-20T14:12:00Z` receipt example is illustrative of a later read, not an opening event; a default-clock read yields `14:00:00Z`. Receipt refs are minted per read, never pre-seeded and never reusable.
- **Single-copy rule.** Canonical lines exist once per (`edition_id`, `revision_id`, `line_no`); pages, slices, digests, search results and verification all read those rows. The index holds postings, not text.

6. **Reference Data**
Required at opening; bulk text is generated deterministically in-environment (not in tool descriptions) with realistic Handbook section headings and numbered subsections, and short of the two fixture passages it must be inert for the queries above.

| Lookup | Entries needed | Used by |
|---|---|---|
| Edition table | `TRH-2026.1`/`r7` current, 2026-02-01 → null, 1380 lines, 12 pages; `TRH-2024.2`/`r4` superseded, 2024-07-01 → 2026-01-31, 1260 lines, 11 pages | status readback, all reads, rebuild |
| Page map (current) | p1 1-120, p10 1081-1200, p11 1201-1320, p12 1321-1380 | page reads, `page_start`/`page_end` derivation |
| Page map (superseded) | p10 1081-1200, p11 1201-1260 | superseded page reads and the decoy receipt |
| Passage table | `RELOC-EMERG` 1195-1201 (p10-11, r7); `RELOC-TEMP` 1189-1195 (p10, r4) | search hit bounds, manifest, operator discovery of the slice |
| `topic_code` closed set | `RELOC-EMERG`, `RELOC-TEMP`, `RELOC-APPEAL` | passage rows and downstream payloads |
| `edition_status` closed set | `current`, `superseded`, `draft` | edition rows; `draft` has no opening row |

`coverage_status`, `verification_status` and `packet_status` belong to peer members and must not appear as CorpusPages state. There is no topic-to-line mapping beyond the passage table, and no classification may be invented to make a downstream payload match.

7. **Response Examples**
Simulator-local envelopes (no vendor published these endpoints); digests shown as placeholders because they are computed per call. Refer to the brief for the peer handoff payloads rather than re-specifying them here.

Bounded search, all editions (`query_text` = "emergency closure relocation payment", `offset` 0):
```json
{"query_text":"emergency closure relocation payment","edition_scope":"all","match_count":2,
 "matches":[{"corpus_id":"TRH","edition_id":"TRH-2026.1","revision_id":"r7","document_id":"TRH-HANDBOOK",
             "line_start":1195,"line_end":1201,"page_number":10,"page_start":10,"page_end":11,"topic_code":"RELOC-EMERG"},
            {"corpus_id":"TRH","edition_id":"TRH-2024.2","revision_id":"r4","document_id":"TRH-HANDBOOK",
             "line_start":1189,"line_end":1195,"page_number":10,"page_start":10,"page_end":10,"topic_code":"RELOC-TEMP"}],
 "next_offset":null,"truncated":false}
```
Silent empty result (`interim lodging exception`):
```json
{"query_text":"interim lodging exception","edition_scope":"all","match_count":0,"matches":[],"next_offset":null,"truncated":false}
```
Bounded page read, short page:
```json
{"edition_id":"TRH-2026.1","revision_id":"r7","document_id":"TRH-HANDBOOK","page_number":12,
 "line_start":1321,"line_end":1380,"line_count":60,"lines":[{"line_number":1321,"text":"..."}],
 "next_offset":null,"truncated":false}
```
Exact slice receipt (bounds 1195-1201; `text` is the seven lines joined by single LFs, no trailing LF; `digest` computed now; `read_at` from the clock):
```json
{"receipt_ref":"RCPT-<fresh>","corpus_id":"TRH","edition_id":"TRH-2026.1","revision_id":"r7",
 "document_id":"TRH-HANDBOOK","line_start":1195,"line_end":1201,"page_start":10,"page_end":11,
 "effective_from":"2026-02-01","effective_to":null,
 "text":"(c) Emergency Closure Relocation Payment.\nA household displaced by a documented emergency closure of its\n...\nten business days after the relocation agreement is signed.",
 "digest":"<runtime sha-256, lowercase 64-hex>","read_at":"2026-07-20T14:00:00Z","truncated":false}
```
Oversize slice (e.g. 1081-1380) → partial success: first 120 lines, `"truncated": true`, `"next_offset": 1201`, `"receipt_ref": null`, `"digest": null`.
Read-only verification rejecting a superseded receipt:
```json
{"edition_id":"TRH-2024.2","revision_id":"r4","line_start":1189,"line_end":1195,
 "supplied_digest":"<64-hex>","recomputed_digest":"<same 64-hex>","digest_matches":true,
 "revision_matches":true,"archive_current_revision":"r7","edition_status":"superseded",
 "within_effective_window_for_date":"2026-07-20: false"}
```
Rebuild readback (two runs) — same `revision_id`, `line_count`, `content_digest`; different `build_id`/`built_at`. Refusals use one error envelope carrying a machine code (`unknown_edition`, `unknown_document`, `invalid_bounds`, `range_not_satisfiable`, `content_mismatch`) plus the echo of resolved bounds and current `revision_id`.

Unresolved for Draft: whether a content-changing publish path exists at all (recommended: no — rebuild only re-derives; a changed source hash is `content_mismatch`), and the concrete filler-text generator, which must stay deterministic, resettable, and free of the fixture term sets.