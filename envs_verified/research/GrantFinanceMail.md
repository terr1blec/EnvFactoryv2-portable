1. **Direction**
`GrantFinanceMail` — the Office of Sponsored Programs finance correspondence store: an operator searches and reads inbound claim threads, must find the exact required reference in the message *body* (not the subject or sender name), and sends an internal notice whose exact recipients, subject, body and server timestamp are then read back. It fills the correspondence gap in GrantExpenseHub: no other member can testify to what was actually received or actually sent.

2. **Overview**
The operator is grant finance coordinator Rina Patel, working signed in to the OSP finance mailbox; other parties (Jordan Ellis, co-investigators, other submitters) are correspondents whose messages are records, not callers. Two connected workflows: (a) locate and read the June 2026 claim thread, judge from the decoded body text whether it contains `EXP-2026-06-014` plus award `AF-2026-0417` and the June 2026 window; if absent or mismatched the case is held and nothing downstream (invoice retrieval, ledger posting, approval notice) may follow; (b) compose/send the internal reconciliation notice and then read the sent copy back to prove recipients, subject, body, `SENT` label and server `internalDate` — a `200` send proves storage only.

Source grounding: the wire model is **Google Gmail API v1** (`users.messages`, `users.threads`, `users.drafts`, `users.labels` resources, `https://gmail.googleapis.com/gmail/v1/users/{userId}/...`), per the Gmail API v1 REST reference and the Gmail API guides on sending messages, managing drafts, and message format (RFC 2822 MIME, base64url per RFC 4648 §5). Where the guide leaves a detail undocumented (notably: whether `messages.send` echoes a populated `payload`, and bounce semantics) it is marked unknown below and left to Draft. **Simulator-local adaptations** (not vendor endpoints/behavior): the "me" mailbox is pinned to the OSP finance account; the operator supplies structured `to`/`cc`/`subject`/`body` and the simulator assembles the RFC 2822 MIME itself; only a text part is modelled (no binary attachments); no labels modification, trash/delete, drafts.update, history, push notifications, settings or send-as aliases; no delivery or bounce records.

Scope exclusions: GrantFinanceMail owns correspondence only. It holds no invoice records or states, no award caps, no balances, no postings and no worksheet rows; it performs **no** business validation of reference strings, recipients or content, and never decides eligibility.

3. **Entities**
- **Mailbox (account / userId).** The single authenticated OSP correspondence account. Gmail API addresses every call by `userId`, with `me` meaning the authenticated user; adaptation: `me` is fixed to the OSP finance mailbox and the operator cannot switch accounts. Ownership: owns messages, threads, drafts, labels. Not a business record; it carries no claim state.
- **Message.** Immutable mailed record. Documented Gmail v1 `Message` fields that matter here: `id` (string, opaque; treated as stable/immutable across reads), `threadId` (string), `labelIds` (array of string label IDs — for a sent notice contains `SENT`; inbound contains `INBOX` and typically `UNREAD`), `snippet` (string; server-generated truncated preview — **not** proof of body text), `historyId` (string; ignored by this member), `internalDate` (string of **milliseconds since epoch**, server-assigned), `sizeEstimate` (integer, approximate bytes), `payload` (`MessagePart` tree, present for `format=full`/`metadata`), `raw` (base64url RFC 2822 whole message; returned **only** with `format=raw`). Recipients and subject are read from `payload.headers` entries `To`, `Cc`, `Bcc` (Bcc only on the sender's own copy), `From`, `Subject`, `Date`, `Message-ID` (`headers[].name`, `headers[].value`). Consequential typing: `internalDate` is a **string** of milliseconds, not an ISO date; `sizeEstimate` and `MessagePart.body.size` are integers; `payload.filename` is `""` for inline text parts.
- **MessagePart / MessagePartBody.** `partId` (string, `""` for the root single-part), `mimeType`, `filename`, `headers[]`, `body{attachmentId, size, data}`, `parts[]` (absent on leaf parts). `body.data` is base64url of the part bytes; `body.attachmentId` appears for attachments (excluded here).
- **Thread.** Documented `Thread` fields: `id`, `snippet`, `historyId`, `messages[]` (array of `Message`). A claim thread is the inbound packet message plus any later replies; thread membership is Gmail's own grouping, not a business key, so a thread may contain the good packet and a later correction. Threading is **not** a substitute for the claim reference.
- **Draft.** Documented `Draft`: `id`, `message` (a `Message` with `labelIds` including `DRAFT`). A draft is stored locally, is absent from `SENT`, and is **not** delivered to any recipient — the unsent record that legitimately exists without any notice having been sent.
- **Label.** Read-only set of **system** labels; `id` equals the name for system labels: `INBOX`, `SENT`, `DRAFT`, `UNREAD`, `STARRED`, `IMPORTANT`, `SPAM`, `TRASH`. Search filters by label **ID**, not display name. User-created labels and any label write operations are out of scope.
- **Business facts carried as text only.** `EXP-2026-06-014`, `AF-2026-0417`, the June 2026 window, claim-level totals and the ledger posting reference exist in this member solely as characters inside a body string. GrantFinanceMail has no `Claim`, `Invoice`, `Award` or `Posting` record, no status catalog for them, and no lookup that would let it confirm any of these values.

4. **Tools** (≤8; each maps to a documented Gmail v1 operation; local names/signatures/envelopes left to Draft)
- **Search messages** — documented `GET /gmail/v1/users/{userId}/messages` with `q` (Gmail search query syntax: `subject:`, `from:`, `to:`, `rfc822msgid:`, quoted phrases), `labelIds` (repeated; label IDs), `maxResults` (**default 100, max 500**), `pageToken`, `includeSpamTrash` (default false). Returns `messages[]` of `{id, threadId}` only, plus `nextPageToken` and `resultSizeEstimate`; **no bodies are returned**, so the search result can locate candidates but cannot establish the required reference. Used to find the inbound packet and later to list `labelIds=["SENT"]` for readback.
- **Get message** — documented `GET /users/{userId}/messages/{id}` with `format` = `full` (default) | `metadata` | `minimal` | `raw`, and `metadataHeaders` (repeatable, honoured only for `format=metadata`). This is the only operation that returns decoded `payload.headers`/`payload.body.data`, so it is the operation that proves body text, recipients and `internalDate`. Refuses with `404` for an unknown message ID.
- **Get thread** — documented `GET /users/{userId}/threads/{id}` (`format` as above). Returns the ordered `messages[]` of one conversation so the operator can see whether the required reference appears in the packet message or only in a later reply.
- **Create draft** — documented `POST /users/{userId}/drafts` with body `{message: {raw, threadId?}}`; returns a `Draft` (`id`, `message.id`, `threadId`, `labelIds` incl. `DRAFT`). Effect: a stored, undelivered record. Used for the held case: the coordinator stages a hold message containing no approved total without any outgoing notice existing.
- **Send draft** — documented `POST /users/{userId}/drafts/send` with `{id}` (or an inline draft message); returns the sent `Message` (with `SENT`) and removes the draft. Effect: identical to sending directly, one message created.
- **Send message** — documented `POST /users/{userId}/messages/send` with `{raw, threadId?, labelIds?}`; `raw` is the base64url RFC 2822 message. Returns a `Message` (HTTP 200) with `id`, `threadId` and `SENT`. Effect: one immutable sent message; **no** check of the recipient, of the claim reference, of duplicates, or of private-detail leakage. Refusals are structural only: `400` for absent/malformed `raw` (bad base64url, unparseable MIME, no syntactically valid address in To/Cc/Bcc per RFC 5322), `401`/`403` for credential/scope problems; unknown docs for other cases are marked unknown below.

Omitted deliberately: `messages.modify`/label writes, `messages.trash`/`delete`, `drafts.update`, `drafts.list` (reachable via search with `labelIds=["DRAFT"]`), `threads.modify`, attachments get/upload, history and watch.

5. **State & Rules**
- **Send is acceptance, not approval.** Any syntactically valid send is accepted and stored, returns HTTP 200, and is delivered to whatever addresses appear in the headers — including a recipient outside OSP and a body with no reference at all. GrantFinanceMail never rejects a message because the reference is absent/mismatched or because it contains vendor invoice numbers; those are operator judgments, and the independent proof is a later read of the sent copy. Wrong-recipient and missing-reference sends therefore exist as evidence, not as errors.
- **Opening-state rule.** The mailbox must contain, before anything is sent: (i) Jordan Ellis's inbound packet message whose decoded body contains `EXP-2026-06-014`, `AF-2026-0417` and the 1–30 June 2026 window; (ii) decoys that fail one test each — a look-alike subject carrying the reference while the body omits it, a same display name "Jordan Ellis" from a different address that never names the required reference, and a same-address message for a different claim reference (e.g. `EXP-2026-05-021`); (iii) unrelated prior correspondence. All seeded `internalDate` values must be at or before the opening instant. No `SENT` notice for `EXP-2026-06-014` and no reconciliation hold exists at opening — later examples do not create them; they arise only by an operator send at the proper time.
- **Immutability and correction.** A sent message's content, recipients and `internalDate` never change (Gmail documents no unsend/recall; trashing is out of scope here). Recovery from a wrong recipient or an incomplete notice is to **preserve** the wrong message as evidence and send a **new** correction message that restates `EXP-2026-06-014` and the claim-level totals; the original cannot be edited, deleted or "fixed" in place. Likewise a draft may be revised only by drafts.update, which is out of scope: within this member, an unsent draft is simply never sent, or is discarded by leaving it alone — an unsent draft is invisible to the counterparty and is not evidence of a notice.
- **Server time, not client time.** `internalDate` is assigned by the server at receive/send time in epoch milliseconds; the `Date:` MIME header is preserved as text and may disagree with it. Readback of "when the notice was sent" therefore uses `internalDate` (converted to America/New_York for display: opening instant `2026-07-20T14:00:00Z` = `1784556000000` ms = 10:00 EDT), never a submitted timestamp or the header text.
- **Readback is mandatory because the send response is thin.** Documented `messages.send` returns the `Message` resource, but the reference does not guarantee a populated `payload` (headers/body) on that response. The operator must `GET` the returned `id` (format `full`) and compare `To`/`Cc` headers, `Subject`, decoded `body.data` and `internalDate` against intent. `snippet` is server-truncated and must not be used as body proof. This is exactly why a 200 cannot stand for business correctness.
- **Search is a locator, not a validator.** Gmail's `q` uses tokenized search with documented operators; it does not guarantee exact-string or punctuation-sensitive matching, so a query for `EXP-2026-06-014` can return look-alikes and can also miss an exact occurrence. Adaptation for the simulator: case-insensitive token/substring matching over sender, recipients, subject and body, with the documented operators limited to `subject:`, `from:`, `to:` and quoted phrases, and dates filtered by America/New_York business date; label filtering by system label ID. The business rule "the body must contain the exact reference" is an operator rule applied after reading the body, never a mailbox rule and never a search-hit rule.
- **Threading.** A sent notice may be supplied with a `threadId` (appended to that conversation) or without one (new conversation); grouping is Gmail's, so thread membership carries no evidentiary weight about which claim a message concerns. Unknown: exact Gmail threading heuristics for same-subject messages; Draft should implement explicit `threadId` or new-thread only and document it as an adaptation.
- **Delivery semantics.** Real Gmail accepts a syntactically valid message to a nonexistent or unknown recipient and reports the failure later asynchronously to the sender; this member models **no** bounce, no delivery receipt and no read receipt, so HTTP 200 means "stored and accepted", full stop. This is consistent with the brief's requirement to return 200 even for a wrong recipient.
- **Privacy boundary.** GrantFinanceMail must never be the place private line detail lives: the seeded inbound packet carries the claim reference, award, window and claim-level figure only, and the outbound notice carries claim-level approved/excluded totals only. Vendor invoice numbers, receipt artifacts and per-line amounts are GrantInvoices' records and must not appear in any seeded message body. The mailbox does not enforce this — the operator and the readback check do.
- **Handoffs.** GrantFinanceMail → GrantInvoices: the reference read from the body is the key the specialist uses in GrantInvoices; if absent or mismatched, no invoice work, no posting, no reconciled row, and the ledger stays at Travel USD 2,412.60 / Lab Supplies USD 2,755.00 with any outbound message being a hold without an approved total. GrantFinanceMail → GrantGrid: the same reference locates the June row by its column A text, not by sender or subject. GrantGrid → GrantFinanceMail: the reconciled row supplies the claim reference and the claim-level approved and excluded totals quoted in the notice; the posting reference, if quoted, is copied verbatim from GrantLedger and is not minted here. Shared version/identity keys are the brief's; mailbox-local `id`, `threadId`, `historyId` and `internalDate` stay inside this member and never become business identifiers.

6. **Reference Data**
System label IDs (read-only, needed by search filters and by sent/draft readback): `INBOX` (inbound), `SENT` (sent copies, incl. operator notices), `DRAFT` (unsent staged notices), `UNREAD`, `STARRED`, `IMPORTANT`, `SPAM`, `TRASH`.

Opening mailbox prerequisites (representative, ≤10; concrete addresses/subjects are proposed fixture values Draft may align with peers — the *properties* in the right-hand column are the requirement):

| Seed | From | Header subject | Body reference test | Labels |
|---|---|---|---|---|
| Packet (eligible) | `jordan.ellis@northbridge.example`, display "Jordan Ellis" | `June 2026 lab expenses — EXP-2026-06-014` | body contains `EXP-2026-06-014`, `AF-2026-0417`, 1–30 June 2026, claim-level total only | `INBOX`, `UNREAD` |
| Look-alike subject decoy | different address, display "J. Ellis" | `EXP-2026-06-014 — supporting documents` | body names no claim reference | `INBOX` |
| Same-name sender decoy | `jordan.ellis.contractor@…`, display "Jordan Ellis" | `Expense packet` | body references a different claim (e.g. `EXP-2026-05-021`) | `INBOX` |
| Prior-cycle mail | OSP staff | `May 2026 reconciliation closed` | no reference to this claim | `INBOX` |

Static environment values: the signed-in account is the OSP finance mailbox used by Rina Patel (adaptation: fixed `me`); currency USD, locale en-US, time zone America/New_York. Grant/claim identifiers (`AF-2026-0417`, `EXP-2026-06-014`), the June 2026 window, the 2026-07-24 due date and the opening totals are the brief's shared facts — seeded text must reproduce them exactly, and no other member's records (invoice states, caps, balances, posting references) may be copied in.

7. **Response Examples**
Verified Gmail v1 shapes below are minimal and abridged (field presence/typing per the Gmail API v1 reference); concrete IDs, dates and body text are simulator-local fixtures, not vendor data.

`GET /users/me/messages/{id}?format=full` → `Message` (note `internalDate` is a **string** of ms; `payload.body.data` is base64url; `filename` empty for inline text):

```json
{
  "id": "18f2c9a4b7d10e55",
  "threadId": "18f2c9a4b7d10e55",
  "labelIds": ["INBOX", "UNREAD"],
  "snippet": "June 2026 lab expense packet for award AF-2026-0417...",
  "historyId": "402118",
  "internalDate": "1784476800000",
  "sizeEstimate": 2841,
  "payload": {
    "partId": "",
    "mimeType": "text/plain",
    "filename": "",
    "headers": [
      {"name": "From", "value": "Jordan Ellis <jordan.ellis@northbridge.example>"},
      {"name": "To", "value": "OSP Finance <grantfinance@northbridge.example>"},
      {"name": "Subject", "value": "June 2026 lab expenses — EXP-2026-06-014"},
      {"name": "Date", "value": "Fri, 17 Jul 2026 16:12:05 -0400"},
      {"name": "Message-ID", "value": "<CAF1x9Q@northbridge.example>"}
    ],
    "body": {"size": 742, "data": "SnVuZSAyMDI2IGxhYiBleHBlbnNlIHBhY2tldCBmb3Ig..."}
  }
}
```

`GET /users/me/messages?q=EXP-2026-06-014&maxResults=100` → list result, **no bodies**:

```json
{
  "messages": [
    {"id": "18f2c9a4b7d10e55", "threadId": "18f2c9a4b7d10e55"},
    {"id": "18f2c9a4b7d10f01", "threadId": "18f2c9a4b7d10f01"}
  ],
  "nextPageToken": "0987654321",
  "resultSizeEstimate": 2
}
```

`POST /users/me/messages/send` (body `{"raw": "<base64url RFC 2822>"}`, optional `threadId`, `labelIds`) → `Message`; documented minimally, `payload` presence **unverified** — hence the mandatory `GET` readback:

```json
{
  "id": "18f2d3c17a904b62",
  "threadId": "18f2d3c17a904b62",
  "labelIds": ["SENT"]
}
```

`POST /users/me/drafts` → `Draft` (stored, undelivered, no `SENT`):

```json
{
  "id": "r-7712093845",
  "message": {
    "id": "18f2d3c17a904b62",
    "threadId": "18f2d3c17a904b62",
    "labelIds": ["DRAFT"]
  }
}
```

Error envelope — Google API standard error model (illustrative; the Gmail guide documents 400 for malformed `raw`, 401/403 for credentials/scope, 404 for unknown message or thread ID):

```json
{"error": {"code": 400, "message": "Invalid value", "errors": [{"message": "Invalid value", "domain": "global", "reason": "invalid"}], "status": "INVALID_ARGUMENT"}}
```

Local record/list/pagination/error JSON for this simulator, and the concrete seeded message bodies, are left to Draft. **Unknown / for Draft to settle:** whether `messages.send` echoes a populated `payload`; exact Gmail threading heuristics; Gmail's precise search-tokenization rules (the simulator uses case-insensitive token/substring matching and must not treat a hit as reference validation); behavior when a `SENT` draft ID is sent twice; and whether an empty `body.data` with `mimeType: "text/html"` only should be supported (recommend: text/plain only, documented as adaptation).

**Sources relied on (no web access this run):** Gmail API v1 REST reference — `users.messages` (`list`, `get`, `send`), `users.threads` (`get`, `list`), `users.drafts` (`create`, `send`), `users.labels`, and the `Message`, `MessagePart`, `MessagePartBody`, `Thread`, `Draft` and `Label` resource schemas; Gmail API developer guides on sending messages, creating/sending drafts and message format; Google API error model; RFC 2822 / RFC 5322 message and address syntax; RFC 4648 §5 base64url.