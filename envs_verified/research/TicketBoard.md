## 1. Direction

**TicketBoard** — the support-queue system of record for Palmetto Process Supply (Charleston, SC) in the HelpDesk ecosystem: the queue lead and assigned agents turn a MailRoom conversation reference into a numbered ticket with its own owner, priority, tags, status and business-hour next-response deadline, cite published AnswerLibrary versions, hand the technical question to a specialist, record the reply that MailRoom actually delivered, and reopen on new inbound evidence. It fills the queue-of-record gap: no existing environment owns ticket numbering, ownership, priority and response deadlines while explicitly *not* sending customer email or owning diagnosis.

## 2. Overview

One signed-in operator (a support agent or the queue lead) works a new inbound customer message about a failed replacement part. The operator carries opaque external references — CustomerDirectory organization/account/contact, MailRoom conversation and original message, AnswerLibrary answer and version, later a SpecialistDesk resolution — and TicketBoard keeps its **own** ticket number, comment thread, audit events and deadline clock, never joining records silently. Primary source for the ticket record contract, status/priority vocabularies, note-vs-reply distinction, search filters and business-hour SLA deadlines is the **Freshdesk API v2** documentation (Tickets, Conversations, Notes/Replies, Search & Filter Tickets endpoints) plus Freshdesk's admin documentation on **SLA policies and business hours**. No vendor endpoint is reproduced here: this is a single-operator simulator that adopts Freshdesk's documented record semantics and business-hour deadline model (see §7 for the verified-shape caveat).

Scope: ticket creation from a conversation, ownership/queue, priority, tags, internal comments, answer citation, specialist handoff, recorded delivered response, resolution/closure, reopen on new evidence, reference corrections, and an append-only event trail. Excluded: sending or recalling email (MailRoom), delivery-receipt ownership (MailRoom), technical diagnosis, evidence and customer-safe resolution text (SpecialistDesk), customer master maintenance (CustomerDirectory), answer authoring/publication (AnswerLibrary), and any cross-system lookup or webhook — the operator supplies every peer reference as an opaque string.

## 3. Entities

**Ticket** (local record, own identifier `ticket_number`, e.g. `TB-2026-0419`; separate from conversation, message, answer, resolution, account and contact identifiers, which are never assumed equal).
- Required at creation: `subject`, external `organization_ref`, `account_ref`, `contact_ref`, `conversation_ref`, `original_message_ref`, and `message_received_at` (the inbound instant MailRoom recorded, ISO-8601 with offset; must not be in the future relative to `current_time`).
- Status (`status_code`): Freshdesk's documented closed set — `2 Open`, `3 Pending`, `4 Resolved`, `5 Closed` (numerals preserved; Draft may expose labels). New tickets are `2 Open`.
- Priority (`priority_code`): Freshdesk's documented closed set — `1 Low`, `2 Medium`, `3 High`, `4 Urgent`. Priority is required from the caller rather than defaulted, because the source default for an omitted priority is not verified.
- Ownership: `responder_ref` (assigned agent or specialist, opaque), `group_ref` (queue), `assigned_at`. Freshdesk distinguishes the requester (contact) from the responder (agent) — here the requester is replaced by the external `contact_ref`, which is a documented **adaptation**, not vendor behavior.
- Classification: `tags` (array of lowercase strings; Freshdesk tags are plain strings, spaces conventionally replaced with underscores), `type` (optional, e.g. `Question`/`Incident`/`Problem`).
- Deadlines: `next_response_due_at` (ISO-8601 instant) plus `response_stage` (`first_response` | `follow_up` | `waiting_on_customer` | `resolved`), `clock_started_at`, and read-time flags `first_response_overdue` / `response_overdue` (the analogue of Freshdesk's `fr_escalated` / `is_escalated`, computed not stored).
- Response statistics (Freshdesk `stats`-style, derived from events): `first_responded_at`, `last_agent_response_at`, `last_customer_message_at`, `resolved_at`, `closed_at`, `reopen_count`, `response_count`, `pending_since`.
- Referenced-but-not-owned: `cited_answer_versions` (answer ref + version pairs), `specialist_assignments` (specialist ref, question, assigned_at), `recorded_responses` (see below).

**TicketComment** — internal thread entry owned by TicketBoard: `comment_id`, `ticket_number`, `author_ref`, `body`, `visibility` (`internal` closed set; comments are Freshdesk-style private notes, `private: true`, `incoming: false`), `created_at`, optional `cited_answer_version`, optional `attachment` reference. TicketBoard never creates a public reply; the customer-facing reply is a MailRoom message.

**RecordedResponse** — the local record that a customer-facing reply exists and was delivered: `response_id`, `ticket_number`, `conversation_ref`, `outbound_message_ref` (MailRoom), `delivery_receipt_ref` (MailRoom), `recipient_contact_ref` (the named contact the receipt shows), optional `resolution_ref` (SpecialistDesk) and `resolution_summary`, `recorded_at`, `status_after`, `superseded_by` (for corrections). TicketBoard stores references only; it never creates the message or the receipt.

**TicketEvent** — append-only audit: `event_id`, `ticket_number`, `event_type` (created, conversation_linked, priority_changed, owner_changed, tags_changed, comment_added, answer_cited, specialist_assigned, response_recorded, response_corrected, reopened, resolved, closed, references_corrected), `occurred_at`, `actor_ref`, before/after values, `reason`. Prior values remain readable after correction (the analogue of Freshdesk ticket conversations/audit trail).

## 4. Tools

Source endpoints named below are Freshdesk API v2 operations whose *semantics* are adopted; local names, arguments and envelopes are Draft's.

**Discovery / readback**
- Reference data (statuses, priorities, priority targets in business hours, business calendar, queue and tag catalogs) — grounded in Freshdesk's ticket field enumerations and SLA/business-hour configuration. Needed before creating or re-prioritising a ticket.
- List/search tickets — Freshdesk's documented filter/search capabilities (`/api/v2/tickets?filter=`, `/api/v2/search/tickets?query="status:2 AND priority:4"`, filterable by status, priority, responder/agent, requester, company, tag, `due_by`/`fr_due_by` ranges). Local needs: open-ticket check by `account_ref`, `contact_ref`, `conversation_ref` and tags; queue views by owner/queue/status; overdue and due-before filters; pagination.
- Get ticket — full local record incl. external refs, ownership, tags, stage, due, derived overdue flags, stats, reopen count, cited answers, latest recorded response.
- List ticket events — audit trail for one ticket, ordered by `occurred_at`.

**Lifecycle writes**
- Create ticket — inputs per §3; effects: allocates `ticket_number`, sets `2 Open`, computes `next_response_due_at` from `message_received_at` with the priority's first-response target, records `created` event, accepts optional `tags`, `type`, `group_ref`, `responder_ref`, and initial `cited_answer_versions`. Refuses when a required external ref is missing, when `message_received_at` is later than `current_time`, or when the same `conversation_ref` + `original_message_ref` is already on a non-closed ticket (duplicate guard, simulator rule).
- Link conversation — attaches an additional `conversation_ref`/`original_message_ref` pair (second thread found by search) to an existing ticket; idempotent per pair; recorded as an event.
- Assign ticket — sets `responder_ref` and/or `group_ref` with `reason`; records `owner_changed` and `assigned_at`; does not alter status or priority. Freshdesk assignment semantics (`responder_id`, `group_id`) apply; ownership changes are the queue lead's or assigned agent's action (in this single-operator desk, the actor is recorded, not enforced).
- Assign specialist — records a specialist handoff on the same ticket number: `specialist_ref`, `question`, optional `cited_answer_versions`, optional `group_ref` change; effect: specialist becomes `responder_ref`, ticket stays `2 Open`, `specialist_assigned` event. The ticket number is the only thing SpecialistDesk receives; TicketBoard never writes diagnosis or resolution text.
- Set priority — changes `priority_code` with `reason`; recomputes `next_response_due_at` from the unchanged `clock_started_at` using the new priority's target for the current `response_stage`; already-recorded responses and their measured times are untouched.
- Update tags — add/remove tags with reason; normalises to lowercase/underscore; unknown tags are allowed but flagged against the tag catalog (Freshdesk tags are free-form strings).
- Add comment — internal note on the ticket (author, body, optional cited answer version); never a customer-facing message.
- Record customer response — the core handoff back from MailRoom: inputs `conversation_ref`, `outbound_message_ref`, `delivery_receipt_ref`, `recipient_contact_ref`, optional `resolution_ref`, `resolution_summary`, and `status_after` (`3 Pending` or `4 Resolved`). Effects: creates a `RecordedResponse`, sets `first_responded_at`/`last_agent_response_at` if first, moves status, recomputes the clock (Pending → `waiting_on_customer`, `next_response_due_at` cleared; Resolved → `resolved`, clock stopped, `resolved_at` set). Refusals: conversation not linked to this ticket; `recipient_contact_ref` ≠ ticket `contact_ref` (the operator must verify who received the reply — simulator guardrail); missing receipt reference; ticket already `5 Closed`.
- Correct response record — replaces the message/receipt/recipient references or the `status_after` of an existing `RecordedResponse` (wrong receipt picked, wrong contact named), superseding rather than deleting the original; re-derives stats and clock from the corrected facts.
- Reopen ticket — records new inbound evidence: `conversation_ref`, `inbound_message_ref`, `received_at`, optional new `responder_ref`/`priority_code`, `reason`. Effects: status → `2 Open`, `reopen_count += 1`, `last_customer_message_at = received_at`, `response_stage = follow_up`, `clock_started_at = received_at`, `next_response_due_at` recomputed with the priority's next-response target. Refuses when `received_at` is not later than the last recorded agent response or last event (a caller assertion cannot contradict the recorded trail), or when the conversation is not linked to the ticket.
- Resolve ticket — sets `4 Resolved` with `resolution_summary` and optional `resolution_ref`/cited answer versions; stops the clock; requires at least one `RecordedResponse` on the ticket.
- Close ticket — terminal `5 Closed` from `4 Resolved` only, with `reason`; no further responses or priority changes are accepted.

## 5. State & Rules

**Status lifecycle (Freshdesk status model).** `2 Open` → `3 Pending` (agent reply delivered, waiting on customer) or `4 Resolved` (resolution recorded) → `5 Closed`. `3 Pending` → `2 Open` on new inbound evidence. `4 Resolved` reopens to `2 Open` on new inbound evidence from the ticket's contact (Freshdesk reopens a resolved ticket when the requester replies; the workflow brief requires this path). `5 Closed` is terminal for this desk; reopening a closed ticket needs an explicit `reopen_ticket` with the new inbound message reference and reason, recorded as a separate event — a labelled simulator choice, not asserted vendor behavior.

**Business-hour deadline computation (Freshdesk SLA/business-hours model; targets are simulator configuration).** Support calendar: Monday–Friday 08:00–18:00 America/New_York (EDT, UTC−4 on 20 July 2026); no holidays are configured for July 2026. Ten business hours per working day. `next_response_due_at` = `clock_started_at` advanced by the priority's target business hours, skipping non-working time and weekends. If `clock_started_at` falls outside business hours, the clock starts at the next business-hour opening (Saturday/Sunday messages start Monday 08:00). A response recorded exactly at the due instant counts as met; a deadline is `overdue` only when `current_time` is strictly past it with no qualifying response. Worked examples from `current_time` = Monday 20 July 2026 10:00 EDT: High (2 BH first response) → 12:00 EDT; Urgent (1 BH) → 11:00 EDT; Medium (4 BH) → 14:00 EDT; Low (8 BH) → Tuesday 21 July 10:00 EDT.

**Which target applies.** `first_response` stage uses the priority's first-response target; after a reopen, `follow_up` uses the next-response target (Freshdesk SLA policies expose first-response and next-response metrics separately). While `waiting_on_customer` (`3 Pending`) no deadline is due — the clock is paused, matching Freshdesk's pausing of SLA timers while a ticket is Pending (documented behavior; exact pause rules per metric are configured in Freshdesk, so the simulator states one rule).

**Priority changes.** A priority change re-derives `next_response_due_at` from the unchanged `clock_started_at` with the new target. Whether Freshdesk recalculates an existing SLA deadline on priority change is **unverified**; this recomputation is a simulator choice, and a deadline that already lapsed stays visible through its event history.

**Evidence and authority.** Every consequential field change carries `actor_ref` and `reason`. The `RecordedResponse` must cite MailRoom's `outbound_message_ref` and `delivery_receipt_ref` and name the contact the receipt shows; the desk refuses a receipt naming a different contact than the ticket's `contact_ref`. TicketBoard never claims a message was sent — it only asserts that a sent message was recorded against the ticket. A specialist assignment never carries diagnosis text into TicketBoard; only the reference and the customer-safe summary the agent chooses to record.

**Correction coverage.** (a) Mistaken identity/references: `correct_ticket_references` fixes a mis-keyed organization/account/contact/conversation reference, keeping the ticket number and appending before/after values. (b) Mistaken priority/tags: `set_priority` / `update_tags` with reason. (c) Mistaken response record: `correct_response_record` supersedes the bad receipt/message/recipient reference and re-derives stats. (d) Wrong inbound timestamp or premature reopen: `reopen_ticket` refuses times not later than the recorded trail; the agent must correct via a fresh event rather than backdating. (e) No outbound drafts exist in TicketBoard — the reply is MailRoom's; a reply that was already delivered cannot be unsent here, only superseded by a corrected response record plus a MailRoom follow-up. (f) Immutable source evidence (a MailRoom message, an AnswerLibrary version, a SpecialistDesk resolution) is never edited by TicketBoard; a replacement is referenced by a new reference/version and the old one retired from `cited_answer_versions` by supersession.

**Scope guards.** No customer email, no delivery-receipt creation, no diagnosis or resolution authoring, no customer-master edits, no answer publication, no cross-system fetch: external references are opaque strings supplied by the operator and are not validated against their owners.

## 6. Reference Data

**Priority catalog with business-hour targets** (closed, Freshdesk priority numerals preserved; target values are simulator configuration, not vendor defaults):

| priority_code | label | first_response_bh | next_response_bh |
|---|---|---|---|
| 1 | Low | 8 | 12 |
| 2 | Medium | 4 | 8 |
| 3 | High | 2 | 4 |
| 4 | Urgent | 1 | 2 |

**Status catalog** (closed, Freshdesk numerals): 2 Open, 3 Pending, 4 Resolved, 5 Closed. Also needed: allowed transitions per §5.

**Support calendar**: Mon–Fri 08:00–18:00 America/New_York, 10 business hours/day, no holidays in the July 2026 window. Required by every due computation.

**Queue/group catalog** (prerequisite, mutable local data): e.g. `Tier 1 Support`, `Technical Escalations`, `Accounts`. Used by `assign_ticket`/`assign_specialist`.

**Tag catalog** (open list with suggestions; Freshdesk tags are free-form): e.g. `replacement-part`, `valve`, `warranty`, `shipping`, `specialist-review`. Used for the open-ticket check and queue views.

**External reference prerequisites** (illustrative only, supplied by peers, not owned here): an organization reference, an account reference, a contact reference from CustomerDirectory; a conversation identifier and original message identifier from MailRoom; an answer reference plus version from AnswerLibrary; a ticket number handed to SpecialistDesk and a resolution reference returned. The opening state must include **at least one older open ticket on the same account** (shared fact) plus, ideally, one closed ticket from June 2026 so past-ticket search returns something; these are local fixtures, and the shared brief fixes no values for them. TicketBoard cannot and must not derive one reference from another.

## 7. Response Examples

Verified-source caveat: this run had no network access, so no response was fetched live. The shape below is reconstructed from the Freshdesk API v2 **ticket schema** (field names and enumerations as documented in the Tickets, Conversations, Notes/Replies and Search endpoints); the *values* are illustrative, and the local TicketBoard envelope, pagination block and error body are Draft's to design. Freshdesk also returns `cc_emails`, `custom_fields`, `source`, `spam`, `sla_policy_id`, `association_type` and `stats` on tickets; the trimmed set below covers only fields this member's contract uses.

```json
{
  "id": 10419,
  "subject": "Replacement valve leaking on arrival",
  "status": 2,
  "priority": 3,
  "type": "Question",
  "requester_id": "<contact_ref>",
  "responder_id": "<agent_ref>",
  "group_id": "<queue_ref>",
  "tags": ["replacement-part", "valve"],
  "fr_due_by": "2026-07-20T12:00:00-04:00",
  "due_by": "2026-07-20T18:00:00-04:00",
  "fr_escalated": false,
  "is_escalated": false,
  "created_at": "2026-07-20T10:00:00-04:00",
  "updated_at": "2026-07-20T10:00:00-04:00",
  "stats": {
    "agent_responded_at": null,
    "requester_responded_at": null,
    "first_responded_at": null,
    "status_updated_at": "2026-07-20T10:00:00-04:00",
    "reopened_at": null,
    "resolved_at": null,
    "pending_since": null
  }
}
```

Documented operation-specific differences to preserve: `requester_id`/`responder_id` are the vendor's contact/agent ids (adapted here to opaque external refs); `fr_due_by` and `due_by` are ISO-8601 timestamps computed from the SLA policy and business hours and are `null` when no policy applies; `stats` sub-fields are `null` until the corresponding event occurs. Freshdesk distinguishes a **note** (`private: true` by default, no email) from a **reply** (sends email) — TicketBoard only models the note side, because MailRoom owns the outbound message; the local `RecordedResponse` object has no vendor counterpart and is a documented simulator construct.

**Marked unknowns for Draft**: Freshdesk's default priority when omitted; whether a priority change recalculates an existing SLA due time; per-metric pause rules while Pending; maximum tags per ticket; exact search-filter grammar beyond the documented `status:`/`priority:`/`tag:`/agent/requester/date forms.