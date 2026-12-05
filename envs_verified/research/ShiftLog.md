## 1. Direction

**ShiftLog** — the shift-lead handover log for Millbrook Community Advice's advice line. It fills the one gap left in the AdviceLine ecosystem: no member carries *references* (person, household, referral, appointment, callback, message) across a shift boundary with the status each was observed in, while deliberately copying none of the underlying case notes, preference values, bookings or message records.

## 2. Overview

The signed-in operator is the **shift lead** on the afternoon shift of Monday 20 July 2026 at Millbrook Community Advice, Millbrook, England (advice line open 09:00–17:00 local; BST, so 17:00 local = 16:00 UTC; shared `initial_time` 2026-07-20T14:00:00+00:00 = 15:00 local). Two connected workflows are in scope: (a) **compose and publish the outgoing handover** — open the shift's summary, append referral / appointment / callback status *by reference* with the time the status was read, flag carry-forward items and next steps, then publish before the shift ends; (b) **read, correct and clear** — a lead re-reads a summary they or a previous shift wrote, corrects a wrong reference, wrong observed status or wrong observed time without erasing the original, clears entries that are no longer actionable, restores a mistaken clear, and clears a summary that was raised against the wrong shift. The next shift's read is the same environment: `read_current_handover` returns the latest published summary plus the references to follow into CaseLink, AppointmentDesk and ContactHub.

**Source basis and limitation.** There is no public API specification for a "shift handover log" of this shape, and this run has no search or extract tools, so no vendor contract is reproduced here. ShiftLog is therefore a **business-workflow adaptation**, grounded in documented professional practice rather than a vendor endpoint: structured handover using **SBAR (Situation–Background–Assessment–Recommendation)** with an explicit statement of outstanding actions and read-back confirmation (Institute for Healthcare Improvement, *SBAR Tool*; NHS England/NHS Improvement safe-handover and SBAR communication guidance, building on *Safe handover: safe patients*, BMA/NHS 2004); records-management principles of **authenticity, reliability, integrity and usability**, with authorised correction and no unauthorised alteration or deletion (ISO 15489-1:2016, *Information and documentation — Records management — Concepts and principles*); and UK data-protection duties of **accuracy and rectification** (UK GDPR Art. 5(1)(d) and Art. 16, as applied by the Data Protection Act 2018) together with **data minimisation** (Art. 5(1)(c)). ITIL 4 treats shift handover as a documented transfer of responsibility in incident/service-desk practice; additive, timestamped operational notes (e.g. PagerDuty incident notes) are the pattern for append-only logging. The Lord Chancellor's s.46 Code of Practice on the Management of Records (FOIA 2000) is used only *analogically* for retention and audit-trail expectations — Millbrook Community Advice is a voluntary-sector advice service, not a public authority — and the Advice Quality Standard's case-recording expectations are referenced for sector context only. Every record shape, tool name and status label below is **simulator-local**; nothing here claims to be a vendor API.

**Exclusions (scope once).** ShiftLog does not author case notes, read or write preferences, decide referral status, book/reschedule/cancel appointments, send messages, verify contact channels, or hold delivery receipts. It holds handover text plus opaque peer references and its own observation labels; it cannot resolve a reference or detect that a reference belongs to another household.

## 3. Entities

### ShiftSummary — the handover record for one shift (aggregate root)
Purpose: the unit the next shift reads; one per `(shift_date, shift_code)`. Owns the free handover text and the entry list. Relationships: has many `HandoverEntry`; has many `HandoverEvent`.
Fields (local, consequential types):
- `shift_summary_id` (local id); `shift_date` (local date, Europe/London); `shift_code` (from the closed shift catalogue, §6 — determines local start/end).
- `shift_start_local`, `shift_end_local` (derived and stored as offset-aware local instants, e.g. `2026-07-20T13:00:00+01:00` / `2026-07-20T17:00:00+01:00`). Boundaries are computed in **local** time so a DST change cannot move 09:00–17:00; instants are stored UTC and rendered local.
- `lead_staff_id`, `lead_name` (the signed-in shift lead who owns the summary).
- `state`: `draft` | `published` | `cleared`.
- `revision` (integer, increments on every post-publication change: amendment, late-added entry, entry correction, clear, restore).
- `overview_text` (short; SBAR-style situation/background — see rule S8 for the no-case-content guard); `next_shift_actions` (short, may be empty).
- `created_at`, `created_by`, `updated_at`; `published_at`, `published_by`, `publication_late` (bool), `minutes_late` (int, 0 when not late).
- `cleared_at`, `cleared_by`, `clear_reason_code`, `clear_note`.
- `corrections[]` (append-only: `{corrected_at, corrected_by, reason_code, reason_note, changed_fields, prior_values, new_values}`).

### HandoverEntry — one appended status line, by reference
Purpose: records *which* case item was handed over, *what status the lead read*, and *when they read it*, plus the next step. It is an assertion snapshot, never authority over the peer record.
Fields:
- `entry_id`; `shift_summary_id`.
- `category`: closed catalogue `referral` | `appointment` | `callback` | `message` | `general`.
- `reference_type` + `reference_value`: closed type catalogue (§6) and an **opaque string exactly as issued by the owning member** (do not parse, normalise, truncate or invent a format). Required for every category except `general`, where both must be absent.
- `peer_status_observed`: a label from that category's closed observation catalogue (§6); required when a reference is present, absent for `general`. These are ShiftLog's own observation labels, **not** the peer's enum; mapping is the operator's.
- `status_observed_at` (instant the lead read the peer status; must be ≤ the entry's `created_at` and within the staleness window, rule S7).
- `carry_forward` (bool — open item the next shift must pick up); `next_step` (short text, nullable); `note` (short text, nullable, ≤500 chars).
- `state`: `active` | `cleared`; `revision` (integer); `created_by`, `created_at`, `updated_at`; `added_after_publication` (bool).
- `corrections[]` (same shape as the summary's, per-entry); `cleared_at`, `cleared_by`, `clear_reason_code`, `clear_note`; `restored_at`, `restored_by`, `restore_note`.

### HandoverEvent — append-only audit
Purpose: defensible reconstruction of who did what, when, and why, for a complaint or a disputed handover (ISO 15489-1 integrity).
Fields: `event_id`; `shift_summary_id`; `entry_id` (nullable); `event_type` (`summary_opened`, `summary_updated`, `entry_added`, `entry_updated`, `entry_discarded`, `summary_published`, `summary_amended`, `entry_corrected`, `entry_cleared`, `entry_restored`, `summary_cleared`); `occurred_at`; `actor_staff_id`; `reason_code`; `reason_note`; `changed_fields`; `prior_values`; `new_values`. Events are never edited or deleted.

**Deliberately absent fields.** No caller name, phone number, address, preference key/value, note text, message body, or peer payload is stored on any ShiftLog record — the references carry the detail (§5, S8). Draft should not add them "for readability".

## 4. Tools

Capabilities below are the minimum needed for the two workflows; names, signatures, defaults, envelopes and pagination are Draft's. All act as the signed-in shift lead.

**Discovery / read**
- **`get_reference_data()`** — returns shift codes with local start/end, entry categories, reference types, per-category observation-status catalogues, correction and clear reason codes, time zone and current instant, advice-line hours and the publication-deadline rule. Prerequisite for every write, so labels are never guessed.
- **`list_shift_summaries(from_local_date, to_local_date, shift_code, state, lead_staff_id, page, page_size)`** — find the summary to work on, or a prior shift's handover; cleared summaries appear only when `state=cleared` (or an explicit include flag) is asked for.
- **`get_shift_summary(shift_summary_id, include_cleared)`** — full read: header, publication/late/clear metadata, entries with per-entry correction and clear history. Refuses an unknown id.
- **`read_current_handover(as_of_local)`** — the incoming-shift read. Returns the most recent **published** summary whose shift start is at or before `as_of_local`, with `active` entries ordered carry-forward first, the reference list to follow, and a `gap` indicator naming any intervening shift whose summary is missing or cleared. Read-only; never promotes an older summary silently.
- **`list_handover_events(shift_summary_id, entry_id, occurred_from, occurred_to, event_types, page, page_size)`** — audit read for handover defence and complaint response.

**Compose (draft)**
- **`open_shift_summary(shift_date, shift_code, overview_text)`** — creates the draft owned by the signed-in lead. Refuses: a second summary for the same `(shift_date, shift_code)` (returns the existing one); a shift whose local start is after the current instant; a date outside the permitted window (e.g. more than one day ahead, or before retained history).
- **`update_shift_summary(shift_summary_id, overview_text, next_shift_actions, expected_revision)`** — draft only. Refuses on `published` (use amendment) or `cleared`, and on a stale `expected_revision`.
- **`add_handover_entry(shift_summary_id, category, reference_type, reference_value, peer_status_observed, status_observed_at, carry_forward, next_step, note)`** — the core append. Allowed in `draft`, and **also after publication** (recorded with `added_after_publication=true`, summary `revision` incremented) so a late-breaking callback or cancellation is not lost. Refuses: `cleared` summary; category/status mismatch or a status outside the category catalogue; a non-`general` entry with no reference, or a `general` entry carrying one; a **second active entry for the same reference in the same summary** (rule S5); `status_observed_at` in the future or outside the staleness window (S7); text failing the content guard (S8).
- **`update_handover_entry(entry_id, ...)`** — amend a **draft, active** entry (typo, wrong next step). Refuses on a published entry (use correction) and on a cleared entry (restore first).
- **`discard_handover_entry(entry_id)`** — hard-delete an unsent draft entry that should never have existed. Refuses once the summary is published (use clear); leaves only the audit event.

**Publish and post-publication change**
- **`publish_shift_summary(shift_summary_id, expected_revision)`** — `draft → published`; records `published_at`/`published_by`, sets `publication_late` when `published_at` is after `shift_end_local`. Refuses: already published or cleared; no content at all (needs ≥1 active entry **or** non-empty `overview_text` — an empty handover must say so in words); shift not yet started.
- **`amend_shift_summary(shift_summary_id, overview_text, next_shift_actions, reason_code, reason_note)`** — correct published summary text as a new revision, retaining prior values in `corrections[]`. Refuses `cleared`; refuses without a reason.
- **`correct_handover_entry(entry_id, reason_code, reason_note, category?, reference_type?, reference_value?, peer_status_observed?, status_observed_at?, carry_forward?, next_step?, note?)`** — the post-publication repair path, and the only way to fix a **wrong or cross-household reference**, a wrong observed status or a wrong observed time. Retains prior values, increments entry and summary revisions. Refuses: `cleared` entry; a reference or status change without a `reason_note`; a change that would create a duplicate active reference in the same summary.
- **`clear_handover_entry(entry_id, reason_code, reason_note)`** — marks an entry no longer actionable (`RESOLVED`, `SUPERSEDED`, `WITHDRAWN_UPSTREAM`, `RAISED_IN_ERROR`, `STALE`). It leaves current reads but stays readable and keeps its observed status and note. Refuses if already cleared.
- **`restore_handover_entry(entry_id, reason_note)`** — the recovery path for a mistaken clear; returns the entry to `active` with a restore record. Refuses when a newer active entry already exists for the same reference.
- **`clear_shift_summary(shift_summary_id, reason_code, reason_note)`** — abandon a draft raised in error, or clear a published summary recorded against the wrong shift/date or duplicated. Refuses if already cleared. A cleared **published** summary disappears from `read_current_handover` and the next shift sees the `gap` flag rather than a silently older handover.

**Optional, Draft's call.** A read-back acknowledgement (`acknowledge_handover`) recording that the incoming lead received the summary would match SBAR's read-back step and make "the next shift can read it" observable as a receipt; the brief does not require it, so it should only be added if it does not displace a core operation.

## 5. State & Rules

Sourced rules are cited in §2; everything else is marked **simulation choice** and must be presented as such.

**S1 Lifecycle.** `draft → published → cleared`. Draft content is freely editable; publication freezes the existing entries (no `update_handover_entry`, no `discard_handover_entry`); afterwards only amendment, late addition, correction, clear and restore are possible, each producing an audit event and a revision. A summary that was published in error is `cleared`, not deleted. *(Simulation choice, shaped by ISO 15489-1 integrity and UK GDPR Art. 16's preference for rectification over erasure.)*

**S2 One summary per shift.** Unique `(shift_date, shift_code)`; a duplicate open returns the existing summary. A summary may only be opened/published for a shift whose start is at or before the current instant (no future-shift handovers).

**S3 Publication deadline.** The outgoing handover is due by `shift_end_local` (17:00 local = 16:00 UTC on 2026-07-20). Publishing at or before it is normal (at the shared `initial_time` of 15:00 local, publishing is two hours early and not late). Publishing after it is **not refused** — a handover that slips must not become unrecordable — but `publication_late`/`minutes_late` are set and the next shift sees them. No clock skew or early-processing tolerance is introduced.

**S4 Assertion, not authority.** `peer_status_observed` is what the shift lead read at `status_observed_at`; ShiftLog cannot verify it, cannot resolve the reference, and never writes to the peer. A later change upstream does not retroactively alter the handover entry — the next shift appends its own entry for the same reference (that is how carry-forward works: the same reference legitimately appears in consecutive summaries).

**S5 No contradictory current status.** Within one summary there may be at most one **active** entry per reference. A changed status is recorded by **correcting** the existing entry (with reason and retained prior value), not by appending a second line. This is the locally enforceable form of "a caller assertion cannot contradict known predecessor evidence".

**S6 Correction vs clear vs discard vs restore.** *Correct* = a value in a published (or draft) entry was wrong — reference, category, status, observed time, note, carry-forward — and both the old and new values survive. *Clear* = the item was genuinely there but is no longer actionable; the entry keeps its observed status. *Discard* = an unsent draft line that never happened. *Restore* = undo a mistaken clear. Clearing may never be used to erase an adverse outcome (e.g. a `FAILED` callback), only to mark it no longer actionable.

**S7 Staleness of observed evidence.** `status_observed_at` must not be later than the entry's creation and must fall within a bounded window before the summary's shift start (**simulation choice: 24 hours**). A status read earlier than that must be re-read before it is handed over; there is no automatic refresh, because ShiftLog does not read peers.

**S8 Content minimisation guard.** Summary text, `next_step` and `note` carry only a brief status narrative. They must not contain caller names, phone numbers, email addresses, addresses, preference keys or values, note text or message bodies; references identify the case. *(UK GDPR Art. 5(1)(c) minimisation; the brief's "copies neither the booking nor the message record".)* **Simulation choice:** reject writes whose text matches a phone-number-like or email-like pattern and direct the lead to use a reference.

**S9 Wrong case / cross-household reference.** If an entry cites another household's or another person's reference, the lead corrects it with `reason_code=WRONG_REFERENCE` and a note; the wrong reference remains in the correction history. ShiftLog cannot detect this itself, and if the wrong reference was already read by the next shift, the correction note must say so — ShiftLog cannot recall a peer record it never owned.

**S10 Clearing a published summary leaves a visible gap.** `read_current_handover` returns the latest published summary plus a `gap` flag naming missing/cleared shifts, so the next shift knows the handover for the intervening shift is absent instead of assuming the older summary is current.

**S11 Time handling.** All instants are stored UTC; local rendering uses Europe/London (BST, UTC+1 on 2026-07-20). Shift boundaries are defined in local wall-clock time and converted per date, so 09:00–17:00 stays 09:00–17:00 across a DST change. Durations are minutes; there is no currency field.

**S12 Reference immutability.** Reference values are opaque peer-issued strings: never parsed, padded, upper-cased, re-derived or generated by ShiftLog. ShiftLog must not mint or guess a reference for a case the operator has not been given.

**S13 Consent.** Callers consent before case information is stored, and that consent is CallDesk's precondition, recorded upstream. ShiftLog therefore asserts nothing about consent and stores only references. **Unresolved for Draft:** whether an entry citing a person/household/referral reference should require a `consent_reference` carried from CallDesk; if added, it must not become a way for ShiftLog to store or judge consent content.

**S14 Opening state.** At `initial_time` (2026-07-20T14:00:00Z = 15:00 local) the afternoon shift is in progress; the preferred opening is **no shift summary yet exists**, so the operator opens the 2026-07-20 `AFTERNOON` draft and publishes it during the workflow. An alternative minimal opening — the `MORNING` summary of 2026-07-20 already published — would give "reads the existing summary" a target, but it must then contain only `overview_text` or entries whose references are supplied as opening facts; no upstream reference may be invented. Either way, nothing published by the afternoon shift exists at 14:00 UTC, and no booking/callback/receipt is asserted by ShiftLog.

## 6. Reference Data

Local closed catalogues (simulation choice; Draft may relabel but must keep the values needed by the workflow). All are ShiftLog's own labels, not peer enums.

**Shift codes** (needed to open a summary and derive its deadline) — `MORNING` 09:00–13:00 local, `AFTERNOON` 13:00–17:00 local. The afternoon shift's 17:00 end is the fixed publication deadline from the brief.

**Entry categories and observation-status catalogues** (needed to append a status line; the workflow needs referral, booking and callback at minimum):

| category | reference types accepted | observation labels (examples) |
|---|---|---|
| `referral` | `REFERRAL`, `PERSON`, `HOUSEHOLD` | `ACTIVE`, `WITHDRAWN`, `UNRESOLVED` |
| `appointment` | `APPOINTMENT`, `REFERRAL` | `BOOKED`, `RESCHEDULED`, `CANCELLED`, `COMPLETED`, `NO_ATTEND` |
| `callback` | `CALLBACK`, `PERSON` | `REQUESTED`, `PENDING`, `DELIVERED`, `FAILED`, `CANCELLED` |
| `message` | `MESSAGE`, `PERSON` | `QUEUED`, `SENT`, `DELIVERED`, `FAILED` |
| `general` | none (reference forbidden) | none |

`REFERRAL`, `PERSON` and `HOUSEHOLD` are the shared CaseLink keys; `APPOINTMENT`, `CALLBACK` and `MESSAGE` are AppointmentDesk/ContactHub references. These references are **mutable peer-owned records** that arrive through the operator (the lead reads the peer and types the reference and status), never through a sync; ShiftLog stores no peer payload.

**Reason codes** — corrections: `WRONG_REFERENCE`, `WRONG_CATEGORY`, `WRONG_STATUS`, `WRONG_TIME`, `WRONG_NOTE`, `OTHER`. Entry clears: `RESOLVED`, `SUPERSEDED`, `WITHDRAWN_UPSTREAM`, `RAISED_IN_ERROR`, `STALE`. Summary clears: `RAISED_IN_ERROR`, `WRONG_SHIFT`, `DUPLICATE`, `NO_HANDOVER`. **Reason notes are mandatory** for reference/status corrections and for every clear/restore.

**Static environment values** — time zone `Europe/London`; advice line 09:00–17:00 local; currency GBP (no monetary field exists); current instant 2026-07-20T14:00:00Z (15:00 local, BST). No reference-value formats are published anywhere: reference strings are opaque, and Draft must not seed a closed catalogue of case references.

## 7. Response Examples

No verified public source responses exist for this member, and this run had no search or extract tools to obtain any: ShiftLog has **no vendor contract**, so no wire example is reproduced and none should be treated as source-grounded. Local record, list, pagination and error JSON are Draft's to design. The only shape constraints carried over are the business consequences stated above: `get_shift_summary` must expose header + entries + per-entry correction/clear history + audit availability; `read_current_handover` must expose the chosen summary, its active entries with carry-forward items first, the opaque references to follow, and the `gap` indicator; refusal messages for the cases in §4 must name the rule that refused (duplicate shift, unpublished-then-edit, duplicate active reference, stale observation, cleared entry, content-guard hit). Two details remain explicitly **unknown/unresolved** for Draft: whether a consent reference is required on person-scoped entries (S13), and whether the optional read-back acknowledgement is included.