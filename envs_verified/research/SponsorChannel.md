## 1. Direction

**SponsorChannel** — the event team's Slack-style channel workspace for Twin Forks Summit 2026, where the sponsor operations lead reads `#sponsor-fulfillment` history and posts the free-text reconciliation update (event, sponsor key, contract revision, venue booking refs, ticket allocation ref, explicit "withdrawn benefits not allocated") and then reads back the exact text, author and server timestamp. It fills the "internal announcement of record" gap between the reconciled upstream systems and the SponsorGrid fulfillment block: it stores what was said verbatim, grants no approval, and validates neither revision nor referenced bookings.

## 2. Overview

Scope is one member only: a Slack-style workspace containing the channel directory, message history and posting surface the operator acts in. The operator is the **sponsor operations lead** (a workspace member, e.g. Dana Whitfield) posting under her own user identity; every other party (venue ops, ticket ops, sponsor contacts) appears only as seeded history, roster entries or bots — not as callers with their own permissions. Two connected workflows: (a) **history reconciliation read** — list channels, resolve the exact `#sponsor-fulfillment` conversation among same-named/archived decoys, and page the existing posts to see which revision and which references were previously announced; (b) **update post and independent readback** — post the fulfillment update, then re-read the exact message by its `ts` to confirm text, author and timestamp, and (if the post is wrong) either post a clearly identified correction or edit it via `chat.update`, knowing the edit replaces the text and only adds an `edited` marker. The message `ts` is the stable reference handed to SponsorGrid.

Grounding: Slack Web API (`chat.postMessage`, `chat.update`, `conversations.list`, `conversations.history`) as documented in Slack's public API reference at api.slack.com/methods and the "Using the Slack Web API" / rate-limit guides. This run has no web access; facts below come from that documentation as known, and every Slack-specific shape that I could not reconfirm is flagged. Notable exclusions: threads and replies, reactions, blocks/attachments authoring, file uploads, search, direct messages, channel administration (create/archive/invite), and permalinks (`chat.getPermalink` is documented but not selected; the `ts` alone is the cross-system reference).

## 3. Entities

**Channel (conversation)** — owned by the workspace. Source fields per `conversations.list`: `id` (`C…`), `name` (no `#`), `is_channel`, `is_private`, `is_archived`, `is_general`, `is_member`, `is_shared`, `created` (epoch seconds), `creator` (`U…` or empty), `num_members`, `topic` and `purpose` as `{ "value": string, "creator": string, "last_set": integer }`, and `previous_names` (array, may be empty/omitted). Decoy surface the operator must survive: `#sponsor-fulfillment` (the real one), `#sponsor-fulfillment-2025` (archived prior-year channel), `#sponsor-fulfillment-updates` (similar name, unrelated purpose), plus `#general` and `#venue-ops`. Names are not unique identifiers; only the `id` is.

**Message (post)** — owned by the channel; immutable once posted except through `chat.update`. Source fields: `type` = `"message"`, `ts` (string, `"<epoch_seconds>.<microseconds>"`, the message's identifier and sort key), `text`, `user` (`U…`; present for user-authored posts), `bot_id` + `app_id` (present instead of/alongside `user` for app posts), `subtype` (e.g. `channel_join`, `bot_message`; omitted for ordinary posts), `thread_ts` (omitted unless a reply), `reply_count`/`reply_users_count`/`latest_reply` (omitted when no replies), `edited` `{ user, ts }` (present **only** after an update), `client_msg_id` (echo of a caller-supplied dedupe UUID, when given), `blocks`/`attachments` (omitted when none), `reactions` (omitted when none), `team` on `chat.postMessage` responses. `ts` is server-assigned; it is not the business event time in the posted text.

**Workspace member (author)** — `U…` id, `name`, `real_name`, `is_bot`, `deleted` (from `users.list`, not selected as a tool; supplied as reference data). The posting identity is the sponsor operations lead; readback must resolve `user` → roster name so "author" is checkable.

**Posting identity / token** — the operator's own user identity in workspace `T0B4TWINFORK`; this is what makes "author = Dana Whitfield" verifiable and what lets `chat.update` succeed on her own posts and fail on others'. Simulator-local: modelled as a fixed signed-in operator, not a token.

Unverified/local-only: message IDs are Slack `ts` strings, not integer keys — Draft must not invent a numeric message id. Any notion of a "draft post" does not exist in Slack (nothing is stored until `chat.postMessage`), so an unsent update is simply absent.

## 4. Tools

Four operations, all grounded in Slack Web API methods.

1. **`list_channels`** — `conversations.list`. Inputs: `cursor` (optional), `limit` (optional, default 100; Slack caps page size), `exclude_archived` (optional boolean), `types` (optional, default `public_channel`). Effect: returns channels with cursor/`has_more` semantics for paging. Purpose: resolve the human-supplied name `#sponsor-fulfillment` (or `sponsor-fulfillment`) to its `C…` id, and expose the archived/same-named decoy channels. Refusal: `invalid_auth` only; a name that matches nothing is **not** an error here — it is the absence of a match, and posting to it later yields `channel_not_found`.

2. **`post_message`** — `chat.postMessage`. Inputs: `channel` (required; accepts a channel id or a channel name, as Slack does), `text` (required in this simulator; Slack requires `text` or `blocks`/`attachments`), optional `client_msg_id` (UUID, documented retry-dedupe), optional `unfurl_links`/`unfurl_media` (accepted, no effect in the simulator). Effects: appends a new message at a server-assigned `ts`, author = the signed-in operator, and returns the posted object. Storage is verbatim: no revision check, no booking-reference check, no sponsor check, no trimming of business fields, no reordering of the update's lines. Refusals (authentic, HTTP-style 200 with `ok:false`): `channel_not_found`, `not_in_channel`, `is_archived`, `no_text`, `msg_too_long` (Slack caps `text` at ~40,000 characters), `invalid_auth`, `ratelimited` (retry after the `Retry-After` header). Nothing here authorizes the benefit — a successful post is not approval.

3. **`read_channel_history`** — `conversations.history`. Inputs: `channel` (required), `limit` (default 100), `oldest` / `latest` (`ts` strings, the window bounds), `inclusive` (boolean, default false — makes `oldest`/`latest` inclusive), `cursor`. Effect: returns messages newest-first with `has_more` and `response_metadata.next_cursor`. This is also the documented way to read back **one** message: `oldest = latest = <ts>`, `inclusive = true`, `limit = 1` — used for post-hoc verification of exact text, author and timestamp after a post or edit. Refusals: `channel_not_found`, `not_in_channel`, `invalid_cursor`.

4. **`update_message`** — `chat.update`. Inputs: `channel`, `ts` (required, identifies the message), `text` (new text). Effect: replaces the stored `text`, records `edited = { user, ts }` and returns the updated object. Recovery semantics to preserve: the **original text is not retained or returned** by Slack, so an edit destroys the evidence of what was said; only the caller's own messages are editable. Refusals: `message_not_found`, `cant_update_message` (not the author / not editable), `edit_window_closed`, `not_authorized`, `no_text`, `msg_too_long`. Because edits erase the prior text, the workflow's preferred correction is a new, clearly identified correction post; `update_message` exists as the alternative the operator may legitimately choose, and the simulator must not silently prefer or block either.

Deliberately omitted as peripheral/alias-shaped: `chat.delete` (deletion would remove audit evidence), `chat.postEphemeral`, threads/`conversations.replies`, `reactions.*`, `chat.getPermalink`, `users.list`, `auth.test` (author identity comes from the fixed signed-in operator plus roster reference data).

## 5. State & Rules

- **Append-only log, server-assigned identity and time.** Each successful `post_message` appends exactly one message whose `ts` is assigned by the server at post time, strictly increasing within the channel; `user` is the signed-in operator. Message `ts` values are opaque strings and must be preserved as strings (they are identifiers, not numbers to reformat). Order of readback is descending `ts` per `conversations.history`. *(Documented Slack behavior.)*
- **HTTP-style 200 is not validation.** Slack Web API returns `200 OK` for most failures with `{"ok": false, "error": "..."}` in the body; success is `{"ok": true, ...}`. The simulator must reproduce the 200-with-`ok:false` pattern and must return 200 with `ok:true` for any syntactically valid post to a resolvable channel, even when the text cites revision `TFS26-041-R3`, cites a decoy sponsor, claims the withdrawn HOSPITALITY lounge was allocated, or omits the booking/ticket references entirely. *(Documented Slack behavior.)*
- **Verbatim storage / no business validation.** Text is stored as sent; channel content is not checked against SponsorRights, SponsorVenue or SponsorTickets. Slack itself may build link unfurls or render markup, but the `text` field is returned as submitted; the simulator performs no unfurling and no normalization (adaptation: document it, don't emulate unfurling). Automatic correction is forbidden — a wrong revision stays wrong until the operator acts.
- **Wrong-channel and same-name hazard.** `#sponsor-fulfillment-updates` and the archived `#sponsor-fulfillment-2025` are postable-looking targets; a post there returns `ok:true` and is stored there. The only safe target is the `C…` id resolved from `list_channels` for the exact name and non-archived state. Posting to an archived channel yields `is_archived`. *(Documented Slack behavior; the decoy set is a scenario choice.)*
- **Correction/replacement paths.** Two operator-initiated paths, both persisted: (i) **correction post** — a new message whose text explicitly identifies itself as a correction of the prior `ts`; the original stays intact and both are visible; (ii) **edit** — `chat.update` on the operator's own message, which replaces `text` and adds `edited.{user,ts}`, erasing the prior text from the API. Terminal path: no deletion tool exists, so nothing is ever removed; a superseded post remains history and must not be counted as current fulfillment. A caller assertion cannot make an edited or corrected post "approved": eligibility remains SponsorRights' decision.
- **Version identity is text, not a field.** `TFS26-041-R4` (and any later `R5`) appears only inside `text`; the channel has no revision attribute and cannot order revisions. The check is a text comparison by the operator between the post and SponsorRights' current revision — the simulator must not extract, normalize or lint the revision token.
- **Time presentation.** `ts` is UTC epoch seconds; business display is America/Boise (MDT, UTC−6) at opening. Anchor for fixture arithmetic: `2026-07-20T14:00:00Z` = `1784556000`; an 08:05 MDT post on opening day is `1784556300` (e.g. `"1784556300.000200"`). The channel does not convert or assert business times; it reports `ts` and the operator compares.
- **Retry/idempotency.** `client_msg_id` is documented for dedupe on retry; the simulator may store/echo it but must not dedupe in a way that suppresses a genuinely distinct second post, since a deliberate correction post must land. `ratelimited` is surfaced as an error, not auto-retried. *(Mechanism documented; simulator policy is a choice.)*

## 6. Reference Data

Prerequisite lookups, seeded once at 2026-07-20T14:00:00Z; Draft owns exact ids and seeding. All values are fictional fixtures.

Workspace: `T0B4TWINFORK`, "Twin Forks Summit 2026". Channel directory (needed by `list_channels` → resolve exact target, expose decoys):

| id | name | flags | purpose (abridged) |
|---|---|---|---|
| C0B7FUL26 | sponsor-fulfillment | is_member, not archived | Sponsor benefit fulfillment before lock |
| C0B7FUL25 | sponsor-fulfillment-2025 | archived, previous_names ["sponsor-fulfillment"] | prior-year channel (decoy) |
| C0B7FULUP | sponsor-fulfillment-updates | is_member | auto-posted status digests (decoy) |
| C0B7VENUE | venue-ops | is_member | Bellwether Hall load-in and rooms |
| C0B7GENRL | general | is_general | event-wide announcements |

Member roster (needed to resolve message `user` → author name):

| id | name | real_name | role | is_bot |
|---|---|---|---|---|
| U0B7DWHT | dwhitfield | Dana Whitfield | sponsor operations lead (the operator) | false |
| U0B7MREY | mreyes | Marco Reyes | venue operations | false |
| U0B7PAND | pandand | Priya Anand | ticket operations | false |
| U0B7SKCR | crm-sync | CRM Sync | app posting bot (`bot_message`) | true |

Seeded history in `#sponsor-fulfillment` (illustrative; Draft fixes final values) — one post citing stale `TFS26-041-R3`, one claiming the withdrawn HOSPITALITY lounge was secured, one naming decoy sponsor "Northwind Payment Services" / `SP-20477`, one unrelated load-in note, and one bot digest. Anchor ts examples: `1784301120.000100` = 2026-07-17T15:12:00Z = 09:12 MDT; `1784556000.000100` = the opening instant. No channel row holds sponsor or contract attributes — those arrive only as free text, which is exactly why the operator must cross-check upstream.

## 7. Response Examples

Verified Slack Web API shapes (api.slack.com/methods). Slack error bodies accompany HTTP 200.

`chat.postMessage` (success; note `channel` returns the resolved **id** even when a name was supplied, and `ts` is a string):

```json
{
  "ok": true,
  "channel": "C0B7FUL26",
  "ts": "1784556240.000200",
  "message": {
    "user": "U0B7DWHT",
    "type": "message",
    "ts": "1784556240.000200",
    "text": "TFS26 sponsor fulfillment — SP-2047 Northwind Payments, contract TFS26-041-R4. Venue bookings VB-... (SIGNAGE), VB-... (SESSION x2); ticket allocation TA-... Withdrawn HOSPITALITY lounge naming and DIGITAL stage announcement were NOT allocated.",
    "team": "T0B4TWINFORK",
    "client_msg_id": "3f0e1c62-9a4e-4c1b-9ad0-8f3a4b0c9d11"
  }
}
```

`conversations.history` (newest-first; omitted-when-absent fields shown by contrast; `edited` only after an update):

```json
{
  "ok": true,
  "messages": [
    { "user": "U0B7DWHT", "type": "message", "ts": "1784556240.000200",
      "text": "TFS26 sponsor fulfillment — SP-2047 Northwind Payments, contract TFS26-041-R4. ...",
      "edited": { "user": "U0B7DWHT", "ts": "1784556600.000300" } },
    { "bot_id": "B0B7SKCR", "type": "message", "subtype": "bot_message", "app_id": "A0B7SKCR",
      "ts": "1784387520.000100", "text": "Sponsor status digest: 4 contracts at R3." }
  ],
  "has_more": false,
  "pin_count": 0,
  "channel_actions_ts": null,
  "channel_actions_count": 0,
  "response_metadata": { "next_cursor": "" }
}
```

`conversations.list`:

```json
{
  "ok": true,
  "channels": [
    { "id": "C0B7FUL26", "name": "sponsor-fulfillment", "is_channel": true, "is_private": false,
      "is_archived": false, "is_general": false, "is_member": true, "created": 1767225600,
      "creator": "U0B7DWHT", "num_members": 6,
      "topic": { "value": "Contract-verified benefit fulfillment before lock", "creator": "U0B7DWHT", "last_set": 1767225700 },
      "purpose": { "value": "Sponsor fulfillment updates for TFS26", "creator": "U0B7DWHT", "last_set": 1767225700 } },
    { "id": "C0B7FUL25", "name": "sponsor-fulfillment-2025", "is_channel": true, "is_private": false,
      "is_archived": true, "is_general": false, "is_member": true,
      "previous_names": ["sponsor-fulfillment"] }
  ],
  "response_metadata": { "next_cursor": "" }
}
```

`chat.update` (success; `edited` added, prior text gone):

```json
{
  "ok": true,
  "channel": "C0B7FUL26",
  "ts": "1784556240.000200",
  "text": "CORRECTION of ts 1784556240.000200 — TFS26 sponsor fulfillment for SP-2047 cites TFS26-041-R4 ...",
  "message": { "type": "message", "user": "U0B7DWHT", "ts": "1784556240.000200",
    "text": "CORRECTION of ts 1784556240.000200 — ...",
    "edited": { "user": "U0B7DWHT", "ts": "1784556660.000400" } }
}
```

Errors (HTTP-style 200, `ok:false`): `{"ok": false, "error": "channel_not_found"}`, `{"ok": false, "error": "is_archived"}`, `{"ok": false, "error": "not_in_channel"}`, `{"ok": false, "error": "no_text"}`, `{"ok": false, "error": "message_not_found", "needed": "ts"}` (the extra `needed` field appears on some Slack argument errors), `{"ok": false, "error": "cant_update_message"}`, `{"ok": false, "error": "ratelimited"}`.

Local list/pagination/error envelopes beyond the above are Draft's choice; the Slack shapes above must be preserved where emitted. **Uncertain / unverified here:** exact per-method `limit` maximums, whether `conversations.history` returns `channel_actions_ts` as `null` versus omitting it, precise `text` length cap, and whether `unfurl_links` defaults to `false` — treat all of these as low-consequence and let Draft pick the documented-default reading; do not present an invented value as a Slack guarantee.