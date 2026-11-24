1. **Direction**
MailRoom — the support correspondence console for Palmetto Process Supply (Charleston, SC) where one support agent/operations lead works inbound and outbound customer email: finding past threads by sender, preserving the original message, threading replies by RFC 5322 headers, tagging, sending replies against a named contact and recording delivery receipts. It fills the correspondence gap implied by CustomerDirectory (customer context exists, but no system owns the actual mail thread, message identity or delivery evidence).

2. **Overview**
Operator: a signed-in support agent (also used by the correspondence operations lead) at Palmetto Process Supply. Two connected workflows: (a) locate the account's earlier correspondence and the new inbound "failed replacement part" message, record the customer's original message, reply in that same thread and obtain a delivery receipt naming the contact; (b) when the customer answers with new evidence, record the new inbound message in the same conversation, which reopens it so TicketBoard can re-open its case, and resend an earlier reply that bounced to a corrected address.
Business basis: no single vendor product is specified, so the console is grounded in the documented semantics of real mail/support APIs — Gmail API v1 `users.threads`/`users.messages`, Microsoft Graph `message` resource, Postmark message/bounce APIs and inbound/outbound webhooks, SendGrid Event Webhook categories, and RFC 5322 (message identity and threading) and RFC 3464 (delivery status notifications). These are evidence for behaviour and field semantics only; local envelopes, identifiers and status catalogues are simulator choices for Draft.
Scope: conversations, messages, reply drafts, tags, delivery receipts, external customer references recorded on a conversation, and audit events. Exclusions: no customer-master profiles (CustomerDirectory owns organization/account/contact), no ticket number, owner, priority or next-response due (TicketBoard), no published answers (AnswerLibrary), no diagnosis or private internal notes (SpecialistDesk). MailRoom never sends a real email; outbound dispatch and receipts are simulated.

3. **Entities**

**Conversation** — one customer correspondence thread; the record the agent carries to TicketBoard.
- `conversation_reference` — MailRoom's own thread identifier, distinct from every message identifier and from all external customer references (Gmail `threadId` and Graph `conversationId` are provider-scoped equivalents, RFC 5322 gives no thread id at all).
- `subject_normalised` — subject with `Re:`/`Fwd:` prefixes stripped; display-only, never the threading key.
- `status` — local correspondence state (e.g. open / awaiting customer / closed); changed by inbound and outbound events and by an explicit status tool, not by ticket state.
- `channel` — email in the opening data; catalog-driven.
- `participants` — observed header addresses (name + address) with direction; addresses are message evidence, not customer identifiers.
- External references recorded by the agent, each separate and independently correctable: `organization_reference`, `account_reference`, `contact_reference` (CustomerDirectory); optionally one opaque `case_reference` supplied by the agent for cross-reference (MailRoom never interprets or maintains ticket status/owner/priority).
- `tags` — operator-applied labels (Postmark "tag" / SendGrid "category" analogue).
- `original_message_reference`, `latest_message_reference`, `first_received_at`, `last_message_at`, `inbound_message_count`, `outbound_message_count`, `created_at`, `updated_at`.

**Message** — one inbound or outbound email inside a conversation; immutable once recorded except through the correction/void tools.
- `message_reference` — MailRoom's identifier, never equal to `conversation_reference`.
- `internet_message_id` — the RFC 5322 `Message-ID` header value as received (angle-bracketed, globally unique per message per RFC 5322 §3.6.4); absent on some inbound mail and on drafts, so nullable.
- `in_reply_to_message_id`, `references_message_ids[]` — RFC 5322 threading headers, nullable.
- `direction` — inbound | outbound.
- `from` (name, address), `to[]`, `cc[]`, `bcc[]` (address + optional display name); `reply_to[]` nullable.
- `subject_as_received`, `body_text`, `body_html` (nullable), `attachment_metadata[]` (filename, content_type, size_bytes, sha256 — metadata only; MailRoom is not a file store).
- `received_at` (inbound) / `sent_at` (outbound), UTC ISO-8601; `recorded_at`.
- `delivery_state` for outbound only: accepted → delivered | bounced | deferred | failed (plus complaint), derived from receipts; inbound messages carry no delivery state.
- `status` — active | corrected | void, so a wrongly recorded message stays readable.

**ReplyDraft** — an unsent outbound reply: `draft_reference`, `conversation_reference`, `in_reply_to_message_reference`, recipients with `contact_reference` per named recipient, subject, body, `created_at`, `updated_at`, `status` (draft | discarded | sent), `sent_message_reference` once sent.

**DeliveryReceipt** — per-recipient delivery evidence for one outbound message, the object the agent carries back to TicketBoard.
- `receipt_reference`, `message_reference`, `conversation_reference`, `attempt_number`.
- `recipient_address`, `recipient_contact_reference` (external CustomerDirectory reference — this is how "which named contact received the response" is verified), `recipient_display_name` nullable.
- `status` — accepted | delivered | deferred | bounced | failed | complaint (local catalogue mapped to Postmark event types and SendGrid `event` values).
- `dsn_action` (delivered | failed | delayed | relayed), `dsn_status_code` (e.g. `5.1.1`, `4.2.2`, `5.2.2`), `diagnostic_code` (e.g. `smtp; 550 5.1.1 unknown recipient`), `remote_mta` — modelled on RFC 3464 §2.3 per-recipient fields.
- `occurred_at` (when the MTA event happened), `recorded_at`, `source` (simulated), `status` (active | corrected | superseded), `superseded_by_receipt_reference`, correction reason code/note.

**ConversationEvent** — append-only audit row (`event_reference`, `conversation_reference`, optional `message_reference`/`receipt_reference`, `event_type`, `occurred_at`, `actor`, `detail`) covering message recorded, draft created/updated/discarded, reply sent, receipt recorded/corrected, tag added/removed, external references recorded/corrected, message corrected/voided, conversation closed/reopened.

4. **Tools**
Capabilities the member needs (local names, arguments and envelopes are Draft's). Every write is scoped to the signed-in operator.

Discovery / readback
- **Reference data** — channel catalogue, direction, conversation status, delivery status catalogue with DSN mapping, tag catalogue, time zone America/New_York and support hours 08:00–18:00 Mon–Fri, plus the current instant (must equal 2026-07-20T14:00:00+00:00) and the address of the signed-in operator.
- **Search conversations** — by sender/recipient address, subject words, `contact_reference`, `account_reference`, `organization_reference`, `case_reference`, tag, status, message date range, and "has an unanswered inbound message"; paginated. This is the past-message search the agent runs after resolving the sender address in CustomerDirectory; the address is a search aid, not an identifier.
- **Get conversation** — the full thread: identifiers, participants, recorded external references, tags, status, messages in received/sent order with their own identifiers and RFC 5322 linkage, per-message delivery state, receipt rows, and the audit trail.
- **Get message** — one message with headers, body, attachment metadata, its conversation and its receipts; used to confirm the original message identifier quoted to TicketBoard.
- **Get reply receipt** — the handoff readback for one outbound message: conversation reference, message reference, receipt reference, recipient contact reference and address, status, `occurred_at`; this is what the agent carries to TicketBoard as delivery evidence.

Core lifecycle writes
- **Record inbound message** — records a received customer email: from/to/cc addresses, subject, bodies, `internet_message_id`, `in_reply_to`/`references`, `received_at`, optional tags and optional external references. With no conversation reference it opens a new conversation; with one it appends to that thread. Effects: new message reference; conversation `last_message_at` and status move to open; a closed conversation is reopened; the first inbound message becomes `original_message_reference`. Refuses a duplicate `internet_message_id` already stored (RFC 5322 uniqueness) and refuses a message whose `received_at` is in the future relative to the member clock.
- **Create / update / discard reply draft** — compose an outbound reply in an existing conversation addressed to one or more named recipients (address plus `contact_reference` where the contact is known), subject defaulted to `Re: <subject_as_received>`, body required non-empty; correct any field before sending; discard a never-sent draft so a known-wrong reply is never dispatched. Drafts are invisible to the customer and are not carried to peers.
- **Send reply** — dispatches a draft (or composes and sends in one step) as an outbound message: assigns a new message reference and a new `internet_message_id`, sets `sent_at`, moves the conversation to awaiting customer, and creates one accepted/queued receipt row per recipient. Refuses an empty body, an address-less recipient, or sending a draft already sent. A sent message cannot be unsent — wrong content after send is handled by a further reply, and wrong addressing by resend.
- **Record delivery receipt** — records the simulated MTA outcome for one outbound message and recipient: status, DSN action/status code, diagnostic code, `occurred_at`, attempt number. Updates the message's `delivery_state` and the conversation's delivery summary; a bounce makes the recipient a resend candidate. Accepts multiple events per message in order (accepted → delivered, or accepted → deferred → failed).
- **Correct delivery receipt** — supersedes a mis-keyed receipt (wrong status, wrong recipient, wrong occurrence time, wrong attempt) with a new receipt revision and a reason, leaving the original readable as superseded; the message's delivery state is recomputed from current receipts.
- **Resend message** — re-attempts delivery of a prior outbound message's content, creating a *new* outbound message (new message reference, new `internet_message_id`, next attempt number) that references the original, optionally to a corrected recipient address/contact reference with a reason. The original message and its failed receipt remain intact. Refuses resending a message already delivered unless a reason code is supplied.
- **Tag conversation / untag conversation** — add or remove catalogue tags on a conversation (Postmark tag / SendGrid category analogue); duplicates refused.
- **Record customer references** — records or corrects the organization, account and contact references (and optional opaque case reference) on a conversation, each independent, with reason on correction. This is how MailRoom links correspondence to CustomerDirectory master data without copying it; MailRoom validates nothing about the master record and never creates or edits it.

Correction / recovery
- **Correct message** — fixes mis-keyed metadata on a recorded message (`received_at`, sender/recipient addresses, subject, `internet_message_id`, `in_reply_to`, or the conversation it belongs to) with reason and retained prior values. The body of a genuinely received message is never rewritten; a wholly wrong record is voided instead.
- **Void message** — retires a message recorded in error (duplicate ingestion, wrong customer, message that was never received) keeping it readable as void with reason; if it was the original message the conversation shows the void and the next inbound becomes the citable original.
- **Set conversation status** — close or reopen a conversation with a reason (the operations lead's tidying path); inbound and outbound events also move status implicitly.

5. **State & Rules**

*Threading (RFC 5322 §3.6.4).* An inbound message joins the conversation of the stored message whose `internet_message_id` appears in its `In-Reply-To`/`References`; matching is by that header value, not by subject, sender or recency. If no reference matches, a new conversation is opened even when the subject looks identical — merging two customers' threads on subject text is refused. A message with no threading headers always opens a new conversation unless the operator explicitly names an existing conversation reference (the operator's override for a reply whose headers were stripped). MailRoom's `conversation_reference` is never derived from an internet message id.

*Identity separation.* Conversation, message, receipt, draft and event identifiers are separate; `conversation_reference`, `message_reference` and `internet_message_id` are never assumed equal, and none of them is an organization, account, contact or ticket identifier. The sender address is search evidence only; the agent records the CustomerDirectory contact reference explicitly.

*Original message preserved.* The first inbound message reference is the citable original for the whole case; its received content is immutable. Later inbound messages append; nothing overwrites the original. Corrections use correct/void with retained prior values, and every write appends a ConversationEvent.

*Reply and delivery lifecycle.* Draft → sent → accepted → delivered | bounced | deferred | failed | complaint. Only `send_reply` produces an outbound message; only `record_delivery_receipt` changes delivery state. A reply is "delivered" only when a delivered receipt exists for the named recipient; the handoff readback must therefore expose the receipt reference and the recipient contact reference. Failed/bounced delivery requires either a resend (new message, new attempt) or a documented no-resend decision — the original outbound message is never edited or voided to hide a bounce.

*Reopen on new evidence.* A new inbound message in an existing conversation sets status open and marks the previous reply as answered; this is the observable effect TicketBoard reads when it reopens its ticket. MailRoom does not itself change ticket status, owner, priority or next-response due, and holds no business-hour deadline logic — those are TicketBoard's.

*Temporal rules.* All stored instants are UTC ISO-8601; display and all operator-facing clocks are America/New_York (EDT, UTC-4 on 20 July 2026). Support hours 08:00–18:00 Mon–Fri are context only. `received_at`/`sent_at` must not be later than the member clock; a backdated correction is allowed with reason but is flagged as corrected.

*Correction coverage (mistaken inputs).* Wrong sender/recipient address, wrong received time, wrong internet message id, wrong thread, duplicate ingestion, wrong receipt status/recipient/time, and a draft that is known-wrong (discarded, never sent) are all covered. A sent message is never force-dispatched again as a "fix" of its own content; a wrong address is fixed by resend, wrong content by a new reply. Simulator choices (status catalogue names, ID formats, whether an unknown recipient may be addressed at all) are Draft's; they are not vendor facts.

6. **Reference Data**
Prerequisite: the operator identity (`agent@palmetto…`, support hours, time zone) and the recorded external customer references for the opening account — MailRoom seeds no customer profiles, only the references and header addresses the messages carry.
- Delivery status catalogue: `accepted`, `delivered`, `deferred`, `bounced`, `failed`, `complaint` with mapping to source events (SendGrid `delivered`/`bounce`/`deferred`/`dropped`/`spamreport`; Postmark `Delivered`/`Bounce`/`SoftBounce`/`HardBounce`/`SpamComplaint`). Needed by record/correct receipt and the receipt readback.
- DSN status codes: `5.1.1` unknown recipient (failed), `5.2.2` mailbox full (failed), `5.7.1` blocked by policy (failed), `4.2.2` mailbox full (delayed), `4.4.7` delivery time expired (failed). Needed to express a bounce faithfully.
- Tag catalogue (few, operator-extensible): `product-failure`, `replacement-part`, `warranty`, `shipping`, `invoice`, `escalation`. Needed by search and tagging.
- Channel catalogue: `email` only in the opening data.
Opening fixture requirement (illustrative, Draft fixes values): one conversation with a single unanswered inbound message received 2026-07-20T13:52:00Z (09:52 local) from a named contact, no outbound message; plus two or three older conversations from prior days with sent replies, delivered receipts and tags, at least one with a `5.1.1` bounce whose resend is still outstanding, so past-message search, receipt readback and resend are reachable without inventing later events.

7. **Response Examples**
Verified source shapes below are from the named public documentation and are *not* MailRoom's envelopes; MailRoom's own record/list/pagination/error JSON is unverified and left to Draft.

Gmail API v1 `users.threads.get` / `users.messages.get` (documented: thread id, message id, `internalDate` as epoch-milliseconds string, headers in `payload.headers`):
```json
{"id":"18f2b7c9d41e0a55","snippet":"The replacement part 88-4410 failed again on start-up",
 "historyId":"1234567",
 "messages":[{"id":"18f2b7c9d41e0a55","threadId":"18f2b7c9d41e0a55",
   "labelIds":["INBOX","UNREAD"],"internalDate":"1784555520000","sizeEstimate":4821,
   "payload":{"mimeType":"text/plain","headers":[
     {"name":"Message-ID","value":"<CAF1x9@mail.customer.example>"},
     {"name":"In-Reply-To","value":"<20260717190000.3f2@palmetto.example>"},
     {"name":"References","value":"<20260717183000.1aa@palmetto.example> <20260717190000.3f2@palmetto.example>"},
     {"name":"Subject","value":"RE: Replacement part 88-4410 failure"},
     {"name":"From","value":"Dana Whitfield <dana.whitfield@customer.example>"}]}}]}
```
Note: message id equals thread id only here because it is a one-message thread; the two are distinct fields.

Microsoft Graph `message` resource (documented subset; `internetMessageId` is the RFC 2822 id, `conversationId` is provider-scoped, `isDraft` distinguishes unsent drafts):
```json
{"id":"AAMkADk0ZTQ1","internetMessageId":"<CAF1x9@mail.customer.example>",
 "conversationId":"AAQkADk0ZTQ1","conversationIndex":"AQHZ0abc",
 "subject":"RE: Replacement part 88-4410 failure",
 "body":{"contentType":"html","content":"<p>…</p>"},
 "from":{"emailAddress":{"name":"Dana Whitfield","address":"dana.whitfield@customer.example"}},
 "toRecipients":[{"emailAddress":{"name":"Support","address":"support@palmetto.example"}}],
 "receivedDateTime":"2026-07-20T13:52:00Z","sentDateTime":"2026-07-20T13:51:58Z",
 "isDraft":false,"isRead":false,"hasAttachments":false,"categories":[]}
```

Postmark bounce record (documented: `Type`/`TypeCode` for hard vs soft bounce, `MessageID` linking back to the outbound message, `Details`/`Description`, `Inactive`):
```json
{"RecordType":"Bounce","ID":43233743,"MessageID":"883e2f4e-6d1b-4a8e-9f3a-1c2d3e4f5a6b",
 "Type":"HardBounce","TypeCode":1,"Email":"d.whitfield@customer.example",
 "BouncedAt":"2026-07-16T18:22:41Z","Details":"SMTP error 550 5.1.1: unknown recipient",
 "Description":"The server was unable to deliver your message.","Inactive":true,
 "Tag":"replacement-part","Subject":"RE: Replacement part 88-4410 failure"}
```

RFC 3464 §2.3 per-recipient DSN fields (text/part form, the field vocabulary used for `dsn_action`, `dsn_status_code`, `diagnostic_code`):
```
Final-Recipient: rfc822; d.whitfield@customer.example
Action: failed
Status: 5.1.1
Remote-MTA: dns; mx.customer.example
Diagnostic-Code: smtp; 550 5.1.1 <d.whitfield@customer.example> unknown recipient
Last-Attempt-Date: Thu, 16 Jul 2026 14:22:41 -0400
```
Unresolved/unknown for Draft: Postmark and SendGrid message-search parameter sets and their exact status vocabularies, and whether an unknown recipient address may be addressed at all in a local send. These are marked simulator choices rather than vendor facts.