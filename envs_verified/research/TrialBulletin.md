1. **Direction**
TrialBulletin — the aggregate site-announcement channel `#ridge-204-site-018` that a site communications designee posts to under the coordinator's authority. It fills the ecosystem's final outbound step: a plain, non-scanning announcement store that persists exact free text, author and server time so the aggregate 2026-M07 figures can be read back and checked against TrialRegister's eligible keys and TrialGrid's cells.

2. **Overview**
Operator: the single signed-in communications designee acting for Dana Okafor's 2026-M07 pack at the fictional Lakeview Clinical Research Unit, site LV-018 of Wexford Cancer Institute, Naperville, Illinois. Two connected workflows: (a) at opening, confirm the channel exists with earlier aggregate notices and **no** 2026-M07 post; (b) after TrialEthics returns a passing AGGREGATE_ONLY check for the announcement text, append exactly the text Dana submits, then independently read back the new post (text, author, server time) and the untouched earlier notices. TrialBulletin never reads TrialGrid, TrialRegister or TrialMail, never resolves a participant key, and never scans or blocks protected content.

Source basis: channel-post semantics are modeled on the **Slack Web API** (`chat.postMessage`, `conversations.history`, `conversations.list`, `chat.update`) as documented in Slack's published method reference at `api.slack.com/methods/...` (current revision, Slack Web API, accessed from prior knowledge; no live fetch this run). The Slack mapping is a strong fit because Slack already returns the stored message object with an opaque string `ts` message ID, exposes ordered history with cursor pagination, derives the author from the auth token, and returns HTTP 200 with `{"ok": false, "error": ...}` for most refusals. Every channel name, ID, message text, timestamp value and seeded notice below is **simulation-local scenario data**, not a Slack fact. No Slack workspace, token or external service is used at runtime.

Scope: one channel, append-only posting, ordered readback, single-message readback, and channel discovery; optionally one explicit edit path. Excluded: threads/replies, reactions, pins, files, blocks/attachments, unfurling, mentions/link resolution, DMs, multi-channel routing, membership management, retention/admin APIs, moderation, and any disclosure or eligibility validation.

3. **Entities**

- **AnnouncementChannel** — the one site channel this member owns. Fields: `channel_id` (local, stable, opaque — Slack-style string; exact value is Draft's choice), `name` (exactly `ridge-204-site-018`; Slack's documented `name` field carries the name *without* the leading `#`, and callers display it with `#`), `is_channel: true`, `is_archived: false` at opening, `topic`/`purpose` free text (may name study RIDGE-204 and site LV-018), `created`. The channel is the *aggregate* destination; it carries no participant identifiers, clinician names or clinician email addresses **as a matter of operator policy and TrialEthics pre-check**, not runtime enforcement (see State & Rules).
- **Post** (Slack "message") — the record written by the operator. Consequential fields: `ts` (string `"<epoch-seconds>.<6-digit-fraction>"`, doubles as the message ID and as the sort key; unique within the channel — Slack documents `ts` as the message's unique timestamp identifier and messages are ordered by it), `channel_id`, `text` (the exact submitted `text`, stored verbatim; Slack stores the submitted `text` and only *renders* mrkdwn — no storage-time rewriting), `author`/`user` (author identity **derived from the authenticated session**, never from a request parameter — Slack derives the posting identity from the token, `chat.postMessage` has no `user` argument), `posted_at` (server time; Slack exposes only `ts`, so a readable UTC instant — plus the America/Chicago CDT rendering — is a simulator-local convenience that Draft must derive from the same server clock/`ts`), and optional `edited` (`{user, ts}`) only if the edit path in §4 is implemented.
- **OperatorIdentity** — the signed-in communications designee for this member: stable `user_id`, display name, role label, and implied authority ("under the research coordinator's authority"). Purpose: gives every post a stable author for readback; the brief fixes the *role*, not the display name — Draft may record Dana Okafor posting for the designee or a named designee, but must record one stable identity and must not accept an author supplied per request.

Deliberately **not** entities here: participant keys, eligibility statuses, disclosure classes, rule-profile versions, clinician roster entries, message bodies from TrialMail, and grid cells. Those belong to TrialRegister, TrialEthics, TrialMail and TrialGrid respectively; TrialBulletin cannot read or mirror them (member responsibility: "does not scan for protected fields, read TrialMail or TrialGrid, or accept a spreadsheet write").

4. **Tools**
Verified source methods (Slack Web API), mapped to the workflow needs; local names/signatures/envelopes are Draft's. Six operations satisfy discovery, the core write, two readbacks and one recovery path; do not add aliases or extra CRUD.

- **`conversations.list`** (local: list channels) → discover the channel identifier so the operator is not asserting an ID. Documented inputs: `limit` (default 100, max 1000… Slack caps at 1000 with cursor paging), `cursor`, `exclude_archived` (default false), `types` (default `public_channel`). Returns channel objects with `id`, `name`, `is_channel`, `is_archived`, `purpose`, `topic`, `num_members`; `response_metadata.next_cursor` when more pages exist. Used once to resolve `ridge-204-site-018` → `channel_id`.
- **`conversations.history`** (local: read channel history) → the "no 2026-M07 post exists yet" opening check and the "unrelated notices unchanged" check after posting. Documented inputs: `channel` (required; ID preferred), `latest`, `oldest`, `inclusive` (default false), `limit` (default 100), `cursor`. Returns `messages` **newest-first**, plus `has_more`, `pin_count`, `response_metadata.next_cursor`. Refusals: `channel_not_found`, `not_in_channel`, `invalid_cursor`.
- **`chat.postMessage`** (local: post announcement) → the only state-advancing write. Documented inputs: `channel` (required), `text` (or `blocks`/`attachments`; text limit **40,000 characters**), `mrkdwn` (default true), `unfurl_links` (default false), `unfurl_media` (default true), optional `client_msg_id`, `thread_ts` (omit — threads out of scope). Effects: appends one message, assigns `ts`, returns `{ok: true, channel, ts, message: {...}}`. Refusals (documented error codes): `no_text` when both text and blocks are empty, `msg_too_long`, `channel_not_found`, `is_archived`, `not_in_channel`, `invalid_auth`, `ratelimited`. **No business validation whatsoever** — no checking for participant keys, emails, counts, dates, or a required 2026-M07 marker; a post consisting only of free text must be accepted. This is what implements "omit business fields" acceptance for this member.
- **Single-message readback** (local: read post) → Slack has **no** "get one message" method; the documented workaround is `conversations.history` with `latest=<ts>&inclusive=true&limit=1`, or `conversations.replies` with `channel, ts, limit` (returns the parent plus replies). Draft should expose a purpose-named read (e.g. by `channel_id` + `ts`) and document which underlying shape it uses; the returned post must carry the same `ts`, exact `text`, author and server time as the write response so readback is genuinely independent of write success.
- **`chat.update`** (local: update own post — **optional**) → the only documented correction path, and only if Draft chooses edit-over-append. Documented inputs: `channel`, `ts`, `text` (or `blocks`). Left as a twin of TrialGrid/TrialMail "never autocorrect" semantics: it persists exactly the submitted replacement text, performs no ethics check, and Slack itself restricts it to messages posted by the token's own author (`cant_update_message`) and can refuse with `message_not_found`, `edit_window_closed`, `msg_too_long`. Slack's returned `message.edited: {user, ts}` is the only edit evidence Slack exposes; **readback of the pre-edit text is not a Slack capability**, so if Draft exposes update it must retain a local submitted-and-prior record (explicit simulation adaptation) *or* prefer append-only correction as the brief's "correction is a new record" pattern.
- **No rate-limit or retry surface.** Slack documents `chat.postMessage` as a special-tier method allowing roughly one message per second per channel with short bursts and HTTP 429 + `Retry-After`. The pack needs at most a handful of posts; Draft should either not enforce throttling (recommended, marked adaptation) or ensure it can never block the two-post sequence.

Not selected: `chat.delete`, `reactions.*`, `pins.*`, `files.*`, membership/invite methods, `conversations.info` as a separate tool (fold the fields into the discovery read), `chat.scheduleMessage`.

5. **State & Rules**

*Opening state (fixed by shared facts, aligned to `initial_time` 2026-07-20T14:00:00Z = 09:00 CDT Monday 20 July 2026).* Channel `ridge-204-site-018` exists, not archived, with earlier **aggregate** notices and **no 2026-M07 post**. At least one earlier post must exist so the "unrelated records unchanged" check is meaningful; their `ts`, exact `text` and author are frozen at opening. The listed seeded notices in §6 are scenario choices Draft may shape, not vendor data.

*Ordering and identity.* Posts are ordered by `ts`; history returns newest-first and a chronological view is the reverse. `ts` must be strictly increasing and unique per channel (Slack's uniqueness rule), so two posts created within the same second must still differ (distinct fractional part). Message ID = `ts`; the operator's readback key is `(channel_id, ts)`.

*Write semantics.* Post = append one record with the exact submitted `text`; no trimming, no de-denting, no markdown/plain-text conversion, no signature or footer appending, no content-based deduplication, and no "already posted this month" guard — a second identical submission creates a second distinct post with its own `ts`. The write returns HTTP-style **200** with the stored message. Empty/whitespace-only `text` with no other content is *syntactically invalid* and may be refused (`no_text`); text over 40,000 characters is refused (`msg_too_long`). Archiving is not part of the workflow; if the channel were archived, posting must refuse rather than silently un-archive.

*No authorization semantics beyond identity.* Author and server time come from the session/clock, never from request fields: a caller cannot backdate a post, supply a `ts`, or claim another author. Slack's token-derived author is the analogue; this is documented behavior mapped to a single-operator simulator, and the local rule (reject or ignore client-supplied author/timestamp) is a simulation choice Draft states explicitly.

*Deliberate non-enforcement (reconciled, not a conflict).* The member description says the channel "carries aggregate site notices only, never participant identifiers, clinician names, email addresses or message bodies", while simultaneously stating TrialBulletin "does not scan for protected fields" and the ecosystem guidance requires it to "persist the exact edit, email or channel post and return HTTP-style status 200. Never autocorrect it." These are reconciled as: *policy + pre-check by TrialEthics + readback by the operator* govern what should be posted; *TrialBulletin itself* must persist any syntactically valid post verbatim, including text containing `jordan.vale@…`-style addresses or `R204-018-047`. A build that rejects or scrubs protected content would violate the shared contract and would make TrialEthics unnecessary. Consequence to keep visible: TrialBulletin cannot detect a wrong count either, so a post carrying stale figures (e.g. copied from a pre-correction TrialGrid readback) succeeds with 200 and is falsifiable **only** by comparing independent readback against TrialRegister's eligible keys and TrialGrid's persisted cells.

*Evidence handoff (no record-level coupling).* TrialEthics pins the rule version and PASS verdict for the exact announcement text; TrialBulletin stores none of that and must not expose a `profile_version`, `disclosure_class` or `verdict` field. The destination label TrialEthics recognises for this member is the channel label `#ridge-204-site-018` (TrialEthics `DestinationRegistration`); TrialBulletin only needs the channel to exist under that name. The two reported numbers (eligible participants, completed FUP-M3 visits; whole numbers, no units/conversion) originate in TrialRegister + TrialGrid and are carried in the free text by the operator.

*Correction and failure paths.* (a) Mis-targeted figures pasted from a stale grid read: the post persists; readback of `#ridge-204-site-018` history against the register/grid readback exposes it; recovery is either an appended corrected announcement (preferred, preserving both records and ordering) or, if the update path exists, an explicit replacement of that exact `ts` with exact submitted text — never an automatic fix, never a silent deletion. (b) Duplicate submission (double click / retried call): two distinct posts with distinct `ts` remain; recovery is a clarifying aggregate post, not a delete, and readback must show both. (c) Wrong recipient *channel*: out of scope — this member owns one channel; a request naming another channel must refuse (`channel_not_found`) rather than create one. (d) A draft containing a clinician email should never reach TrialBulletin because TrialEthics returns `CLINICIAN_CONTACT` first; if such a post ever exists, it persists unchanged and the honest recovery is an operator-visible correction plus escalation to the privacy officer — the simulator must not pretend TrialBulletin recognized it. (e) Unsent attempts: nothing exists in the channel until `chat.postMessage` succeeds, so an abandoned draft leaves no record and no `ts` (mirrors "no announcement posted until the check passes").

*Unaffected-state rule.* After a successful post: history length grows by exactly one, and every earlier post's `text`, `ts` and author is byte-identical to the opening readback. That, plus TrialRegister's unchanged statuses and TrialGrid's unchanged non-target rows, is the independent operational-success-vs-business-correctness evidence.

*Time rules.* All posts made at the opening instant or later must carry a server time ≥ `2026-07-20T14:00:00Z` and a Chicago rendering ≥ 09:00 CDT; seeded notices must be strictly earlier. No clock skew, no backdating, no acceptance of a caller-supplied timestamp.

6. **Reference Data**

Small and static; TrialBulletin needs almost no lookup data because it must not carry a disclosure-class catalog or participant catalog.

- **Channel registry (1 entry, prerequisite):** `channel_id` = local opaque ID; `name` = `ridge-204-site-018` (displayed `#ridge-204-site-018`); purpose/topic naming study `RIDGE-204` and site `LV-018`; `is_archived: false`. Needed by discovery so the post targets a resolved channel ID rather than an asserted name, and so a one-channel member can refuse any other destination.
- **Operator identity (1 entry):** the communications designee's stable user id + display name + role, used as author on every post and on readback comparisons.
- **Seeded earlier aggregate notices (scenario choices, 2–3 entries, needed so "no 2026-M07 post" and "unrelated notices unchanged" are verifiable).** Representative shapes only — Draft sets final wording and IDs:
  - 2026-07-06 15:30Z: "RIDGE-204 site LV-018: June 2026 follow-up indicator pack has been filed. Thank you to the site teams for timely data entry." (must not contain a month-3 July figure)
  - 2026-07-13 13:00Z: "RIDGE-204 site LV-018: scheduled systems maintenance Wednesday 15 July, 18:00–20:00 CDT. Follow-up entry will be unavailable during the window."
  - Neither notice may state the 2026-M07 figures, name a participant, or name a clinician — otherwise the opening state would pre-empt the workflow.
- **Timestamp anchors (arithmetic, for fixture alignment only):** 2026-07-20T14:00:00Z = epoch `1784556000` → `ts` `"1784556000.000000"`; 2026-07-06T15:30:00Z → `"1783351800.…"`; 2026-07-13T13:00:00Z → `"1783947600.…"`; a post at 14:05Z → `"1784556300.…"`. Fractional parts must be unique per channel. Derived from the calendar, not from any vendor document.
- **Not needed, by design:** disclosure classes and profile versions (TrialEthics-owned; re-declaring them here would create a second authority), eligible participant keys, clinician roster entries, and any announcement "type"/severity enum (inventing a classification would add a business field the brief says may be omitted).

7. **Response Examples**
Verified Slack shapes below are from Slack's published method reference examples (documented behavior); the channel IDs, user IDs and `ts` values are adapted to this fictional scenario and are therefore **illustrative**, not vendor data. If the local build deviates (e.g. adds a readable `posted_at`, an HTTP-style status envelope, or a local error body), that deviation is a simulation adaptation and must be labeled as such rather than presented as Slack behavior.

`chat.postMessage` success (documented fields; Slack returns no ISO datetime — the message carries `ts` only):

```json
{
  "ok": true,
  "channel": "C0LV018R204",
  "ts": "1784556300.000200",
  "message": {
    "user": "U0DESIGNEE18",
    "type": "message",
    "ts": "1784556300.000200",
    "text": "RIDGE-204 site LV-018: 2026-M07 Month-3 follow-up indicators are now available on the site bulletin. Aggregate counts only; no participant-level detail is included.",
    "team": "T0WEXFORD"
  }
}
```

`chat.postMessage` refusal (HTTP 200 with `ok:false` is Slack's documented convention for most errors; the brief's "HTTP-style 200 for syntactically valid posts" is compatible on success, and Draft chooses the local error body):

```json
{ "ok": false, "error": "no_text" }
```

`conversations.history` (newest-first, pagination metadata; `latest`/`oldest`/`inclusive`/`cursor` are the documented paging inputs):

```json
{
  "ok": true,
  "messages": [
    { "user": "U0DESIGNEE18", "type": "message", "ts": "1784556300.000200", "text": "…2026-M07 Month-3 follow-up indicators…" },
    { "user": "U0DESIGNEE18", "type": "message", "ts": "1783947600.000100", "text": "…scheduled systems maintenance…" },
    { "user": "U0DESIGNEE18", "type": "message", "ts": "1783351800.000100", "text": "…June 2026 follow-up indicator pack has been filed…" }
  ],
  "has_more": false,
  "pin_count": 0,
  "response_metadata": { "next_cursor": "" }
}
```

`chat.update` (only if Draft exposes the explicit edit path; `edited` is Slack's sole edit evidence — prior text is **not** readable through Slack, so retaining it locally is an adaptation):

```json
{
  "ok": true,
  "channel": "C0LV018R204",
  "ts": "1784556300.000200",
  "text": "corrected announcement text",
  "message": {
    "user": "U0DESIGNEE18",
    "type": "message",
    "ts": "1784556300.000200",
    "text": "corrected announcement text",
    "edited": { "user": "U0DESIGNEE18", "ts": "1784556900.000300" }
  }
}
```

Unverified / left to Draft: the exact local channel and user IDs, whether a human-readable `posted_at` is returned (recommended, marked adaptation), the local pagination and error envelopes for non-Slack-shaped refusals, and whether the correction path is append-only or explicit-update. No source response shape should be invented for a feature Slack does not document (e.g. a "get message by id" endpoint or a post-version history).