1. **Direction**

CampaignMail is Fieldnote Media's returns mailbox for the June 2026 Wren & Loom close: a single Gmail-API-v1-shaped mailbox in which the performance analyst composes, stages, sends and independently reads back channel returns, hold notes and corrections to freely typed recipients — with no recipient, eligibility or content check, so a wrong address or a missing required field persists with a 200 status.

2. **Overview**

Operator: Ivy Okafor, performance analyst at Fieldnote Media. The mailbox is the last hop of the CampaignLedger close: she takes the published META/GOOG summary rows and the held TIKT row from the Jun-2026 Channel Summary block in CampaignGrid, types each figure into a message addressed per the CampaignLimits routing register, sends it, and then re-reads the sent message (recipient, subject, body, send time) rather than trusting the send response. Grounding: **Google Workspace Gmail API, v1** (`gmail.googleapis.com/gmail/v1`, resources `users.messages`, `users.drafts`, `users.threads`, verified from Google's Gmail API reference and guide, "Sending Email" / "Create and send draft messages"). Gmail is chosen over Microsoft Graph `sendMail` because Graph returns **202 Accepted with an empty body** and exposes no message identifier at send time, whereas Gmail's `messages.send` returns **200 OK with the persisted Message resource** (`id`, `threadId`, `labelIds`) — which is exactly the "HTTP-style 200 plus readback" contract the workflow needs. No other provider is blended in. Scope: one mailbox with a SENT view, a DRAFTS view, threads, message readback and an append-only sent history; exclusions: attachments, labels/taxonomy management, spam/trash, vacation responders, signatures, send-as alias administration, IMAP/SMTP envelope handling, and delivery/bounce simulation. Nothing about the routing register, caps, formulas or attribution is re-implemented here; those arrive from peers as business facts typed into message text.

3. **Entities**

**Message** — one persisted email, the mailbox's only durable evidence of a sent return.
- `id` (string, provider-assigned, opaque; Gmail message id, e.g. `18f2c9a1b7d34e55`). The readback key. Never derived from subject or recipient.
- `thread_id` (string) — thread membership; a message sent with an existing `thread_id` is appended to that thread (Gmail `messages.send` `threadId` field).
- `label_ids` (array of strings). A message sent by the authenticated user is labelled `SENT`; preloaded received mail carries `INBOX`/`UNREAD`. Gmail: sending automatically applies `SENT` and removes `DRAFT`.
- `internal_date` (integer, epoch milliseconds) — the server-recorded arrival time. This, not any `Date` header the composer wrote, is the authoritative send time for the close (business timezone America/New_York, EDT, UTC-4 at opening 2026-07-20T14:00:00Z).
- RFC 5322 headers carried in `payload.headers[]` as `{name, value}` pairs: `From`, `To`, `Cc`, `Bcc` (as composed; see the Bcc caveat in §5), `Subject`, `Date`, `Message-ID`, `In-Reply-To`, `References`.
- Body: `payload.mimeType` `text/plain` with `payload.body.data` (base64url) and a derived `snippet`; multipart only if the draft supplies an HTML alternative. Plain text is sufficient for every return, hold note and correction.
- `size_estimate` (integer, bytes).
- Immutability: the Gmail API has **no update/replace operation on a sent message** — `users.messages` exposes `get`, `list`, `send`, `insert`, `modify` (label changes only), `trash`, `delete`. There is no way to change a recipient, subject or body after send. This is the source fact behind the workflow's "the sent message cannot be edited, so she sends a corrected copy".

**Draft** — the staged, not-yet-sent composition.
- `id` (string, stable draft id, distinct from the underlying message id).
- `message` (`{id, threadId}` plus the composed headers/body). Replacing a draft's content (`drafts.update`, PUT semantics) **replaces the underlying message**, so the draft id survives while the message id changes — partial field edits do not exist.
- A draft is not a message in the mailbox: it is absent from `messages.list` and from any thread read until sent, and it disappears from `drafts` once sent.

**Thread** — the conversation readback unit.
- `id`, `historyId` (string), `messages[]` (chronological Message resources, oldest first).
- Threads are how "the earlier hold note stays readable … as superseded history" is observed: hold note and the later TIKT return share a thread only if the second send passes that `thread_id` plus `In-Reply-To`/`References`; otherwise they are two one-message threads and readback must show both.

**Recipient set** — free-form addresses/display names on `To`/`Cc`/`Bcc` (`"Priya Raman" <...>` form allowed). Only RFC 5322 syntax constrains them. Nothing links an address to the register, an employee, a channel or a thread.

4. **Tools**

Capabilities only; local names, signatures, defaults and envelopes are Draft's. Gmail endpoint and parameter names are given for fidelity. Suggested seven (one send primitive, so no redundant `send_message` alias):

- **List messages** — `GET /users/me/messages` (`q`, `labelIds`, `maxResults` default 100 / max 500, `pageToken`, `includeSpamTrash`). Returns ids + thread ids + `nextPageToken`, **not** recipients or subjects; `q` supports operators such as `to:`, `subject:`, `from:`, `after:`/`before:`, `in:sent`. Discovery/queueing only — documented Gmail search is word/stem based, so "exact recipient and exact subject tag" cannot be proven from this call.
- **Get message** — `GET /users/me/messages/{id}` (`format=full|metadata|minimal`). The verification call: headers, body, `internal_date`, `label_ids`, `thread_id`. Unknown id → 404.
- **Get thread** — `GET /users/me/threads/{id}`. Ordered `messages[]` for hold-note-then-return history.
- **Create draft** — `POST /users/me/drafts` with a composed message. Returns draft id + message id. **No validation against the routing register, no channel/campaign/eligibility check, no required-field check**; body may be empty or missing the policy's fields and the draft still persists.
- **Update draft** — `PUT /users/me/drafts/{id}` with a full replacement composition (Gmail semantics: replace, not patch). Same draft id, new message id. Used when a staged return is corrected before sending.
- **Discard draft** — `DELETE /users/me/drafts/{id}`. The recovery path for a wrong staged composition; never available for a sent message.
- **Send draft** — `POST /users/me/drafts/send` with the draft id (equivalently `messages.send` with `raw`). Returns **HTTP 200** and the persisted Message (`id`, `threadId`, `labelIds:["SENT"]`); accepts optional `threadId` to append to an existing thread. The response does **not** echo `To`, `Subject` or the body text, so it can never certify business correctness. Refusals are limited to transport-level faults: malformed base64url/`raw` or syntactically invalid address header → 400 `INVALID_ARGUMENT`; unknown draft id → 404.

Optional eighth, only if Draft needs it: **list threads** (`GET /users/me/threads`) — otherwise reachable via each message's `thread_id`.

5. **State & Rules**

- **Append-only send.** A successful send adds a new immutable message; it never mutates or removes an existing one, and no mailbox-wide side effect occurs (no auto-reply, no label other than `SENT`, no thread merge beyond the explicit `thread_id`). Sourced: Gmail `users.messages` has no update method.
- **Success ≠ correctness.** 200 + `{id, threadId, labelIds}` says only that bytes were stored. Recipient, subject, body and time must be read back with Get message; the register comparison is entirely the analyst's. Source: `messages.send` response shape; simulation adaptation: none needed.
- **No validation (adaptation boundary).** Gmail itself *does* reject malformed addresses and unverifiable `From` aliases (400). The simulator keeps only that syntactic floor and adds **no** recipient/register/required-field/content/duplicate checks: a syntactically valid wrong address (e.g. May's personal address instead of the register's distribution address) sends with 200, an empty or incomplete body sends with 200, a subject missing the tag sends with 200. Delivery failure/bounce is out of scope and unobservable — the mailbox shows a sent message, not a delivered one.
- **`From` is fixed.** The authenticated operator's account (`sendAs`) is the only sender; only recipients, subject and body are free. Gmail's rewrite-vs-error behaviour for a non-alias `From` in `raw` is not clearly documented — mark unknown; the simulator should pin `From` to Ivy's Fieldnote address rather than model rewriting.
- **No autocorrection.** Recipients are stored verbatim (case, display name, angle brackets), subjects byte-for-byte (no trim, no re-casing, no tag normalisation). The exact subject tag is the register's string and comparison happens outside the mailbox.
- **Draft lifecycle.** create → draft (message id M1) → update (draft id kept, message id M2; M1 gone) → send (draft consumed, message M2 labelled `SENT`, now in threads/messages) or discard (draft deleted, never in SENT). Unsent drafts are absent from `messages.list` and from thread reads — correct behaviour, not data loss.
- **Correction path (terminal).** A sent wrong return is not edited or withdrawn: a new message is composed to the register recipient with the exact tag, carrying a line identifying it as the corrected return, and sent either into the same thread (with `In-Reply-To`/`References`) so the wrong one remains visible as history, or as a new message. Readback must show both, plus the wrong one unchanged at its original address — that persisting error is the evidence, not a defect. Discard/trash/delete is not offered as correction coverage for a known-wrong *sent* message.
- **Time.** `internal_date` is set by the mailbox at send; every seeded May message predates opening (`2026-07-20T14:00:00Z`). A composer-supplied `Date` header is preserved as a header and may disagree with `internal_date`; send-time verification uses the server value. No clock skew, no future tolerance.
- **Unaffected state.** May returns and ordinary correspondence read identically before and after the close: same ids, threads, recipients and subjects. Sending June mail creates new messages/threads only.
- **Ordering & paging.** `messages.list` results are provider-ordered (Gmail newest-first, not a documented guarantee); `resultSizeEstimate` is an estimate, not a count; `nextPageToken` must be followed before claiming a complete SENT view.
- **Bcc.** Gmail's treatment of a composed `Bcc` header in the stored sent copy is not documented with certainty — mark unknown; the workflow needs no Bcc.

6. **Reference Data**

CampaignMail seeds **no** routing data and owns no eligibility lookups. The register values (exact recipient address, exact subject tag incl. the TikTok hold tag, required body fields) are read from CampaignLimits and appear here only as free text the analyst types; nothing in the mailbox can validate them. Illustrative values for cross-member fixture alignment, not a closed catalogue: META → distribution address with tag like `[WL-01][META][2026-06]`; GOOG → `[WL-01][GOOG][2026-06]`; TIKT hold → `[WL-01][TIKT][2026-06][HOLD]`. Draft/Code should take the authoritative strings from CampaignLimits.

Opening mailbox (illustrative genealogy; every item dated before 2026-07-20T14:00:00Z, stable ids and thread ids, fictional people):

| id / thread | direction | To | Subject | date |
|---|---|---|---|---|
| May META return | sent by Ivy | `priya.raman@fieldnotemedia.com` (personal, **not** a register address) | `[WL-01][META][2026-05]` | 2026-06-02 |
| May GOOG return | sent by Ivy | `dev.anand@fieldnotemedia.com` | `[WL-01][GOOG][2026-05]` | 2026-06-02 |
| May TIKT return | sent by Ivy | `marco.silva@fieldnotemedia.com` | `[WL-01][TIKT][2026-05]` | 2026-06-03 |
| close kickoff (received) | from media finance lead | Ivy | `June close — returns due Jul 21` | 2026-07-17 |
| platform notice (received) | vendor notification | Ivy | `Summer Refresh pacing digest` | 2026-07-16 |

The May sends matter twice: they are the untouched prior-period evidence, and their personal addresses are the realistic trap the June register supersedes. May ids/thread ids are static seed; the June returns must be *created through the workflow* at the proper time, never pre-seeded.

7. **Response Examples**

Verified Gmail API v1 shapes (Gmail API reference, `users.messages.send`, `users.messages.get`, `users.messages.list`, `users.threads.get`, `users.drafts.create`); field sets are as documented, ids truncated.

`messages.send`/`drafts.send` → 200:
```json
{
  "id": "18f2c9a1b7d34e55",
  "threadId": "18f2c9a1b7d34e55",
  "labelIds": ["SENT"]
}
```

`messages.list` → 200 (no recipients or subjects; `resultSizeEstimate` is approximate):
```json
{
  "messages": [
    {"id": "18f2c9a1b7d34e55", "threadId": "18f2c9a1b7d34e55"},
    {"id": "18e0aa11c9d24f02", "threadId": "18e0aa11c9d24f02"}
  ],
  "nextPageToken": "09876543210987654321",
  "resultSizeEstimate": 5
}
```

`messages.get?format=full` (abridged: headers + body; `internalDate` is a string in the JSON representation, epoch ms):
```json
{
  "id": "18f2c9a1b7d34e55",
  "threadId": "18f2c9a1b7d34e55",
  "labelIds": ["SENT"],
  "internalDate": "1784983200000",
  "sizeEstimate": 1284,
  "snippet": "WL-01 Summer Refresh 2026 - META June 2026 return. Eligible groups 4 ...",
  "payload": {
    "mimeType": "text/plain",
    "headers": [
      {"name": "From", "value": "Ivy Okafor <ivy.okafor@fieldnotemedia.com>"},
      {"name": "To", "value": "paid-social-returns@fieldnotemedia.com"},
      {"name": "Subject", "value": "[WL-01][META][2026-06]"},
      {"name": "Date", "value": "Mon, 20 Jul 2026 10:04:11 -0400"},
      {"name": "Message-ID", "value": "<CAF1x9...@mail.fieldnotemedia.com>"}
    ],
    "body": {"size": 812, "data": "V0wtMDEgU3VtbWVyIFJlZnJlc2ggMjAyNiAtIE1FVEEg..."}
  }
}
```

`threads.get` (abridged: two messages, hold note then return — the superseded-history shape):
```json
{
  "id": "18f2c9a1b7d34e55",
  "historyId": "9900112",
  "messages": [
    {"id": "18f0bb02...", "threadId": "18f2c9a1b7d34e55",
     "payload": {"headers": [{"name": "Subject", "value": "[WL-01][TIKT][2026-06][HOLD]"}]}},
    {"id": "18f2c9a1b7d34e55", "threadId": "18f2c9a1b7d34e55",
     "payload": {"headers": [{"name": "Subject", "value": "[WL-01][TIKT][2026-06]"},
                              {"name": "In-Reply-To", "value": "<18f0bb02...@mail.fieldnotemedia.com>"}]}}
  ]
}
```

`drafts.create` → 200 (draft id stable, message id changes on `drafts.update`):
```json
{"id": "r-7654321", "message": {"id": "18f2c9a1b7d34e55", "threadId": "18f2c9a1b7d34e55"}}
```

Error (syntactic floor only), 400 — the only kind of refusal the mailbox contributes:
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

Unverified / left to Draft: local record, list page-envelope, SENT-view and thread-view JSON shapes and any local audit fields; the exact seeded May message ids, byte sizes and body text; whether a stored sent copy retains a composed `Bcc` header; Gmail's exact `From`-alias rewrite behaviour. No source response above should be read as evidence that a June message already exists.