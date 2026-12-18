1. **Direction**
   AlumniPost is the outreach mailbox for Calderbrook University's Office of Alumni & Donor Relations: the third member of AlumniDonorDesk, where the coordinator composes, sends and independently reads back the FY27 opening-batch acknowledgements (`ACK-2026-07-OB`) over a general-purpose mail store that performs no eligibility, identity or suppression checks.

2. **Overview**
   One signed-in operator — the alumni relations outreach coordinator — works a single office mailbox. Two connected workflows: (a) **compose / keep / send** an acknowledgement to an address the operator types, citing the gift ID(s) and reconciliation reference as free text; (b) **independent readback** of the sent message, thread, recipient, subject, body and server timestamp, plus the sent listing used to prove exactly one message per contactable donor and none to a suppressed one. Recipients are not records the mailbox owns; the authoritative donor address, display name and `ANONYMOUS` / `DO_NOT_CONTACT` flags live in AlumniGifts, and the mailbox neither reads them nor blocks anything typed.

   Source basis: **Gmail API v1** (`users.messages.send`, `users.messages.get`, `users.messages.list`, `users.drafts.create`, `users.drafts.get`, `users.drafts.list`, `users.drafts.update`, `users.drafts.send`, `users.threads.get`), per the Gmail API v1 reference for the `Message`, `Draft` and `Thread` resources, the `format`/`metadataHeaders`/`maxResults`/`pageToken`/`q` parameters, and the Google API standard error model. This run had no web access, so those documents are cited by name from training knowledge, not linked; details I could not confirm are flagged below rather than invented. Microsoft Graph `sendMail` was considered and **rejected** so the simulator is not a blend of two providers (Graph would additionally make `saveToSentItems` optional and return `202` with an empty body; Gmail always files sent mail under `SENT` and returns a message resource).

   Scope/exclusions once: one mailbox (`userId: "me"`, no multi-user permissions, no `sendAs` aliases), plain and HTML bodies with no attachments, drafts, threads, label-scoped listing, and per-message readback. Excluded: attachment upload, label CRUD, filters/settings, push notifications, trash/delete/unsend (relevant — see §5 corrections), delegation, and any business rule about gifts, donors or contact flags (owned by AlumniGifts and AlumniGrid).

3. **Entities**
   - **Mailbox** — the office account (fictional address chosen by Draft, e.g. `alumni@calderbrook.edu`). Owns every message, draft and thread below. The `From` of everything it sends is this account; the API's `userId` path parameter is fixed to the signed-in user and need not be exposed locally. Gmail files all sent mail under `SENT`; there is no "don't save" option.
   - **Message** (source resource) — server-owned: `id` (opaque string, server-assigned), `threadId` (string), `labelIds[]` (`SENT`, `DRAFT`, `INBOX`, `UNREAD`, …), `snippet` (server-truncated preview), `historyId` (numeric string), `internalDate` (**string of milliseconds since the Unix epoch, UTC** — the server timestamp; `2026-07-20T14:00:00Z` = `"1784556000000"`), `sizeEstimate` (integer, bytes), `payload` (`mimeType`, `headers[]` of `{name, value}`, `body{attachmentId?, size, data}`, `parts[]`), and `raw` (base64url RFC 2822 source, returned only when `format=raw`). Body bytes arrive in `payload.body.data` (or per `parts[]` entry) base64url-encoded; the **decoded** text is authoritative for "exactly what went out".
   - **Recipient set** — the `To`/`Cc`/`Bcc` addresses the operator typed, stored verbatim once syntactically valid. The mailbox holds **no** donor IDs, no ownership of addresses, no address book. Mapping address → `D-…` donor is an AlumniGifts fact the operator carries in their head.
   - **Citation text** — gift ID(s) and `ACK-2026-07-OB` appear only as characters inside `subject` and `body`. There is no field for them and no validation; a message citing nothing is still sendable.
   - **Draft** — `{ id, message }` where the inner message carries `DRAFT`. Mutable until sent; `drafts.send` finalises it and the draft disappears from the drafts list. A draft is not visible to the sent listing, so an unsent acknowledgement cannot be mistaken for a delivered one.
   - **Thread** — `{ id, snippet, historyId, messages[] }`, ordered server-side; membership is decided by the server from `In-Reply-To`/`References` or an explicit thread reference, not by any business rule.
   - **Ordinary correspondence** — unrelated seeded threads/drafts (see §6) so the mailbox is not empty and so a new acknowledgement must be found within, not instead of, existing traffic.

4. **Tools** (source operations; local names/signatures are Draft's to choose)
   - **Send a composed message** — `POST /gmail/v1/users/{userId}/messages/send`, body `{"raw": <base64url RFC 2822>}`. Effects: server sets `From`, `Date`, `Message-ID`, `internalDate`, `SENT` label, assigns `id`/`threadId`, stores headers/body exactly as submitted. Returns the created message resource (identifier fields; content must be re-read). Refuses only *syntactic* problems: non-base64url `raw` or malformed address → `400` `invalidArgument`; no recipient at all → failure (Gmail requires at least one `To`/`Cc`/`Bcc`; exact message string unconfirmed). It does **not** refuse a wrong-but-valid recipient, an empty subject, an empty body, a missing gift ID, a do-not-contact donor, or a second copy of an already-sent acknowledgement.
   - **Read one stored message** — `GET /gmail/v1/users/{userId}/messages/{id}`, `format` ∈ `full` (default) | `metadata` (+`metadataHeaders`) | `minimal` | `raw`. Returns the message resource including `internalDate`, `labelIds`, headers and body data. This is the independent verification path: it never consults what was submitted.
   - **List mailbox messages** — `GET /gmail/v1/users/{userId}/messages` with `q` (Gmail search syntax: `subject:`, `to:`, `from:`, `newer_than:`, space = AND, `OR` must be uppercase), `labelIds[]`, `maxResults` (default 100, max 500), `pageToken`, `includeSpamTrash`. Returns `{messages:[{id, threadId}], nextPageToken?, resultSizeEstimate}` — identifiers only, so proving recipient/subject/body requires one `get` per message. Useful queries: `label:SENT subject:ACK-2026-07-OB`, `to:<address>`.
   - **Create a draft** — `POST /gmail/v1/users/{userId}/drafts`, body `{"message":{"raw": …}}`; returns `Draft{id, message{…}}`. Same syntactic acceptance as send; nothing is transmitted.
   - **List drafts** — `GET …/drafts` (`maxResults`, `pageToken`, `q`); returns `{drafts:[Draft], nextPageToken?, resultSizeEstimate}`. Used to prove which acknowledgements were prepared but not sent.
   - **Read one draft** — `GET …/drafts/{id}` with optional `format`; returns the stored `Draft` content, so a saved draft is verifiable before it goes out.
   - **Send an existing draft** — `POST …/drafts/send`, body `{"id": <draftId>}`; returns the sent message resource. The draft leaves the drafts list; read the sent message back **by the returned id** (whether that id equals the draft's inner message id is a documented-vs-actual detail I could not confirm).
   - **Read a thread** — `GET …/threads/{id}` (`format` as above, plus `metadataHeaders`); returns `{id, snippet, historyId, messages[]}`. Lets the operator prove the acknowledgement is (or is not) grouped with earlier correspondence to that donor.
   
   Optional eighth only if needed for recovery of a mis-worded *unsent* draft: `PUT …/drafts/{id}` with a new `raw`. Deliberately omitted: attachments, label management, trash/delete/modify, settings, watch/push.

5. **State & Rules**
   - **Syntax-only gate (sourced).** Acceptance is decided solely by whether the request is well formed: base64url `raw` encoding a valid RFC 5322 message and at least one syntactically valid address (Google API `invalidArgument` / standard Google error envelope). A valid address that belongs to the wrong person, a missing gift ID, a missing or blank subject, a body with no acknowledgement language, and a message that duplicates one already sent are all accepted and stored exactly. No autocorrection of address, name, subject or body (simulator requirement; consistent with Gmail, which stores submitted content without business validation).
   - **Stored-equals-submitted.** Headers and body are persisted as written; the server only adds transport headers (`From`, `Date`, `Message-ID`), the `SENT`/`DRAFT` label and the internal date. Decoded body text must equal the submitted text; exact transfer encoding of `payload.body.data` is unspecified, so verification compares decoded content, not bytes.
   - **Timestamp authority.** `internalDate` is server-assigned at send time in UTC milliseconds; the office reads it in America/New_York (EDT, UTC−4, so `1784556000000` displays as `2026-07-20 10:00:00 EDT`). July has no DST ambiguity. The mailbox has no notion of the `ACK-2026-07-OB` due date (2026-07-24) and imposes no deadline or expiry.
   - **Immutability and correction path.** A sent message cannot be altered or un-sent through this surface (and unsend/trash is out of scope). Mistaken recipient or mistaken wording is corrected by **sending a new, corrected message** and proving by readback — `id`, `internalDate`, `To`, subject/body — which one is right; the wrong one remains in the sent list forever. This is the grounded form of the brief's recovery rule.
   - **Suppression and eligibility live elsewhere.** `ANONYMOUS` / `DO_NOT_CONTACT` and gift status are AlumniGifts facts; cleared/eligible rows are AlumniGrid facts. The mailbox will happily send to a suppressed donor or cite a cancelled gift — that is the designed failure surface, detected only by comparing the sent list against the other members.
   - **Duplicates and repeats.** Two sends of identical content produce two distinct messages with distinct `id`s and `internalDate`s; no dedupe. Legitimately repeated giving by one donor under two gift IDs normally yields one acknowledgement citing both; the mailbox does not care which.
   - **Threading.** New mail forms a new thread unless the request carries `In-Reply-To`/`References` (or an existing thread) — server-side, unvalidated. Reply-threading must not be relied on to link an acknowledgement to a donor.
   - **`From` identity.** Mail leaves as the signed-in mailbox; arbitrary `From` spoofing needs `sendAs` configuration, which is out of scope — so the acknowledgement's sender is fixed and the donor-visible identity is entirely determined by recipient content.
   - **Uncertain / unknown, left to Draft:** exact `messages.send` populated fields; whether a sent draft's message `id` changes; exact wording of `invalidArgument` reasons; whether `Bcc` survives readback in headers (assume it may not; verify through the intended `To`); Gmail's handling of addresses it considers deliverable-but-nonexistent (the simulator should accept any syntactically valid address, per the brief's "no business checks").

6. **Reference Data**
   - **System labels needed**: `SENT` (every accepted send), `DRAFT`, `INBOX`, `UNREAD` (unrelated seeded received mail). No custom labels are required.
   - **`format` enum**: `full`, `metadata`, `minimal`, `raw`; `metadataHeaders` used with `metadata`.
   - **Paging**: `maxResults` default 100, maximum 500; `nextPageToken` opaque; `resultSizeEstimate` approximate.
   - **Office sending identity** (fictional, Draft may pick): `Calderbrook University Office of Alumni & Donor Relations <alumni@calderbrook.edu>`, signature naming Calderbrook University, Asheville, North Carolina and the office's phone; time zone display America/New_York.
   - **Opening ordinary correspondence** (unrelated, at most a handful; no `ACK-2026-07-OB` message and no acknowledgement for any `OB-2026-07` gift may exist): e.g. a `SENT` thread about the October homecoming brunch with a class volunteer; an `INBOX` question about updating a mailing address; a `SENT` note thanking a library fund volunteer that predates 2026-07-01 and cites no gift ID; and one unrelated `DRAFT` (e.g. a save-the-date reminder) that is clearly not an acknowledgement. Representative donor addresses that the guidance's workflow will eventually type (authoritative home is AlumniGifts, not this member): `r.achebe@example.com` for `D-20851`; suppressed donors whose addresses must never appear in a sent acknowledgement.
   - **Not reference data here**: designation codes (`ANNUAL`, `SCHOLARSHIP`, `LIBRARY`, `ATHLETICS`), gift statuses, donor flags, batch window and totals — all owned by AlumniGifts/AlumniGrid; the mailbox only stores them if they appear as text in a subject or body.
   - **Prerequisites for reachability**: at least one contactable donor with a verified address, and at least one cleared gift ID, both obtainable from the other two members before any send is attempted.

7. **Response Examples**
   Values below are illustrative (fictional mailbox); **shapes** follow the Gmail API v1 `Message`, `Draft` and `Thread` resources and the Google standard error model.

   `messages.send` response (identifier fields; body is read via `get`):
   ```json
   {
     "id": "18f4c2a91b7d3e55",
     "threadId": "18f4c2a91b7d3e55",
     "labelIds": ["SENT"]
   }
   ```

   `messages.get?format=full` for a sent acknowledgement (abridged to consequential fields):
   ```json
   {
     "id": "18f4c2a91b7d3e55",
     "threadId": "18f4c2a91b7d3e55",
     "labelIds": ["SENT"],
     "snippet": "Dear Ms. Achebe, thank you for your gift of $500.00",
     "historyId": "482915",
     "internalDate": "1784557200000",
     "sizeEstimate": 2314,
     "payload": {
       "mimeType": "text/plain",
       "headers": [
         {"name": "From", "value": "Calderbrook University Office of Alumni & Donor Relations <alumni@calderbrook.edu>"},
         {"name": "To", "value": "Rosalind T. Achebe <r.achebe@example.com>"},
         {"name": "Subject", "value": "Thank you for your gift GF-2026-0709-0114 (ACK-2026-07-OB)"},
         {"name": "Date", "value": "Mon, 20 Jul 2026 10:20:00 -0400"},
         {"name": "Message-ID", "value": "<CAF1x...@mail.example.net>"}
       ],
       "body": {"size": 612, "data": "RGVhciBNcy4gQWNoZWJlLCB0aGFuayB5b3Ug..."}
     }
   }
   ```
   (`internalDate` `1784557200000` = 2026-07-20T14:20:00Z = 10:20 EDT; `data` is base64url of the submitted body.)

   `messages.list?q=label:SENT subject:ACK-2026-07-OB&maxResults=100`:
   ```json
   {
     "messages": [
       {"id": "18f4c2a91b7d3e55", "threadId": "18f4c2a91b7d3e55"},
       {"id": "18f4c2b07c8a11de", "threadId": "18f4c2b07c8a11de"}
     ],
     "resultSizeEstimate": 2
   }
   ```

   `drafts.create` response:
   ```json
   {
     "id": "r-7291846355021187331",
     "message": {"id": "18f4c1f0aa21c9b7", "threadId": "18f4c1f0aa21c9b7", "labelIds": ["DRAFT"]}
   }
   ```

   `threads.get` response (abridged): `{"id": "...", "snippet": "...", "historyId": "482915", "messages": [ <Message>, <Message> ]}`.

   Error (malformed address or bad `raw`):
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

   Unknown message id returns `404` with reason `notFound` in the same envelope.

   **Limitation stated plainly:** no response shape above was checked against live documentation during this run; the resource field sets, parameter defaults and the error envelope are given from the Gmail API v1 reference and Google's standard error model, while every concrete id, address, timestamp and body is simulation-local and must be regenerated as fixtures. Local list/draft/thread envelopes and any pagination the Draft stage adds are simulator choices, not vendor endpoints.