1. **Direction**
SponsorMail — the sponsor communications coordinator's business mailbox for Twin Forks Summit 2026: freely composed outbound mail (recipients, subject, body) that is stored verbatim with server timestamps and read back independently, with no contact, entitlement or contract-revision validation. It fills the "outreach that succeeds operationally without being business-correct" gap between SponsorCRM/SponsorRights (identity and entitlement) and SponsorGrid/SponsorChannel (plan and internal announcement).

2. **Overview**
Operator: the sponsorship operations coordinator for Twin Forks Summit 2026 (event TFS26, Bellwether Hall, Boise, Idaho; sponsor lock 2026-08-21; opening instant 2026-07-20T14:00:00Z = 08:00 MDT). The member models a real Google Workspace mailbox accessed through the **Gmail API v1** (`users.messages.send`, `users.messages.get`, `users.messages.list`, `users.threads.get`, `users.drafts.*`, `users.getProfile`). Two connected workflows: (a) *compose-and-send* — the coordinator sends the benefit-confirmation to the contact email obtained from SponsorCRM, naming Twin Forks Summit 2026 and revision TFS26-041-R4 from SponsorRights, then reads the stored message back (exact To/Cc recipients, subject, body, server timestamp) and hands the message id to SponsorGrid and SponsorChannel; (b) *draft-and-correct* — content is prepared as a mutable draft, revised while unsent, then sent; once sent, a message is immutable, so a wrong recipient or a stale revision is corrected only by an explicit new correction message that identifies itself and the superseded message id.

Scope exclusions, stated once: no contact directory, no entitlement/revision checking, no delivery/bounce simulation, no attachment handling beyond pass-through, no labels/threads administration, no mailbox settings or filters, no external SMTP ingress. SponsorMail is not SponsorCRM (it does not know which "Jordan Reyes" is CT-8842) and not SponsorRights (it does not know whether R4 or R5 is current).

3. **Entities**
Verified against the Gmail API v1 "Message resource", "Draft resource", "Thread resource", "Label resource" and `users.getProfile` reference pages.

- **Mailbox profile** (`users.getProfile`): `emailAddress` (string, the authenticated address, e.g. a fictional `sponsor-ops@…` address), `messagesTotal` (integer), `threadsTotal` (integer), `historyId` (string). Purpose: gives the operator the *From* identity and a discovery anchor; also the `userId` value ("me") for every call. Not a contact list.
- **Message**: `id` (string, mailbox-unique, opaque; Gmail ids look like `17c1a1b2c3d4e5f6`), `threadId` (string), `labelIds` (array of strings, e.g. `["SENT"]`, or `["DRAFT"]`, `["INBOX","UNREAD"]`), `snippet` (string — Gmail's short, truncated, whitespace-collapsed preview; not the body), `historyId` (string), `internalDate` (string containing **milliseconds** since the Unix epoch — Gmail's own message-creation/receipt timestamp, not the RFC 5322 `Date` header), `sizeEstimate` (integer, bytes, estimate), `payload` (MessagePart: `partId`, `mimeType`, `filename`, `headers[]` of `{name, value}` including `From`, `To`, `Cc`, `Subject`, `Date`, `Message-ID`, `MIME-Version`, `Content-Type`; `body` with `size` (integer) and `data` (base64url string); nested `parts[]`), and `raw` (base64url RFC 5322 message, returned only when `format=raw`). Consequential: Gmail has **no typed `to`/`subject`/`body` fields** — recipients and subject live in `payload.headers`, and body text lives in base64url `payload.body.data` (or `parts[].body.data` for multipart). `raw` and `payload` are mutually exclusive in practice (only one is populated per `format`).
- **Simulator-local recipient record (adaptation, not a vendor field)**: because the brief requires "stores exact recipients" and independent readback of recipients, SponsorMail additionally retains the composed `to`/`cc`/`bcc` strings exactly as supplied (display names and address forms preserved, Bcc included). Real Gmail exposes To/Cc in `payload.headers` but is not documented to return the Bcc header in the stored payload, and normalizes some header formatting; the local exact-recipient retention is therefore a labelled adaptation, not a claim about Gmail.
- **Draft** (`drafts` resource): `id` (draft id — **distinct from** its message id), `message` (a Message with `labelIds` containing `DRAFT`). Sending a draft returns a sent Message and removes the draft; the durable reference for downstream systems is the returned **message id**.
- **Thread**: `id`, `historyId`, `messages[]` (Messages in the conversation, ordered). Sending with a `threadId` appends to that thread (Gmail applies thread subject semantics: a `References`/`In-Reply-To` thread or a matching subject).
- **Label**: `id`, `name`, `type` (`system` | `user`), `messageListVisibility`, `labelListVisibility`. Only system labels matter here.
- **Shared cross-system keys used by this member's records (from the brief)**: event `TFS26`, sponsor `SP-2047`, contract `TFS26-041`, revision `TFS26-041-R4`, contact `CT-8842`. SponsorMail stores them only as free text inside subject/body — it never parses, validates or promotes them to fields.

4. **Tools**
Verified endpoint behavior from the Gmail API v1 reference; local tool names/argument names/envelopes are Draft's choice.

- **Send a message** — source: `POST /gmail/v1/users/{userId}/messages/send`, body is a Message resource whose only meaningful field is `raw` (base64url RFC 5322 message, required), optional `threadId` to append to an existing thread. Documented: returns **HTTP 200 with the sent Message resource** (id, threadId, labelIds including `SENT`, internalDate, sizeEstimate). Transport-level refusals only: 400 for missing/undecodable `raw` or an unparseable RFC 5322 message; 403/429 for quota — quota is out of scope for the simulator. No receiver-existence check, no dedup, no content validation: any syntactically valid address set and any body text is accepted and assigned a new id. Local adaptation: accept structured `to`/`cc`/`bcc`/`subject`/`body` inputs and encode them to `raw` internally, so "freely composed recipients, subject and body" is the operator-facing surface (see Response Examples for the raw contract).
- **Read a message** — source: `GET /gmail/v1/users/{userId}/messages/{id}` with `format` = `full` (default) | `metadata` (with `metadataHeaders` repeated query params) | `minimal` (id/threadId/labelIds only, no headers) | `raw`. Returns the Message; **404** for an unknown id. Consequential: `minimal` cannot prove a recipient, `metadata` cannot prove the body, and `snippet` is truncated — exact body verification requires `full`/`raw`. The same call reads a draft's message (it carries the `DRAFT` label), but not by draft id.
- **List messages** — source: `GET /gmail/v1/users/{userId}/messages` with `labelIds[]` (e.g. `SENT`, `INBOX`), `q` (Gmail search syntax, e.g. `subject:"Twin Forks Summit 2026"`, `to:jordan.reyes@…`, `rfc822msgid:…`), `maxResults` (default 100, max 500), `pageToken`, `includeSpamTrash`. Returns `{ messages: [{id, threadId}], nextPageToken, resultSizeEstimate }` — ids only, so an id discovered here must be re-read before it is trusted as evidence. Used to find the sent confirmation and to enumerate decoy mail.
- **Read a thread** — source: `GET /gmail/v1/users/{userId}/threads/{id}` (`format` full/metadata/minimal). Returns `{id, historyId, messages[]}`; useful for proving a correction message sits in the same conversation as the original and cites it.
- **Create a draft** — source: `POST /gmail/v1/users/{userId}/drafts`, body `{ "message": { "raw": … } }` (also accepts a plain raw upload body). Returns a Draft `{id, message{id, threadId, labelIds:["DRAFT"]}}`. Drafts are the only mutable composition surface: the coordinator can hold a message unsent, inspect it, and rewrite it before it ever reaches a recipient.
- **Update a draft** — source: `PUT /gmail/v1/users/{userId}/drafts/{id}`, body `{ "message": { "raw": … } }`. Full replacement of the draft's content; returns the new Draft state. Evidence rule for the operator: read the draft (via its message id) **before** overwriting, because the response shows only the new content and the prior content is not returned. `DELETE /drafts/{id}` exists but is peripheral.
- **Send a draft** — source: `POST /gmail/v1/users/{userId}/drafts/send`, body `{ "id": <draft id> }`. Returns the sent Message (SENT label, new internalDate); the draft is removed. Ids are not interchangeable: draft id ≠ message id, and the message id may change on send — downstream references must use the id returned by this call.
- **Mailbox profile** — source: `GET /gmail/v1/users/{userId}/profile`. Returns `{emailAddress, messagesTotal, threadsTotal, historyId}`. Used once to establish the sender identity and the self-address the operator quotes in the confirmation.

That is eight operations: send, get, list (SENT/INBOX discovery), thread read, draft create/update/send, profile. No aliases, no label/admin/settings surface, no getters beyond these.

5. **State & Rules**
- **Send effects (documented).** A successful `messages.send` creates a new message with a new `id`, a `threadId` (new thread unless one is supplied), label `SENT`, and `internalDate` set by the server at send time in milliseconds since the epoch (opening instant 2026-07-20T14:00:00Z = `"1784556000000"`). Because Gmail does not validate recipient existence or business content, a message addressed to the wrong (decoy) contact, or whose body omits the contract revision, is still stored and returns 200 — this is exactly the environment's required behavior, not a relaxation. *(Sourced: Gmail API v1 send reference — send returns the created Message; recipient existence is verified only by asynchronous delivery/bounce outside the API call. Simulator choice: bounces are not simulated, so an undeliverable address produces no evidence at all — the only observable is the stored recipient string.)*
- **Timestamp authority.** `internalDate` is the authoritative server timestamp; the `Date` header in `raw` is caller-supplied, is not overwritten, and can therefore be arbitrary or backdated. Rules: evidence of "when it was sent" comes from `internalDate` only; the body of the message may quote Boise local time (MDT, UTC-6) but that is content, not a timestamp. Do not invent clock skew or future tolerances; a generated `Date` header must not be treated as proof of ordering. *(Documented: `internalDate` = "internal message creation timestamp … milliseconds since the Unix Epoch".)*
- **Idempotency and immutability.** There is no message update operation in the API; a sent message's recipients, subject and body cannot be edited. Sending identical content twice yields two distinct messages and ids — there is no dedup and no autocorrect. Correction is therefore a **new** message that names itself as a correction and cites the superseded message id (and, per the brief, the correct revision), or, for unsent content, a draft rewrite. Retirement path for a known-wrong send: the original stays in `SENT` as immutable history; the correction becomes the current evidence and its id — not the original's — goes into SponsorGrid.
- **Draft lifecycle (documented, partly adapted).** `create draft` → `DRAFT` label, mutable; `update draft` → full content replacement, prior content must be captured beforehand; `send draft` → SENT message, draft removed, **use the returned message id**. *Adaptation/uncertain:* Gmail documents that a draft's message id may change when the draft is updated or sent; the simulator must therefore never let a draft's message id stand in as the durable downstream reference.
- **Readback sufficiency rules (documented consequences).** `snippet` is truncated and whitespace-collapsed — insufficient to prove exact body text. `format=minimal` returns no headers — insufficient to prove recipients. `format=metadata` with `metadataHeaders=To,Cc,Subject,Date` proves addressing and subject but not body. Only `format=full` (decode `payload.body.data` / `parts`) or `format=raw` proves the exact body. Business correctness ("was this sent to CT-8842's address and did it cite TFS26-041-R4?") is *always* established by comparing readback against SponsorCRM (`CT-8842` email) and SponsorRights (`TFS26-041-R4`), never by the 200 status.
- **Transport refusals (documented, boundary).** 400 for `raw` that is not base64url-decodable or not parseable as RFC 5322; 404 for an unknown message/draft/thread id; 403/429 quota (not simulated). *Adaptation:* the local surface should reject a send with no recipients at all as a transport error (real Gmail rejects messages with no To/Cc/Bcc recipient), while explicitly accepting an arbitrary, unknown, same-name or duplicate recipient string and any body that omits business fields — this is the only refusal boundary and it is about message syntax, not business meaning.
- **Unsent drafts and mistaken inputs in coverage.** (i) A draft citing the superseded revision R3 seeded at opening: it must remain a draft; sending it unchanged is permitted by the mailbox and is a business error detectable by comparing to SponsorRights; the correct recovery is `update draft` then `send draft`. (ii) A send whose `to` was picked from a same-name contact: stored, 200, corrected by a new correction message. (iii) A draft overwritten by mistake: recoverable only if its content was read before overwrite. (iv) A caller assertion in the body ("this confirms R4") never contradicts knowledge held elsewhere — SponsorMail cannot check it, so downstream systems must reconcile against SponsorRights' own revision label.
- **Threading.** Providing `threadId` appends to the existing conversation; a correction appended to the original's thread keeps both ids resolvable and makes the supersession legible to a human reader. *(Documented: send accepts `threadId`; threads resource returns `messages[]`.)*
- **Shared identity boundary.** TFS26 / SP-2047 / TFS26-041-R4 / CT-8842 appear in this member only as free text inside subject and body. SponsorMail imposes no schema, no state machine, no catalog on them and must not be described as enforcing the shared states ACTIVE/PENDING/WITHDRAWN/CANCELLED/CONFIRMED.

6. **Reference Data**
Lookup codes and prerequisite fixtures SponsorMail needs; no contact or eligibility catalog exists here by design.

- **System labels (closed Gmail set, needed to scope reads):** `INBOX`, `SENT`, `DRAFT`, `TRASH`, `SPAM`, `UNREAD`, `STARRED`, `IMPORTANT` (`type: system`). Only `SENT`, `DRAFT` and `INBOX` are used by this workflow.
- **Read formats:** `full` (default), `metadata` (+`metadataHeaders`), `minimal`, `raw`.
- **MIME/header values needed to parse stored messages:** `text/plain; charset="UTF-8"`, `multipart/alternative`; headers `From`, `To`, `Cc`, `Subject`, `Date`, `Message-ID`, `MIME-Version`, `Content-Type`.
- **Encoding:** base64url (RFC 4648 §5) for `raw` and `body.data`; RFC 5322 for the message itself; addresses in `Name <local@domain>` or bare `local@domain` form. All fixture addresses must be fictional (e.g. `…@northwindpayments.example`, `…@twinforkssummit2026.example`) so no real domain is mailed or implied.
- **Prerequisite opening fixtures (all stamped before 2026-07-20T14:00:00Z; ids allocated by Draft):**
  1. Mailbox profile: the coordinator's own address plus `messagesTotal`/`threadsTotal`/`historyId` consistent with the seeded messages.
  2. In `SENT`: an earlier confirmation for contract TFS26-041 at **revision R3** to CT-8842's address — the "cites an older revision" decoy; plus one unrelated logistics message (e.g. load-in access at Bellwether Hall) that must stay untouched.
  3. In `INBOX`: a message from a **same-name** contact at a similarly named company (decoy `SP-3184` / contact `CT-8843`, display name "Jordan Reyes", different domain) asking about hospitality — the wrong-recipient trap for the reply.
  4. In `DRAFT`: an unsent draft for the R4 confirmation whose `to` is the decoy address and whose body cites R3 — the mutation/correction probe.
  5. No R4 confirmation exists at opening: it is created only by workflow step 6 at or after the opening instant. Later examples do not pre-exist as real messages.
- **Not present (and must not be invented):** a contact table, a revision table, an eligibility flag, a delivery-status record. SponsorMail cannot resolve CT-8842 or decide that R4 is current; those come from SponsorCRM and SponsorRights.

7. **Response Examples**
Verified Gmail API v1 shapes (from the Message/Draft/Thread resource and `users.messages.list`, `users.getProfile` references). All ids, addresses and body text below are simulator fixtures, not vendor data.

`users.messages.send` → **200** (abridged Message, `format=full`):

```json
{
  "id": "18f4a2c9d31b7e60",
  "threadId": "18f4a2c9d31b7e60",
  "labelIds": ["SENT"],
  "snippet": "Dear Jordan, This confirms Northwind Payments' benefits for Twin Forks Summit 2026 under contract TFS26-041-R4 …",
  "historyId": "41277",
  "internalDate": "1784556000000",
  "sizeEstimate": 3841,
  "payload": {
    "partId": "",
    "mimeType": "text/plain; charset=\"UTF-8\"",
    "headers": [
      {"name": "From", "value": "Sponsor Ops <sponsor-ops@twinforkssummit2026.example>"},
      {"name": "To", "value": "Jordan Reyes <jordan.reyes@northwindpayments.example>"},
      {"name": "Subject", "value": "Twin Forks Summit 2026 — benefit confirmation, contract TFS26-041-R4"},
      {"name": "Date", "value": "Mon, 20 Jul 2026 08:00:00 -0600"},
      {"name": "Message-ID", "value": "<CAF1x2y3@twinforkssummit2026.example>"},
      {"name": "MIME-Version", "value": "1.0"},
      {"name": "Content-Type", "value": "text/plain; charset=\"UTF-8\""}
    ],
    "body": {"size": 2740, "data": "RGVhciBKb3JkYW4sIFRoaXMgY29uZmlybXMgTm9ydGh3aW5k…"}
  }
}
```

`users.messages.get?format=metadata&metadataHeaders=To&metadataHeaders=Subject` → **200**, same envelope but `payload.headers` contains only the requested headers and `payload.body` is empty/omitted; `format=minimal` → `id`, `threadId`, `labelIds` only; `format=raw` → `raw` populated, `payload` omitted. `users.messages.get` with an unknown id → **404** (Gmail error body, e.g. `{"error":{"code":404,"message":"Requested entity was not found.","status":"NOT_FOUND"}}`).

`users.messages.list?labelIds=SENT&q=subject:"Twin Forks Summit 2026"&maxResults=10` → **200**:

```json
{
  "messages": [
    {"id": "18f4a2c9d31b7e60", "threadId": "18f4a2c9d31b7e60"},
    {"id": "18e0c74b9a12ff03", "threadId": "18e0c74b9a12ff03"}
  ],
  "nextPageToken": null,
  "resultSizeEstimate": 2
}
```

`users.drafts.create` → **200** `{ "id": "r-4f81c0", "message": { "id": "18f4b01c77aa9e42", "threadId": "18f4b01c77aa9e42", "labelIds": ["DRAFT"] } }` (draft id and message id differ). `users.drafts.send` → **200** with the sent Message (SENT label, fresh `internalDate`), and a subsequent `drafts.get` on that draft id returns 404.

`users.getProfile` → **200**:

```json
{"emailAddress": "sponsor-ops@twinforkssummit2026.example", "messagesTotal": 4, "threadsTotal": 3, "historyId": "41280"}
```

Unverified/unknown and left to Draft: the exact local tool signatures, the simulator's raw-versus-structured send input choice, how multipart bodies are stored locally, whether Bcc is echoed in stored recipients (the brief requires exact recipients, so Draft must store them even though Gmail's payload is not documented to return the Bcc header), pagination defaults, and the local error envelope for transport refusals. Local list/pagination/error JSON must not be presented as a Gmail shape.

Sources relied on (no web access this run, from working knowledge of the public documentation): Gmail API v1 reference — *Users.messages: send*, *Users.messages: get*, *Users.messages: list*, *Users.threads: get*, *Users.drafts: create / update / send*, *Users: getProfile*, and the *Message*, *Draft*, *Thread* and *Label* resource pages; RFC 5322 (Internet Message Format) and RFC 4648 §5 (base64url); the supplied EventSponsorOps brief for all shared facts (opening instant, keys, categories, states, workflow steps).