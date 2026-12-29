1. **Direction**
   RebateMail: the vendor-communications mailbox of the Halbrook Components rebate desk (Cedar Rapids, Iowa) — a signed-in operator sends the Q2 2026 Negley Industrial Supply (NEG) rebate statement into a mailbox whose inbound NEG and decoy NEG-F threads already exist, and later proves *independently* that recipients, subject, body and send time are what the reconciliation claims. No other member is built here.

2. **Overview**
   Operator: a vendor-communications analyst working one mailbox at `rebate.desk@halbrook-components.example` (local choice, see §6). Two connected workflows: (a) **discovery** — read the inbound NEG thread (statement timing, invoices INV-88120 / INV-88121) while separating it from the identically named NEG-F coordinator thread that quotes the same invoice number; (b) **statement and readback** — compose and send the NRB-2026-Q2 statement whose body quotes the RebateGrid payload (Tier 3, 5.0%, USD 2,948.00, four line amounts), then read the sent message back so RebateApproval can compare the stated amount against the sheet total and the RebateWire post. The mailbox recalculates nothing and validates no business field; it only enforces message syntax.
   Source grounding: the environment is modelled on the **Google Gmail API v1** (`users.messages.send`, `users.messages.get`, `users.messages.list`, `users.threads.get`, `users.getProfile`, and `users.drafts.*`), whose Message/Thread/Draft resources and quota costs are documented in the Gmail API v1 reference and the Gmail API "quota usage" table; wire message syntax follows **RFC 5322** (message format, `From`/`To`/`Date`/`Subject`/`Message-ID`, `addr-spec`), **RFC 2047** (encoded-word headers) and **RFC 5321** (transfer semantics). Version verified: Gmail API v1 (current revision). Microsoft Graph `/me/sendMail` was considered and **not** used, because it answers `202` with an empty body and returns no message identifier, which would make the "read the sent content back" workflow depend on a search heuristic rather than an identifier; this is a design choice, not a claim about Graph.
   Scope: one mailbox, message send + readback + optional draft pair, headers and plain-text body. Exclusions: no label administration, no trash/delete/recall, no attachments, no calendar, no other desk's mailbox, no delivery/bounce modelling, no address-book or contact store. There is no outgoing statement, draft or RebateWire-related message at the opening clock.

3. **Entities**

   **Mailbox** (local adaptation of the Gmail "user's mailbox"; owner is not a caller)
   - `email_address` string, the authenticated account; it is the `From` of anything the operator sends (Gmail sets `From` from the authenticated user unless a `sendAs` alias exists — Gmail API `users.settings.sendAs`).
   - `messages_total`, `threads_total`, `history_id` strings/numbers as returned by `users.getProfile` (output-only; not business data).
   - Opening fixture: 3 messages, 2 threads, 0 `SENT`, 0 `DRAFT` (see §6).

   **Message** (Gmail Message resource — fields below are the documented resource; preserve the output-only ones as output-only)
   - `id` string, server-assigned, output-only; opaque (hex-like). This is the only message key; a subject or an invoice number is never a key.
   - `threadId` string, server-assigned.
   - `labelIds` array of strings; system labels are uppercase — `INBOX`, `SENT`, `DRAFT`, `UNREAD`, `STARRED`, `IMPORTANT`, `TRASH`, `SPAM`. A sent statement carries `SENT`; a composed-but-unsent draft carries `DRAFT` and **not** `SENT`.
   - `internalDate` string, **milliseconds since epoch**, output-only, server-assigned (this is the authoritative `sent_at`; the `Date` header is sender-supplied text and only advisory).
   - `snippet` string, server-derived short text; present in `list`/`get`, may be omitted from the `send` response.
   - `sizeEstimate` integer (bytes, approximate), output-only.
   - `payload` MessagePart — header list + body; **omitted from `list` results** and from the minimal `send` response.
   - `raw` base64url string, returned **only** with `format=raw`.
   - `historyId` string, mailbox state marker, output-only.

   **MessagePart** (`payload`, and nested `parts[]` for `multipart/alternative`)
   - `partId` string, `mimeType` string (seeded inbound and the statement are `text/plain; charset="UTF-8"`; a `multipart/alternative` statement with a `text/html` part is acceptable but not required).
   - `headers[]`: `{name: string, value: string}`. Names are case-insensitive, order is not significant, and repeats are legal (`Received`). Consequential headers for this desk: `From`, `To`, `Cc`, `Subject`, `Date`, `Message-ID`, `MIME-Version`, `Content-Type`.
   - `body`: `{data?: base64url string, size: integer, attachmentId?: string}`. `data` is present only for `format=full`; with `format=metadata` the header list is returned and body data is not.

   **Thread** (Gmail Thread resource)
   - `id` string, `historyId` string, `snippet`, `messages[]` (Message resources in list or expanded form depending on the `format` argument).
   - Seeded at open: the NEG thread and the NEG-F thread. `messages[]` order and `internalDate` are the only ordering evidence.

   **Draft** (optional, only if Draft elects the draft pair)
   - `id` string (draft id, distinct from the enclosed message id), `message` (a Message resource with `DRAFT` label). Gmail exposes `drafts.create`, `drafts.update` (replace content) and `drafts.send`; the *only* editable copy of a message in Gmail is a draft.

   **Recipient address** (field semantics, not a record)
   - `addr-spec` per RFC 5322 §3.4.1, free-form: `local@domain`. The mailbox stores exactly what was addressed. Display names are arbitrary text and carry no identity — the "same" person appears as `m.okafor@negley-industrial.example` (in scope) and `m.okafor@negley-fasteners.example` (decoy).

4. **Tools**
   Recommended surface (6 required, 2 optional = 8 maximum; Draft picks final names/signatures/envelopes). Source operations, documented inputs/defaults, effects and refusals:

   - **`users.messages.send`** — the only write that creates an outgoing statement. Input `{raw: base64url RFC 5322 message, threadId?: string}`; `raw` is required; `threadId` optional and, when supplied, appends to that thread. Scope `gmail.send` (or `gmail.modify`/`mail.google.com`). Effect: an immutable message with `SENT` label, server-assigned `id`, `threadId`, `internalDate`, HTTP **200** with a Message resource. Documented quota cost 100 units. Refusals: `400 INVALID_ARGUMENT` for undecodable/structurally invalid `raw`; `401` bad credentials; `403` `insufficientPermissions`/`userRateLimitExceeded`; `429`. **No recipient-existence check and no business validation** — a syntactically valid wrong recipient is accepted.
   - **`users.messages.get`** — the readback that makes send success distinct from correctness. Inputs `id` (required), `format` ∈ `full` (default) | `metadata` | `minimal` | `raw`, `metadataHeaders[]` (used with `format=metadata`). Effect: Message resource; `404 notFound` for an unknown id; `400` for a malformed id. Quota 5.
   - **`users.messages.list`** — discovery and "has a statement already gone out?" checks. Inputs `q` (Gmail search syntax, e.g. `in:sent`, `from:`, `to:`, `subject:`, `rfc822msgid:`), `labelIds[]`, `maxResults` (default 100, max 500), `pageToken`, `includeSpamTrash` (default false). Effect: `{messages: [{id, threadId}], nextPageToken?, resultSizeEstimate}` — **ids only, no headers or bodies**, and `resultSizeEstimate` is approximate. Quota 5.
   - **`users.threads.get`** — read a whole inbound conversation in one call. Inputs `id` (required), `format` ∈ `full`|`metadata`|`minimal`, `metadataHeaders[]`. Effect: Thread with `messages[]`. Quota 10. `users.threads.list` (`q`, `labelIds`, `maxResults` default 100, `pageToken`) may replace it for discovery.
   - **`users.getProfile`** — establishes the mailbox's own address (the `From` of the statement) without hardcoding it. No inputs; returns `{emailAddress, messagesTotal, threadsTotal, historyId}`. Quota 1.
   - **Optional `users.drafts.create`** (input `{message:{raw}}`; returns Draft) and **`users.drafts.send`** (input draft id/body; returns Message, 200). Include only if Draft wants the "composed but unsent" correction path; read a draft back with `messages.get`/`messages.list(labelIds:["DRAFT"])`.

   Consequential behaviour Draft must keep: `send` answers 200 and returns an identifier for *any* syntactically valid message; recipients, subject and body are readable **only** via `messages.get`; and there is no operation that edits, recalls or redirects a message that already carries `SENT`. No tool reads RebateGrid, RebateDisputes or RebateChannel, and no tool parses an amount out of a body.

5. **State & Rules**

   - **Opening state (fixed).** `current_time` = `2026-07-20T14:00:00Z` (Mon 09:00 CDT, America/Chicago). Mailbox holds the two inbound threads (§6) and nothing else: no `SENT` message, no `DRAFT`, no statement for NRB-2026-Q2, no message to RebateWire or from RebateApproval. All seeded `internalDate` values precede the opening instant; nothing is seeded with a future send time.
   - **Send is one atomic, server-stamped act.** Composition and send are the same operation (Gmail has no "queue"); the server assigns `id`, `threadId` and `internalDate`, `labelIds` gains `SENT`, status 200. `internalDate` is the mailbox's only legitimate `sent_at`; the caller may write any `Date:` header it likes and that header must never be used as the send time. No caller-supplied timestamps, no clock skew, no tolerance for "early" sends.
   - **Recipient freedom, no verification.** Any RFC 5322 `addr-spec` in `To`/`Cc` is stored and sent verbatim; Gmail does not check that the counterparty exists, that the domain is the in-scope vendor's, or that the address belongs to the named person. Therefore sending to `m.okafor@negley-fasteners.example` **succeeds** and is only detectable on readback. A message with no `To`/`Cc`/`Bcc` recipient is not deliverable and is refused (documented as `400 INVALID_ARGUMENT`; the exact reason string is **unverified** — Draft should assert the status, not a message text).
   - **Content freedom, no business validation.** Subject and body are accepted verbatim: a statement may omit the program code, the tier, the rate or the amount, or state a wrong amount, and still return 200. The mailbox never recalculates, reformats or completes a figure. Business correctness is settled by RebateApproval's comparison, not here.
   - **Immutability of sent evidence.** Gmail has no content update or recall for a stored message; label modification (`users.modify`) and trash (`users.delete`) exist but are **out of scope** here, so a sent statement's `To`/`Cc`/`Subject`/body/`internalDate` never change. Recovery from any mistake is a **new** message; the erroneous one stays readable forever. (If the draft pair is implemented: a draft *may* be replaced via `drafts.update`, and sending a draft produces a `SENT` message — an unsent draft therefore advances nothing downstream, which is exactly the "composed but never sent" correction case.)
   - **Two-dimensional independence of send and correctness.** Success of `send` (200 + id) is not evidence of a correct statement. The check is `messages.get` on the returned id: `To` must be exactly `m.okafor@negley-industrial.example`; `Subject` must name `NRB-2026-Q2` and both invoices `INV-88120` and `INV-88121`; the body text must state Tier 3, 5.0% and `USD 2,948.00`; `internalDate` must be at or after the opening clock; `labelIds` must contain `SENT`.
   - **Stated amount is a human reading, not a field.** RebateMail exposes no amount column and performs no extraction; RebateMail→RebateApproval's `stated_total_usd` is the controller's recorded reading of the sent body. `message_id`, `to`, `subject`, `sent_at` come from the readback; `stated_total_usd` is attested by the controller. Keep this split explicit so an approval cannot be produced by the mailbox alone.
   - **Stale evidence.** A statement sent before the grid total was written (or before DSP-2026-014 was attested) states `0.00` or the pre-attestation `2,037.36`; it remains posted and readable. The alternative path also holds here: if the determination is attested `rejected`, a statement that still says `2,948.00` must not be edited — a correct `2,037.36` statement is sent and the controller compares the **newest** statement by `internalDate`.
   - **Multiple statements / supersession.** Two or three statements may all carry `SENT`. `messages.list` returns them newest-first and `internalDate` orders them authoritatively; nothing is hidden or deleted. A block caused by disagreeing totals is cleared only by a further correct statement to the correct address.
   - **Identity discovery rules.** Persons are matched by full address, never by display name (`m.okafor` exists twice) and never by invoice number (`INV-88120` appears on both a NEG and a NEG-F invoice and is quoted in both threads). A search on `INV-88120` or on `Mariam Okafor` returns both threads; `from:negley-industrial.example` vs `from:negley-fasteners.example` separates them. Gmail's `q` text matching is heuristic and body search may lag; header readback via `messages.get` is definitive.
   - **Threading.** A reply sent with the inbound NEG `threadId` (and `In-Reply-To`/`References` headers) joins the NEG thread; the Q2 statement is a new subject/thread. Gmail's subject-based thread merging is heuristic — Draft should treat `threadId` as the join key, never the subject.
   - **No implicit peer access.** RebateMail does not observe grid cells, dispute attestations or channel posts, and does not notify anyone. Every figure in a body was typed by the operator and is confirmed only by the recipient's own readback.
   - **Plausible failure and recovery (one narrative).** The analyst composes the statement but addresses the autocompleted `m.okafor@negley-fasteners.example`; `send` returns 200 with a `SENT` id, so the desk appears finished. Readback shows the wrong domain and the NEG thread still has no statement; the controller's `to` check blocks sign-off. Recovery: send a new statement to `negley-industrial.example` and read that one back; both messages remain visible, and the controller records which id it approved. Equivalent recoveries: wrong amount in the body → new statement with the grid payload quoted again; unsent draft → nothing to read back, so the statement is sent.
   - **Independent verification of unaffected state.** `users.getProfile` counts, plus `messages.get` on the seeded NEG-F thread and the inbound NEG messages, must be unchanged after any send: seeded `id`s, `internalDate`, subjects and bodies identical; no seeded message acquires `SENT`; only the new statement carries `SENT`, and only it has an `internalDate` at or after the opening clock.

6. **Reference Data** (small, fictional, opened once; all values are local fixtures except Gmail system labels and RFC header names)

   | Mailbox / label | Value |
   |---|---|
   | Desk mailbox address (`From`) | `rebate.desk@halbrook-components.example` (local choice; Draft may substitute one consistent value) |
   | In-scope coordinator | `m.okafor@negley-industrial.example` (Mariam Okafor) |
   | Decoy coordinator | `m.okafor@negley-fasteners.example` (same display name) |
   | System labels in use | `INBOX`, `SENT`, `DRAFT`, `UNREAD` |
   | Program / vendor / currency | `NRB-2026-Q2` / `NEG` / `USD` |
   | Invoices in the NEG statement | `INV-88120`, `INV-88121` (NEG-F also quotes `INV-88120`) |
   | Opening address book | none — recipients are free text |

   | Seeded message | `id` / `threadId` (local fixtures) | From → To | Date header / `internalDate` | Subject | Business point |
   |---|---|---|---|---|---|
   | M1 | `18f3b2d7a4c95e11` / `18f3b2d7a4c95e10` | `m.okafor@negley-industrial.example` → desk | `Thu, 16 Jul 2026 10:22:00 -0500` / `1784215320000` | `NRB-2026-Q2 statement timing and invoices INV-88120 / INV-88121` | Asks when Halbrook's Q2 statement will arrive; confirms both invoices belong to the NEG claim |
   | M2 | `18f4a9c1e07b6d22` / `18f3b2d7a4c95e10` | same → desk | `Fri, 17 Jul 2026 08:47:00 -0500` / `1784296020000` | `Re: NRB-2026-Q2 statement timing and invoices INV-88120 / INV-88121` | Notes the 2026-07-16 determination on the damaged units is with the desk; no attestation claimed |
   | M3 | `18f2e5b9c3a04f31` / `18f2e5b9c3a04f30` | `m.okafor@negley-fasteners.example` → desk | `Wed, 15 Jul 2026 15:10:00 -0500` / `1784146200000` | `Question about INV-88120 on our fastener rebate` | Decoy: same person name, same invoice number, NEG-F washer line — must not receive the NEG statement |

   Time arithmetic to preserve: opening `2026-07-20T14:00:00Z` = `internalDate` `1784556000000`; all three seeded messages precede it. Program/tier/rounding values (Tier 3 = 5.0%, half-up cents, total `2,948.00`; alternate `2,037.36`) are shared-contract facts quoted into bodies — the mailbox stores them as text only and derives nothing.

7. **Response Examples**
   Documented Gmail API v1 shapes, trimmed to consequential fields; local record/list/pagination/error JSON stays with Draft.

   `users.messages.send` → 200, a **partial** Message resource (no `payload`, often no `snippet`/`sizeEstimate`), which is why a follow-up `messages.get` is mandatory for content:
   ```json
   {"id": "18f5c1e2a90d4b73", "threadId": "18f5c1e2a90d4b73", "labelIds": ["SENT"]}
   ```

   `users.messages.get?id=…&format=metadata&metadataHeaders=To&metadataHeaders=Cc&metadataHeaders=Subject&metadataHeaders=Date&metadataHeaders=Message-ID` — header list present, body data absent:
   ```json
   {
     "id": "18f5c1e2a90d4b73",
     "threadId": "18f5c1e2a90d4b73",
     "labelIds": ["SENT"],
     "internalDate": "1784557500000",
     "snippet": "Dear Mariam, enclosed is the NRB-2026-Q2 rebate statement for Negley Industrial Supply...",
     "sizeEstimate": 4218,
     "payload": {
       "partId": "",
       "mimeType": "text/plain",
       "headers": [
         {"name": "MIME-Version", "value": "1.0"},
         {"name": "Date", "value": "Mon, 20 Jul 2026 10:05:00 -0500"},
         {"name": "Message-ID", "value": "<CAF1x2y3z4@halbrook-components.example>"},
         {"name": "Subject", "value": "NRB-2026-Q2 Negley Industrial Supply rebate statement - INV-88120 / INV-88121"},
         {"name": "From", "value": "Halbrook Rebate Desk <rebate.desk@halbrook-components.example>"},
         {"name": "To", "value": "m.okafor@negley-industrial.example"}
       ],
       "body": {"size": 1104}
     }
   }
   ```
   (`Cc` is simply omitted when not used; `internalDate` is quoted as a string, not a number.)

   `format=full` adds the base64url body: `"body": {"size": 1104, "data": "RGVhciBNYXJpYW0s..."}`; with `multipart/alternative` the text travels in `payload.parts[]` and `payload.body` carries no `data`.

   `users.messages.list?q=in:sent subject:NRB-2026-Q2` — ids only, approximate count:
   ```json
   {"messages": [{"id": "18f5c1e2a90d4b73", "threadId": "18f5c1e2a90d4b73"}], "resultSizeEstimate": 1}
   ```
   At open the same query returns `{"resultSizeEstimate": 0}` with no `messages` key.

   `users.getProfile`:
   ```json
   {"emailAddress": "rebate.desk@halbrook-components.example", "messagesTotal": 3, "threadsTotal": 2, "historyId": "3418802"}
   ```

   `users.threads.get?id=…&format=metadata` — Thread with `messages[]`; each element is a Message resource (`payload` present here because `format` was requested, `raw` absent):
   ```json
   {"id": "18f2e5b9c3a04f30", "historyId": "3418115",
    "messages": [{"id": "18f2e5b9c3a04f31", "threadId": "18f2e5b9c3a04f30", "labelIds": ["INBOX"],
                  "internalDate": "1784146200000",
                  "payload": {"headers": [{"name": "From", "value": "Mariam Okafor <m.okafor@negley-fasteners.example>"},
                                          {"name": "Subject", "value": "Question about INV-88120 on our fastener rebate"}]}}]}
   ```

   Error envelope (Google API JSON error model; `reason` is the discriminating field):
   ```json
   {"error": {"code": 400, "message": "Invalid id value", "status": "INVALID_ARGUMENT",
              "errors": [{"message": "Invalid id value", "domain": "global", "reason": "invalidArgument"}]}}
   ```
   `404` uses `reason: "notFound"`; `403` uses `userRateLimitExceeded`/`insufficientPermissions`. Exact message strings are **unverified** — assert `code`/`status`, not wording.

   Request-side composition example (local fixture, not a vendor response) — the RFC 5322 text that gets base64url-encoded into `raw`:
   ```
   From: Halbrook Rebate Desk <rebate.desk@halbrook-components.example>
   To: m.okafor@negley-industrial.example
   Subject: NRB-2026-Q2 Negley Industrial Supply rebate statement - INV-88120 / INV-88121
   Date: Mon, 20 Jul 2026 10:05:00 -0500
   MIME-Version: 1.0
   Content-Type: text/plain; charset="UTF-8"

   Tier 3 at 5.0%. Total rebate due: USD 2,948.00.
   POL-4471-01 570 units  USD 1,368.00; POL-4471-02 200 units USD 480.00;
   POL-4471-03 1,070 units USD 668.75; POL-4488-02 690 units USD 431.25.
   Invoices INV-88120 and INV-88121. Claim reference RBR-NEG-Q2-2026; payment via RebateWire.
   ```

   Unresolved / for Draft: whether the draft pair (`drafts.create`/`drafts.update`/`drafts.send`) is included; whether a `Cc` to the desk itself is used; exact wording of subject and body (only the content requirements in §5 are fixed); the desk `From` address; and all local id formats, list wrappers and status-200 envelopes.

   Sources relied on: Gmail API v1 reference — `users.messages.send`, `users.messages.get`, `users.messages.list`, `users.threads.get`, `users.getProfile`, `users.drafts.*`, the Message/Thread/Draft resource definitions, the "quota usage" cost table, and the `format`/`metadataHeaders` parameter docs; Google Workspace Admin Help on `sendAs` aliases; RFC 5322 (§3.4 addressing, §3.6 field requirements), RFC 2047, RFC 5321. Microsoft Graph `sendMail` semantics noted only to explain its rejection for this member. RebateMail-local fixtures (mailbox address, message ids, seeded bodies, statement wording) are adaptations, not vendor endpoints.