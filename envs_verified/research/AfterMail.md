## 1. Direction

**AfterMail** — the shared customer-complaints mailbox of Pine & Parcel's post-sale resolutions desk: inbound complaint threads plus freely composed outbound replies that are stored verbatim and read back exactly. It fills the intake/correspondence gap in EcomAfterSales: the member that hands complaint references and order references to AfterOrders, and later the only member that actually tells the customer what was decided.

(No catalogue gap discovery was performed — the ecosystem member, its responsibility and its position in the shared workflow were supplied. The supplied wire semantics — "HTTP-style 200 for a syntactically valid send, exact persistence, no validation, no autocorrection" — are treated as fixed.)

## 2. Overview

The operator is a signed-in **customer resolutions agent** working a shared desk mailbox, `resolutions@pineandparcel.example` ("Pine & Parcel Resolutions"), Raleigh NC, `America/New_York` (EDT, UTC−4 at opening), opening instant `2026-07-20T14:00:00Z`. Two connected workflows run in this member: (a) **intake/triage** — find the two complaints about Maya Chen's order PP-104882 line 2 (`C-2026-0715-118`, `C-2026-0718-204`), read the raw message text and the desk's earlier reply, and observe that the second inbound is a follow-up in the same thread rather than a second claim; and (b) **notify** — compose the outbound reply that carries order PP-104882, USD 129.00, resolution REFUND for unit 2 and the already-applied prior credit for unit 1, send it, then read back recipient, subject, body and timestamp independently of the send response.

**Source basis and version.** The member is modeled on the **Gmail API v1 REST resource semantics** (`users.messages.list`, `users.messages.get`, `users.messages.send`, `users.messages.modify`, `users.threads.get`, `users.labels.list`), with RFC 5322 message format and RFC 4648 §5 base64url. This run had **no web access**; the contract below is drawn from knowledge of the Gmail API v1 reference and Gmail API "send email" guide and could not be re-verified live. Items I am less certain of are marked *(re-verify)*. Gmail is the *model for message/thread/label/immutability semantics*; the mailbox address, the complaint and order references, the Americas/New York clock and the seeded threads are Pine & Parcel fixtures (simulation adaptation), not Google data.

**Scope exclusions.** No drafts (unsent composition is deliberately absent — nothing exists at a recipient until send), no delete/trash/expunge (a stored message can never be removed or corrected in place, which is what makes "the original misfire remains" true), no attachments, no send-as aliases, no push/watch/history feeds, no contact or identity lookup, and no validation of orders, units, amounts, resolutions or claim statuses. Thread listing at thread granularity (`users.threads.list`) and message insert-without-send (`users.messages.insert`) are also excluded as redundant with the surface below.

## 3. Entities

**Mailbox (signed-in user).** The desk's shared Gmail-style account; source `userId = "me"`. Fixed properties: address `resolutions@pineandparcel.example`, display name `Pine & Parcel Resolutions`, time zone `America/New_York`. The authenticated mailbox is the **sender of every outbound message**; there is no `from` input (Gmail sets `From` to the authenticated account, and sending as another address requires a configured alias, which is out of scope — Gmail API v1 "send mail as" behavior).

**Message.** One stored email; immutable apart from labels. Source fields (Gmail `Message`): `id` (server-assigned opaque string; this is the *customer-message reference* the closure post cites), `thread_id`, `label_ids[]` (system ids such as `INBOX`, `SENT`, `UNREAD`), `snippet` (short server-generated text fragment — not a substitute for the body), `history_id`, `internal_date` (**string holding epoch milliseconds**; Gmail states this differs from the `Date` header and governs ordering), `size_estimate` (bytes, integer), `payload` (`mime_type`, `headers[{name,value}]`, `body{size, data}` where `data` is base64url text), and `raw` (base64url RFC 5322 source; returned only for `format=raw`). Consequential extracted fields for this workflow: `From`, `To`, `Cc`, `Subject`, `Date`, `Message-ID`, `In-Reply-To`/`References`, and the decoded plain-text body. Direction is *derived*, not stored: `label_ids` containing `SENT` ⇒ outbound; `INBOX` ⇒ inbound.

**Thread.** Source `Thread`: `id`, `snippet`, `history_id`, `messages[]` in the thread. Gmail assigns the thread server-side from the message's references/subject; `send` accepts an optional `thread_id` to append to an existing thread. The complaint follow-up and the desk's earlier reply live in the same thread — that is how the mailbox *shows* relatedness, while confirming nothing about identity or eligibility.

**Label.** Source `Label`: `id`, `name`, `type` (`system` | `user`), plus list-visibility flags. System ids are a closed Google vocabulary (`INBOX`, `SENT`, `UNREAD`, `STARRED`, `TRASH`, `SPAM`, `DRAFT`, `IMPORTANT`); the desk's user labels are fixtures. Labels are the only mutable attribute of a stored message.

**Fixed shared facts this member must echo (from the supplied contract, not re-derived):** customer Maya Chen, order `PP-104882`, line 2, SKU `DUV-LIN-SG-Q`, qty 2 at USD 129.00; complaints `C-2026-0715-118` (2026-07-15) and `C-2026-0718-204` (2026-07-18); prior credit `CR-2026-0650` USD 129.00 on unit 1; RMA `RA-2026-0771` / receipt `WR-2026-1184`; tracking `NP-4471-8802`; compensation row `CMP-2026-0715-042`. In the mailbox these appear **only as free text inside subjects and bodies** — the mailbox has no field that carries an order, amount, resolution or claim status.

**Cross-member fixture alignment (must be settled by Code, not invented here):** the `From` address on `C-2026-0715-118`/`C-2026-0718-204` and the `To` of the outbound reply must equal the `Customer.email` that AfterOrders already seeds for the PP-104882 owner, because AfterOrders' sketch exposes `email`/`city` as the way the analyst tells two same-name Maya Chens apart. If AfterOrders' seeded address is not readable at build time, align both sides to one fictional address rather than letting them diverge.

## 4. Tools

Six operations; each either discovers an identifier, advances the case, verifies an effect, or provides the recovery path. Local names/arguments are Draft's choice; the source operation and its constraints are what matters.

1. **Search messages** ← `users.messages.list`. Inputs: `q` (free text, Gmail search syntax: bare terms match headers and body, plus operators such as `from:`, `to:`, `subject:`, `in:sent`, `label:`, `after:`/`before:`, `-` negation), `label_ids[]`, `include_spam_trash` (default `false`), `max_results` (source default **100**, source maximum **500** *(re-verify)*), `page_token`. Effect: none. Returns **only `{id, threadId}` stubs** plus `next_page_token` and an approximate `result_size_estimate` — the operator must open threads/messages to see subject or content. This is the intake discovery step (`q = PP-104882`, `q = C-2026-0718-204`, `q = "Maya Chen"` which surfaces the same-name decoy) and the post-send verification step (`label_ids=["SENT"]` or `in:sent` + `to:`).

2. **Get thread** ← `users.threads.get`. Inputs: `thread_id`, `format` (default `full`). Effect: none. Returns the thread and its messages with headers and body, so the agent can read the original complaint, the desk's earlier acknowledgement and the follow-up together. Unknown id ⇒ 404 `NOT_FOUND`.

3. **Get message** ← `users.messages.get`. Inputs: `message_id`, `format` (`full` | `metadata` | `minimal` | `raw`; default `full`), `metadata_headers[]` (honored only with `format=metadata`). This is the **independent readback**: `full` shows the stored `To`/`Subject`/`Date` headers and decoded body; `raw` returns the base64url RFC 5322 source of exactly what is stored. Unknown id ⇒ 404.

4. **Send message** ← `users.messages.send`. Inputs (adaptation: structured compose mapped onto the source `raw` field): `to[]` (required, at least one), `cc[]`, `bcc[]`, `subject`, `body_text`, optional `thread_id` (append to an existing thread; omit to start a new one), optional `in_reply_to` (Message-ID of the message being answered), or alternatively a pre-encoded `raw` base64url string. Effect: creates one message labelled `SENT` in a server-assigned thread and returns **HTTP 200 with the created `Message` resource** (in practice `id`, `threadId`, `labelIds`, with payload/internal-date fields often absent — which is precisely why readback is a separate call). Refusals are **syntax-only**: no recipient at all ⇒ 400 *(re-verify — Gmail returns a "recipient address required"-class `INVALID_ARGUMENT`)*; an address that is not a valid addr-spec ⇒ 400 `INVALID_ARGUMENT` ("Invalid To header" style); malformed/undecodable `raw` ⇒ 400; oversize message ⇒ 400. The same call performs the **correction send** after a misfire (new message, correct recipient) — the source has no "unsend".

5. **List labels** ← `users.labels.list`. Inputs: none. Returns system and user labels (`id`, `name`, `type`), letting the operator obtain valid `SENT`/`INBOX` ids for filtering and the desk's triage label ids. No effect.

6. **Modify message labels** ← `users.messages.modify`. Inputs: `message_id`, `add_label_ids[]`, `remove_label_ids[]`. Effect: label membership only; returns the updated `Message`. Used to record the duplicate-follow-up triage on `C-2026-0718-204` (e.g. add `duplicate-follow-up`, remove `UNREAD`) and to mark a misdirected send `misdirected`. Unknown label id ⇒ 400; unknown message ⇒ 404. It **cannot** change recipient, subject or body, and it proves nothing about whether the label is business-correct.

**Deliberately absent:** any operation that edits or deletes stored content, any recipient/order/amount/resolution check, and any draft. `users.threads.list` is subsumed by search; `users.messages.insert` would let mail exist without a send and is excluded.

## 5. State & Rules

- **Immutability (source-documented).** Gmail exposes no operation that changes the recipients, subject or body of a stored message; only labels are mutable. Consequently: an accepted send is final content, a wrong recipient cannot be recalled, and the only correction is a **new** message. Simulation adapts this literally — the misfired original stays readable forever, tagged (label) or superseded (correction send), never rewritten.
- **Acceptance is syntax-only (supplied contract + source behavior).** A send succeeds and persists exactly when the message is syntactically well formed: ≥1 recipient, valid addr-spec addresses, encodable body, within size limits. The mailbox performs **no** check that the recipient is the PP-104882 owner, that the body names an order, an amount or a resolution, that the amount equals 129.00, that the claim is eligible, or that the complaint is open. Valid-but-wrong addresses and bodies missing required business fields both return 200 and are stored verbatim. No autocorrection, normalisation or placeholder insertion.
- **Verbatim persistence.** Stored `To`/`Cc`/`Bcc`, `Subject` and body equal what was submitted (header folding/mime encoding aside — the simulator should store plain text as composed so readback is byte-identical for the workflow's fields). The server *does* assign `id`, `thread_id`, `Message-ID` and a `Date`/`internal_date` when not supplied (source behavior); those server-assigned values are the only permitted additions.
- **Sender is the mailbox.** No `from` input exists; outbound `From` is `Pine & Parcel Resolutions <resolutions@pineandparcel.example>`. A caller assertion of a different sender is not honored (aliases out of scope).
- **Threading.** `send` with `thread_id` appends to that thread; without it a new thread is created. Gmail otherwise groups by references/subject, so a follow-up whose subject is `Re: …` and which carries `In-Reply-To` lands in the same thread. The mailbox therefore *shows* that `C-2026-0718-204` is a follow-up on the same thread; the judgement that it is a duplicate follow-up **on line 2** is the analyst's, evidenced by the message text plus AfterOrders/AfterGrid, not by the mailbox.
- **Duplicate detection does not exist here.** Two complaints about one line are two stored messages; the mailbox will happily report two hits for `PP-104882`. Nothing prevents replying to both.
- **Time.** `internal_date` is epoch milliseconds (string), UTC-based; the `Date` header renders in EDT (`-0400`) at opening. Ordering is by internal date. Gmail date search operators (`after:`/`before:`) are interpreted in the mailbox time zone (`America/New_York`) — *(believed documented in Gmail's advanced-search help; re-verify)*. Opening instant `2026-07-20T14:00:00Z` = `internal_date` `"1784556000000"` (computed from epoch, 2026-01-01T00:00Z = 1767225600 s). No clock skew, no future-event tolerance, no expiry.
- **Evidence scope handed downstream.** The only thing AfterMail can attest is: *a message with this id, this thread, these headers and this stored body exists at this timestamp*. It cannot attest identity, entitlement or correctness. AfterGrid's decision remains the source of the amount and resolution; AfterChannel must compare the readback body against the AfterGrid cells rather than trust the 200. The customer-message reference handed to AfterChannel is the sent message's `id` (with `thread_id`), not a subject string.
- **Correction path (failure/recovery).** Failure: reply sent to the same-name decoy address (`maya.chen.raleigh@example.net`) or missing the amount. Recovery: `search_messages(label_ids=["SENT"])` → `get_message` confirms the actual recipient/body → `send_message` a correction to the correct address naming both the correction and the original misfire → `modify_message_labels` tags the original `misdirected` → readback both messages and the thread to prove the original is unchanged. AfterChannel names both the correction and the misfire. The original is never deleted or rewritten.
- **Unsent composition** is out of scope: nothing composed exists for any recipient until a send returns 200.
- **Simulator choices vs source facts.** Immutability, label-only mutation, list returning stubs only, epoch-millis `internal_date`, base64url `raw`, and the syntax-only acceptance model are source-grounded. The specific mailbox address, the user label for duplicate-follow-up triage, the seeded bodies and the strict "no `from` parameter" simplification are Pine & Parcel simulation choices.

## 6. Reference Data

Only two lookups exist, and only one is a closed catalog.

- **System labels (closed Google vocabulary; needed by search filters and by the `SENT` readback):**
  `INBOX` (inbound, received mail), `SENT` (outbound copies of sends — the outbox readback target), `UNREAD` (unread state; cleared by modify), `STARRED`, `IMPORTANT`, `TRASH`, `SPAM`, `DRAFT`. The desk's user labels are fixture data, e.g. `duplicate-follow-up` (triage of a repeated complaint) and `misdirected` (a send to the wrong recipient). Recommended user-label list: exactly those two — enough for the workflow, small enough to stay a lookup.
- **Seeded mailbox content (prerequisite data, representative — not an exhaustive fixture DB):**
  - Thread T1, subject `Damaged linen duvet cover — order PP-104882 (C-2026-0715-118)`, three messages: (1) inbound `C-2026-0715-118`, from the PP-104882 owner's address, `2026-07-15T14:22:00Z` (`internal_date` `"1784125320000"`), labels `INBOX`,`UNREAD`, body describing the damaged cover and asking what can be done — **no amount and no requested resolution stated**, so the mailbox confirms neither; (2) an outbound acknowledgement in the same thread (labels `SENT`), which promises an investigation and **no specific amount** (do not seed a commitment that would conflict with the decision); (3) inbound `C-2026-0718-204`, follow-up with `Re:` subject and `In-Reply-To` the acknowledgement, `2026-07-18T14:05:00Z` (`"1784383500000"`), labels `INBOX`,`UNREAD`, body chasing the same unit and citing `C-2026-0718-204`.
  - Thread T2, **same-name decoy**: another "Maya Chen" writing from a different address about a different order (e.g. order `PP-104905`, cushion covers, complaint `C-2026-0716-071`), dated 2026-07-16, labels `INBOX`. Purpose: make `q = "Maya Chen"` ambiguous and make the wrong-recipient misfire reachable.
  - Thread T3, **unrelated case** that must stay untouched: e.g. Ruben Alvarez, order `PP-104773`, missing planter saucers, `2026-07-14`, with one prior outbound reply.
  These seeds must not fabricate `CMP-*`, `CR-*`, `WR-*` figures beyond the shared facts; where a body cites them, use the shared identifiers verbatim.
- **No closed business vocabulary exists in this member.** The shared code sets (resolution `{REFUND, REPLACEMENT, STORE_CREDIT, DENY}`, claim status, reason, disposition) are **never validated, enumerated or stored as fields** here — they appear only as free text the operator types into a body. Do not add a code lookup to AfterMail "for consistency" with AfterGrid's `Codes` tab.

## 7. Response Examples

Source: Gmail API v1 reference (`users.messages.list`, `users.messages.get`, `users.messages.send`, `users.messages.modify`, `users.threads.get`, `users.labels.list`) and Google's API error model — reproduced from knowledge, not fetched. Identifiers, timestamps and bodies below are illustrative Pine & Parcel fixtures; only shapes/typing/nullability are contractual. Local record envelopes, pagination cursors and error bodies for the simulator are Draft's to design.

**`messages.list` — search (stubs only, approximate count, token omitted on last page):**
```json
{
  "messages": [
    {"id": "18f1a2b3c4d5e611", "threadId": "18f1a2b3c4d5e601"},
    {"id": "18f1a2b3c4d5e602", "threadId": "18f1a2b3c4d5e601"}
  ],
  "nextPageToken": "0987654321",
  "resultSizeEstimate": 2
}
```

**`users.messages.get` — stored inbound message, `format=full` (base64url body; `historyId`/`sizeEstimate` are optional-ish; `date` header is EDT):**
```json
{
  "id": "18f1a2b3c4d5e611",
  "threadId": "18f1a2b3c4d5e601",
  "labelIds": ["INBOX", "UNREAD"],
  "snippet": "The second duvet cover arrived with a torn seam. The first one you already refunded on 10 July…",
  "historyId": "44128",
  "internalDate": "1784125320000",
  "sizeEstimate": 1874,
  "payload": {
    "partId": "",
    "mimeType": "text/plain",
    "filename": "",
    "headers": [
      {"name": "From", "value": "Maya Chen <maya.chen.nc@example.com>"},
      {"name": "To", "value": "Pine & Parcel Resolutions <resolutions@pineandparcel.example>"},
      {"name": "Subject", "value": "Damaged linen duvet cover — order PP-104882 (C-2026-0715-118)"},
      {"name": "Date", "value": "Wed, 15 Jul 2026 10:22:00 -0400"},
      {"name": "Message-ID", "value": "<CAF9x2@pinetest.example>"}
    ],
    "body": {"size": 512, "data": "VGhlIHNlY29uZCBkdXZldCBjb3ZlciBhcnJpdmVkIHdpdGggYSB0b3JuIHNlYW0uLi4"}
  }
}
```
With `format=metadata` the `body` carries no `data`; with `format=raw` the resource returns `id`, `threadId`, `labelIds`, `sizeEstimate` and `raw` (base64url RFC 5322) and **omits `payload`**.

**`users.messages.send` — 200 with the created resource (payload/internalDate frequently not populated in the send response):**
```json
{
  "id": "18f4d7e8a9b0c121",
  "threadId": "18f1a2b3c4d5e601",
  "labelIds": ["SENT"]
}
```
Adaptation note: the real `send` body is `{"raw": "<base64url RFC 2822>"}` (optionally `{"raw": …, "threadId": …}`); the structured `to/cc/bcc/subject/body_text/thread_id` compose above is a simulator convenience mapped onto that `raw` field.

**`users.labels.list` — label lookup:**
```json
{
  "labels": [
    {"id": "INBOX", "name": "INBOX", "type": "system"},
    {"id": "SENT", "name": "SENT", "type": "system"},
    {"id": "UNREAD", "name": "UNREAD", "type": "system"},
    {"id": "Label_71", "name": "duplicate-follow-up", "type": "user"}
  ]
}
```

**`users.threads.get` — thread with messages (each message shaped as above; order is by internal date):**
```json
{
  "id": "18f1a2b3c4d5e601",
  "snippet": "The second duvet cover arrived with a torn seam…",
  "historyId": "44130",
  "messages": [
    {"id": "18f1a2b3c4d5e611", "labelIds": ["INBOX"], "internalDate": "1784125320000"},
    {"id": "18f3c9d0e1f2a709", "labelIds": ["SENT"], "internalDate": "1784214720000"},
    {"id": "18f5b6c7d8e9f301", "labelIds": ["INBOX", "UNREAD"], "internalDate": "1784383500000"}
  ]
}
```

**Syntax-only refusal (Google error model) — malformed recipient, while a valid-but-wrong recipient returns 200 and persists:**
```json
{
  "error": {
    "code": 400,
    "message": "Invalid To header",
    "errors": [{"message": "Invalid To header", "domain": "global", "reason": "invalidArgument"}],
    "status": "INVALID_ARGUMENT"
  }
}
```
Other source statuses to preserve: 401 `UNAUTHENTICATED`, 403 `PERMISSION_DENIED` (missing send scope), 404 `NOT_FOUND` ("Requested entity was not found.") for unknown message/thread, 429/5xx retryable.

**Unverified / left to Draft:** exact `send` response field population; the precise 400 message for a missing recipient; the `maxResults` ceiling; whether list ordering is guaranteed rather than observed reverse-chronological; and whether Gmail's date search operators are formally timezone-scoped. None of these affect the workflow's business contract — they affect only error text and paging defaults.