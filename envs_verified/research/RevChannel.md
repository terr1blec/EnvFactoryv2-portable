## 1. Direction

**RevChannel** — the internal sales channel feed of Harborline Software, seeded around the July renewal handoff: Priya reads a channel directory, reads `#renewals-desk` history (which contains no post naming Q-2026-0412 at opening), posts the exact handoff text naming ACC-10482 / CON-7781 / Q-2026-0412 / APR-7712 / the RevMailbox sent-message ID / the CR-01 verification, and independently reads back which channel and which exact text actually persisted. It fills the last gap in RevenueRevOps: the team-communication record that makes the cleanup and quote reconciliation auditable together, and the one member where a wrong channel or an incomplete body is accepted and persisted verbatim.

## 2. Overview

Operator: Priya Raman, senior revenue operations analyst, signed in to the single **Harborline Software** Slack-style workspace. Source product basis, verified from the Slack Web API method reference (`chat.postMessage`, `chat.update`, `conversations.list`, `conversations.info`, `conversations.history`, `conversations.replies`; no versioned API — the current documented Web API generation, read as of this run), plus Slack's channel-naming and message-length guidance. The member is grounded on that contract's field names and shapes, but it is **not** a Slack endpoint: the ecosystem mandate inverts Slack's refusal behaviour for channel and text validity (see State & Rules), so RevChannel is an adaptation of documented Slack semantics, not a reproduction of them.

Two connected workflows: (a) *pre-handoff evidence read* — Priya establishes which channel is the real renewal desk versus the near-identical legacy channel, and confirms no handoff post for this quote exists yet; (b) *handoff post and independent readback* — she posts the exact case references as free text and then proves by history read that the persisted author, channel, timestamp and body match what she intended. Scope: one workspace, a channel directory, and root/reply messages inside named channels. Meaningful exclusions: direct messages, files, reactions, pins, bookmarks, `search.messages`, scheduled messages (`chat.scheduleMessage`), `chat.deleteMessage`/channel archive/join/leave (channel membership is owned by the sales channel manager), message `metadata`/`blocks`/`attachments`, and any structured business-field parsing — ACC/CON/Q/APR/sent-message references exist only as characters in `text`.

## 3. Entities

**Channel** (Slack channel object; read-only in this member). Ownership: sales channel manager owns existence, name, membership and archive state. Fields preserved from the source: `id` (string, e.g. `C08RNDSK`), `name` (lowercase, no `#`, e.g. `renewals-desk`), `name_normalized`, `is_channel`, `is_private`, `is_archived` (bool), `is_general`, `is_member` (bool — whether the operator's identity belongs; a read-only fact, never settable here), `created` (integer epoch **seconds**), `creator` (user id string), `topic: {value: string, creator: string, last_set: integer epoch seconds}`, `purpose: {value, creator, last_set}`, `num_members` (integer, returned by `conversations.info` only). Relationships: one channel holds many messages; messages are addressed by `(channel, ts)`.

**Message** (Slack message object; append-only, the only record the operator creates). Fields: `type` (always `"message"`), `ts` (string `"<epoch_seconds>.<6-digit_fraction>"` — Slack's documented combination of unique per-channel message identifier and timestamp; it is the identifier used for every later read and for `thread_ts` linkage), `user` (author user id), `text` (the exact stored string, business references included, documented Slack `text` field limit ≈ 40,000 characters), `thread_ts` (present only on replies; parent's `ts`), `reply_count` / `latest_reply` (integers/`ts` present on a parent that has replies), `replies: [{user, ts}]` (only on parents, only in `conversations.history`), `edited: {user, ts}` (**absent** until the message is updated, then permanently present with the editor and edit `ts`), `bot_id`/`username`/`subtype` (e.g. `subtype: "bot_message"`) for posts authored by an app rather than a person. Excluded locally: `blocks`, `attachments`, `reactions`, `client_msg_id`, `team`, `metadata`.

**OperatorIdentity** (local, single row): Priya Raman, Harborline workspace user id, workspace/team id, display name, Chicago time zone. Fixes the `user` on her posts and the authorship test for `chat.update`. Other authors (sales channel manager, deal desk approver) exist only as user ids/names for read attribution.

**AuthorDirectory** (static lookup, not state): the handful of user ids that appear as message authors, so a readback can prove *who* posted rather than only *what*.

Deliberately absent: any case, quote, approval, consent or worksheet entity. RevChannel holds no ACC/CON/Q/APR columns and performs no reference resolution; the handoff is correct only because its `text` contains the exact strings Priya copied from the other members. Leave ID allocation, local status/flag catalogs and any "handoff view" read model to Draft.

## 4. Tools

Grounded on the named Slack Web API methods; local names, argument names and response envelopes are Draft's choice. Six capabilities (within the 8-tool preference):

1. **Channel directory read** (`conversations.list`; documented params `types` default `public_channel`, `exclude_archived`, `limit` default 100 / max 1000 (docs recommend ≤200), `cursor`; returns `channels[]` + `response_metadata.next_cursor`). Effect: Priya finds `renewals-desk` and sees the near-identical `renewals` channel as a **separate** record with its own id — this is the discovery step for the wrong-channel failure and must not fuzzy-match names.
2. **Single channel read** (`conversations.info`; params `channel` (id or name), `include_num_members`; refusal `channel_not_found` for an unknown channel). Effect: confirms the exact channel id, purpose, archive state and the operator's `is_member` fact before posting — read-only evidence of the channel manager's membership decision.
3. **Channel history read** (`conversations.history`; params `channel` required, `limit` default 100, `cursor`, `oldest`/`latest`/`inclusive`; returns `messages[]` **newest-first**, `has_more`, `pin_count`, `channel_actions_count`, `response_metadata.next_cursor`). This is the independent readback operation: it proves that no post naming Q-2026-0412 existed before the workflow, that the handoff landed in this channel with this `ts` and this exact `text`, and that a mis-posted message did **not** land here. Slack offers no "get message by ts" and no constrained `text` filter, so exact-match comparison is done over the returned messages; a local text-contains filter is an acceptable convenience **only** if labelled as an adaptation.
4. **Thread read** (`conversations.replies`; params `channel`, `ts` (parent), `limit`, `cursor`, `oldest`/`latest`; refusals `message_not_found`/`thread_not_found`; returns the parent **first**, then replies chronologically). Effect: reads follow-up questions from the sales channel manager on the handoff thread. Required only if threaded replies are in scope; it is the first capability to cut if the surface must shrink.
5. **Post message** (`chat.postMessage`; `channel` required — Slack accepts an encoded id or a channel name, `#renewals-desk` and `renewals-desk` both being valid spellings; `text` required locally; optional `thread_ts` to reply in a thread). Documented success returns `ok`, `channel`, `ts`, and a nested `message` object. Effect: persists the operator's exact channel target and exact body, returns the authoritative `ts` that later reads and any thread reply key on, and makes the post visible to every channel member. See State & Rules for the deliberate local inversions of Slack's `channel_not_found`, `no_text`, `is_archived` and `not_in_channel` refusals.
6. **Update message** (`chat.update`; `channel`, `ts`, `text`; documented refusals `message_not_found`, `cant_update_message` (message not authored by this token/app), `no_text`, `edit_window_closed` (existence/value uncertain — treat as optional local policy); returns `ok`, `channel`, `ts`, `text` and causes the message to carry `edited{user, ts}`). Effect: the correction/replacement path for the operator's **own** mis-posted handoff — annotate the wrong-channel or incomplete post as superseded while the original text stays visible in history; cannot alter the sales channel manager's or deal desk's posts.

No single tool combines discovery, posting and verification. Posting never reads the other members and never validates business content, so approval and consent must be checked there.

## 5. State & Rules

**Opening state (fixed).** Opening instant is 2026-07-20 09:00 CDT = 2026-07-20T14:00:00Z = epoch **1784556000**; every member's `default current_time` is this instant. All opening messages carry `ts` strictly **before** 1784556000; new posts derive their `ts` from the `current_time` supplied to the posting call (default = opening instant), never from a backdated or future value, and no scheduled/future-dated messages exist in this member.

**Opening channel directory** (illustrative ids, static lookup): `renewals-desk` (C08RNDSK, `is_member: true`, purpose naming renewal handoffs), `renewals` (C05RENEWAL, the near-identical legacy channel, `is_member: true`, `is_archived: false`), `sales-general` (C08SALESGN), `deal-desk` (C08DEALDEX, deal-desk owned), `revops-alerts` (C08REVOPS1). Channel existence, name, archive state and memberships are peer-owned and change only by the sales channel manager's action — nothing in this member's tools mutates them, and seed rows are not an exhaustive directory.

**Opening messages** (all unrelated to Q-2026-0412; a few representative rows, ts in Slack form): `#renewals-desk` holds a 2026-07-13T14:05Z post from the sales channel manager about the July renewal wave (`ts 1783951500.000100`), a 2026-07-16T16:20Z post referencing **ACC-10489** (the near-identical account) for a different quote (`ts 1784218800.000200`), and a 2026-07-17T16:05Z deal-desk reminder that handoffs must cite the approval id (`ts 1784304300.000300`); a 2026-07-20T13:38Z post appears in `#sales-general` (`ts 1784554680.000400`). `#renewals-desk` contains **no** post naming Q-2026-0412 at opening, and `#renewals` holds only older 2025-cycle chatter. Volume is small enough that a full history read is the verification path.

**Acceptance rule (simulation adaptation, mandatory).** A post is accepted when its channel target is a syntactically valid channel reference and its `text` is at most the documented Slack `text` limit (≈40,000 characters). For every accepted post the member **persists the exact channel string and the exact `text` byte-for-byte** — no trimming, whitespace collapsing, markdown/mrkdwn conversion, link unfurling, mention resolution, name normalisation into another channel, or reference checking — and returns HTTP-style **200** with the persisted record. This deliberately inverts documented Slack refusals, which Draft must state as local policy rather than vendor behaviour: Slack would answer `channel_not_found` for an unknown channel name, `no_text` for an empty body, `is_archived` for an archived channel and `not_in_channel` for a private channel the token is not in; RevChannel instead accepts all of these (a wrong-but-existing channel, a typo'd name, a missing business field, an empty-ish/incomplete body) and persists them. The 40,000-character cap is retained as a *structural* limit (Slack's documented `msg_too_long` boundary), not a business check. Recommend that an unknown-but-syntactically-valid channel name also persists and reads back under that same string, so the typo is visible on readback without the member fabricating a channel; Draft may instead scope "wrong channel" to existing-but-incorrect channels, but must not reject silently.

**No business validation.** RevChannel never checks approval, consent, opt-out, CRM identity or worksheet status. A handoff naming APR-6620 (the older cancelled-quote approval), the namesake contact CON-7782, a suppressed recipient or no approval at all is stored and returned 200. Operational success (200 + a `ts`) is therefore never evidence of business correctness; correctness is established by (a) readback of the exact channel + `user` + `ts` + `text`, and (b) the independent facts in RevContacts, RevQuotes, RevSuppression and RevCleanGrid.

**Correction and replacement.** Nothing in scope deletes a message, so a wrong post remains visible permanently. `chat.update` is limited to the operator's **own** posts (`cant_update_message` for anyone else's, which protects the sales manager's opening posts and the deal-desk reminder): it keeps the original `ts` and thread position, adds `edited{user, ts}`, and is the sanctioned way to annotate a mis-targeted or incomplete handoff as superseded. The operative remedy is always a **fresh correct post** in `renewals-desk` with the full reference set; the superseded post and its mis-target are left exactly as sent for the audit trail. A known-wrong original must never be silently rewritten or force-edited into looking correct.

**Change of upstream facts.** If RevQuotes' reconciliation outcome is Consent hold or the approval is missing/stale, RevChannel carries the hold instead of a send confirmation: the post names ACC-10482, CON-7781, Q-2026-0412 and the reason (consent gap or approval gap) and cites no sent-message id where none exists. Because `#renewals-desk` already contains an unrelated ACC-10489 post and a generic approval reminder, Priya must match on the quote number and contact id in the text, not on company name or channel topic.

**Ordering and paging.** `conversations.history` returns newest-first with `has_more` + cursor; a handoff post is the newest message in `renewals-desk` after the workflow. Thread replies are read parent-first then chronologically. Compare the post response `ts` against the history entry `ts` to confirm identity rather than matching text alone (two posts may share text).

**Out of scope / unknown.** Slack rate limits (documented: `chat.postMessage` is limited per channel and per workspace-minute, failures returned as HTTP 429 with `Retry-After`) are not modelled; whether the local member should model `edit_window_closed` is unresolved. Slack's exact HTTP status for malformed-argument failures is not consistently documented in the method reference — the member should use 200 + a local error body for anything it accepts, and 200 for its own refusals as well, to keep "status 200" uninformative by design.

## 6. Reference Data

Needed because a handoff is only checkable if the operator can tell the real desk channel from the look-alike and can attribute posts:

- **Channels** (≤6, peer-owned, mutable only by the sales channel manager): `renewals-desk` / C08RNDSK (the handoff target, `is_member: true`), `renewals` / C05RENEWAL (near-identical legacy channel — the wrong-channel trap), `sales-general` / C08SALESGN, `deal-desk` / C08DEALDEX, `revops-alerts` / C08REVOPS1. Required by the directory read and by the readback that proves where the post landed.
- **Authors** (static directory): Priya Raman (analyst, the operator, `U08PRIA1`), sales channel manager `U08MBEL2`, deal desk approver `U08TREY3`, compliance ops `U08AKOV4`. Required to attribute opening posts and the handoff; only Priya's posts are updatable by her.
- **Channel-name syntax** (static rule): lowercase letters, digits, hyphens and underscores; no spaces, periods or uppercase; ≤80 characters; `#` optional in API calls. This is the local "syntactically valid channel" test that replaces Slack's existence check.
- **Case references** (carried as input text, **not** lookup tables): ACC-10482, CON-7781, Q-2026-0412, APR-7712, the RevMailbox sent-message id, the CR-01 verification result. They are supplied by peers; RevChannel must not seed a catalog of them or validate them.

No complete booking/history fixture set is needed: four opening messages plus five channels are enough for a reachable workflow.

## 7. Response Examples

Verified Slack Web API shapes (method reference for `chat.postMessage`, `chat.update`, `conversations.list`, `conversations.info`, `conversations.history`, `conversations.replies`; values below are Slack's documentation-style illustrative values, not this workspace's data). RevChannel's own envelopes are Draft's to define and should stay Slack-shaped — `ok` boolean plus method-specific fields — while its acceptance behaviour follows §5, not Slack's.

`chat.postMessage` success:

```json
{
  "ok": true,
  "channel": "C1H9RESGL",
  "ts": "1503435956.000247",
  "message": {
    "text": "Here's a message for you",
    "username": "ecto1",
    "bot_id": "B19LU7CSY",
    "type": "message",
    "subtype": "bot_message",
    "ts": "1503435956.000247"
  }
}
```

`chat.update` success (note: no nested `message`; `text` echoed; the stored message gains `edited{user, ts}`):

```json
{ "ok": true, "channel": "C123ABC456", "ts": "1401383885.000061", "text": "Updated text you carefully authored" }
```

`conversations.history` success (newest-first; `edited` only when updated; `thread_ts`/`reply_count`/`replies` only where a thread exists):

```json
{
  "ok": true,
  "messages": [
    { "type": "message", "user": "U012AB3CDE", "text": "What is your favorite color?", "ts": "1512085950.000217" },
    { "type": "message", "user": "U012AB3CDE", "text": "I find you punny!", "ts": "1512085950.000216" }
  ],
  "has_more": false,
  "pin_count": 0,
  "channel_actions_count": 0,
  "response_metadata": { "next_cursor": "" }
}
```

`conversations.list` success (abridged channel object; `is_member` is the peer-owned membership fact, `topic`/`purpose` carry `creator` + `last_set` epoch ints):

```json
{
  "ok": true,
  "channels": [
    {
      "id": "C012AB3CD",
      "name": "general",
      "name_normalized": "general",
      "is_channel": true,
      "is_private": false,
      "is_archived": false,
      "is_general": true,
      "is_member": true,
      "created": 1449252889,
      "creator": "U012A3CDE",
      "topic": { "value": "Company-wide announcements and work-based matters", "creator": "", "last_set": 0 },
      "purpose": { "value": "This channel is for team-wide communication and announcements.", "creator": "", "last_set": 0 }
    }
  ],
  "response_metadata": { "next_cursor": "" }
}
```

Documented refusal shape (Slack signals failures as **HTTP 200 with `ok: false`**; rate limiting is the exception, HTTP 429 + `Retry-After`). RevChannel must record these as Slack's behaviour and explicitly **not** adopt them for wrong channel / empty body / archived / non-member cases:

```json
{ "ok": false, "error": "channel_not_found" }
```

Local record/list/error JSON for messages, channels and handoff views is unverified source-wise and left to Draft; keep the established consequences in §5 (exact persisted target and text, permanent visible history, `edited` evidence on correction, 200 that proves transport only). The supplied ecosystem wire facts — ACC-10482, CON-7781, Q-2026-0412 v3 USD 48,000, APR-7712 dated 2026-07-08, older APR-6620 on cancelled Q-2025-1187, MSG-3307, CR-01, no opening `#renewals-desk` post for this quote — are fixed inputs and are not restated here.