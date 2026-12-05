## 1. Direction

**CampaignDesk** — the marketing coordinator's email-campaign desk for The Wickham Theater's August Mainstage opening. It fills the gap between "who may be contacted" (PatronBook) and "what the campaign produced" (TicketWindow): an immutable audience snapshot resting on named PatronBook versions, one scheduled campaign bound to one performance reference, a campaign source code, a per-recipient send result that accounts for opt-out/do-not-contact suppression instead of silently dropping people, and a stored reconciliation of attributed orders and gross USD that can be re-read after a moved performance turns sales into exchanges and refunds.

## 2. Overview

The operator is the Wickham Theater's marketing coordinator in Fairhaven, Connecticut (America/New_York, EDT UTC-4; initial instant 2026-07-20T14:00:00+00:00 = 10:00 local). She (1) transcribes the live Playbill listing read for the performance she will promote, (2) records a PatronBook contactability read as an immutable, versioned audience segment snapshot naming the consent/restriction versions it rests on, (3) schedules one campaign against that performance reference with a send window, which issues the campaign source code, (4) runs the send, producing exactly one result per snapshot recipient — sent, suppressed by opt-out, suppressed by do-not-contact, suppressed by declined/missing consent, suppressed for missing destination, or bounced, (5) records the TicketWindow attribution read for that source code as a reconciliation version, and (6) later records a superseding reconciliation that reads the same orders back as exchanged or refunded after StageCalendar moves the performance.

**Business/API basis (verified):** the desk's contract follows the **Mailchimp Marketing API v3** (Mailchimp developer reference: *Campaigns*, *Lists → Segments*, *Reports*, *Ecommerce → Orders*), the most widely documented campaign-audience-send-attribution contract. Where the ecosystem needs something Mailchimp does not expose, that is marked as a simulation adaptation below. No Mailchimp account, list, store, or credential is involved; all audience and order facts come from PatronBook and TicketWindow inside the ecosystem.

**Scope and exclusions (once):** this member owns campaigns, audience snapshots, send runs/results and reconciliation reads only. It does **not** own households, consent, opt-outs or subscriptions (PatronBook), performance dates/times (StageCalendar), public listing copy (Playbill), orders/seats (TicketWindow), or payments/refunds (HouseAccounts). It holds no seat inventory, no ticket revenue of its own, and never computes a performance date.

## 3. Entities

### Campaign (local record; `campaign_reference` is the desk's identifier)
Purpose: the coordinator's unit of work and the origin of the attribution key. Fields:
- `campaign_reference` — local identifier, issued at draft creation, stable for life.
- `campaign_source_code` — the attribution key the box office stores on orders. **Issued once, at scheduling**, and immutable thereafter; a campaign that never reaches scheduled has no source code, and a code is never reused for another campaign. (Adaptation of Mailchimp's campaign `id`, which the ecommerce `orders[].campaign_id` field references — Mailchimp Marketing API v3, Ecommerce Orders: "campaign_id — The ID of the campaign associated with the order".)
- `label` / internal title, `objective` (e.g. `OPENING_NIGHT_FILL`), `from_name`, `reply_to`, `subject_line`.
- `performance_reference` — the single StageCalendar/Playbill performance reference the campaign targets; required at scheduling; immutable once the send has run.
- `channel_codes` — closed set, `EMAIL` in scope for the Wickham season (see Reference Data).
- `send_window_start`, `send_window_end` — instants, America/New_York local with offset; half-open `[start, end)`.
- `status` — local lifecycle (see State & Rules): draft, scheduled, sent, cancelled; Mailchimp's campaign `status` vocabulary (`save`, `paused`, `schedule`, `sending`, `sent`, `canceled`, `canceling`, `archived`) is the documented analogue, mapped rather than copied.
- `bound_snapshot_reference` / `bound_snapshot_version` — the audience snapshot version the send actually used.
- `superseded_schedule` history (send-window / target changes before send, with reason).
- `created_at`, `updated_at`, `record_version` (optimistic guard).

### ListingReference (transcribed read; one current row per performance reference)
Purpose: proves the campaign targets a real, currently listed performance instead of a typed-in title or date. Fields copied verbatim from the Playbill public listing: `performance_reference`, `public_title`, `production_title`, `space_code`, `local_date`, `local_time`, `time_zone`, `on_sale_state`, `event_status`, `listing_version` (the Playbill version read), `read_at`. CampaignDesk never edits these values and never derives a date; a later read supersedes the stored row and keeps the prior one readable.

### AudienceSegmentSnapshot (immutable, versioned)
Purpose: the coordinator's kept copy of the PatronBook contactability read. Fields:
- `snapshot_reference`, `version` (1..n per reference), `campaign_reference`, `read_at` (the PatronBook `as_of` instant), `purpose` (e.g. `MARKETING`), `channel_codes`, `criteria` (the filters used: standing, tier, restriction inclusion), `supersedes_version`.
- Counts: `household_count`, `contactable_count`, `suppressed_count`.
- `patronbook_read` provenance: the version identifiers the read rests on, held per recipient row (below) and summarised in the header.
- Immutable: a re-read is a new version, never an edit. (Mailchimp analogue: a saved `segment` object with `id`, `name`, `member_count`, `type`, `options.match`/`options.conditions` — Mailchimp Marketing API v3, Lists/Segments.)

### SnapshotRecipient (row of a snapshot version)
Per household, copied from PatronBook's contactability read — no local derivation of consent:
- `household_reference`, `display_name`, `channel_code`, `destination`, `destination_present` (bool).
- `consent_version_id`, `consent_status` (`GRANTED` / `DECLINED` / none) — the PatronBook consent version the read relied on.
- `subscription_version_id`, `tier_code`, `standing` — carried for segment reporting only; the desk does not own it.
- `restriction_ids[]`, `restriction_types[]` (opt-out, do-not-contact flag) — the responsible PatronBook records.
- `contactable` (bool) and `suppression_reasons[]` — copied from PatronBook, not recomputed.

### SendRun (one per campaign)
`send_reference`, `campaign_reference`, `campaign_source_code`, `bound_snapshot_version`, `window_start`, `window_end`, `started_at`, counts per outcome, `total_recipients`. A campaign has at most one send run; a second send is refused (Mailchimp: sending an already-sent campaign returns an error; the send action returns HTTP 204 with no body).

### SendResult (one per recipient per send run)
`result_reference`, `send_reference`, `household_reference`, `channel_code`, `destination`, `outcome`, `reason_code`, `responsible_restriction_ids[]`, `recorded_at`, `supersedes_result_reference`, `correction_reason`, `is_current`. Outcome vocabulary (closed): `SENT`, `SUPPRESSED_OPT_OUT`, `SUPPRESSED_DO_NOT_CONTACT`, `SUPPRESSED_NO_CONSENT`, `SUPPRESSED_MISSING_DESTINATION`, `BOUNCED`. Every snapshot recipient has exactly one current result; nothing is dropped. (Mailchimp analogue for the per-recipient record is Reports `/reports/{campaign_id}/sent-to`, which lists only recipients actually sent to; **per-recipient suppression reasons are a simulation adaptation** grounded in Mailchimp member `status` values `unsubscribed` / `cleaned` / `transactional` being excluded from marketing sends.)

### CampaignReconciliation (immutable, versioned)
Purpose: the stored TicketWindow read that makes the campaign's effect visible. Fields:
- `reconciliation_reference`, `version`, `campaign_reference`, `campaign_source_code`, `read_at`, `supersedes_version`, `correction_reason`.
- `order_rows[]`: `order_reference`, `performance_reference`, `total_usd`, `order_state` (as TicketWindow reports it: open/paid, exchanged, refunded, void), `placed_at` — no seats, no patron PII.
- Totals: `attributed_order_count`, `gross_attributed_usd` (sum of `total_usd` across all attributed orders at read time — gross sales, not net of refunds), `refunded_order_count`/`refunded_usd`, `exchanged_order_count`, `open_order_count`.
- The reconciliation is a transcription: CampaignDesk does not compute order state, does not see refund confirmations (HouseAccounts), and cannot mark an order exchanged or refunded.

### CampaignEvent
Append-only trail (`event_reference`, `campaign_reference`, `action`, `detail`, `from_status`, `to_status`, `at`) covering drafts, snapshot records, schedule/revise/cancel, send, result corrections, reconciliations.

## 4. Tools

Source mapping is Mailchimp Marketing API v3; local names/signatures are Draft's choice.

**Discovery / reference**
- **`get_reference_data`** — one read of closed catalogues: campaign statuses, send-outcome codes, suppression reason codes, channel codes, currency `USD`, time zone `America/New_York`, season window 2026-07-24…2026-11-15, current instant. Required before any write so codes are never guessed (analogue: no single Mailchimp endpoint; catalogues are local reference data).
- **`list_campaigns`** — filter by status, performance reference, campaign source code, send-window overlap, label; paginated. Analogue: `GET /3.0/campaigns` (`count`, `offset`, `status`, `before_send_time`/`since_send_time` filters).
- **`get_campaign`** — full readback: identity, source code (or explicit "not yet issued"), target performance reference, listing reference read, status, send window, bound snapshot version, latest send summary, latest reconciliation version and totals, and the exact handoff values the box office needs (`campaign_source_code`, `performance_reference`, `send_window_start`, `send_window_end`, `campaign_label`).

**Prerequisite evidence**
- **`record_listing_reference`** — transcribe a Playbill public listing read for one performance reference (title, local date/time, space, on-sale state, listing version, read time). Supersedes the prior stored row for that reference and keeps it readable. Refuses a reference whose listing version is older than the one already recorded, and refuses `on_sale_state` values outside the catalogue. Precondition for scheduling.

**Draft lifecycle**
- **`create_campaign_draft`** — label, objective, channel codes, planned window, `from_name`, `reply_to`, `subject_line`; issues `campaign_reference`; no source code.
- **`update_campaign_draft`** — change any draft field under `expected_record_version`; no audit-free edits.
- **`discard_campaign_draft`** — delete an unsent draft, freeing it; nothing was ever sent, so nothing downstream exists.

**Audience**
- **`record_audience_snapshot`** — record the coordinator's PatronBook `list_contactable_households` read for one campaign: `read_at`, purpose, channels, criteria, and one row per household carrying the PatronBook version ids, destinations, restriction ids and suppression reasons. Issues `snapshot_reference` + next `version`; immutable. Refuses rows without a consent version id or restriction provenance (the desk may not invent consent), refuses a `read_at` after the current instant, and refuses a channel outside the catalogue. A later read is a new version, optionally stating `supersedes_version` and why.
- **`get_audience_snapshot`** — read one snapshot version with its rows, counts and suppression breakdown; `list_audience_snapshots` for the chain per campaign.

**Scheduling**
- **`schedule_campaign`** — bind one snapshot version + one performance reference + `send_window_start`/`send_window_end` + from/reply/subject; issues `campaign_source_code`; status `scheduled`. Preconditions/refusals: listing reference recorded for that performance and `on_sale_state` on sale; window start after the current instant and end after start; window inside the season window; snapshot belongs to the campaign and `read_at` is not after the current instant; campaign not already scheduled/sent/cancelled. Analogue: `POST /3.0/campaigns/{campaign_id}/actions/schedule` with `schedule_time` (returns 204; Mailchimp refuses a past `schedule_time` and an already-scheduled campaign).
- **`revise_scheduled_campaign`** — before the send, change the send window (or the targeted performance reference, subject, from/reply) with a stated reason and `expected_record_version`; keeps the source code, appends a superseded schedule to history. Refused once the send has run. Analogue: `POST /actions/unschedule` then re-schedule (204 each).
- **`cancel_campaign`** — cancel a draft or scheduled-but-unsent campaign with a reason; status `cancelled`; the source code is retired and reconciliation is refused for it (no send ever produced attributable sales). Analogue: campaign `status` transition to `canceled`; Mailchimp's `/actions/cancel-send` only applies mid-send, so this pre-send cancellation is a local adaptation.

**Send**
- **`send_campaign`** — run the send for a scheduled campaign. Preconditions/refusals: current instant within `[window_start, window_end)`; a scheduled status; no prior send run. Binds the campaign's **latest** snapshot version (a re-read recorded after scheduling governs the send, so a household that opted out or was flagged after the original read is suppressed rather than dropped). Produces one `SendResult` per snapshot recipient: `SENT` when contactable with a destination, else the matching suppression outcome and reason. Emits `send_reference`, counts, and marks the campaign `sent`. Analogue: `POST /3.0/campaigns/{campaign_id}/actions/send` (204; Mailchimp errors on an already-sent campaign; segment membership is what determines who is mailed, and the campaign object's `recipients.recipient_count` is not the per-recipient record — that comes from Reports).
- **`record_send_result`** — record a bounce, or correct a mis-recorded result, on a sent campaign: `household_reference`, new `outcome` (`BOUNCED` or a corrected outcome), `reason_code`, `evidence_reference`, `supersedes_result_reference`, `correction_reason`. Exactly one current result per recipient; the superseded result stays readable. Refuses a household not in the send's bound snapshot and refuses to turn a suppression into `SENT` without a cited fresh PatronBook consent version. Analogue of a hard bounce moving a member to `cleaned` (Mailchimp Lists/Members `status` enum).
- **`get_send_report`** — the send report: counts per outcome, per-recipient results with destination and reason, suppression totals by reason, and the bound snapshot version — the evidence that every recipient is accounted for.

**Reconciliation**
- **`record_reconciliation`** — store the TicketWindow `get_campaign_attribution` read for one campaign source code: `read_at`, `order_rows[]` (`order_reference`, `total_usd`, `order_state`, `placed_at`), computed counts and `gross_attributed_usd`, `supersedes_version`, `correction_reason`. Issues `reconciliation_reference` + version. Refusals: campaign not sent (a draft, scheduled or cancelled-before-send campaign has no attributable sales); order state or currency outside the catalogue; `total_usd` not a non-negative number with two decimals; a superseding version without a reason; an order reference repeated in one read. The earlier read stays readable, which is how "refunded rather than carried" is shown. Analogue: Mailchimp ecommerce `orders` filtered by `campaign_id` with `order_total` and `financial_status`; the stored read-and-compare is a local adaptation because Mailchimp computes campaign revenue server-side.
- **`get_reconciliation`** — read one reconciliation version (rows, totals, supersession chain), plus the campaign's latest version by default.
- **`list_campaign_events`** — the audit trail for one campaign.

## 5. State & Rules

**Campaign lifecycle (local, sourced analogue in parentheses).**
`draft → scheduled → sent`, with `draft|scheduled → cancelled` and `scheduled → scheduled` on revision. Only `scheduled` campaigns can be sent; only unsent campaigns can be revised or cancelled; `sent` and `cancelled` are terminal (a fresh campaign is a new record with a new source code). Mailchimp's documented status set (`save`, `paused`, `schedule`, `sending`, `sent`, `canceled`, `canceling`, `archived`) is mapped to these five local states rather than reproduced.

**Source-code issuance.** The `campaign_source_code` is issued exactly once, at `schedule_campaign`, and never changes, is never reused, and is never issued to a draft or a cancelled campaign. This is what the box office stores on an order; CampaignDesk never stores seats or orders itself. (Sourced: Mailchimp campaign `id` is the value an ecommerce order's `campaign_id` references.)

**Audience eligibility and suppression.** Contactability is PatronBook's fact, copied verbatim. At send time a recipient is `SENT` only if the snapshot row shows `contactable = true` **and** a present destination **and** `consent_status = GRANTED` on the campaign channel. Otherwise the result names one suppression outcome and the responsible PatronBook restriction id: `SUPPRESSED_OPT_OUT`, `SUPPRESSED_DO_NOT_CONTACT`, `SUPPRESSED_NO_CONSENT`, `SUPPRESSED_MISSING_DESTINATION`. A do-not-contact flag or opt-out suppresses regardless of consent; no local tool can override or clear it — only PatronBook can, and the corrected fact arrives through a new snapshot version. The desk must never silently drop a recipient: `total_recipients` of the send equals the snapshot's `household_count` for the campaign channel. (Business rule from the ecosystem brief; Mailchimp analogue is exclusion of `unsubscribed`/`cleaned`/`transactional` members from marketing sends.)

**Snapshot recency and re-read.** The snapshot's `read_at` cannot be after the current instant, and the send binds the campaign's latest snapshot version, not necessarily the one bound at scheduling. This is the supported path for "a household opted out between planning and send": record a fresh snapshot, then send; the new suppression appears in the report. (Local rule; consistent with Mailchimp evaluating a saved segment's membership at send time.)

**Send window and time.** Send windows are America/New_York local instants rendered with offset; the shared instant 2026-07-20T14:00:00+00:00 is 10:00 EDT. A send is allowed only inside `[window_start, window_end)`, with no early tolerance and no invented clock skew; a send attempted before the window opens or after it closes is refused, and the recovery is `revise_scheduled_campaign` to a still-future window. Window end must be after window start, and both inside the 2026-07-24…2026-11-15 season window. (Local rule; Mailchimp refuses a past `schedule_time`.)

**Listing prerequisite and the move.** Scheduling requires a recorded Playbill listing read for the performance reference with `on_sale_state` on sale. If the performance is later moved or cancelled in StageCalendar, CampaignDesk does not learn it by itself: the coordinator records a fresh listing reference (the superseding Playbill version) and the campaign's stored listing row shows the new date with the old one still readable. **The campaign's `performance_reference` and source code do not change on a move** — orders stay matched by reference — so the effect of a move is visible only in a later reconciliation version where those orders read back as exchanged or refunded. On a cancellation there is no new date to schedule a follow-up send against; the desk simply has no listing read with an on-sale state for a future date, and a follow-up campaign would be refused at scheduling.

**Reconciliation and correction.** A reconciliation is a complete read for one source code at one `read_at`; it must not be recorded before the send ran. A later read supersedes it and must carry a reason; both versions stay readable. Amounts are USD with two decimals; `gross_attributed_usd` is the sum of attributed order totals at read time (gross, not net of refunds), and refunded/exchanged/open counts are separate. CampaignDesk may not assert an order state that TicketWindow did not report, may not drop an order that the read contained, and may not record a reconciliation for a campaign whose send never ran. A mistaken read is repaired by a superseding version with a correction reason, never by editing the old one.

**Correction coverage.** Unsent drafts (`update_campaign_draft`, `discard_campaign_draft`); wrong window or wrong targeted performance before send (`revise_scheduled_campaign`, with superseded schedule retained); pre-send cancellation (`cancel_campaign`, source code retired); mis-keyed recipient or wrong outcome after send (`record_send_result` with supersession, one current result per recipient); mis-transcribed order set or amount (`record_reconciliation` superseding version); and immutable evidence that cannot be corrected in place (snapshot versions, send runs, reconciliation versions) — each has a replacement path, never a forced dispatch of a known-wrong original. Caller assertions cannot contradict known predecessor events: a household not in the bound snapshot cannot receive a result, and an unsent campaign cannot carry revenue.

**Unknowns / left to Draft.** The exact `outcome`-to-`reason_code` catalogue granularity, whether the desk allows multiple channels per campaign in the season fixture, the local ID format for `campaign_reference`/`snapshot_reference`/`reconciliation_reference`, and pagination envelope shapes. Mailchimp does not document per-recipient suppression reasons, so the suppression result model is a declared adaptation, not a vendor fact.

## 6. Reference Data

Needed because every write validates against closed catalogues and the season clock. Representative entries only.

| Catalogue | Representative values | Needed by |
|---|---|---|
| Campaign statuses | `draft`, `scheduled`, `sent`, `cancelled` (mapped from Mailchimp `save`/`schedule`/`sent`/`canceled`) | schedule, revise, cancel, send, reconcile |
| Channel codes | `EMAIL` (marketing channel in scope); `SMS`/`PHONE` not offered this season | snapshot record, send |
| Send outcomes | `SENT`, `SUPPRESSED_OPT_OUT`, `SUPPRESSED_DO_NOT_CONTACT`, `SUPPRESSED_NO_CONSENT`, `SUPPRESSED_MISSING_DESTINATION`, `BOUNCED` | send, result correction, report |
| Suppression reason codes | `PATRON_OPT_OUT`, `STAFF_DO_NOT_CONTACT`, `LEGAL_HOLD`, `CONSENT_DECLINED`, `CONSENT_ABSENT`, `NO_DESTINATION` | snapshot copy, send results |
| Bounce reason codes | `HARD_BOUNCE`, `ADDRESS_REJECTED`, `MAILBOX_FULL` | result correction |
| Order states (as TicketWindow reports) | `open`, `paid`, `exchanged`, `refunded`, `void` | reconciliation |
| Campaign objectives | `OPENING_NIGHT_FILL`, `PREVIEW_FILL`, `GENERAL_AWARENESS` | draft creation |
| Constants | currency `USD`; time zone `America/New_York` (EDT, UTC-4); season 2026-07-24…2026-11-15; current instant 2026-07-20T14:00:00+00:00 | all tools |

Peer-owned (mutable, never seeded as a closed catalogue): PatronBook household/consent/restriction/subscription records — they legitimately arrive only through a recorded snapshot; Playbill listing versions — they legitimately arrive only through `record_listing_reference`; TicketWindow attribution reads — they legitimately arrive only through `record_reconciliation`. Opening fixture hints (Draft's choice): the Playbill entry for the 2026-08-08 19:30 Mainstage opening night (on sale) and the 2026-08-07 preview; an unsent campaign draft for the opening; **no** snapshot, no source code, no send run and no reconciliation, since no campaign has been sent and no order carries a campaign source.

## 7. Response Examples

Verified Mailchimp Marketing API v3 shapes (trimmed; unlisted fields omitted). These ground local field types and the "no value yet" conventions; local JSON envelopes, list pagination and error bodies are Draft's.

**Campaign created — `POST /3.0/campaigns` (200):** note `send_time` is the **empty string** for an unsent campaign, `emails_sent` is `0`, and `recipients.recipient_count` is a stored count, not the per-recipient record.

```json
{
  "id": "42694e9e57",
  "web_id": 96007,
  "type": "regular",
  "status": "save",
  "create_time": "2026-07-20T14:05:00+00:00",
  "send_time": "",
  "emails_sent": 0,
  "recipients": {
    "list_id": "4ba7f4c6b8",
    "list_name": "Wickham Patrons 2026",
    "segment_text": "",
    "recipient_count": 0
  },
  "settings": {
    "subject_line": "Opening night: August 8",
    "title": "August opening",
    "from_name": "The Wickham Theater",
    "reply_to": "boxoffice@wickham.example",
    "preview_text": "One night only pricing"
  },
  "delivery_status": {"enabled": false, "can_cancel": false, "status": "not_sent", "email_count": 0}
}
```

**Saved segment — `POST /3.0/lists/{list_id}/segments` (200):** `member_count` is an integer evaluated for the segment; `type` is `static` | `saved` | `fuzzy`.

```json
{
  "id": 49381,
  "name": "Contactable households - email",
  "member_count": 128,
  "type": "saved",
  "created_at": "2026-07-20T14:10:00+00:00",
  "updated_at": "2026-07-20T14:10:00+00:00",
  "options": {"match": "any", "conditions": [{"condition_type": "TextMerge", "field": "TIER", "op": "is", "value": "FULL_SEASON"}]},
  "list_id": "4ba7f4c6b8"
}
```

**Per-recipient campaign report — `GET /3.0/reports/{campaign_id}/sent-to` (200):** lists only recipients actually sent to; `opens_count`/`clicks_count` are integers and `last_open` may be absent.

```json
{
  "members": [
    {"email_id": "62eeb292278cc15f5817cb78f7790b88", "email_address": "patron@example.com", "opens_count": 1, "clicks_count": 0, "last_open": "2026-07-22T13:02:11+00:00", "merge_fields": {}}
  ],
  "total_items": 121,
  "campaign_id": "42694e9e57"
}
```

**Attributed order — Mailchimp ecommerce `orders` object (`POST/GET /3.0/ecommerce/stores/{store_id}/orders`):** `campaign_id` is the campaign identifier; `order_total` is a number in `currency_code`.

```json
{
  "id": "order-1001",
  "customer": {"id": "cust-1", "email_address": "patron@example.com"},
  "order_total": 96.00,
  "currency_code": "USD",
  "financial_status": "paid",
  "fulfillment_status": "fulfilled",
  "processed_at": "2026-07-22T19:41:00+00:00",
  "campaign_id": "42694e9e57",
  "lines": []
}
```

**Send/schedule actions** return `204 No Content` with no body (`/actions/schedule`, `/actions/send`, `/actions/unschedule`); Mailchimp's failure modes are 400-class errors for a past schedule time, an already-scheduled campaign or an already-sent campaign. Correspondingly, the local send report, snapshot, reconciliation and error JSON are unverified against any vendor and are left to Draft; the established business fields and consequences are in Entities and State & Rules.

**Sources relied on (no live access this run):** Mailchimp Marketing API v3 developer reference — *Campaigns* (campaign object, status enum, schedule/send/unschedule actions), *Lists → Segments* (segment object), *Lists → Members* (`status` enum incl. `unsubscribed`, `cleaned`), *Reports* (`/reports/{campaign_id}`, `/reports/{campaign_id}/sent-to`), *Ecommerce → Orders* (`campaign_id`, `order_total`, `financial_status`). The ecosystem's audience/consent/order facts come from the supplied BoxOffice brief and the PatronBook/Playbill/TicketWindow/StageCalendar/HouseAccounts contracts, not from Mailchimp.

**Contract check:** no material conflict found between the supplied BoxOffice brief, the five peer contracts, the shared opening facts and the researched Mailchimp contract. The only adaptations are explicitly labelled: per-recipient suppression outcomes, the five-state local campaign lifecycle, pre-send cancellation of a source code, and storing reconciliation reads locally instead of computing campaign revenue server-side.