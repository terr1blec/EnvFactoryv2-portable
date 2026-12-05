1. **Direction**
DeskWire — the internal, non-public newsroom message channel for Arden Falls' city newsroom, keyed to TipLine assignment references and StoryDesk story references, carrying verification questions, answers, notes and correction assignments with per-staff read state, and never usable as a citation or a public source.

2. **Overview**
The signed-in operator is the newsroom's internal-channel operator (a desk coordinator working for the assigning editor), who opens a thread against one carried reference, records and posts internal messages from named newsroom staff, corrects or tombstones wording, records per-staff read state, and assigns and closes correction work between the editor, the reporter and the librarian. Two connected workflows: (a) the verification loop — the reporter's unresolved question ("does 1,200 count households or service lines?") is asked in the thread keyed to the story/assignment, the editor's answer is recorded in the same thread, and read state shows who has seen it; (b) the correction loop — after SourceIndex supersedes the utility notice, the editor's correction assignment for a specific post reference and edition is carried in-thread and tracked to completion. Nothing here is public and nothing here is citable; FrontPage never reads it and CopyDesk/StoryDesk may only cite SourceIndex quote checks.

Source grounding: the message/thread/read-state semantics are modelled on the **Google Chat API v1** (`chat.googleapis.com`, REST reference for `spaces.messages.create|get|list|update|delete`, `spaces.threads.getThreadReadState`, and the `Message`, `Thread`, `ThreadReadState`, `Space` resources). Google Chat is used only as the behavioural contract for messages, `threadKey` threading, edits, tombstones and read state; the newsroom-specific objects (reference-keyed threads, message kinds, correction assignments, relayed senders, per-participant read receipts) are **simulator-local adaptations** and are labelled as such below.

Scope and exclusions (state once): no public projection, no citable references, no attachments/uploads, no reactions, no cards/widgets, no user provisioning, no notifications or email/push delivery, no scheduled or draft messages, no cross-system reads of TipLine, SourceIndex, StoryDesk, CopyDesk or FrontPage. DeskWire never validates that a cited peer reference exists.

3. **Entities**

- **Staff member (participant record; DeskWire-local directory).** Purpose: the identity a message is attributed to and the subject of read state. Fields: local `staff_id`; display name; role from a closed local vocabulary (`day_editor`, `librarian`, `reporter`, `translator`, `assigning_editor`, `audience_editor`); active flag; Chat-mapped sender identity (`sender.name` of the form `users/{id}`, `sender.displayName`, `sender.type` — Chat documents `HUMAN`/`BOT`) (Google Chat `Message.sender`, `User`). Relationship: messages and read states reference one staff member. Names are not fixed by the shared facts; Draft chooses them.
- **Thread (conversation).** Purpose: the internal conversation for exactly one carried business reference. Fields: local thread reference; **reference type** from a closed local vocabulary (`assignment`, `story`); **reference key** = the peer-owned string as supplied (e.g. `eastside-lead-lines` for a TipLine assignment, or a StoryDesk story reference), stored verbatim and unverified; optional short subject; created time; created-by staff; latest activity time; message count and latest-reply time (Chat `Thread` exposes `name` = `spaces/{space}/threads/{thread}` and `threadKey`; message resources expose `replyCount`, `latestReply`, `replyUsersCount`-style aggregate fields on parent messages — verify exact field presence against the version used). Source mapping: the newsroom's single channel corresponds to one Chat **space** with threading enabled (`Space.spaceThreadingState` = `THREADED_MESSAGES` or `GROUPED_MESSAGES`), and the reference key maps to Chat's client-assigned **`threadKey`** (Google Chat `spaces.messages.create` `threadKey`). Chat assigns the internal thread name; **looking a thread up by its reference key is a local index, not a Chat capability** (Chat offers no thread-get/list by key).
- **Message.** Purpose: one internal utterance. Fields: local message reference; thread reference; sender staff reference (immutable — Chat derives the sender from the authenticated caller); **message kind** from a closed local vocabulary (`verification_question`, `answer`, `note`, `correction_assignment`, `correction_completion`); body text (plain text; Chat `text`, with `formattedText` an output-only rendering); server-assigned `create_time` (RFC 3339 UTC with microseconds); `last_update_time` (set on edit); optional quoted/parent message reference (Chat `threadReply: true` plus `quotedMessageMetadata`); optional `client_assigned_message_id` for idempotent posting (Chat `clientAssignedMessageId`); tombstone fields `delete_time` and deletion type (Chat `deleteTime`, `deletionMetadata.deletionType` ∈ `PURGED`, `TRASHED`) (Google Chat `Message` resource).
- **Local wording history (adaptation).** Google Chat does **not** retain prior message text after `spaces.messages.update`; DeskWire keeps the superseded wording in a local append-only event log so a corrected message's earlier text stays inspectable. Flag clearly as simulator-local.
- **Read state.** Purpose: how far a given staff member has read a given thread. Fields: thread reference; staff reference; `last_read_time`; updated time. Source mapping: Chat `ThreadReadState { name: "spaces/{space}/threads/{thread}/threadReadState", lastReadTime }` returned by `spaces.threads.getThreadReadState` (Google Chat API v1). Adaptation: Chat exposes read state **only for the calling user** and offers no method to read or write another user's state, so DeskWire's per-staff receipts are recorded by the operator (see State & Rules).
- **Correction assignment (local business object, carried as a message kind).** Purpose: internal hand-off of an editor-approved correction task. Fields: thread reference; assigning staff; assignee staff; **target post reference** (peer-owned FrontPage/CopyDesk string, recorded verbatim, may refer to a post that is not yet published); **edition label** from the closed set `English` / `Spanish` (fixed by shared facts); instruction text; optional due time in Arden Falls local time; local status (`open`, `completed`, `withdrawn`) with the status-changing event retained. Google Chat has no structured task object — the record is a message plus a local status; label as adaptation.

4. **Tools** (capabilities; local names, signatures, defaults and envelopes are Draft's)

Discovery and readback
- **Reference data read** — staff directory, message kinds, reference types, edition labels, time zone. Chat analogue: none (local reference data).
- **List threads** — filter by reference type, reference key, assignee, has-unread-for-staff, last-activity window; paginated. Local composition over `spaces.messages.list` (`filter`, `orderBy`, `pageSize`, `pageToken`, `showDeleted`); Chat has no thread list, so grouping is local.
- **Get thread** — thread header, its messages in creation order (optionally including tombstones), correction assignments and their status, and read state for one or all staff.
- **List messages / get message** — Chat `spaces.messages.list` and `spaces.messages.get`; `spaces.messages.list` documents `pageSize` default 25, maximum 1000, `pageToken`/`nextPageToken`, `filter` (e.g. `createTime > "..."`), `orderBy`, and `showDeleted` for deleted messages.
- **Get read state** — one staff member's `last_read_time` for a thread, plus derived unread count.

Core lifecycle writes
- **Open thread** — supply reference type, reference key and optional subject; refuses a second thread for the same (type, key) pair. Chat analogue: implicit thread creation via `spaces.messages.create` with `threadKey` (if no thread with that key exists, one is created; `messageReplyOption` ∈ `MESSAGE_REPLY_OPTION_UNSPECIFIED`, `REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD`, `REPLY_MESSAGE_OR_FAIL` controls fallback).
- **Post message** — thread reference, sender staff, kind, body, optional quoted message reference, optional client-assigned message id; sets `create_time` to the environment's current time; returns the created message. Chat `spaces.messages.create` accepts `threadKey` and `messageId` query parameters and documents the `Message` body; the server, not the client, sets `createTime`.
- **Record received message (adaptation)** — the same effect for a message a colleague sent into the channel that the operator is relaying/recording; differs only in that the sender is a chosen staff record rather than the signed-in operator, and the record carries a local "relayed/recorded by operator" marker outside the message body.
- **Update message wording** — Chat `spaces.messages.update` (patch with `updateMask`; `text` is the mutable field; `lastUpdateTime` refreshed). Refuse for tombstoned messages; retain superseded wording in the local history log.
- **Delete message** — Chat `spaces.messages.delete`; yields a tombstone (`deleteTime`, `deletionMetadata`) that remains listable with `showDeleted`; body text is no longer served.
- **Mark thread read** — set a staff member's `last_read_time` to a named message's `create_time` (or the thread's latest message); monotonic, never backwards. Chat analogue: read state advances as a user reads; there is no `updateThreadReadState`, so the explicit setter is a labelled adaptation.
- **Assign correction** — create a `correction_assignment` message with assignee, target post reference, edition, instruction and optional due time; only a staff member with the `assigning_editor` role may author one (local role check).
- **Complete / withdraw correction assignment** — record a `correction_completion` message and move the assignment status; both terminal states stay inspectable and neither deletes the original assignment message.

Excluded deliberately: reactions, attachments, cards, space/member administration, message search beyond the local filters, any operation that mints a citation reference, and any read/write path to another member environment.

5. **State & Rules**

*Threading and references*
- One thread per (reference type, reference key). The reference key is recorded verbatim; DeskWire performs no existence check against TipLine or StoryDesk and must not require their state to open a thread — a thread keyed to `eastside-lead-lines` may exist before or after StoryDesk opens its case, and DeskWire cannot tell. Unknown or malformed peer references are accepted as claimed values; nothing in DeskWire may assert a peer record's status.
- Chat documents that a thread with a given `threadKey` is created if absent and reused if present; DeskWire mirrors that as "first message opens the thread, later messages append". A `threadKey` is scoped to one space (here: the newsroom channel), so the same key in another space would be a different thread — not modelled.

*Message lifecycle and correction*
- `create_time` is server-assigned at posting to the environment's current time; clients never supply or backdate a message time (Chat: `createTime` is output-only). No scheduled or draft messages exist — Chat has no draft message resource, so a message either exists with a `createTime` or does not exist.
- Editing changes body text only and sets `last_update_time`; Google Chat does not preserve the earlier wording, so the local wording-history log is the only place prior text survives (labelled adaptation).
- Deletion is a tombstone, not erasure of the record: sender, creation time and deletion metadata stay readable, body text does not (Chat `deleteTime`, `deletionMetadata.deletionType`). Deleting never changes another message or a correction assignment's status.
- Mistake coverage. **Wrong thread key:** Chat has no move-message operation; the supported path is delete (tombstone) and repost in the correct thread, leaving the tombstone visible. **Wrong sender:** Chat's sender is the authenticated caller and is immutable; the operator records a tombstone plus a repost under the correct staff record, with a local note explaining the misattribution. **Wrong wording:** edit, or delete-and-repost when the correction changes the claim; either way the original is not silently rewritten. **Wrong kind:** kinds are editable metadata in DeskWire (adaptation), and a changed kind is logged in the local event history.
- A correction assignment that is withdrawn or completed stays visible with its original instruction, target post reference and edition; a later replacement assignment is a new message, not an overwrite.

*Read state*
- Read state is a timestamp horizon per (thread, staff): messages created after `last_read_time` and not authored by that staff member are unread; own messages never count as unread (consistent with how Chat clients derive unread from `ThreadReadState.lastReadTime`, which the API itself does not convert into counts).
- `last_read_time` is monotonic — it may not move earlier, and may not be later than the thread's latest message; a new message posted after it makes the thread unread again. Reading does not alter messages.
- Adaptation: Google Chat read state belongs to the calling user and cannot be read or written for other users through the API; DeskWire's per-staff receipts are therefore operator-recorded and are an internal record, not a vendor-documented capability. A recorded receipt is evidence of internal review only and never evidence of publication or of a checked source.

*Non-publicity and non-citability*
- DeskWire exposes no public projection and no anonymous/read-only external view; nothing in it can be published. FrontPage never reads it, and no DeskWire reference (thread, message, read state, assignment) may be used as a citation by StoryDesk or CopyDesk.
- A quoted document line or transcript timecode pasted into a DeskWire message is text only: it creates no SourceIndex quote check and is not citable. Only a SourceIndex quote check recorded against an opened page anchor or timecode is citable, and DeskWire must not mirror or infer quote-check standing.
- Internal read state and answers may be described in a thread but cannot contradict or substitute for peer events (e.g. a message claiming a correction "already applied" does not make FrontPage show one).

*Roles and authorisation (local)*
- Only a staff record with the `assigning_editor` role may author a `correction_assignment`; a `correction_completion` may be recorded by the assignee or the assigning editor. Role checks are DeskWire-local policy, not Chat semantics (Chat authorises by space membership and OAuth scope).

*Time*
- All times are stored in UTC (RFC 3339, microsecond precision) and displayed in Arden Falls local time, America/New_York (EDT, UTC-4 during the story). The environment's default current time is the shared `2026-07-20T14:00:00+00:00`; the workflow's question and answer occur later that day, so message times are produced by normal posting, not by fixtures.

*Errors (source-grounded)*
- Google Chat returns `google.rpc.Status` bodies with HTTP 400 `INVALID_ARGUMENT` (e.g. empty body, bad `threadKey`/`messageId`), 401 `UNAUTHENTICATED`, 403 `PERMISSION_DENIED`, 404 `NOT_FOUND` (unknown message/thread name), 409 `ALREADY_EXISTS` (reused `clientAssignedMessageId`), 429 `RESOURCE_EXHAUSTED` (quota), 500 `INTERNAL`. DeskWire should refuse: duplicate thread for a (type, key), posting to a tombstoned parent, backwards read state, read state later than the latest message, and a correction assignment authored by a non-editor role.

*Unresolved / for Draft*
- Exact Chat field names and presence for thread aggregates (`replyCount`, `latestReply`) and the precise `clientAssignedMessageId` character rules should be treated as approximate; the simulator should not rely on Chat's ID format.
- Whether DeskWire needs a thread-closing concept is not established by any source (Chat threads have no lifecycle state); if Draft wants one, it is local policy and must not delete messages.

6. **Reference Data**
- **Staff directory (local, ≤10 seeded rows).** Needed by every message, read state and correction assignment. Representative entries: `day_editor` (opens intake and hands out the assignment reference), `librarian` (records quote checks in SourceIndex; answers library questions in-thread), `reporter` (asks the `1,200` households-vs-service-lines question), `translator` (Spanish edition drafting), `assigning_editor` (answers the question, approves editions, issues correction assignments), `audience_editor` (publishes via FrontPage; never reads DeskWire). Names and IDs are Draft's choice.
- **Message kinds (closed local vocabulary).** `verification_question`, `answer`, `note`, `correction_assignment`, `correction_completion`. Needed to make the verification and correction loops legible without inventing a public meaning.
- **Reference types (closed local vocabulary).** `assignment`, `story` — needed to key a thread to the TipLine assignment reference or the StoryDesk story reference.
- **Edition labels (closed, from shared facts).** `English`, `Spanish` — the only values a correction assignment may name.
- **Time zone / display convention.** America/New_York (EDT, UTC-4), stated for any human-readable time.
- **Opening state.** The staff directory exists; there are **no threads, messages, read states or correction assignments** at 10:00 on Monday 20 July 2026 — the first thread appears only when the reporter's question is actually posted through the workflow. Peer references (`eastside-lead-lines`, post references, quote-check references) are peer-owned values recorded verbatim; they are not a DeskWire catalogue and must not be pre-seeded as an eligibility list.

7. **Response Examples**
Verified source shapes (Google Chat API v1 — Message and ThreadReadState resources; minimal, consequential fields only):

```
{
  "name": "spaces/AAQAnewsroom/messages/3f9c2b1a",
  "sender": { "name": "users/1042", "displayName": "Night desk reporter", "type": "HUMAN" },
  "createTime": "2026-07-20T19:42:07.318221Z",
  "text": "Q: does 1,200 count households or service lines? Need it before filing.",
  "thread": { "name": "spaces/AAQAnewsroom/threads/9dJ2k", "threadKey": "story-eastside-lead-lines-r2" },
  "space": { "name": "spaces/AAQAnewsroom", "spaceType": "SPACE", "spaceThreadingState": "THREADED_MESSAGES" },
  "threadReply": false,
  "clientAssignedMessageId": "q-20260720-01"
}
```

```
{
  "name": "spaces/AAQAnewsroom/messages/7b41e0cc",
  "sender": { "name": "users/1007", "displayName": "Assigning editor", "type": "HUMAN" },
  "createTime": "2026-07-20T20:05:44.902110Z",
  "text": "Service lines, per the agency report's service-line table. Not households.",
  "thread": { "name": "spaces/AAQAnewsroom/threads/9dJ2k", "threadKey": "story-eastside-lead-lines-r2" },
  "threadReply": true,
  "quotedMessageMetadata": { "name": "spaces/AAQAnewsroom/messages/3f9c2b1a" },
  "lastUpdateTime": "2026-07-20T20:11:02.004100Z"
}
```

```
{ "name": "spaces/AAQAnewsroom/threads/9dJ2k/threadReadState",
  "lastReadTime": "2026-07-20T20:05:44.902110Z" }
```

```
{ "error": { "code": 409, "message": "Message with clientAssignedMessageId 'q-20260720-01' already exists.",
  "status": "ALREADY_EXISTS" } }
```

Not verified / left to Draft: DeskWire's own thread, message-list, read-state-for-all-staff and correction-assignment envelopes have **no vendor counterpart** — Chat exposes no thread listing, no cross-user read state and no task object. Their JSON shape, pagination envelope, tombstone projection and wording-history structure are simulator-local and should be designed by Draft against the shared contract. Likewise the exact Chat field presence for thread aggregates and the `clientAssignedMessageId` format rules are stated from documentation memory and should not be hardened into simulator validation.

Sources relied on (no live fetch this run): Google Chat API v1 REST reference — `spaces.messages` (create/get/list/update/delete, `threadKey`, `messageId`, `messageReplyOption`, `filter`, `orderBy`, `pageSize`, `pageToken`, `showDeleted`), `spaces.threads.getThreadReadState`, and the `Message`, `Thread`, `ThreadReadState`, `Space`, `DeletionMetadata` resources; plus `google.rpc.Status` error conventions. Slack's `chat.postMessage`/`conversations.mark` were considered and rejected as the primary model because its read marking is channel-scoped rather than per-thread.