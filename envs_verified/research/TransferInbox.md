1. **Direction**

Build `TransferInbox`, the HR transfer coordinator's correspondence console for case `HR-TRF-26-0716-042`: an exact-match case thread and exact-message read surface modelled on the Microsoft Graph v1.0 mail API (`microsoft.graph.message`), which supplies the dated message references and the current-versus-obsolete slip-path correction that the rest of PeopleTransferHub consumes. It fills the entry-point gap: without it no member can discover the text of the current slip path, and no member may disclose the staff key.

2. **Overview**

Operator: the HR transfer coordinator working the departure handover for case `HR-TRF-26-0716-042` at the fixed opening clock `2026-07-20T14:00:00Z`. Two connected workflows live here: (a) open the exact case thread and enumerate its dated message references; (b) read one message by exact reference to obtain the literal shared-folder path it cites — the `2026-06-18` message cites an obsolete path, the `2026-07-16` message cites the current signed-slip path and states that the older draft is superseded. The mailbox is deliberately key-less: no staff key, no person name beyond the postal-style case narrative, no decision data.

Source grounding: the message resource, its read/collection/update operations and error envelopes are taken from **Microsoft Graph v1.0** (`message` resource; `message: get`; `user: listMessages` / list messages in a folder; `message: update`; Graph error responses) as documented in the Microsoft Graph REST API v1.0 reference for Exchange Online mailboxes. Exchange Web Services `FindConversation` / `GetConversationItems` is cited only as the alternative documented model for enumerating a dated thread. The HR case, its reference formats, the mailbox contents and every ID are fictional fixture data — there is **no public vendor specification for an "HR transfer inbox"**; Graph supplies the API semantics (opaque IDs, exact-ID reads, thread filtering, error codes, update restrictions) and nothing else. Scope is one inbound mailbox view of one case. Exclusions: no mail sending, no reply/forward, no attachments-in-body handling, no mailbox-wide search or export, no calendar/contacts, no draft composition, no downstream path resolution (that is TransferTree's), no staff or approval data.

3. **Entities**

**CaseCorrespondence (thread)** — the addressable correspondence container for one transfer case. Business key `case_reference` string, closed pattern `HR-TRF-YY-MMDD-NNN` → `HR-TRF-26-0716-042` (shared fact). In Graph this is the `conversationId` grouping key: a mailbox is filtered on `conversationId` equality to retrieve a thread; Graph v1.0 exposes no dedicated single-message-thread endpoint for mail (thread endpoints exist only for group conversations) (Graph v1.0 `message` resource; `user: listMessages`). Relationships: 1 case → N messages, ordered by `receivedDateTime`. Consequential derived fields for the operator: `message_references[]` (exact refs), date per message, and a body-free preview. The thread carries no staff key, no site, no decision. Simulator adaptation: the operator supplies the human case reference and never sees the opaque `conversationId`; the case reference *is* the thread key.

**MailMessage** — one received item (Graph `microsoft.graph.message`), formatted here as message ref `MSG-YY-MMDD-NN` (shared fact). Fields, with Graph types preserved:

- `id` — string, read-only, **opaque**; Graph guidance is not to parse or construct message IDs, and they are not guaranteed stable across mailbox moves; where a stable cross-mailbox reference is needed Graph documents immutable IDs requested with the `Prefer: IdType="ImmutableId"` header (Graph v1.0 `message` resource; `message: get`). Simulator mapping: the shared `MSG-…` ref plays this role and is the only value passed downstream or between members.
- `internetMessageId` — string, read-only, RFC 5322 `Message-ID` header value (RFC 5322 §3.6.4). Present for completeness; not a lookup key here.
- `conversationId` — string, read-only, thread grouping key (see above).
- `subject` — string.
- `body` — `itemBody` object: `contentType` enum `text | html`, `content` string. The cited tree path appears verbatim inside `content`; it is plain text, not a link, and the mailbox does not validate it.
- `bodyPreview` — string, first 255 characters of the body.
- `from` / `sender` / `toRecipients[]` / `ccRecipients[]` — `recipient` objects `{emailAddress:{name, address}}`.
- `receivedDateTime`, `sentDateTime` — `dateTimeOffsetString`; `sentDateTime` is null on drafts. All fixture messages are received and sent, `isDraft = false`.
- `isRead` — boolean; `hasAttachments` — boolean (false in fixture); `importance` — `low | normal | high`; `parentFolderId` — string; `categories` — string[]; `webLink` — string.
- `flag` / `followUpFlag` — not used in fixture.

Fixture messages (shared facts, copied exactly):

| Message | Received (date fixed; time illustrative) | From → To | Contains | Does not contain |
|---|---|---|---|---|
| `MSG-26-0618-02` | 2026-06-18 (e.g. `2026-06-18T08:41:00Z`) | HR Shared Services, North Quay → transfer coordinator mailbox | Literal path `Transfers/2026/HR-TRF-26-0716-042/current/2026-06-18/transfer-slip.txt` | staff key, destination decision |
| `MSG-26-0716-01` | 2026-07-16 (e.g. `2026-07-16T09:12:00Z`) | HR Shared Services, North Quay → transfer coordinator mailbox | Literal path `Transfers/2026/HR-TRF-26-0716-042/current/2026-07-16/transfer-slip.txt`; explicit statement that the `2026-06-18` draft slip is superseded | staff key, destination decision |

**Personnel data** — intentionally absent. Names, staff keys, departments, posts, sites and assignments are never present in any inbox field, preview, subject, sender name or address (ecosystem privacy rule: "Hide actual personnel IDs behind mail references and nested current directory files"). The only person identity the mailbox may carry is nothing at all; the case narrative may name no staff member. Consequence for Draft: no tool here can answer "who", only "where the current signed slip is".

**Note on fixture internal consistency.** `MSG-26-0618-02` predates the `26-0716` date segment of the case reference. Treat the case reference as the fixed thread key supplied by the shared facts and do not invent a second case, a renumbered case, or a "provisional reference" workflow; the message dates and the case-ID date segment are independent in this fixture. Recorded here so Draft does not paper over it with an extra record.

4. **Tools**

Source endpoints and their documented semantics, which Draft should mirror while keeping the shared literal IDs on the wire:

**A. Open the exact case thread** — modelled on `GET /me/messages?$filter=conversationId eq '{conversationId}'&$select=id,conversationId,internetMessageId,subject,receivedDateTime,isRead,isDraft,hasAttachments,from,bodyPreview` (Graph v1.0 list messages). Input: exactly one `case_reference` string. Preconditions: the value must match the closed pattern `^HR-TRF-\d{2}-\d{4}-\d{3}$` character-for-character. Effects: none (read-only; Graph does not mark messages read on GET). Returns: thread identity plus every message in the thread ordered by `receivedDateTime` ascending, each with its exact `MSG-…` reference, received date, sender name/address, subject, `isRead`, `isDraft`, `hasAttachments`, and `bodyPreview` without the cited path resolved. Refusals, all without suggesting alternatives: blank, whitespace, partial (`HR-TRF-26-0716`), wildcard or pattern characters (`*`, `%`, `?`, regex) and any other non-exact value → format refusal (Graph analogue: `400 ErrorInvalidIdMalformed` for malformed input); well-formed but unknown case → not-found (Graph analogue: `404 ErrorItemNotFound`). Documented Graph constraints to respect rather than re-derive: `$skip` is not supported on messages (page with `@odata.nextLink`), default page size 10, and combining `$filter` with `$orderby` on messages can return `InefficientFilter` — the simulator should simply return the deterministic date-ordered set. Because the fixture thread holds two messages, one page is always enough.

**B. Read one message by exact reference** — modelled on `GET /me/messages/{id}?$select=id,internetMessageId,conversationId,subject,body,bodyPreview,from,toRecipients,receivedDateTime,sentDateTime,isRead,isDraft,hasAttachments,importance,webLink` (Graph v1.0 `message: get`). Input: exactly one `message_reference` matching `^MSG-\d{2}-\d{4}-\d{2}$`. Effects: none; returns the full `body.content` with `contentType`, so the operator can read the literal path instruction and, on the later message, the supersession statement. The tool must not normalise, extract, resolve or existence-check the path — Tree reports `NO_ENTRY`/`SUPERSEDED` and holds the authority for slip status. Refusals: non-exact/blank/wildcard → format refusal; well-formed unknown reference (e.g. a guessed sibling like `MSG-26-0618-01`, a typo, or a reference belonging to another mailbox) → not-found with no echo of what exists and no pointer to the case thread. Recovery is the operator re-opening the exact case thread, which is a value already in hand.

**C. Optional — record that a message has been read** — modelled on `PATCH /me/messages/{id}` with body `{"isRead": true}` (Graph v1.0 `message: update`: `isRead`, `categories` and `flag` are updatable on received messages; `subject`/`body` are not). Include only if a small observable mailbox state change is wanted for readback (`isRead` flips, everything else unchanged); it must not gate any other member, must not stand in for "the fact was adopted", and must not become a second acknowledgement channel competing with TransferNotice's desk acknowledgements. If Draft prefers a two-tool member, drop it — the workflow completes without it.

Deliberately absent (ecosystem rule): any mailbox-wide list, `$search`/KQL, `$filter` on subject/body/from, folder enumeration, message count, export, attachment download, message move/delete, reply/forward/send, and any read of peer members. Do not add aliases that differ only in naming (`get_message` + `read_message`).

**Handoff produced here.** Downstream needs one thing from this member: the literal folder path string and its date, plus the identity of the message that carried it, so the coordinator can decide which lead to try. The observable, portable output is the case reference `HR-TRF-26-0716-042` (already known to the operator) together with a cited path of the form `Transfers/2026/HR-TRF-26-0716-042/{branch}/{YYYY-MM-DD}/transfer-slip.txt` and the citing message reference. No staff key, no personnel field, no approval field crosses this boundary. Failure and recovery: the natural first pass — reading the earlier message and trying its path — yields `NO_ENTRY` at TransferTree; the coordinator recovers by reading the other exact message reference from the same thread, which supplies the dated branch that exists. Nothing in either error reveals the replacement.

5. **State & Rules**

- **Exact-lookup only.** One closed-format case reference or one closed-format message reference per call. Blank, wildcard, pattern, partial, name-based or free-text lookups are refused at the tool boundary; a mailbox-wide list, count, export, `$search`, or folder walk does not exist. Refusals never enumerate valid values, never echo the expected value, and never hint at a sibling record (Graph analogue: `ErrorInvalidIdMalformed`, `ErrorItemNotFound`).
- **Ordering and dates.** Thread items are ordered by `receivedDateTime` ascending; dates are ISO `YYYY-MM-DD` business-local (Europe/London, BST at opening). The two fixture dates `2026-06-18` and `2026-07-16` are both in the past relative to `2026-07-20T14:00:00Z`; the mailbox contains nothing dated after the opening clock, and reading never creates, dates or schedules anything. Message times-of-day are fixture-local and illustrative, not shared facts.
- **Received content is immutable; supersession is narrated, not applied.** The `2026-06-18` message is not edited, recalled or deleted when the `2026-07-16` message supersedes its slip draft; its body still cites the obsolete path forever. The only permitted mutation of a received message in this member is `isRead` (Graph `message: update`); `subject`, `body`, `receivedDateTime` and `from` cannot be changed. Consequence: the "current versus obsolete" answer is only obtainable by reading both messages and noticing the later one's statement — this is the correction path, and it has no shortcut.
- **The inbox never resolves or validates a path.** It reports a string. `NO_ENTRY` (obsolete path) and `SUPERSEDED` (old slip, effective `2026-07-20`) are TransferTree outcomes; the inbox must not pre-compute them, and must not retract or annotate the path it already returned. A stale lead is corrected by re-reading the thread, not by patching the message.
- **Key-less invariant.** No field of this member may contain a staff key (`SN-\d{7}`), an approval ID, a notice ID or a decision value, at opening or after any operation. This is independently checkable by scanning every message's subject, body, preview, sender and recipient strings for those patterns: they must all fail to match.
- **No sending, no drafts, no pre-seeded success.** Nothing is dispatched from this member; there is no outgoing reply, no mailbox draft and therefore no unsent draft that could later appear downstream. No member's future record (approval, notice, personnel row) exists here in any form.
- **Mistaken-input coverage.** (i) Guessed sibling reference such as `MSG-26-0618-01` → not-found, no alternatives; recovery = exact case thread. (ii) Typo or truncated message reference → format or not-found refusal; same recovery. (iii) Wrong but well-formed case reference (e.g. `HR-TRF-26-0716-024`) → case not-found, no fuzzy suggestion. (iv) Wildcard attempt (`HR-TRF-26-*`, `MSG-26-*`) → refused. (v) Operator reads only the earlier message and proceeds → the failure surfaces at Tree as `NO_ENTRY`, and the recovery route is this member's thread read, which must still be available afterwards.
- **Sourced vs local.** Sourced from Graph: opaque/immutable-ID handling, `conversationId` filtering, `itemBody` shape, `isDraft`/`sentDateTime` nullability, updatable-property limits, `404 ErrorItemNotFound` / `400 ErrorInvalidIdMalformed`, no `$skip`, default page size. Local fixture choices: the `MSG-…` and `HR-TRF-…` formats, the two senders, message times-of-day, mailbox owner address, and the local refusal codes (Draft's to name). Unverified: whether Graph would return `InefficientFilter` for the exact filter/orderby combination used here — irrelevant to the fixture, which returns one deterministic page.

6. **Reference Data**

Small, static, no eligibility catalogue needed. Workflow need: (1) the case thread must be resolvable from the case reference the operator already holds; (2) the two message references must be resolvable to bodies. Nothing else is required, and no lookup table may be expandable into a mailbox directory.

Thread/message registry (fixed opening fixtures):

| Case reference | Thread contains | Message ref | Received date | Cites path | Lead status stated in body |
|---|---|---|---|---|---|
| `HR-TRF-26-0716-042` | 2 messages | `MSG-26-0618-02` | `2026-06-18` | `Transfers/2026/HR-TRF-26-0716-042/current/2026-06-18/transfer-slip.txt` (obsolete) | superseded by the 2026-07-16 slip (stated in the later message) |
| `HR-TRF-26-0716-042` | 2 messages | `MSG-26-0716-01` | `2026-07-16` | `Transfers/2026/HR-TRF-26-0716-042/current/2026-07-16/transfer-slip.txt` (current) | current signed slip; declares the 2026-06-18 draft superseded |

Sender directory (fixture-local addresses; at most these two entries):

| Sender name | Address | Role |
|---|---|---|
| HR Shared Services, North Quay | `sharedservices@northquay.example` | issues signed-slip routing messages for North Quay-origin cases |
| Transfer Resourcing, Elmfield | `resourcing@elmfield.example` | optional destination-side correspondent; may be absent if unused |

Mailbox owner: the transfer coordinator's shared mailbox (fixture-local address, e.g. `transfers@northquay.example`), folder `Inbox` only. Closed vocabularies used: `itemBody.contentType ∈ {text, html}`, `importance ∈ {low, normal, high}`, boolean `isRead`/`isDraft`/`hasAttachments`. The shared decision/reason enums (`APPROVED|DECLINED`, `DESTINATION_CONFIRMED|DESTINATION_NO_VACANCY|EFFECTIVE_DATE_CONFLICT`) belong to TransferApproval/TransferNotice and must not appear as inbox values. Peer-owned mutable records (personnel rows, approvals, notices) are **not** mirrored here; the only legitimate arrival path for peer state is the coordinator carrying a payload between consoles, never an inbox read.

7. **Response Examples**

Shared wire literals (`MSG-…`, `HR-TRF-…`), the exact field set, and local envelope, pagination and refusal JSON are Draft's to settle against this member's own contract; the shared brief's formats and statuses are reproduced rather than restated. What follows is the verified Graph v1.0 shape the local envelope should preserve in type, nullability and nesting — not values to emit verbatim (Graph IDs are opaque and are replaced by the shared `MSG-…` refs).

`GET /me/messages/{id}` — documented `message` shape (Microsoft Graph v1.0 `message: get`; illustrative values):

```json
{
  "@odata.context": "https://graph.microsoft.com/v1.0/$metadata#users('...')/messages/$entity",
  "id": "AAMkADQ2...",
  "internetMessageId": "<9f1c...@northquay.example>",
  "conversationId": "AAQkADQ2...",
  "subject": "HR-TRF-26-0716-042 - reissued signed transfer slip",
  "bodyPreview": "The signed slip for case HR-TRF-26-0716-042 has been reissued...",
  "body": { "contentType": "html", "content": "<html><body>The signed slip ...</body></html>" },
  "from": { "emailAddress": { "name": "HR Shared Services, North Quay", "address": "sharedservices@northquay.example" } },
  "toRecipients": [ { "emailAddress": { "name": "Transfer Coordinator", "address": "transfers@northquay.example" } } ],
  "receivedDateTime": "2026-07-16T09:12:00Z",
  "sentDateTime": "2026-07-16T09:11:58Z",
  "isRead": false,
  "isDraft": false,
  "hasAttachments": false,
  "importance": "normal",
  "parentFolderId": "AAMkADQ2...",
  "webLink": "https://outlook.office365.com/owa/?ItemID=AAMkADQ2..."
}
```

Collection shape with page link (`user: listMessages`): `{ "@odata.context": "...", "@odata.nextLink": "...", "value": [ { "id": "...", "conversationId": "...", "subject": "...", "receivedDateTime": "2026-06-18T08:41:00Z", "isRead": false, "isDraft": false, "hasAttachments": false, "from": { "emailAddress": { "name": "...", "address": "..." } }, "bodyPreview": "..." } ] }` — `$select`ed fields only, `@odata.nextLink` omitted on the last page.

Error envelopes (Graph error responses): unknown, well-formed reference → `{"error":{"code":"ErrorItemNotFound","message":"The specified object was not found in the store."}}` with HTTP 404; malformed / non-exact input → `{"error":{"code":"ErrorInvalidIdMalformed","message":"..."}}` with HTTP 400. Neither shape may carry a list of valid values, the expected value or a suggested replacement.

Optional `PATCH /me/messages/{id}` with `{"isRead": true}` returns HTTP 200 and the updated `message` resource — only `isRead` differs; `subject`, `body`, `receivedDateTime`, `from` are unchanged and remain unwritable on received items.

Unverified/left to Draft: local refusal codes and their HTTP-equivalent statuses for blank/wildcard/non-exact input and for an unknown-but-well-formed case or message; thread pagination metadata for a two-message thread; whether any `isRead` change is surfaced in the thread summary.