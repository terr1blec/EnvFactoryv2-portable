1. **Direction**
AfterChannel — the staff-only internal service-channel workspace where Pine & Parcel's post-sale desk lead posts (and later re-reads) the free-text closure handoff for case CMP-2026-0715-042, with the gap being that no existing member can hold/verify that internal, unvalidated, append-only human handoff.

2. **Overview**
AfterChannel is modelled on the **Slack Web API** (Slack platform method reference for `chat.postMessage`, `conversations.history`, `conversations.list`, `conversations.info`, `users.info`, `chat.getPermalink`; Slack's Web API is unversioned — details below are from the published method documentation as known through 2025; no live documentation access was available during this run, so fields marked *(uncertain)* must be treated as optional by Draft). The operator is the post-sale **resolutions desk lead** signed into one workspace; the connected workflow is: read the channel's opening history to re-establish the case identity, post one free-text closure note to `#after-sales-resolutions` naming order, line, unit, claim, amount, resolution, the AfterMail customer-message reference and the prior-credit exclusion, then independently read back text, author and timestamp and prove that earlier posts (cancelled case, same-name decoy, unrelated cases) are byte-identical. Scope is deliberately narrow: **text posts and reads only**. Excluded: customer email/recipients (AfterMail's job), any order/return/credit/compensation record, validation of case numbers, amounts or resolutions, threaded replies, edits/deletes, reactions, file uploads, search, channel creation/archiving, and any inbound webhook or event (this member never receives traffic from outside). One consequential vendor behaviour is retained as the member's core defect-by-design: Slack answers `HTTP 200` with `{"ok": true, ...}` for any well-formed post regardless of what the text says, and stores the submitted text verbatim.

3. **Entities**
- **Workspace (team)** — single tenant `T0PINEPARCEL` *(fixture)*; owns channels and users. Citation: Slack `team_id` appears on user/channel objects in the Web API method docs.
- **Channel** — Slack channel object. Consequential fields: `id` (string, `C…`-prefixed, e.g. `C0AFTRSLS`; ids of private channels also start with `C`), `name` (`after-sales-resolutions`, no `#`), `name_normalized`, `is_channel` (true), `is_private` (true — this is how "staff-only" maps to Slack), `is_archived` (false), `is_member` (true), `created` (**integer** Unix seconds), `topic` / `purpose` (objects `{value: string, creator: user id, last_set: integer epoch}`), `num_members` *(uncertain in list responses; documented on `conversations.info` only when `include_num_members=true`)*. Purpose text is a fixture: "Post-sale case handoffs to the payout team."
- **Message (post)** — `type: "message"`, `ts` (**string**, `"<unix-seconds>.<microsecond-suffix>"`, e.g. `"1784556000.000100"` — Slack's message primary key and sort key, *not* a number), `user` (author user id), `text` (string, stored verbatim as submitted), optional `bot_id`/`app_id`/`username` for bot posts, optional `edited: {user, ts}` when a message has been edited, optional `thread_ts` on thread replies. Slack's `ts` is a UTC epoch with a microsecond suffix; the API never returns a local-time string.
- **Staff user (author)** — `id` (`U…`), `name` (handle), `real_name`, `profile.display_name`, `profile.title`, `tz` (`"America/New_York"`), `tz_label` (`"Eastern Daylight Time"` in July 2026), `tz_offset` (**integer seconds**, `-14400` in EDT), `is_bot`, `deleted`. Author readback is required by the brief, so the desk lead's user record is a first-class record.
- **Case facts are *not* records here.** Order `PP-104882`, line 2, unit 2, SKU `DUV-LIN-SG-Q`, customer Maya Chen, complaint `C-2026-0715-118` / follow-up `C-2026-0718-204`, claim `CMP-2026-0715-042`, RMA `RA-2026-0771`, receipt `WR-2026-1184`, prior credit `CR-2026-0650` (unit 1, USD 129.00), amount `129.00`, resolution `REFUND`, and the AfterMail customer-message reference exist inside AfterChannel **only as characters in `text`**. AfterChannel stores no structured case fields, has no schema for them, and parses none. This is the member's defining property and must not be softened into validation.

4. **Tools** (source methods named; local names/signatures left to Draft)
- **List channels** ← `conversations.list` (`types`, default `public_channel`; `exclude_archived`, default false; `limit` default 100, max 1000; `cursor`). Purpose: discover `C0AFTRSLS` and distinguish it from seeded distractors (`#payout-run`, `#cs-desk`). Response is `{"ok":…, "channels":[…], "response_metadata":{"next_cursor": ""}}`. Refusal: `invalid_auth`, `missing_scope` (`channels:read`).
- **Channel info** ← `conversations.info` (`channel` required; `include_num_members` default false). Purpose: confirm `is_private`, `is_archived`, `purpose`, and `latest` (ts of newest message). Refusal: `channel_not_found`.
- **Read channel history** ← `conversations.history` (`channel` required; `limit` default 100; `oldest`/`latest` as `ts` strings; `inclusive` **default false**; `cursor`). Purpose: read opening history and, after posting, read the closure post back plus prove older posts unchanged. Returns `messages` **newest-first**, `has_more`, `response_metadata.next_cursor` (empty string when exhausted). Scope note: a private channel needs `groups:history` (public: `channels:history`).
- **Post message** ← `chat.postMessage` (`channel` required; `text` required unless `blocks`/`attachments` supplied; `mrkdwn` default true, `parse` default `"none"`, `unfurl_links` default false, `unfurl_media` default true — these affect client rendering only, never the stored `text`). Effect: appends a top-level message authored by the signed-in desk lead at the current instant. Documented refusals that stay enforced: `channel_not_found` (no such channel id), `not_in_channel` (operator not a member of the private channel), `is_archived`, `no_text` (empty text, no blocks/attachments), `msg_too_long` (documented error; exact threshold not verified here), `rate_limited` (HTTP 429 + `Retry-After`). **No** refusal for wrong order/claim/amount/missing business facts.
- **Resolve user** ← `users.info` (`user` required; `include_locale` default false). Purpose: turn `message.user` into a readable author (real name, title, `tz_label`, `tz_offset`) for the author readback. Refusal: `user_not_found`.
- **Get permalink** (optional, lowest priority) ← `chat.getPermalink` (`channel`, `message_ts`). Gives a stable handle for the closure post or for naming the misfire in a correction. The host is workspace-specific (e.g. `https://pineandparcel.slack.com/archives/C0AFTRSLS/p1784556000000100`) — a local adaptation, since the workspace domain is fictional.
Do **not** add `search.messages`, `conversations.replies`, `chat.update`, `chat.delete`, `reactions.*`, `files.*`, webhooks or Events API: full-history read plus ts-filtered read covers discovery and verification, and edit/delete would let history be rewritten (see §5).

5. **State & Rules**
- **Append-only history; no self-correction.** Slack documents `chat.update` and `chat.delete` (with `cant_update_message`, `message_not_found`), but AfterChannel **excludes them (simulation choice)** so that the misfired post remains as evidence and the operator's only remedy is a new post. Opening posts are immutable; a valid post is never altered, reformatted, deduplicated or retracted by the simulator. Two posts with identical text are two distinct messages with distinct `ts`.
- **Validity boundary = transport, not business.** Structural preconditions are enforced exactly as Slack documents them (channel exists, operator is a member, channel not archived, non-empty text) and fail with the vendor's error strings. Content is never examined: wrong order, wrong line/unit, wrong claim, missing amount, missing resolution, missing customer-message reference, or wrong customer all produce `ok: true` and are stored verbatim, including whitespace and newlines. Caller assertions in `text` cannot be checked against predecessor events because AfterChannel has no access to them.
- **Timestamps.** A post is stamped at the operator's `current_time`; every session default `current_time` is the shared opening instant `2026-07-20T14:00:00Z` = epoch **1784556000**, so a post made at opening has a `ts` of the form `"1784556000.000100"`. Epochs are UTC; the desk reads them as America/New_York (EDT, UTC−4) at opening, matching the desk lead's `tz_offset: -14400`. `ts` is monotonically increasing per channel, so history order (newest-first) is the posting order. No clock skew, no backdating, no fabricated `ts` accepted from the caller, no posts before the opening instant.
- **Readback semantics that matter for verification.** `conversations.history` returns newest-first, so the closure post is element 0; `has_more`/`next_cursor` must be followed to prove *all* earlier posts are intact. `oldest`/`latest` are **exclusive by default** — a message whose `ts` equals the boundary is omitted unless `inclusive=true`. Reading back one specific `ts` therefore requires `oldest = latest = ts` **with `inclusive=true`**; this is the single most likely way an operator "confirms" a post that was never checked.
- **No threads (simulation choice).** Slack replies carry `thread_ts` and do **not** appear in top-level `conversations.history`. AfterChannel exposes only top-level posts so a single history read proves both the closure post and any correction; a consequence is that corrections are new top-level posts that must name the original `ts`/case and the corrected fact, per the ecosystem rule "the channel note names both the correction and the original misfire."
- **Case scope at opening (fixture).** The target case is already discussed in-channel before the decision: 2026-07-15 intake note for `CMP-2026-0715-042` / `PP-104882` line 2, a 2026-07-17 note recording `CR-2026-0650` against unit 1 and `WR-2026-1184` unit 2 `DAMAGED` as the exclusion basis, and a 2026-07-18 note recording `C-2026-0718-204` as a duplicate follow-up, not a second claim. These make the case identifiable inside AfterChannel alone; they are local fixtures, not vendor API facts, and all precede `2026-07-20T14:00:00Z`.
- **Decoys and unaffected state.** History also contains messages for a cancelled claim, an unrelated closed goodwill case and a same-name decoy (a different customer named M. Chen on a different order). Their `ts`, `user` and `text` must be identical before and after the closure post; AfterChannel never participates in "reconciling" them.
- **Cross-member correctness is out of scope by construction.** AfterChannel cannot confirm that `129.00`/`REFUND`/unit 2 match AfterGrid's cells or that the AfterMail message was correct; it confirms only that the desk lead posted this exact text at this instant. The ecosystem's "all three agree" check is the operator's comparison across members, not an AfterChannel rule.
- **Correction/recovery paths.** (a) Wrong text in the right channel → post a correction that cites the original `ts`, the misfire and the correct facts; never edit. (b) Wrong channel (e.g. `#payout-run` instead of `#after-sales-resolutions`) → post a retraction in the misfire channel and the correct note in the target channel; both remain visible. (c) Business reality changed after posting (e.g. a later credit appears) → post a superseding note; the earlier note stands as history. All three leave the earlier posts readable, which is exactly what the readback must show.
- **Unknowns for Draft.** Whether to expose pagination/`oldest`/`latest` at full Slack fidelity or as a simplified window; whether the length cap is enforced at all; whether `num_members` and `latest` are exposed. These are local design choices.

6. **Reference Data**
Static identifiers and the small opening history only; Draft allocates the rest.

*Channels (fixture ids; name/purpose semantics are Slack's):*
| id | name | is_private | role |
|---|---|---|---|
| C0AFTRSLS | after-sales-resolutions | true | target: staff-only case handoffs |
| C0PAYOUT1 | payout-run | true | distractor: payout team channel |
| C0CSDESK01 | cs-desk | false | distractor: general CS chatter |

*Staff users (fixture):* `U0DESKLEAD` — Jordan Rivera, "Post-Sale Resolutions Desk Lead", `America/New_York`, `tz_label "Eastern Daylight Time"`, `tz_offset -14400`, `is_bot false`; plus one or two colleagues (e.g. the ops admin who created the channel) so `creator`/`last_set` fields are populated.

*Opening history (all before 1784556000; `ts` epoch arithmetic derived from the shared opening instant — helper values, not vendor facts):*
| ts | ~UTC | author | gist |
|---|---|---|---|
| 1783699500.000100 | 2026-07-10T16:05Z | U0DESKLEAD | cancelled claim `CMP-2026-0629-017` / order `PP-104733` — CANCELLED, no action |
| 1784059800.000100 | 2026-07-14T20:10Z | U0DESKLEAD | unrelated `PP-104511` — GOODWILL USD 25.00 STORE_CREDIT — closed |
| 1784128920.000100 | 2026-07-15T15:22Z | U0DESKLEAD | intake: `CMP-2026-0715-042`, `PP-104882` line 2 (`DUV-LIN-SG-Q`), complaint `C-2026-0715-118`, amount TBD, PENDING |
| 1784212200.000100 | 2026-07-16T14:30Z | U0DESKLEAD | decoy: similar customer name, different order `PP-104903`, different line — PENDING (must not be touched) |
| 1784295600.000100 | 2026-07-17T13:40Z | U0DESKLEAD | `RA-2026-0771` → `WR-2026-1184`, unit 2 of 2, qty 1, DAMAGED; `CR-2026-0650` USD 129.00 already on unit 1 |
| 1784401500.000100 | 2026-07-18T19:05Z | U0DESKLEAD | `C-2026-0718-204` is a duplicate follow-up on the same line, not a second claim |

*Free-text code sets* (`RESOLUTION {REFUND, REPLACEMENT, STORE_CREDIT, DENY}`, `claim status {PENDING, ELIGIBLE, CANCELLED, DUPLICATE, PAID}`, reason `{DAMAGED, LATE_DELIVERY, MISSING_ITEM, WRONG_ITEM, GOODWILL}`, disposition `{DAMAGED, RESELLABLE, QUARANTINE, SCRAP}`) are **prose vocabulary only** — AfterChannel must not validate or enumerate them.

7. **Response Examples**
Shapes below are the documented Slack method responses, trimmed; values are fixtures consistent with the shared facts. Any field not shown here (e.g. `blocks`, `attachments`, `team`, `bot_id`, `pin_count`, `channel_actions_count`) may be absent or present and must be treated as optional by Draft.

`chat.postMessage` — HTTP 200 for every well-formed post, whatever the text says:
```json
{ "ok": true, "channel": "C0AFTRSLS", "ts": "1784556000.000100",
  "message": { "type": "message", "user": "U0DESKLEAD",
    "text": "CLOSED PP-104882 line 2 unit 2 — CMP-2026-0715-042 — USD 129.00 REFUND (DAMAGED, WR-2026-1184) — complaint C-2026-0715-118, dup follow-up C-2026-0718-204 — customer msg ref <AfterMail ref> — unit 1 excluded, CR-2026-0650 USD 129.00 already credited",
    "ts": "1784556000.000100" } }
```
Documented failure of the same call (value error, still HTTP 200): `{"ok": false, "error": "no_text"}`; other documented `error` strings: `channel_not_found`, `not_in_channel`, `is_archived`, `msg_too_long`. Rate limiting is HTTP 429 with `Retry-After`.

`conversations.history` (limit 2, newest-first):
```json
{ "ok": true,
  "messages": [
    { "type": "message", "user": "U0DESKLEAD", "ts": "1784556000.000100", "text": "CLOSED PP-104882 line 2 unit 2 …" },
    { "type": "message", "user": "U0DESKLEAD", "ts": "1784401500.000100", "text": "C-2026-0718-204 is a duplicate follow-up on PP-104882 line 2 …" }
  ],
  "has_more": true, "response_metadata": { "next_cursor": "bmV4dF90cw…" } }
```

`conversations.list`:
```json
{ "ok": true,
  "channels": [ { "id": "C0AFTRSLS", "name": "after-sales-resolutions", "name_normalized": "after-sales-resolutions",
      "is_channel": true, "is_private": true, "is_archived": false, "is_general": false, "is_member": true,
      "created": 1783000000, "creator": "U0OPSADMIN",
      "topic": { "value": "", "creator": "", "last_set": 0 },
      "purpose": { "value": "Post-sale case handoffs to the payout team", "creator": "U0OPSADMIN", "last_set": 1783000000 } } ],
  "response_metadata": { "next_cursor": "" } }
```

`users.info`:
```json
{ "ok": true, "user": { "id": "U0DESKLEAD", "team_id": "T0PINEPARCEL", "name": "jrivera", "deleted": false,
  "real_name": "Jordan Rivera", "tz": "America/New_York", "tz_label": "Eastern Daylight Time", "tz_offset": -14400,
  "is_bot": false, "profile": { "display_name": "Jordan Rivera", "real_name": "Jordan Rivera",
    "title": "Post-Sale Resolutions Desk Lead" } } }
```

`chat.getPermalink`: `{"ok": true, "channel": "C0AFTRSLS", "permalink": "https://pineandparcel.slack.com/archives/C0AFTRSLS/p1784556000000100"}` — the workspace host is a local adaptation (fictional tenant); the `p<ts-without-dot>` path pattern is Slack's documented permalink form.

**Evidence limitation:** no response shapes for AfterChannel are unverified vendor calls in the sense of an unlocatable product — the source product and methods are identified, but this run had no documentation access, so the `(uncertain)` markers above (num_members in list responses, exact message-length cap, `pin_count`-style extras) should be resolved in Draft's favour by treating those fields as optional and unenforced. Simulator-local elements explicitly *not* claimed as vendor behaviour: channel ids `C0AFTRSLS`/`C0PAYOUT1`/`C0CSDESK01`, user ids, team id `T0PINEPARCEL`, the workspace domain, all seeded message texts and `ts` values, and the exclusion of threads and edit/delete.