1. **Direction**
PulseChannel — the team channel workspace where the Week 28 figures are published after the spreadsheet summary exists, built on the semantics of the Slack Web API (message posting, channel history, thread/message readback, user resolution). It fills the "publication + verbatim readback" gap left by PulseTickets (eligibility), PulseScoreGrid (figures) and PulseMail (email), and is the last member in the chain.

2. **Overview**
Operator: Dana Whitfield, support operations analyst at Kestrel Outfitters' Retail Support desk (Denver, Colorado; America/Denver; USD), signed in at 2026-07-20T14:00:00Z (08:00 Denver) for the 10:00 Denver review. She posts the Week 28 summary — week label, queue RTL-SUPPORT, closure window, eligible closed cases, surveyed cases, QA-scored cases, CSAT 1-5 average and QA 0-100 average, each rounded one decimal half-up, plus the exception notes — into the channel `support-quality`, then reads the post back to prove exact text, author and timestamp, and to prove earlier-week posts and other channels are untouched.

Source product: **Slack Web API** (methods `chat.postMessage`, `conversations.history`, `conversations.replies`, `conversations.list`, `users.list`, `chat.update`, `chat.delete`), as documented on api.slack.com/methods/* and Slack's "Message objects", "Errors", "Pagination" and "Basic formatting" pages. Caveat: this run has no browser, so the shapes below come from my knowledge of that public documentation, not a live fetch; field lists marked *(verify)* should be re-checked against api.slack.com before fixtures are frozen. Slack has no dated API version — note "Slack Web API, current methods as documented in 2026" if a version string is wanted.

Scope/exclusions: one workspace, the `support-quality` channel as the review venue, its message history, and the workspace user roster needed to resolve message authors. Excluded deliberately: channel creation/archival, file uploads, reactions, pins, scheduled messages, DMs (`conversations.open`), bot/app posting customization (`username`, `icon_emoji` overrides), and message deletion (rationale in §5). The sibling members use Sheets-style and Gmail-style semantics; Slack-style semantics here keeps the three legs of the workflow visibly different, which is what makes cross-system verification meaningful.

3. **Entities**

- **Channel** — a named room in the Kestrel Outfitters workspace. Fields per `conversations.list` *(verify exact optional set)*: `id` (`C…`, immutable, the only address new posts should use after discovery), `name` (no leading `#`; the brief's `#support-quality` is presentation only — seeding must use `name: "support-quality"`), `is_channel` (true), `is_private`, `is_archived`, `is_member`, `is_general`, `created`, `creator`, `num_members`, `topic`/`purpose` (`{value, creator, last_set}`). Ownership: the workspace owns channels; Dana is a member of `support-quality`, so her session can read and post there.
- **Message** — one posted item; the record the whole member exists to make provable. Fields per Slack message objects: `type` ("message"), `user` (author's user ID, **server-assigned from the authenticated session — never a client-supplied argument**), `text` (the exact string stored, incl. whitespace and mrkdwn markup), `ts` (string `"<unix-seconds>.<6 digits>"`, doubles as the message's identity and as its sort key), `thread_ts` (present only on thread replies, equal to the parent's `ts`), plus optional `subtype`, `bot_id`, `blocks`, `attachments`, `client_msg_id` *(verify whether echoed)*. An `edited: {user, ts}` object appears only if `chat.update` is used — out of the public surface here (§5). Messages are immutable after posting in this member.
- **User** — workspace member record used to turn `message.user` into a person (needed because the brief requires reading back the *author*, and Slack messages carry an ID, not a name). Fields per `users.list` *(verify)*: `id` (`U…`), `name` (handle), `real_name`, `profile.real_name`, `profile.display_name`, `profile.email`, `tz` (e.g. "America/Denver"), `deleted`, `is_bot`, `is_admin`. The signed-in operator is Dana Whitfield; other authors in the seeded history are the quality lead and the support manager.
- **Relationship to the workflow's stable references**: `case_ref` (e.g. `KO-51842`), `queue_code` (`RTL-SUPPORT`), the window `2026-07-06 … 2026-07-12` and the status vocabulary are *only ever free text inside `message.text`* here. PulseChannel holds no ticket, score or survey record and cannot confirm any of them; it stores whatever was posted.

4. **Tools** (Slack-grounded; local names/signatures/envelopes for Draft)

- **list_channels** — `conversations.list`. Inputs: `types` (default public_channel), `exclude_archived` (default true), `limit` (default 100, max 1000), `cursor`. Effect: discover `support-quality`'s `id` and confirm `is_archived:false`, `is_member:true`; also reveals the decoy channel(s) so a mispost can be detected. Response: `channels[]` + `response_metadata.next_cursor`.
- **read_channel_history** — `conversations.history`. Inputs: `channel` (id or name), `limit` (default 100), `oldest`, `latest` (ts strings), `inclusive` (default false), `cursor`. Effect: newest-first list of messages; used at the start to confirm no Week 28 post exists, and after posting to read the new post plus confirm earlier-week posts are byte-identical. Response: `messages[]`, `has_more`, `pin_count`, `channel_actions_count`, `response_metadata.next_cursor`. Refusals: `channel_not_found`, `not_in_channel`, `invalid_ts`, `invalid_arguments` — all returned as `ok:false` with HTTP 200.
- **read_thread** (message readback by identity) — `conversations.replies`. Inputs: `channel`, `ts` (parent or single message ts), `limit` (default 100), `cursor`. Effect: returns the message with that `ts` first, then any replies in order — the reliable way to re-read *one exact post* when several posts share similar text. Refusals: `thread_not_found`, `channel_not_found`.
- **post_message** — `chat.postMessage`. Inputs: `channel` (id or name), `text` (required unless blocks/attachments supplied), `thread_ts` (optional; must be an existing message in that channel, else `thread_not_found`), `mrkdwn` (default true), `unfurl_links`, `unfurl_media`, optional `client_msg_id` *(verify)*. Documented syntax limits: `text` max 40,000 chars (`msg_too_long`); empty text without blocks → `no_text`. Effect: appends a new message authored by the authenticated user, server-assigns `ts`, and returns `{ok, channel, ts, message}`. **No business validation of any kind** — a wrong count, a wrong week label, a stale denominator, a misspelled name and a post to the wrong channel all succeed; nothing is trimmed, reformatted, rounded or autocorrected.
- **list_users** — `users.list`. Inputs: `limit`, `cursor`, optional `presence`, `include_locale`. Effect: resolve `message.user` to `real_name`/display name so author readback is meaningful and prior posts' authors can be attributed. Refusals: `invalid_cursor`, `not_authed`/`invalid_auth`.

Excluded and why (state once, do not re-litigate in Draft): `chat.update` exists in the source and would let the analyst silently rewrite a published figure; the shared workflow puts supersession in the support manager's hands and depends on the wrong post staying visible, so the correction path is a **new** post, not an edit. `chat.delete` likewise would erase the evidence the review needs. `chat.scheduleMessage`/`reminders`/`reactions.add`/`files.upload` serve nothing in this workflow.

5. **State & Rules**

Publication rules (documented Slack behaviour):
- Author is the session identity. `chat.postMessage` takes no author argument, so the only possible author of Dana's post is Dana — this is exactly the property the review needs ("author" cannot be asserted by the caller). Prior posts by the quality lead and support manager therefore remain attributed to them and cannot be impersonated (the legacy `username`/`icon_emoji` bot overrides are excluded).
- `ts` is assigned by the server at creation, is unique per message, and is the identity used for readback; Slack does not guarantee microsecond accuracy, so treat it as an **opaque string** used for ordering and lookup, never reformat it, and derive a display time only by reading the leading seconds as Unix time (America/Denver rendering). Seeded messages must all carry `ts` strictly earlier than the opening instant `1784556000.000000` (2026-07-20T14:00:00Z); the Week 28 post Dana creates must carry a later `ts`.
- Ordering in `conversations.history` is newest-first; `oldest`/`latest` filter by `ts` and are exclusive unless `inclusive:true`. A wrong `oldest`/`latest` (mistaken time input) legitimately hides the post — recovery is re-reading with corrected bounds, not assuming the post failed.
- Pagination: `limit` + `cursor` with `has_more`/`response_metadata.next_cursor` (`""` at end). An incomplete page walk must not be read as "no Week 28 post exists".
- Text storage is verbatim: whitespace, line breaks, digits and mrkdwn markers (`*bold*`, `<…|…>` links) come back exactly as submitted; Slack's documented convention is that a poster escapes literal `&`, `<`, `>` as `&amp;`, `&lt;`, `&gt;`, so figures and labels should avoid raw angle brackets. Comparison between the post and the spreadsheet/email is an exact-substring/number comparison, not a fuzzy one.
- Failure leaves no residue: a refused call (`ok:false`) creates no message, so "unsent/ never-composed" content simply does not appear in history — a wake-up check is that message count and message list are unchanged.
- HTTP status: Slack returns HTTP 200 with `{"ok": false, "error": "…"}` for method-level errors (unknown channel, empty text, bad ts) and HTTP 429 with `Retry-After` for rate limiting. So "200" alone never means "correct" and, for refusals, "200 with ok:false" never means "posted".

Business/review rules the channel participates in (from the shared contract; not enforced by this member):
- The Week 28 post must carry the same week label, queue code, window, three denominators (eligible closed cases, cases with a survey answer, cases with a QA score) and two one-decimal averages as the PulseScoreGrid summary cells and the PulseMail sent copy. Consistency is proven by cross-system readback, never by the channel.
- The post must be timestamped after the email's send time (compare PulseMail's `internalDate`/ISO time with this member's `ts` seconds in America/Denver) — the sequence email-then-post is part of "review done".
- Content figures may only be taken from PulseScoreGrid cells after they are read back; the exception notes (one missing survey, one genuine zero) may only be described from PulseTickets. PulseChannel cannot derive, recompute or reconcile them.
- Supersession: after the alternate path (PulseTickets records a reopen on KO-51842, so eligibility drops), the already-sent post is stale but stays in history. Recovery is a follow-up message that names the new reduced eligible count, the new denominators and averages, and quotes the superseded post's `ts`; only the support manager decides that the correction supersedes the original. No edit, no delete, no channel relocation — a stray post in the wrong channel cannot be moved, only superseded.
- Adaptations (simulator choices, not vendor facts): the `#`-prefixed channel label maps to Slack's bare `name`; "author" readback is a join from `user` to `users.list` (or an adapted display-name field that must be derived from that user, not asserted by the caller); Dana is seeded as a member of `support-quality` so no join step is needed; no rate limiting is modelled beyond a trivial per-channel throttle, if any; the `edited` field never appears because `chat.update` is out of scope.
- Unknowns left to Draft: exact optional field set on `message` objects, whether `client_msg_id` is echoed, exact `conversations.replies` behaviour when passed a non-parent `ts` (documented as a thread read; returning the single message is the expected, widely used behaviour), and Slack's precise error-string list per method.

6. **Reference Data**

Channels (`conversations.list` seed; the target plus decoys that make misdelivery observable):

| id | name | is_archived | is_member | purpose |
|---|---|---|---|---|
| C07RTLQ28 | support-quality | false | true (Dana) | the Week 28 review venue |
| C07RTLDSK | support-desk | false | true | queue chatter, unrelated, must stay untouched |
| C07SQARCH | support-quality-archive | true | false | similarly-named decoy; posting fails with `is_archived` |

Users (`users.list` seed; IDs are fixtures, names are from the shared facts):

| id | name | real_name | profile.display_name | tz | role |
|---|---|---|---|---|---|
| U07DWHTF1 | dana | Dana Whitfield | dana | America/Denver | support operations analyst (session author) |
| U07MBELT2 | monica | Monica Beltran | monica | America/Denver | quality lead |
| U07ROKAF3 | ray | Ray Okafor | ray | America/Denver | support manager |

Representative seeded messages (fixture-authored; `ts` values are illustrative but ordered and all < `1784556000.000000`):
- `support-quality`, by U07DWHTF1, Week 27 review, `ts "1784005920.000200"` (2026-07-13 ~15:12Z): "Week 27 · RTL-SUPPORT · 2026-06-29–2026-07-05 — eligible closed cases 14 · survey answers 11 · QA scored 14 · CSAT 4.5 · QA 88.6". Prior-week figures exist so that copying last week's numbers is detectable.
- `support-quality`, by U07MBELT2, `ts "1783400700.000300"`: a QA rubric note (what 0 on the 0-100 scale means) — background, not authority.
- `support-quality`, by U07ROKAF3, `ts "1784378400.000400"` (Fri 2026-07-17 ~22:40Z): a rough guess such as "looks like about 11 closed cases this week" — explicitly non-authoritative; the count comes from PulseTickets and the sheet.
- `support-desk`, by U07ROKAF3 or U07DWHTF1, a couple of ordinary desk messages quoting no Week 28 figures.
- No message anywhere states Week 28 figures; `support-quality` has no Week 28 post at the opening instant. Seed enough messages (and keep any single channel comfortably under the default `limit`, or deliberately over it if a pagination check is wanted) that a `limit`-limited read shows `has_more` at least once.

7. **Response Examples**

Verified-shape examples from the Slack Web API documentation (api.slack.com/methods/*; recalled, not fetched — treat optional fields as *verify*). These are source shapes only; the member's own wrapper envelope is Draft's choice.

`chat.postMessage` — success (text-only user post; note the returned `ts` equals `message.ts`, and `message` may also carry `blocks`, `attachments`, `thread_ts`, `bot_id`, `subtype` when applicable):
```json
{
  "ok": true,
  "channel": "C07RTLQ28",
  "ts": "1784559300.000200",
  "message": { "type": "message", "user": "U07DWHTF1", "text": "Week 28 · RTL-SUPPORT · 2026-07-06–2026-07-12 — eligible closed cases 12 · survey answers 11 · QA scored 12 · CSAT 4.6 · QA 84.2", "ts": "1784559300.000200" }
}
```

`conversations.history` — newest first, paginated:
```json
{
  "ok": true,
  "messages": [
    { "type": "message", "user": "U07DWHTF1", "text": "Week 28 · RTL-SUPPORT · …", "ts": "1784559300.000200" },
    { "type": "message", "user": "U07ROKAF3", "text": "looks like about 11 closed cases this week", "ts": "1784378400.000400" }
  ],
  "has_more": true,
  "pin_count": 0,
  "channel_actions_count": 0,
  "response_metadata": { "next_cursor": "bmV4dF90czoxNzg0Mzc4NDAwMDAwNDAw" }
}
```

`conversations.replies` — parent first, then thread replies (`has_more`, `response_metadata.next_cursor` as above):
```json
{ "ok": true, "messages": [ { "type": "message", "user": "U07DWHTF1", "text": "…", "ts": "1784559300.000200" } ], "has_more": false }
```

`conversations.list` / `users.list` — arrays `channels[]` / `members[]` with the fields in §3 plus `response_metadata.next_cursor`.

Method-level failure — HTTP 200, `ok:false`, nothing persisted:
```json
{ "ok": false, "error": "channel_not_found" }
```
(other documented error strings usable here: `not_in_channel`, `is_archived`, `no_text`, `msg_too_long`, `thread_not_found`, `invalid_ts`, `invalid_arguments`, `invalid_auth`, `ratelimited` with HTTP 429.)

Limitation: no live documentation retrieval was possible in this run, so these shapes are from documented memory of the Slack Web API and omit optional fields Slack may return. Local list/error envelopes, `ts` allocation, and any adapted author field are simulator choices for Draft.