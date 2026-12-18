1. **Direction**

PulseMail — the shared customer-service mailbox for Kestrel Outfitters' Retail Support desk: the analyst composes and sends the Week 28 quality-and-satisfaction review, and the only way to establish what was actually published is to read the stored copy back by recipients, subject, body and server timestamp. It fills the "outbound publication + proof of what was said" gap that PulseScoreGrid (internal figures) and PulseTickets (eligibility) leave open.

2. **Overview**

Grounded in the **Gmail API v1 (Google Workspace)** message and draft surface — `users.getProfile`, `users.messages.list/get/send`, `users.threads.get`, `users.drafts.create/send` (Gmail API reference, "Users.messages", "Users.drafts", "Users.threads", "Users.getProfile"; Gmail API usage guidance on `raw` base64url RFC 2822 messages and Gmail search `q` syntax). The operator is Dana Whitfield, support operations analyst; she reads the eligible ticket IDs and exception notes established in PulseTickets and the five summary values read back from PulseScoreGrid, then (a) prepares the Week 28 Retail Support review message in the mailbox and sends it to the quality lead and support manager, and (b) later sends a corrected/follow-up message after a reopen or a mis-addressed send, proving which copy is authoritative by reading sent copies back with their IDs, recipients, subjects, bodies and server timestamps. Scope: one shared mailbox, free-form recipients/subject/body, sent copies and unsent drafts, readback and thread ordering. Exclusions: attachments, spam/trash management, send-as alias administration, Gmail history/push notifications, delivery or bounce tracking (a bounce would arrive later as an ordinary inbound message at best; the API response is never evidence of delivery). Simulator-local: single fixed mailbox (no `userId` argument), and, if Draft prefers structured compose fields over raw MIME, that encoding choice — Gmail's documented wire is base64url RFC 2822 `raw`.

3. **Entities**

- **Mailbox (profile)** — the single shared mailbox this member serves; establishes the sending identity that recipients see and that the operator uses to confirm a copy came from the review mailbox. Verified Gmail profile fields: `emailAddress` (string), `messagesTotal` (int), `threadsTotal` (int), `historyId` (string). Gmail API reference: Users.getProfile. Local: no account/user id parameter (adaptation, matching a single-mailbox simulator).
- **Message** — an immutable stored email; both inbound customer correspondence and outbound sent copies. Verified Gmail `Message` fields: `id` (string), `threadId` (string), `labelIds` (array of string; system labels used here `SENT`, `DRAFT`, `INBOX`, `UNREAD`, plus user labels), `snippet` (short escaped text), `historyId` (string, on `get` only), `internalDate` (string-encoded long, milliseconds since epoch, assigned by the server — the authoritative event time for a sent copy), `sizeEstimate` (int, on `get` only), `payload` (object) with `partId`, `mimeType`, `filename` ("" for non-attachments), `headers` (array of `{name, value}`; case-insensitive names), `body` (`{attachmentId?, size, data}` where `data` is base64url and is **absent on multipart container parts**), and `parts` (nested array for `multipart/*`). `raw` (base64url) is returned only with `format=raw`. Gmail API reference: Message resource, Users.messages.get. Headers the operator depends on: `From`, `To`, `Cc` (only when supplied), `Subject`, `Date`, `Message-ID`. **Bcc:** Gmail does not expose Bcc recipients in the returned payload headers, so recipient readback is reliable for To/Cc and must not be relied on for Bcc — treat Bcc readback as an unresolved Gmail detail (mark for Draft; do not promise Bcc verification).
- **Thread** — Gmail's conversation grouping; `threadId` on every message, and `threads.get` returns `{id, snippet, historyId, messages[]}` in conversation order. Used to establish that a follow-up/correction came after the original in the same exchange. Gmail API reference: Users.threads.get. Grouping is by Gmail's own rules (references/subject); a differently-worded correction subject may open a new thread, so ordering authority rests on `internalDate`/`id`, not on thread containment alone (simulator note).
- **Draft** — an unsent composed message; verified `Draft` shape `{id, message:{id, threadId, labelIds}}` where the inner message carries `DRAFT` and **no** `SENT`. Gmail API reference: Users.drafts.create/send/list/get. An unsent draft is not a publication: no recipient copy exists.
- **Send request (compose input)** — verified Gmail wire for `messages.send` / `drafts.create`: `{raw: base64url(RFC 2822 message), threadId?}`. Recipients, subject and body live in the raw MIME headers/body, so "free-form recipients, subject and body" is exactly the documented behavior. Local adaptation permitted: structured `to`/`cc`/`bcc`/`subject`/`body` compose fields rendered into the stored message — Draft's choice, but the persisted copy must round-trip verbatim.

4. **Tools** (capabilities; local names/signatures/responses are Draft's)

- **Read mailbox identity/profile** — Gmail `users.getProfile`. Supplied: nothing (single mailbox). Establishes the `From` identity and baseline totals before and after sending; used to prove a copy was authored by the review mailbox and to detect that nothing new appeared when a send was refused.
- **List messages by search** — Gmail `users.messages.list` with `q` (Gmail search syntax: `from:`, `to:`, `subject:`, `after:`/`before:`, `label:`, `is:draft`), `labelIds[]`, `maxResults` (default 100, max 500), `pageToken`. Used to discover whether a Week 28 review has already been sent, to find the prior-week decoy thread, and to enumerate `SENT` copies. Documented constraint: results contain only `{id, threadId}` plus `nextPageToken`/`resultSizeEstimate` — no subjects or bodies — so discovery must be followed by a `get` per candidate. Default ordering is newest-first; ordering must not be treated as proof of authority (simulator rule: compare `internalDate`).
- **Read one message** — Gmail `users.messages.get` with `id`, `format` (`full` default; `metadata` + `metadataHeaders[]` for header-only readback; `raw` for exact bytes). Supplies recipients (`To`/`Cc`), `Subject`, body text, `internalDate` and `labelIds`, which is the whole business-correctness check. Unknown id → 404.
- **Read one thread** — Gmail `users.threads.get` with `id`, `format`. Returns all messages of the exchange in order, so the analyst can show the original review and a later correction together and name which message id is authoritative.
- **Send a message** — Gmail `users.messages.send` with a message body (`raw` base64url RFC 2822; optional `threadId`). Effect: message stored, assigned an `id`/`threadId`/`internalDate`, `SENT` label applied; response is the Message resource. Documented refusals: undecodable/non-RFC 2822 `raw`, and invalid address syntax (400 `INVALID_ARGUMENT`) — but a syntactically valid yet wrong/nonexistent recipient, a wrong subject, an omitted figure or a typo in the body is **accepted with 200 and stored verbatim** (that acceptance is the behavioral point this member must reproduce).
- **List drafts / create draft / send draft** — Gmail `users.drafts.list`, `users.drafts.create`, `users.drafts.send` (`{id}`); sending a draft removes the draft and returns the sent Message. Lets the analyst stage the review, read it back *before* anyone can receive it, and leave a bad draft permanently unsent as the recovery for an early mistake. Gmail also documents `users.drafts.get` (`id`, `format`) for draft content; if the surface is held to ~8 tools, Draft may either include it or make `list_drafts` return the draft's message content (local adaptation, so a wrong draft can be inspected without sending it).

Not selected: attachments, labels CRUD, `users.history`, `watch`, `sendAs` settings, `trash`/`delete` beyond drafts, `threads.modify`.

5. **State & Rules**

- **Acceptance is syntactic, not semantic.** A send returns 200 and persists when the message can be parsed and carries at least one syntactically valid recipient address; recipients need not exist, need not be the intended role holders, and need not match any PulseScoreGrid or PulseTickets content. From from the *Gmail API v1* contract: Gmail requires at least one To/Cc/Bcc recipient and rejects malformed address syntax with 400; content, figures, subject wording and casing are never validated. **Simulator rule (from the ecosystem brief):** no autocorrection — the stored copy keeps the exact submitted recipient strings, subject and body bytes (including typos, missing counts, wrong denominators); `snippet` may be derived for display but the body is not rewritten.
- **Sending identity is protected, recipients are not.** Gmail sends as the authenticated mailbox or a configured send-as alias, and refuses an unowned `From`; PulseMail therefore fixes `From` to the mailbox address and refuses a mismatched From (400). This is the one field the operator cannot freely compose — contrasting deliberately with free-form recipients.
- **Server-assigned time.** `internalDate` is set by the service at send, not by the requester; a client-supplied `Date` header is not authority. Readback of "send time" uses `internalDate` (epoch ms UTC), mapped to America/Denver (MDT, UTC−6 in July 2026: `2026-07-20T14:00:00Z` = 08:00 Denver; the 10:00 Denver review = `16:00:00Z`). Ordering of two sent copies is decided by `internalDate`, ties broken by id order — never by list position.
- **Sent copies are immutable; correction is a new message.** A sent message cannot be edited in Gmail, so the only recovery from a wrong recipient or an incomplete body is to send a further message that names itself authoritative (typically "@… [CORRECTION] — supersedes message id …"), then read both back. What that message supersedes is the support manager's decision per the ecosystem contract; PulseMail only returns exact copies, ids, recipients and timestamps so that decision can be evidenced.
- **Draft vs sent is a hard distinction.** A draft has `DRAFT` and no `SENT`; it has not been published to anyone. A wrong draft is corrected by creating a replacement (or editing) and, if kept, left unsent — never by "sending it anyway". Verify via `drafts.list` plus `get`: the wrong draft still exists and no `SENT` message carries its content.
- **Refusal leaves no residue.** On 400/404 nothing is stored and nothing carries `SENT`; the mailbox profile totals and `SENT` listing are unchanged except for messages that existed before. The operator confirms a refusal by re-reading, not by the error text alone.
- **No content authority.** PulseMail cannot verify that the email's eligible count, denominators (surveyed cases, QA-scored cases) or one-decimal half-up averages match PulseScoreGrid, and must not "fix" them. Correctness is established only by the operator comparing the readback against the summary cells she wrote and read back in PulseScoreGrid; a caller's assertion that figures are right is not evidence. Likewise PulseMail never re-derives which case lacked a survey or which case was reopened — those facts come from PulseTickets and are only *described* in the body.
- **Ordering obligation lives outside the mailbox.** The ecosystem requires the email to precede the channel post; PulseMail cannot enforce that, but `internalDate` on the sent copy is the evidence a later reader can compare with PulseChannel's post timestamp.
- **Preconditions at opening (fixed).** The mailbox already holds ordinary customer service correspondence and prior-week review traffic, and **no Week 28 summary** — no sent message, and no Week 28 draft. Assertion about a Week 28 send cannot be sourced from any existing record.

6. **Reference Data** (representative; Draft fixes exact fixtures)

| Item | Value | Why needed |
|---|---|---|
| Mailbox address (`From`, profile) | `support-quality@kestreloutfitters.com` | Sending identity and readback of authorship |
| Quality lead recipient | `priya.raman@kestreloutfitters.com` | Intended addressee of the Week 28 review |
| Support manager recipient | `owen.brady@kestreloutfitters.com` | Second intended addressee; decides supersession |
| Look-alike wrong recipient | `priya.raman@kestrel-outfitters.com` | Syntactically valid wrong-domain address accepted with 200 — the mis-address recovery case |
| System labels present | `SENT`, `DRAFT`, `INBOX`, `UNREAD` | Sent-vs-draft evidence |
| Prior-week sent copy (decoy) | subject containing `Week 27`, internalDate `2026-07-13` | Must not be mistaken for Week 28 |
| Ordinary service traffic | 3–5 inbound customer messages (e.g., tent return, boot sizing, order status) and 1–2 sent replies, latest around `2026-07-17` | Realistic mailbox; unrelated rows/threads must stay intact |
| Unrelated draft | half-written reply to a customer about an exchange authorization | Proves `DRAFT` exists without any Week 28 content |
| Anchor case reference used in body | `KO-51842`, agent `Marisol Vega`, closed `2026-07-09T16:42:00Z` | Ties the email to PulseTickets and PulseScoreGrid on the shared ticket ID |
| Figure vocabulary in body | eligible closed cases, cases with a survey answer, cases with a QA score, CSAT 1–5 average, QA 0–100 average, one decimal half-up | The same set must appear in sheet, mail and channel |

Recipient addresses are mutable scenario fixtures; only the mailbox's own address is identity-bearing. No closed external catalog is required beyond Gmail's system label names.

7. **Response Examples** (verified Gmail API v1 shapes, trimmed)

`messages.send` → 200, Message resource (note `SENT`, server `internalDate`, no `INBOX`):
```json
{"id":"19c4a1f07b2e5d40","threadId":"19c4a1f07b2e5d40",
 "labelIds":["SENT"],
 "internalDate":"1784557200000","sizeEstimate":2684,"historyId":"4421187",
 "snippet":"Week 28 Retail Support quality and satisfaction review (2026-07-06 to 2026-07-12)"}
```

`messages.list` → only ids and paging fields (`messages` is absent when nothing matches; `nextPageToken` absent on the last page):
```json
{"messages":[{"id":"19c4a1f07b2e5d40","threadId":"19c4a1f07b2e5d40"}],
 "nextPageToken":"09876543210987654321","resultSizeEstimate":1}
```

`messages.get` (`format=full`) → recipients/subject/body/send time; multipart containers carry `parts` and no `body.data`; `Cc` header present only if supplied:
```json
{"id":"19c4a1f07b2e5d40","threadId":"19c4a1f07b2e5d40","labelIds":["SENT"],
 "internalDate":"1784557200000","sizeEstimate":2684,"historyId":"4421187",
 "payload":{"partId":"","mimeType":"multipart/alternative","filename":"","headers":[
   {"name":"From","value":"Kestrel Support Quality <support-quality@kestreloutfitters.com>"},
   {"name":"To","value":"Priya Raman <priya.raman@kestreloutfitters.com>, Owen Brady <owen.brady@kestreloutfitters.com>"},
   {"name":"Subject","value":"Week 28 Retail Support quality and satisfaction review"},
   {"name":"Date","value":"Mon, 20 Jul 2026 08:12:31 -0600"},
   {"name":"Message-ID","value":"<CAF7x1...@mail.gmail.com>"}],
  "parts":[
    {"partId":"0","mimeType":"text/plain","filename":"","headers":[],
     "body":{"size":742,"data":"V2VlayAyOCBSZXRhaWwgU3VwcG9ydCBxdWFsaXR5..."}},
    {"partId":"1","mimeType":"text/html","filename":"","headers":[],
     "body":{"size":1180,"data":"PGRpdiBkaXI9Imx0ciI+V2VlayAyOCBSZXRhaWwg..."}}]}}
```

`drafts.create` → draft with `DRAFT` and no `SENT`; `threadId` may be null for a fresh draft:
```json
{"id":"r-7719022338455120112","message":{"id":"19c4a20d55aa1e77","threadId":"19c4a20d55aa1e77","labelIds":["DRAFT"]}}
```

`users.getProfile` → `{"emailAddress":"support-quality@kestreloutfitters.com","messagesTotal":412,"threadsTotal":388,"historyId":"4421187"}`

Error shape for a refused send (400; nothing stored) — `{"error":{"code":400,"message":"Invalid To header","status":"INVALID_ARGUMENT"}}`; unknown message id → `{"error":{"code":404,"message":"Requested entity was not found.","status":"NOT_FOUND"}}`. Both are documented Gmail error classes, though the exact `message` strings are not contractual — Draft should not require callers to match error text.

Not verified / left open for Draft: whether Gmail exposes Bcc on readback (assume not); whether a correction carrying a new subject stays in the original thread; exact error strings and quota/limit codes; whether `drafts.get` is included or `list_drafts` returns content locally.