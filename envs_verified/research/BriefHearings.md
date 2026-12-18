## 1. Direction

**BriefHearings** — the hearing clerk's append-only, dated hearing-and-filing stream for Penrose Arbitration Services grievance **ARB-2026-014**: it gives the case manager the only record of *what was filed, by whom, and when* (the three 2026-07-17 filings plus H-1's ruling and H-2's calendared date), and deliberately says nothing about whether a witness entry is effective.

## 2. Overview

**Operator and workflows.** The signed-in operator is the hearing clerk of the Penrose tribunal at 400 Byrd Street, Richmond, Virginia. Two connected workflows: (a) **maintain the dated stream** — lodge a filing receipt when counsel files an amended statement, a withdrawal or a new exhibit, and repair a mis-keyed entry by appending a correction rather than editing history; (b) **serve the record** — answer a civil-date window query over the docket with stable filing references, filers, timestamps and linked subject keys, expose hearing **H-1** (held 2026-07-08) and **H-2** (calendared 2026-07-22 09:30 EDT) with their rulings, and confirm H-2's calendar before the case manager releases the H-2 packet.

**Source basis and limitation.** No public API specification exists for this surface. The arbitration docket is a practice artefact of arbitral administration — hearing notices, adjournments, rulings and party filings entered as dated docket entries (American Arbitration Association, *Commercial Arbitration Rules and Mediation Procedures*, rules on notice of hearings and adjournments; JAMS *Employment Arbitration Rules & Procedures*; the operator-facing docket in FINRA Dispute Resolution's DR Portal). Those portals are documented as *user* products, not as APIs; their internal request/response shapes are not public, so **every wire detail below is a simulator adaptation grounded in docketing practice, not a vendor contract**. Time handling follows the IANA Time Zone Database entry `America/New_York` (EDT, UTC−4 in July 2026) and RFC 3339/ISO 8601 UTC instants; cursor pagination follows the common opaque-cursor convention (as described in RFC 8288 for link relations), labelled as convention, not as any provider's envelope.

**Scope and exclusions.** One case, two hearings, one append-only event stream, docket windows, filing receipts, append-only corrections, and hearing disposition. Excluded deliberately: statement text and effectiveness (BriefWitnesses), exhibit topic tags and supported-fact claims (BriefTags), brief text and capacity (BriefDigest), findings and verdicts (BriefReview). Nothing is fetched live; all filers, counsel and arbitrators are fictional fixtures.

**Observability and handoff.** BriefHearings observes: the case key, the closed shared key sets (W-01…W-05, E-01…E-12, H-1/H-2), document titles, filer names and party roles, and filing/hearing instants. It does **not** observe statement wording, effectiveness decisions, topic codes, fact-status words or brief capacity. Its outputs feed BriefDigest (filing references, filers, timestamps that the brief must cite for W-03's amendment, W-04's withdrawal and E-12's filing), BriefReview (hearing dates and ruling dates for the timeline check, and whether H-2 is still calendared), and — through the `filing_reference` value — BriefWitnesses `filing_reference` fields and BriefTags' `filing_reference`/`filed_date` on exhibits. **Cross-member convention to preserve:** the docket event reference is the value peers store as `filing_reference`; it must be stable, unique per case, never reused, and echoed identically in every read.

## 3. Entities

All records are scoped to `case_key` = `ARB-2026-014` (only case the stream serves). Status vocabularies and the ID format are simulator choices; the shared key sets are fixed inputs.

**HearingRecord** — the tribunal's record of one hearing; owned here, one per shared hearing key.
- `hearing_key`: `H-1` | `H-2` (closed set implied by the shared brief).
- `hearing_type`: `PRELIMINARY` | `EVIDENTIARY`.
- `status`: `SCHEDULED` | `HELD` | `CONTINUED` (local closed set).
- `scheduled_start_utc`: RFC 3339 instant with `Z`, stored UTC — H-2 = `2026-07-22T13:30:00Z`; `scheduled_start_local`: rendered civil string with offset label — `2026-07-22 09:30 EDT`.
- `held_on`: civil date (America/New_York) or null — H-1 = `2026-07-08`.
- `location`, `presiding_arbitrator` (strings, fictional fixture).
- `disposition_filing_reference`: the docket event that records the ruling/continuance, or null.
- `original_start_utc` + `current_start_utc`: differ only after a continuance; both retained so history stays distinct from current truth.
- H-2 remains `SCHEDULED` at opening — BriefReview's READY condition depends on it.

**DocketEvent** — one immutable, append-only docket entry; the unit the case manager cites.
- `filing_reference`: stable string reference, unique within the case, never reused (proposed local format `DKT-0001`…, sequential per case; the *name* is the consequential part, because BriefWitnesses and BriefTags store it as `filing_reference`).
- `event_type`: closed local set — `CASE_DOCKETED`, `HEARING_SCHEDULED`, `HEARING_RULING`, `HEARING_CONTINUED`, `WITNESS_AMENDMENT`, `WITNESS_WITHDRAWAL`, `WITNESS_REINSTATEMENT`, `EXHIBIT_FILED`, `NOTICE`, `DOCKET_CORRECTION`. The type names the *document lodged*, never a decision about it.
- `event_date`: civil date `YYYY-MM-DD` in America/New_York — the date the filing/hearing action occurred; **this is the window filter key**.
- `recorded_at`: RFC 3339 UTC instant the clerk keyed the entry; must be ≤ the member's current time.
- `late_lodged`: boolean, derived as *recorded_at's America/New_York date is later than `event_date`*.
- `filing_party`: closed set `LOCAL_218` | `AUTHORITY` | `JOINT` | `TRIBUNAL`.
- `filers`: non-empty array of strings, name + capacity ("D. Whitfield, counsel for Tidewater Transit Authority") — joints carry both.
- `document_title`: required string (e.g., "Notice of withdrawal of statement of Bev Osei (W-04)").
- `summary_note`: optional clerk note, bounded length, descriptive only.
- `subject_refs`: array of `{ref_type: WITNESS|EXHIBIT|HEARING, key}` validated against the shared sets; at least one for `WITNESS_*` (witness key), `EXHIBIT_FILED` (exhibit key) and `HEARING_*` (hearing key).
- `record_status`: `ACTIVE` | `SUPERSEDED`; `supersedes_filing_reference` (nullable), `superseded_by` (nullable), `correction_reason` (nullable, required on corrections).
- **Must not exist on this record:** statement text, `effective`/effectiveness, fact-status words, topic codes, supported-fact claims, brief capacity. Evidence topic codes for E-12 (SAFETY, RECORDING) come from BriefTags; effectiveness of W-03/W-04 comes from BriefWitnesses.

**DocketWindowResult** — the read envelope's *content* requirements (shape left to Draft): echoed `case_key`, echoed `from_date`/`to_date`, ordered `events[]`, page metadata (`returned`, `next_cursor`, `snapshot_id`, `stream_head_filing_reference`, `event_count`), and `coverage` (`earliest_event_date`, `latest_event_date`, `latest_recorded_at`, `late_lodged_filing_references[]`, `stream_changed`). Coverage exists so a reader never assumes an earlier, narrower scan was complete.

**FilingReceipt** — the write acknowledgement for one appended event: the new `filing_reference`, `recorded_at`, `event_date`, `late_lodged`, the resulting `event_count`, and — on duplicate refusal — `duplicate_of` pointing at the pre-existing reference.

## 4. Tools

Seven capabilities; local names/signatures are Draft's. Every response (read or write) echoes `case_key`, `as_of` (current instant), and the stream head (`event_count`, latest `filing_reference`) so a cold session can prove readback without prior dialogue.

1. **List hearings** (`case_key`) — discovery start: hearing keys, types, statuses, scheduled/held instants (UTC + local), location, presiding arbitrator, disposition reference. Establishes H-1 held 2026-07-08 and H-2 calendared 2026-07-22 09:30 EDT.
2. **Open one hearing** (`case_key`, `hearing_key`) — full record plus its linked docket events: scheduling notice, disposition event with ruling text, and the continuance chain when `original_start_utc` ≠ `current_start_utc`. Refuses an unknown hearing key. Recovery path when the list shows H-2 `CONTINUED`.
3. **Read the docket by civil-date window** (`case_key`, required `from_date`, `to_date` inclusive in America/New_York, optional `page_size`, `cursor`) — compact events ordered by (`event_date`, `recorded_at`, `filing_reference`) ascending, plus page metadata and `coverage`. Refuses `from_date` > `to_date`, malformed dates, and a range wider than a stated maximum (e.g., 366 days). Returns the three 2026-07-17 events with reference, filer, party, recorded time and subject keys — *not* the full detail.
4. **Open one docket event by reference** (`case_key`, `filing_reference`) — the pinned read: full note, correction chain, computed local time, receipt metadata. Stable across sessions and pages; a reference pinned at page 1 resolves identically after paging. Refuses an unknown reference.
5. **Lodge a filing** (`case_key`, `event_type`, `event_date`, `filing_party`, `filers[]`, `document_title`, `subject_refs[]`, optional `summary_note`) — appends exactly one event, stamped `recorded_at` = current instant, and returns the receipt. Refusals, all atomic (nothing appended): unknown case; value outside a closed set; unknown witness/exhibit/hearing key; `event_date` later than the current America/New_York business date; empty `filers`/`document_title`; and **duplicate lodgement** (same `event_type`, `filing_party`, `event_date` and identical `subject_refs`) returning `duplicate_of` with the existing reference instead of a second event. No parameter accepts effectiveness, fact status or topic codes.
6. **Record a docket correction** (`case_key`, `target_filing_reference`, `reason` required, `corrected_fields` — subset of `event_date`, `recorded_at`, `filing_party`, `filers`, `document_title`, `summary_note`, `subject_refs`) — appends one `DOCKET_CORRECTION` event that supersedes the target; the target flips to `SUPERSEDED` with `superseded_by` set, its original values unchanged and readable. Refuses an unknown target, a target already superseded (correct the head of the chain instead), an empty `corrected_fields`, and attempts to correct `filing_reference`, `case_key` or `record_status`.
7. **Record hearing disposition** (`case_key`, `hearing_key`, `outcome` ∈ `HELD` | `CONTINUED`, `ruling_text` required for `HELD`, `continued_to_local` required for `CONTINUED`, optional note) — appends `HEARING_RULING` or `HEARING_CONTINUED`, links `disposition_filing_reference`, and moves the hearing to `HELD` (terminal) or `CONTINUED` with `current_start_utc` updated and `original_start_utc` preserved. Refuses `HELD` before `scheduled_start_utc` (no early processing of a calendared hearing — at the opening instant H-2 cannot be marked held), refuses any outcome on a hearing already `HELD`, and refuses `continued_to_local` that is not strictly after the current start and after the current instant.

## 5. State & Rules

**Append-only stream.** Events are never edited, deleted or renumbered; the only repair is a superseding `DOCKET_CORRECTION`. `filing_reference` values are never reused, including by corrections. Corrections form a chain; only an `ACTIVE` event may be corrected. Window reads return superseded events with `record_status`/`superseded_by` so history is visible but unmistakably not current truth; downstream citation must use the ACTIVE head.

**Time model.** Instants are stored UTC (RFC 3339 `Z`) and rendered in `America/New_York` per the IANA tzdb (`EDT`, UTC−4 at opening; civil dates for windowing and business-hours display). Civil `event_date` uses the local date at the filing's location; stored UTC instants are not date-shifted into the window filter. No clock skew and no future-event tolerance: `recorded_at` may not exceed the current instant, and `event_date` may not exceed the current local business date — a back-dated filing is expressed as an earlier `event_date` with a later `recorded_at`, which is exactly the `late_lodged` condition.

**Window and paging.** The case filing window is **2026-07-13 through 2026-07-20** (shared fact); a read for that window must surface all three 2026-07-17 events. Cursors are bound to a snapshot taken at page 1: if the stream head moved since the snapshot, the envelope sets `stream_changed` and the reader must re-read the window rather than stitch pages — this is the supported recovery when a filing is lodged late inside an already-scanned range. Widening a window and re-reading a pinned reference are always safe and idempotent.

**No effectiveness authority.** A `WITNESS_WITHDRAWAL` records that a withdrawal notice was lodged; it does not make the statement ineffective, and a `WITNESS_REINSTATEMENT` does not restore it. The docket exposes no `effective`-style field, so a caller cannot obtain an effectiveness decision here, and a docket entry is never retracted because a peer's decision changed — BriefWitnesses' `filing_reference` link is the join, and its effective-entry resolution is the authority. Likewise `EXHIBIT_FILED` records E-12's lodgement and its document title; SAFETY/RECORDING tags, exhibit date 2026-05-28 14:05 and the CORROBORATED classification belong to BriefTags and the brief.

**Hearing lifecycle.** `SCHEDULED → HELD` (terminal) or `SCHEDULED → CONTINUED → SCHEDULED` on a new date. A ruling is recorded only at or after the scheduled start and only as a docket event with `ruling_text`; H-2's calendared status is required before any READY_FOR_HEARING verdict can be sealed downstream, so a `HEARING_CONTINUED` event is a legitimate reason for downstream NOT_READY, not a brief-text defect.

**Correction coverage.** Includes mistaken filer, mistaken filing time (including a `recorded_at` keyed on the wrong day), mistaken subject key (wrong witness/exhibit key on an event), duplicate lodgement avoided idempotently, and a lodging keyed before the document was actually served (recorded as `DOCKET_CORRECTION` with reason "lodged in error; not served"). Correction never invents a retroactive deletion: the original stays readable, the ACTIVE head carries corrected values, and unaffected events and the previously read capacity/status of peers are untouched.

**Readback.** Any later session, with or without prior dialogue, can re-enumerate the same stream by window or resolve the same `filing_reference`, obtaining identical `recorded_at`, filers, subject keys, `record_status` and hearing dates. Cold-read verification: list hearings → H-2 still `SCHEDULED` at 2026-07-22T13:30:00Z; read the filing window → three 2026-07-17 events; open each reference → filer, party, time, subject key; reopen after a refused duplicate or a correction → `event_count` unchanged by the refusal and the earlier references unchanged.

**Brief-level tension to note (not blocking this member).** The shared alternate path stamps the further W-03 amendment "2026-07-20 at 09:40 EDT", which precedes the 10:00 EDT opening instant; if that amendment is also docketed here, it can only be lodged at or after the opening instant (as a back-dated `event_date` with a later `recorded_at`) unless the opening stream already carries it. BriefHearings supports either, but the primary path's expected opening stream must not already contain that filing.

## 6. Reference Data

**Shared key sets (fixed inputs, read-only here):** witnesses `W-01`…`W-05` (Marlowe W-01, dispatcher W-02, Silvestri W-03, Osei W-04, one further file W-05); exhibits `E-01`…`E-12`; hearings `H-1`, `H-2`; case `ARB-2026-014`. The docket validates `subject_refs` against these sets but does not own them.

**Local closed catalogs (simulator choice; representative entries):**

| catalog | entries |
|---|---|
| `event_type` | CASE_DOCKETED, HEARING_SCHEDULED, HEARING_RULING, HEARING_CONTINUED, WITNESS_AMENDMENT, WITNESS_WITHDRAWAL, WITNESS_REINSTATEMENT, EXHIBIT_FILED, NOTICE, DOCKET_CORRECTION |
| `filing_party` | LOCAL_218, AUTHORITY, JOINT, TRIBUNAL |
| hearing `status` / `type` | SCHEDULED, HELD, CONTINUED / PRELIMINARY, EVIDENTIARY |

Deliberately **not** present: evidence topic codes SAFETY/DISCIPLINE/POLICY/RECORDING (BriefTags owns that catalog) and fact-status words CORROBORATED/CORRECTED/REVOKED/UNCHANGED (BriefWitnesses owns them). No currency or fee data is needed; fee figures are informational and live elsewhere.

**Opening hearing fixtures** (fictional; date facts fixed by the brief, times marked as scenario choices):

| key | type | status | start / held | notes |
|---|---|---|---|---|
| H-1 | PRELIMINARY | HELD | held 2026-07-08 (start fixture 10:00 EDT) | presiding arbitrator fixture e.g. "Arbitrator D. Okonkwo"; ruling = preliminary order calendaring H-2 for 2026-07-22 09:30 EDT and setting the 2026-07-13…2026-07-20 filing window |
| H-2 | EVIDENTIARY | SCHEDULED | 2026-07-22 09:30 EDT = 2026-07-22T13:30:00Z | location fixture "Hearing Room 2, 400 Byrd Street, Richmond, VA" |

**Opening docket fixtures** (all before or at 2026-07-20T14:00:00Z; the three 2026-07-17 entries are the fixed shared facts, the rest are scenario choices, drafted so a narrow window and a widened window differ and so paging is exercised):

| filing_reference | event_date | recorded_at (UTC) | type | party / filers | subject |
|---|---|---|---|---|---|
| DKT-0001 | 2026-06-05 | 2026-06-05T14:20:00Z | CASE_DOCKETED | LOCAL_218 / P. Okonjo, counsel for Local 218 | — |
| DKT-0002 | 2026-06-26 | 2026-06-26T18:10:00Z | HEARING_SCHEDULED | TRIBUNAL / hearing clerk, Penrose Arbitration Services | H-1 |
| DKT-0003 | 2026-07-08 | 2026-07-08T19:45:00Z | HEARING_RULING | TRIBUNAL / Arbitrator D. Okonkwo | H-1 — preliminary order setting H-2 and the filing window |
| DKT-0004 | 2026-07-09 | 2026-07-09T13:05:00Z | HEARING_SCHEDULED | TRIBUNAL / hearing clerk | H-2 |
| DKT-0005 | 2026-07-13 | 2026-07-13T15:30:00Z | NOTICE | AUTHORITY / D. Whitfield, counsel for Tidewater Transit Authority | — |
| DKT-0006 | 2026-07-17 | 2026-07-17T15:42:00Z | WITNESS_AMENDMENT | AUTHORITY / D. Whitfield | W-03 — "Corrected statement of Renata Silvestri (W-03)" |
| DKT-0007 | 2026-07-17 | 2026-07-17T19:05:00Z | WITNESS_WITHDRAWAL | AUTHORITY / D. Whitfield | W-04 — "Notice of withdrawal of statement of Bev Osei (W-04)" |
| DKT-0008 | 2026-07-17 | 2026-07-17T20:20:00Z | EXHIBIT_FILED | JOINT / D. Whitfield (Authority) and P. Okonjo (Local 218) | E-12 — "Yard-log extract, 2026-05-28 14:05" |

DKT-0006/7/8 are the `filing_reference` values the peers cite for W-03's effective date, W-04's withdrawal and E-12's filed date; DKT-0008 is also the "hearing-event reference" the brief must carry beside the E-12 CORROBORATED sentence. No DKT event asserts effectiveness or tags.

## 7. Response Examples

**Limitation.** No verified public response shapes exist for this surface: the arbitral-administration portals used as practice analogs (AAA, JAMS, FINRA DR Portal) publish no documented public API, so field names, error envelopes, pagination structure and ID formatting here are simulator-local and are left to Draft. What is fixed and must survive into the local envelopes: `case_key`; the stable `filing_reference` echo on every event (the same string BriefWitnesses and BriefTags store as `filing_reference`); `event_date` in America/New_York alongside `recorded_at` in UTC `Z`; `filing_party` + `filers` + `document_title`; `subject_refs` with shared keys; `late_lodged`; `record_status`/`superseded_by`; `event_count` and stream head; `coverage.stream_changed`; hearing instants in both UTC and local renderings with `SCHEDULED`/`HELD`/`CONTINUED`. Refusals must be explicit and atomic — duplicate lodgement returning `duplicate_of` (nothing appended), out-of-set or unknown-key refusal, correction of an already-superseded event, and `HELD` before H-2's 2026-07-22T13:30:00Z start — with the prior stream head and `event_count` echoed so a caller can verify nothing moved.