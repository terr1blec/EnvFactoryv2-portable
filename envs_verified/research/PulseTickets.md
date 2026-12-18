1. **Direction**
   PulseTickets is the read-only system of record for Kestrel Outfitters' Retail Support queue (`RTL-SUPPORT`): it supplies the ticketing facts the whole SupportPulse review depends on — which cases were closed inside Week 28, which of those were later reopened, and which cases were pending or cancelled — plus an independent readback that proves nothing about a ticket changed while the pack was being published.

2. **Overview**
   The operator (Dana Whitfield, support operations analyst) lists `RTL-SUPPORT` tickets whose closure falls inside 2026-07-06…2026-07-12 America/Denver, then reads each ticket's current status, closure timestamp and reopen events to derive the eligible closed set (anchor case KO-51842, agent Marisol Vega, closed 2026-07-09T16:42:00Z), and later re-reads the same records to confirm eligibility and unaffected rows did not move. The verified source model used for behaviour is **Zendesk Support API v2** (Tickets, Ticket Audits, Ticket Metrics, Search/List Tickets, Show Many Tickets), because its audit stream is the only mainstream helpdesk contract that exposes individual status-change events *and* a reopen counter as first-class data; Zendesk Explore's `Reopens` metric documents the same business notion. Important limitation: the brief's status words (closed / pending / cancelled / reopened) and the `KO-` case reference are the ecosystem's vocabulary, not Zendesk's enums (Zendesk: new, open, pending, hold, solved, closed; "reopen" is a *transition*, not a status, and Zendesk's own `closed` is a terminal, agent-immutable state). Those mappings are adaptations and are labelled as such below. Scope is read-only ticket evidence plus one narrow, optional inbound-customer-reply recorder that makes the brief's "reopen after closure" alternate path observable inside this member alone; out of scope are agent assignment changes, SLA metrics, requester records, satisfaction ratings (CSAT lives only in PulseScoreGrid) and any write that would let this member recompute or overwrite downstream figures. This run had no web access, so citations name the documentation relied on rather than linking it; uncertain field-level details are marked.

3. **Entities**
   - **Queue** — a support group the ticket belongs to. `code` (stable string, e.g. `RTL-SUPPORT`), `name`, `timezone` (IANA), `active`. Ownership: PulseTickets. Queue membership is what makes a ticket in-or-out of the review; other queues exist only to host decoy rows and must be visible on the ticket record so a queue mismatch is detectable. (Zendesk analog: `group_id` on the ticket; code is a Kestrel adaptation.)
   - **Agent** — support agent. `agent_id` (stable, e.g. `AG-118`), `name` (display, **not unique**), `queue_code` (primary queue). Relationships: assigned to many tickets. Two distinct agents may share the same display name in different queues; therefore joins must use `agent_id` or the ticket's `queue_code`, never the name. (Zendesk analog: `assignee_id` integer; roster names are fixture data.)
   - **Ticket** — the case record. Consequential fields:
     - `case_ref` — stable business identifier shared across SupportPulse, e.g. `KO-51842` (Kestrel adaptation; Zendesk has an integer `id`, with `external_id` as the free-string analog).
     - `queue_code` — owning queue (`RTL-SUPPORT` for the reviewed queue).
     - `agent_id`, `agent_name` — assignee; `agent_name` is denormalised for display only.
     - `status` — one of the closed catalog `closed | pending | cancelled | reopened` (shared vocabulary, fixed by the brief; adaptation of Zendesk's `status` field, see rule mapping in §5).
     - `closed_at` — RFC 3339 UTC timestamp of the most recent closure; **null when the case has never been closed** (pending). A reopened case **retains** its original `closed_at`. (Zendesk analog: `solved_at` in Ticket Metrics plus the audit status-change event; Zendesk has no single `closed_at` field on the ticket object — this is a local consolidation.)
     - `cancelled_at`, `cancelled_by` — set only when `status = cancelled`; terminal. `closed_at` stays null for cancelled cases.
     - `created_at`, `updated_at` — RFC 3339 UTC; `updated_at` doubles as the ticket revision for readback/version comparison.
     - `subject`, `requester_name`, `channel` (`email | phone | chat | web`) — descriptive context, useful for exception notes ("a customer reply returned the case to the queue").
     - `reopen_events` — ordered list (may be empty). Each event: `event_id`, `occurred_at` (RFC 3339 UTC), `previous_status`, `new_status`, `actor_type` (`requester | agent`), `channel`, optional `note`. Incomplete pending/never-closed cases have no reopen events.
     - `reopens_count` — integer derived count, `len(reopen_events)` (Zendesk analog: the `reopens` integer in Ticket Metrics; documented as a count, so keep it derived and never operator-entered).
     - Ownership: PulseTickets owns identity, status, cancellation and reopen facts. No other member may assert them.

4. **Tools** (capabilities; local names/signatures/envelopes are Draft's)
   - **List tickets with filters** — verified analogs: `GET /api/v2/tickets` (paginated list) and `GET /api/v2/search.json?query=type:ticket …` (filter query syntax such as `status<closed`, group/date qualifiers). Information requirements: optional `queue_code` (default/normal case `RTL-SUPPORT`), optional closure-window `closed_from`/`closed_to` (RFC 3339, evaluated in the queue's timezone), optional `status` set, page size + cursor. Effect: returns ticket summaries plus pagination metadata and total where available; must **not** silently drop reopened cases whose `closed_at` sits in the window (see §5). Refusals: unknown queue code or malformed window → explicit error, no partial "everything" fallback.
   - **Get one ticket** — verified analog: `GET /api/v2/tickets/{id}`. Accepts `case_ref` or numeric id; returns the full entity in §3 including `status`, `closed_at`, `cancelled_at`, `reopen_events`, `updated_at`. Necessary for turning a spreadsheet ID into an authoritative identity and for the final "KO-51842 still closed, no reopen event" readback. Unknown ref → not-found error naming the ref (never a synthesized record).
   - **Get ticket history / events** — verified analog: `GET /api/v2/tickets/{ticket_id}/audits`, where a status transition appears as an event of type `Change` with `field_name: "status"` carrying previous and new values, alongside `Comment` events (`public` flag, `author_id`). Purpose: show that a reopen is a customer reply that moved the case out of `closed`, its timestamp relative to `closed_at`, and who/what caused it. Optional filters: event types, since-time. Read-only; also retrievable for closed/terminal cases (reference-only).
   - **Bulk read by reference list** — verified analog: `GET /api/v2/tickets/show_many?ids=…` (documented cap of 100 ids per call). Information requirement: a list of `case_ref`s taken from the Week 28 block. Effect: returns found tickets **and an explicit `not_found` collection** so a stale, mistyped or foreign ID in the grid is visible rather than silently omitted; used to reconcile the score block's ID column against PulseTickets in one pass.
   - **Record inbound customer reply (optional, narrow write — decision for Draft)** — verified behaviour: in Zendesk a requester's public comment moves a resolved ticket back to `open`, and Explore counts that as a reopen; there is no "reopen endpoint", the state change is the reopen. Required inputs: `case_ref`, message text, `occurred_at` (RFC 3339, not later than the member's current time), channel. Effects: appends a `reopen_event`, sets `status = reopened`, advances `updated_at`, leaves `closed_at` untouched, increments `reopens_count`. Refusals: unknown ref; a case not currently `closed` (pending/cancelled/reopened) with a reason; `occurred_at` earlier than `closed_at` or in the future; queue not `RTL-SUPPORT` unless explicitly targeted. **Conflict to resolve in Draft:** the member responsibility says "read-only for this workflow", yet the brief's alternate path requires an event to *appear* in PulseTickets ("If PulseTickets records a reopen event on KO-51842 after its closure"). Either include this one bounded recorder (grounded above, and the customer is a record the operator acts on, not a caller with permissions), or drop the tool and treat the alternate path as a sealed later state supplied by scenario data. Do not add both.
   - Explicitly excluded: agent/queue admin CRUD, satisfaction ratings, arbitrary ticket updates, and any per-queue aggregate that would hand the analyst the eligible denominator in one call (eligibility derivation stays with the operator).

5. **State & Rules**
   - **Status model (adaptation, brief-fixed catalog).** `closed | pending | cancelled | reopened` only. Mapping note for source fidelity: Zendesk's native `solved`→`closed` here (reopenable by customer reply), while Zendesk's own `closed` is terminal and requester comments spawn a follow-up ticket; Zendesk also allows custom statuses inside status categories — Kestrel's four words are the whole catalog and must not be extended. State shape: `pending` has `closed_at = null`; `cancelled` has `cancelled_at` set and `closed_at = null`; `closed` has `closed_at` set and zero reopen events after it; `reopened` has `closed_at` set **and** at least one reopen event with `occurred_at > closed_at`.
   - **Eligibility (the workflow's core rule, fixed by the brief).** A case counts only if, at read time: (a) `status = closed`; (b) `closed_at` falls inside the Week 28 window; (c) no reopen event has `occurred_at > closed_at`. Window: `2026-07-06T00:00:00` through `2026-07-12T23:59:59` **America/Denver** (MDT = UTC−6 in July 2026 per the IANA tz database), i.e. `2026-07-06T06:00:00Z` ≤ `closed_at` ≤ `2026-07-13T05:59:59Z`; both endpoints inclusive as stated in the brief. Pending and cancelled cases are never eligible regardless of any other attribute.
   - **Why the status filter alone is not enough (grounded, and the reason reopen events are mandatory).** Zendesk retains `solved_at` after a requester reply reopens the case, so a "closed between X and Y" filter still returns reopened cases; Explore computes `Reopens` from those updates. PulseTickets therefore keeps `closed_at` on reopened cases and exposes the events, so the listing alone can neither be trusted as the eligible set nor be "fixed" by the member.
   - **Cancellation authority.** Only PulseTickets may state `cancelled`; a status word in the score block or a mailbox line cannot override it. Cancellation is terminal for this workflow: a cancelled case never acquires a closure, is never eligible, and (if the optional recorder exists) cannot be reopened.
   - **Reopen transition and time constraints.** A reopen is caused by an inbound requester reply to a `closed` case; `occurred_at` must be ≥ `closed_at` and ≤ the member's current time (opening instant `2026-07-20T14:00:00Z`). No clock skew, no future-reply tolerance, no backdating earlier than closure. Only one reopen per closure; a second reply against an already-`reopened` case is refused rather than duplicating the event. A reopen before the *latest* closure (case re-closed later) is not a disqualifier for a closure that itself falls in a later window — the rule is "no reopen after **that** closure", so compare against `closed_at`, not against "any reopens".
   - **Mistaken-target and correction path.** Acting on the wrong reference is the realistic error here (e.g. a decoy ID belonging to another queue). Refuse writes whose ref is unknown, belongs to another queue, or is not `closed`, and return the case's identity (`case_ref`, `queue_code`, `agent_name`, `status`) so the mis-target is visible. If a wrong-but-real `RTL-SUPPORT` case is reopened, there is no silent undo: the case stays `reopened`, drops out of both denominators, and the analyst must (i) state it in the exception notes, (ii) record the reply on the correct case if one exists, and (iii) republish. Retirement path for a bad event is a superseding status transition (re-closure, which is outside this member's surface) — do not offer event deletion.
   - **Readback / non-interference.** Every read returns the record as of `updated_at`; the verification pass must show KO-51842 still `closed` with `reopens_count = 0`, pending/cancelled rows unchanged, and window-boundary cases (week 27 and week 29 closures) still outside. Ticket facts are read-only for this workflow: no tool may recompute, average, or re-derive downstream figures, and no caller assertion may contradict a recorded status, closure or reopen event.
   - **Opening state alignment.** All records predate `2026-07-20T14:00:00Z`; no reopen event exists at opening (the alternate path is created later, if at all); nothing in PulseTickets depends on the grid, mailbox or channel having been written.
   - Unresolved: the exact previous-value attribute name on a Zendesk `Change` audit event (documented in the Ticket Audits reference; older payloads differ) — Draft should treat the audit shape as a case-level event, not copy a literal key blindly.

6. **Reference Data**
   - **Queues** (needed by the listing scope filter and to disqualify decoys): `RTL-SUPPORT` — Retail Support, `America/Denver`; `PRO-SUPPORT` — Pro & Team Sales Support, `America/Denver`; `RET-SUPPORT` — Returns & Warranty, `America/Denver`. Only `RTL-SUPPORT` is in the review.
   - **Agents** (needed to detect that a same display name is a different person in another queue): `AG-118` Marisol Vega, RTL-SUPPORT; `AG-142` Theo Okafor, RTL-SUPPORT; `AG-207` Theo Okafor, PRO-SUPPORT (same name, different person); `AG-233` Priya Raman, RET-SUPPORT. Agent identities, not names, must be what joins resolve to.
   - **Status catalog** (closed, unchanged): `closed`, `pending`, `cancelled`, `reopened`, with the semantic rules in §5.
   - **Reopen source values** (closed catalog for event `actor_type`/`channel`): `requester` via `email | phone | chat | web`; `agent` only as an explicit escalation event if Draft models it, otherwise omit `agent` entirely rather than leaving a dead value.
   - **Representative opening fixture** (Kestrel scenario data, not vendor facts; the grid/mail/channel members must mirror these IDs — one-to-one with the Week 28 block). Anchor row is fixed: `KO-51842`, RTL-SUPPORT, Marisol Vega (AG-118), `closed`, `closed_at 2026-07-09T16:42:00Z`, no reopen events. Suggested supporting rows, extendable only in ID-consistent fashion: `KO-51830` (AG-118, closed `2026-07-06T15:05:00Z`), `KO-51855` (AG-142, closed `2026-07-10T21:18:00Z`), `KO-51861` (AG-118, closed `2026-07-12T22:47:00Z`) — all eligible; `KO-51874` (AG-142, closed `2026-07-08T19:03:00Z`, reopened `2026-07-10T14:26:00Z` by requester email, `status reopened`) — ineligible despite an in-window closure; `KO-51889` (AG-118, `pending`, `closed_at null`); `KO-51893` (AG-142, `cancelled`, `cancelled_at 2026-07-11T18:12:00Z`); `KO-51836` (AG-118, closed `2026-07-02T20:10:00Z`, week 27 boundary); `KO-51868` (AG-142, closed `2026-07-13T15:40:00Z`, week 29 boundary); `KO-51902` (PRO-SUPPORT, AG-207 Theo Okafor, closed `2026-07-09T18:20:00Z`) — the same-name, wrong-queue decoy. The grid's blank-survey row and genuine-QA-0 row must each be one of the *eligible* IDs above; which one is Draft's cross-member decision, not a PulseTickets fact. Surveys/QA values are not PulseTickets data at all.

7. **Response Examples**
   Source shapes below are Zendesk Support API v2 documentation forms (Tickets, Ticket Audits, Ticket Metrics, Show Many / Search & List Tickets), filled with Kestrel fixture values for illustration only. Zendesk numeric `id` stands in for `case_ref`; the `KO-` prefix is a local adaptation.

   Ticket (`GET /api/v2/tickets/{id}`) — consequential fields only; most string fields are nullable and absent fields are omitted by Zendesk rather than sent as null (`assignee_id` may be null on unassigned tickets; `status` is always present):
   ```json
   {
     "ticket": {
       "id": 51842,
       "external_id": "KO-51842",
       "status": "closed",
       "subject": "Trailhead 45L pack — sternum buckle replacement",
       "created_at": "2026-07-07T14:12:09Z",
       "updated_at": "2026-07-09T16:42:31Z",
       "assignee_id": 118,
       "group_id": 360001,
       "tags": ["retail_support", "warranty_parts"]
     }
   }
   ```

   Ticket metrics (`GET /api/v2/tickets/{id}/metrics`) — the reopen counter and the resolution timestamp that PulseTickets consolidates into `reopens_count` / `closed_at`; `*_in_minutes` values are nested `{calendar, business}` objects. Field set per the Ticket Metrics reference; treat `reopens` as authoritative only as a count, with per-event detail coming from audits:
   ```json
   {
     "ticket_metric": {
       "ticket_id": 51842,
       "reopens": 0,
       "created_at": "2026-07-07T14:12:09Z",
       "assigned_at": "2026-07-07T14:20:02Z",
       "solved_at": "2026-07-09T16:42:31Z",
       "updated_at": "2026-07-09T16:42:31Z"
     }
   }
   ```

   Reopen evidence (`GET /api/v2/tickets/{id}/audits`, abridged for `KO-51874`) — a status `Change` event plus the public requester `Comment` that caused it. The previous-value key on `Change` events is documented but has varied across payload generations, so Draft should model the event semantically rather than pin an unverified literal key:
   ```json
   {
     "audits": [
       {
         "id": 918273,
         "ticket_id": 51874,
         "created_at": "2026-07-10T14:26:11Z",
         "author_id": 9912001,
         "events": [
           { "id": 771002, "type": "Comment", "public": true,
             "body": "Buckle still slipping after the swap — any update?", "author_id": 9912001 },
           { "id": 771001, "type": "Change", "field_name": "status",
             "previous_value": "closed", "value": "open" }
         ]
       }
     ]
   }
   ```

   Bulk lookup (`GET /api/v2/tickets/show_many?ids=…`) returns a `tickets` array; **ids with no match are simply absent**, which is exactly why PulseTickets must surface `not_found` explicitly instead of letting a stale grid ID vanish. Lists/searches carry pagination metadata (`count`, `next_page`, cursor/link objects; search responses use a `results` array). Local record envelope, list envelope, pagination and error JSON remain Draft's design; no verified error/refusal shape is claimed here, and no eligibility/derived summary response is proposed — that derivation belongs to the operator and to PulseScoreGrid, not to this member.