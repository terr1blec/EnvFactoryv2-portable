## 1. Direction

`GuildPulse` — a community-and-esports live-ops console for Starforge Interactive's *Aetherfall* (`SEASON-07` / `TOURN-NAW-2026-Q3`), operated by one community manager. It fills the ArenaOps gap for **player-facing communication, moderation and bounded shift memory**: it carries an already-decided integrity outcome outward (player thread reply, tournament/relay/hotfix bulletin, GM paging) and keeps an auditable, bounded record of the shift — without ever re-deciding MMR, compensation, item grants, quarantine or patches.

## 2. Overview

The operator is the community & esports live-ops manager at the Seattle Live-Ops Center (opening instant `2026-08-15T17:00:00Z` = `10:00` PDT). Two connected workflows define the console: (a) **dispute response** — find escalated report thread `DSP-2026-8812` (filed by `PLY-9041` / `@ValkyrieNine` about `MCH-2026-55201`), reply only with the FairPlayGate approval standing transcribed from the integrity console (+18 MMR restored `2,402 → 2,420`, `500` AetherCrystals, `ITEM-SOLAR-GLAIVE` claim denied), and page netops/GM on-call when the case still needs an owning team; (b) **publication** — publish a relay/`BUG-ECON-71` hotfix bulletin scoped to `TOURN-NAW-2026-Q3`, then supersede it (append-only version chain) or retract it when the audit scope changes, and consolidate the shift memory so the next shift can retrieve case facts, decisions and notice refs.

Scope is one staff workspace; players, GMs, netops and the integrity lead are **records and references**, not callers. Explicit exclusions: no chat/session/auth primitives; no MMR/item/quarantine/compensation mutation (`FairPlayGate` and `BalanceSim` own those); no live Discord/forum/PagerDuty/Steam network calls; no shared database with the other four consoles — cross-console facts arrive only as transcribed public references (case ids, approval refs, replay hashes, relay ids) typed by the operator.

**Source basis and limits.** No public vendor API models an internal studio "community + live-ops memory" console, so the record model is a simulation adaptation. Its individual mechanics are grounded in four documented products, and every grounded sentence below cites the documentation by name (this run had no network access; no external URLs are fabricated):

- **Discord Developer Documentation** — Message Resource, Channel/Thread Resources, "Delete Message", "Crosspost Message", rate limits and JSON error codes.
- **Discourse API documentation** (`docs.discourse.org`) — topic and post serializers, post revisions/`version`, `PUT /t/{id}/status`, post actions.
- **PagerDuty Events API v2 documentation** (`developer.pagerduty.com`) — `/v2/enqueue`, `event_action`, `dedup_key`, payload severities, `202` response, rate limits.
- **Atlassian Statuspage API v1** (incidents + `incident_updates`) and **Steamworks Web API `ISteamNews/GetNewsForApp`** — as secondary grounding for announcement/bulletin lifecycle.

Anything below marked *(adaptation)* or *(scenario choice)* is a local design decision, not a vendor fact.

## 3. Entities

Seven records. Verified field names are preserved where a source product supplies them; unverified local fields, id allocation and enum closure are Draft's to finalize.

**3.1 `CommunityReport` — a player dispute/bug thread (aggregated across forum, Discord and Reddit source channels).**
*(adaptation of* Discourse *topic +* Discord *thread; the console normalizes both, so exact source field names are not carried verbatim.)*
- Consequential fields: `report_id`; `linked_case_ref` (nullable; `DSP-2026-8812` for the opening thread); `channel` (closed: `forum` | `discord` | `reddit` | `in_game_support`); `source_ref` (the upstream topic/thread id, opaque string); `author_player_id` (`PLY-9041`) and `author_handle` (`@ValkyrieNine`); `subject`; `priority` (`P1`–`P4`, local); `tags`; `status`; `created_at`, `last_activity_at`; `claimed_outcomes` (structured list the player asserts — for the opening thread: `mmr_delta: -18`, `claimed_item: ITEM-SOLAR-GLAIVE`, `claimed_item_drop_rate: 0.008`, `claimed_item_shard_value: 125`, `window_local: 09:42–09:49`, `relay: US-WEST-2-RELAY-B`). `claimed_outcomes` records a **claim**, never truth.
- Discourse-derived semantics worth keeping: a topic carries independent `closed`, `archived` and `pinned` booleans (not one status enum), plus `posts_count`, `highest_post_number`, `last_posted_at`; Discord threads carry `archived` and `locked` with `locked` meaning "cannot be unarchived". *(adaptation: GuildPulse folds these into one `status` plus explicit `locked`/`archived` flags — Draft chooses.)*
- Relationships: 1 report → N `ThreadMessage`; 0..1 `linked_case_ref` shared with the other consoles.

**3.2 `ThreadMessage` — a post/message inside a report thread.**
*(Discourse post +* Discord *message, adaptation.)*
- Fields: `message_id`; `report_id`; `author`; `author_role` (`player` | `staff` | `system`); `body` (raw text/markdown); `visibility` (`public` | `staff_only`); `created_at`; `edited_at` (nullable); `revision` (int, starts at `1`); `edit_reason` (nullable, required for staff edits after a player reply); `deleted_at` (nullable); `deleted_by` (nullable); `moderation_state` (`visible` | `hidden` | `deleted`).
- Grounded: Discourse exposes `version`, `updated_at`, `deleted_at`, `hidden`, `post_number`, `reply_to_post_number` and `post_type` (regular/moderator/admin/small_action); deleted posts are soft-deleted and recoverable, not destroyed. Discord exposes `content`, `timestamp`, `edited_timestamp` (nullable — omitted when never edited) and `flags`. *Adaptation:* `staff_only` (whisper) has no first-class Discord equivalent — it is a local visibility label and must never be rendered into a public bulletin payload.
- Corrections: edits append a revision; the prior body stays readable, mirroring Discourse post revisions.

**3.3 `ModerationAction` — the audit record of a moderation act.**
*(Discourse post actions +* Discord *message/thread mutations, adaptation.)*
- Fields: `action_id`; `target_kind` (`message` | `report`); `target_id`; `action` (closed: `hide_message`, `restore_message`, `delete_message`, `lock_thread`, `unlock_thread`, `close_thread`, `archive_thread`, `pin_thread`, `add_tags`, `add_staff_note`); `reason_code` (closed, see §6); `rationale` (free text, operator-authored); `actor` (`GM-OPS-205` for all opening-shift staff acts); `created_at`; `reversible` (bool); `reverted_by` (nullable `action_id`).
- Grounded refusals to mirror: Discord returns `403` with JSON error code `50013` ("Missing Permissions") and `10008` ("Unknown Message") with `404` for a nonexistent message; `204` on successful delete. Discourse `PUT /t/{id}/status` takes `status` ∈ `closed`/`archived`/`visible`/`listed`/`unlisted`/`pinned`/`unpinned`/`pinned_globally` with `enabled: "true"|"false"` and optional `until`, i.e. moderation is a state toggle, not a destructive edit.

**3.4 `Bulletin` — a versioned public notice (patch, relay incident, tournament advisory, maintenance, security).**
*(adaptation of* Steam *news item +* Statuspage *incident; version chain is* Discourse-revision-like *append-only.)*
- Fields: `bulletin_id`; `kind` (closed: `patch` | `relay_incident` | `tournament_notice` | `maintenance` | `security`); `scope` (`season: SEASON-07`, optional `tournament: TOURN-NAW-2026-Q3`, optional `relay: US-WEST-2-RELAY-B| -C`, optional `region: NA-WEST`); `title`; `body`; `channels` (subset: `discord_announcement`, `forum_pinned_post`, `steam_news`, `statuspage`); `status` (`draft` | `published` | `superseded` | `retracted`); `version` (int ≥ 1); `supersedes` (nullable `bulletin_id`); `superseded_by` (nullable `bulletin_id`); `published_at`, `published_by`; `retracted_at`, `retracted_by`, `retraction_reason` (all nullable); `approval_ref` (FairPlayGate standing transcribed by the operator, e.g. an approval id carrying `+18` / `500` AetherCrystals); `evidence_refs` (list of transcribed upstream refs: replay hash prefix `ea41b90c7721`, relay/reroute ref, `BUG-ECON-71` sink-model ref); `patch_state` (nullable; `modeled` | `scheduled` | `deployed`, plus `execution_ref` required only for `deployed`); `effective_from` / `effective_to` (nullable, future-dated scheduling is legitimate).
- Grounded analogues: Steam news items are immutable per `gid` (`gid`, `title`, `url`, `author`, `contents`, `feedlabel`, `date` as Unix seconds, `feed_type`, `appid`) — publication is a new item, never an in-place rewrite. Statuspage incidents carry a status enum (`investigating`/`identified`/`monitoring`/`resolved`/scheduled variants) and an append-only `incident_updates[]` of `{id, status, body, created_at, display_at, affected_components}`, so the *history* is the record. Discord announcements are ordinary messages: `PATCH …/messages/{id}` accepts `content`/`embeds`, requires MANAGE_MESSAGES for others' messages, and loses prior text — which is exactly why the local console must version instead of overwrite.
- Rules: content is immutable once `published` (only the status/pointer fields move); `superseded` and `retracted` bulletins remain readable.

**3.5 `OnCallPage` — an urgent page to an on-call team.**
*(PagerDuty Events API v2, adaptation to a local record.)*
- Fields: `page_id`; `dedup_key` (deterministic composition — see §5); `routing_team` (from §6 on-call table); `event_action` history (`trigger`, `acknowledge`, `resolve`); `severity` (closed: `critical` | `error` | `warning` | `info`, documented PagerDuty vocabulary, default `error`); `summary` (required, max 1024 chars); `source` (required, max 255 chars — e.g. `guildpulse/liveops-center`); `component`, `group`, `class` (optional strings); `custom_details` (flat map of string/number values, e.g. `case_ref`, `relay`, `report_id`); `status` (`triggered` | `acknowledged` | `resolved`); `triggered_at`, `acknowledged_at` (nullable), `resolved_at` (nullable); `notification_count`.
- Documented semantics preserved: `acknowledge`/`resolve` require a `dedup_key` that matches an open page; a `trigger` with an already-open `dedup_key` **updates rather than duplicates** the page (this is the documented purpose of `dedup_key` in Events v2). Success is `202 Accepted` with `{"status":"success","message":…,"dedup_key":…}`, not a `200` object; invalid payloads are `400`; the service rate-limits per routing key and answers `429` with `Retry-After`.

**3.6 `MemoryEntry` — one consolidated fact in the bounded shift memory.**
*(adaptation; no vendor contract exists for this.)*
- Fields: `entry_id`; `topic_key` (consolidation key, e.g. `case:DSP-2026-8812`, `relay:US-WEST-2-RELAY-B`, `exploit:BUG-ECON-71`, `bulletin:<id>`); `priority` (`P0` | `P1` | `P2` | `P3`); `headline` (bounded string); `facts` (bounded list of short strings); `refs` (`case_ref`, `approval_ref`, `bulletin_id`, `page_id`, `replay_hash`, `report_id`); `first_observed_at`, `last_observed_at`; `source_report_refs`.
- Invariant: entries are **summaries of already-recorded records**; an entry may cite a decision but must never assert an outcome absent from the referenced record.

**3.7 `MemorySnapshot` — the bounded, versioned view returned to the next shift.**
- Fields: `revision` (monotonic int); `consolidated_at`; `budget` (`max_entries`, `max_chars_per_entry`, `max_total_chars`); `entries` (ordered deterministically — priority desc, then `last_observed_at` desc, then `entry_id` asc); `evicted` (entry ids removed by budget, retained for audit); `open_case_refs` (unconsolidated case ids).
- Design intent: a bounded working set (the brief's "bounded live-ops shift memory"), so consolidation must be an explicit, reproducible reduction, not an append-only log.

*Not modelled:* player accounts as first-class entities (only `author_player_id`/`author_handle` strings), reputation, DM channels, attachments/media, and any cross-console state.

## 4. Tools

Capabilities required by the two workflows. Nine are mandated by the member spec; four supporting reads are proposed to reach the 13-tool target and to let an operator verify effects — **Draft selects the final surface, names, signatures and envelopes.** All are staff-only; none takes credentials, tokens, sessions or `acting_as`.

**Discovery / reads**
1. **`search_community_reports`** — ranked retrieval over report subjects + message bodies (+ tags), filters: `query` (terms), optional `channel`, `status`, `priority`, `case_ref`, `limit`. Deterministic BM25 scoring (§5.1) with a stable tie-break; returns scored hits with matched-term evidence so the opening dispute `DSP-2026-8812` is findable by `packet loss`, `ITEM-SOLAR-GLAIVE`, `MMR`, or `@ValkyrieNine`. Refusal: empty/stopword-only query → validation error, not "everything".
2. **`get_community_report`** *(supporting)* — full report + paged message history (cursor/limit; mirrors the `fetch_query_cursor` page-size convention used in the ecosystem). Reads must surface `claimed_outcomes` distinctly from any staff/decision record.
3. **`get_liveops_memory`** — current `MemorySnapshot` (latest revision) or a specific `revision`; returns entries, budget and `evicted` ids. Must be readable at opening (empty or seed-only state).

**Thread response & moderation**
4. **`reply_player_thread`** — inputs: `report_id`, `body`, optional `visibility` (`public` default | `staff_only`), optional `decision` block transcribed from FairPlayGate (`approval_ref`, `mmr_after`, `crystals`, `item_granted`, `item_ids`, `denied_item_ids`, `case_ref`), optional `message_reference` (reply-to `message_id`). Effects: appends a `ThreadMessage` with `author_role=staff`, `revision=1`, sets report `status=answered` and `first_staff_reply_at`, bumps `last_activity_at`. Refusals (§5.2): compensation language without a `decision.approval_ref`; `item_granted=true` or any granted/denied item other than the case's recorded denied item; `decision` amounts inconsistent with the cited approval; `report_id` whose author/`linked_case_ref` does not match the cited `case_ref` (mistaken identity guard); replying to `closed`/`archived` reports. If published, a public reply is immutable except by recorded revision.
5. **`moderate_forum_post`** — inputs: `target_kind`, `target_id`, `action`, `reason_code`, `rationale` (min length), optional `tags`, optional `until` (for temporary locks). Effects: writes a `ModerationAction` and the corresponding state change on the message/report (`hidden`/`deleted`/`locked`/`closed`/`archived`/tags). Refusals: unknown target; action incompatible with current state (delete an already deleted message, lock an archived thread, unlock a thread that was never locked); `restore_message` on a message not in `hidden`/`deleted`; missing `rationale`. Staff-authored official replies are never hard-deleted — hiding/soft-delete only, with the audit row preserved.

**Paging**
6. **`page_liveops_oncall`** — inputs: `routing_team`, `severity`, `summary` (≤1024), `source` (≤255), optional `case_ref`, `report_id`, `relay`, `custom_details`. Effects: derives the `dedup_key`, and on a fresh key creates `OnCallPage{status: triggered}` with `notification_count=1`; on an existing open key it appends an update and increments `notification_count` **without** creating a second page. Returns the PagerDuty-shaped acknowledgement (dedup key + `status: success`, §7). Refusals: unknown `routing_team`; empty/oversize `summary` or `source`; severity outside the vocabulary; paging for a case with no report or no case ref when `custom_details.case_ref` was supplied inconsistently.
7. **`acknowledge_liveops_page`** *(supporting)* — `dedup_key` (or `page_id`); only valid on `triggered`; sets `acknowledged_at`.
8. **`resolve_liveops_page`** *(supporting)* — `dedup_key`, optional `resolution_note`; valid from `triggered` or `acknowledged` (direct resolve is documented PagerDuty behaviour); idempotent re-resolve returns the existing resolved page instead of mutating timestamps.

**Bulletin lifecycle**
9. **`publish_patch_bulletin`** — inputs: `kind`, `title`, `body`, `scope`, `channels`, `evidence_refs`, optional `approval_ref`, optional `patch_state`, optional `effective_from`, optional `supersedes` (null on first publish). Effects: creates `version=1`, `status=published`, `published_at = current_time`, assigns `bulletin_id`; a `supersedes` on publish instead delegates to the supersede path. Refusals (§5.4): missing evidence ref for a `relay_incident` claim, missing `approval_ref` when the body carries a compensation outcome, `patch_state="deployed"` without an `execution_ref` (must be described as `modeled`/`scheduled`), empty `channels`, empty title/body, and duplicate publication of identical content in an already-published bulletin.
10. **`supersede_patch_bulletin`** — inputs: `bulletin_id` (the version being replaced), `title`/`body`/`scope` deltas, `channels`, `evidence_refs`, `reason`. Effects: creates version `n+1` with `supersedes=<old id>`, sets old `status=superseded` and `superseded_by=<new id>`; both remain readable. Refusals: superseding a `retracted` or `draft` bulletin; superseding a version that is already superseded (must target the current version); `reason` missing.
11. **`retract_patch_bulletin`** — inputs: `bulletin_id`, `reason`, optional `follow_up_bulletin_id`. Effects: `status=retracted`, records `retracted_at`/`retracted_by`/`retraction_reason`; content retained for audit. Refusals: retracting a non-published bulletin; retracting a stale (already superseded) version; missing `reason`.
12. **`list_bulletins`** *(supporting)* — filter by `kind`, `scope`, `status`, `version family`; returns current versions plus superseded history so the operator can prove the audit chain.

**Memory**
13. **`consolidate_liveops_memory`** — inputs: `entries` (candidate facts with `topic_key`, `priority`, `headline`, `facts`, `refs`), or `from_record_refs` (pull summaries from reports/pages/bulletins already in the console), plus optional `budget_override` within allowed caps. Effects: merges by `topic_key`, applies deterministic ranking/eviction (§5.5), writes `revision+1`, records `evicted` ids. Refusals: over-cap `headline`/`facts` (reject rather than silently truncate), an entry citing a `case_ref` with no local record, an entry asserting an outcome absent from its cited record, and a no-op consolidation that would produce an identical revision (return the existing revision instead of bumping).

## 5. State & Rules

**5.1 Search determinism.** BM25 with Lucene's documented defaults (`k1 = 1.2`, `b = 0.75`): `idf(q) = ln(1 + (N − n + 0.5)/(n + 0.5))`, `score = Σ idf(q)·(f·(k1+1))/(f + k1·(1 − b + b·|D|/avgdl))`. Tokenization: lowercase, split on non-alphanumerics, no stemming, no randomness. Ties break on `report_id` ascending. Multi-term queries require no operator overrides; if a query matches nothing, return an empty hit list (distinct from a validation error for a malformed query).

**5.2 Communication is downstream of decision (adaptation, enforced locally).** `GuildPulse` cannot verify FairPlayGate state, so it enforces **citation discipline** instead of fetching: any reply or bulletin that communicates a compensation outcome must carry an `approval_ref` plus the approved values (`+18` MMR, restored rating `2,420` from `2,402`, `500` AetherCrystals) as transcribed by the operator; the reply is refused if the stated amounts differ from the cited values, if `case_ref` does not match the report's `linked_case_ref` (mistaken reference), or if the author/player id does not match the report (mistaken identity). **Mythic item guard:** `PLY-9041`'s thread records `claimed_item = ITEM-SOLAR-GLAIVE` as a *claim*; the reply tool refuses `item_granted=true` and refuses any granted/denied item set other than the adjudicated denial, and the refusal must state that no loot-roll proof for a mythic drop exists in this console. Nothing in GuildPulse can mint, price or revoke an item — that is FairPlayGate/BalanceSim territory. Caller-supplied text cannot contradict records the console already holds (e.g. replying that the relay was healthy contradicts the recorded 14.8% edge-loss reference once it is transcribed).

**5.3 Thread lifecycle.** `open` → (`staff_only` note allowed, status unchanged) → `answered` on the first public staff reply → `closed` (or `locked`, after which no replies) or `archived`. Refusals already fixed in §4.4/§4.5. Correction paths: a wrong public reply is corrected by a new staff message or a revision with `edit_reason` (prior body retained); a wrongly moderated message is restored via `restore_message` (reversible actions only); a wrongly closed thread is reopened via `moderate_forum_post(action=…)` — closures are reversible, hard deletions are not, so hard delete is never offered for staff-authored content. Unsent drafts: a `draft` bulletin must not appear in `list_bulletins` current/publication views, must never be paged or announced, and may be discarded without an audit row (no public effect occurred).

**5.4 Bulletin lifecycle & claim integrity.** `draft` → `published` (version 1, immutable content) → `superseded` (version n+1, content immutable, chain preserved) and/or → `retracted` (terminal for that version, content retained). Only the **current published version** can be superseded or retracted. Claim rules, all grounded in the other consoles' ownership: (a) a relay statement ("`US-WEST-2-RELAY-C` is carrying traffic") requires a ClientDiagSync reroute/health reference in `evidence_refs`; (b) a hotfix/`BUG-ECON-71` gold-sink statement requires the BalanceSim sink-model reference and must be phrased as `modeled`/`scheduled` unless an `execution_ref` exists — `deployed` without one is refused; (c) a compensation statement requires `approval_ref`; (d) `TOURN-NAW-2026-Q3` scope statements must name the bracket exactly, and a supersession that changes the affected player set or match window (the alternate audit path) must not silently rewrite the original text. Ordering: a bulletin may be published only after the cited decision/evidence refs exist upstream in real life; locally the console enforces only that the refs are present and internally consistent. *(Scenario choice: this is the console's transcription-based enforcement, not a cross-system query.)*

**5.5 Bounded memory.** Deterministic consolidation: group candidates by `topic_key`; within a group keep the highest `priority`, then the latest `last_observed_at`, then the lexicographically smallest `entry_id`; rank groups by `priority` desc → `last_observed_at` desc → `entry_id` asc; keep while `max_entries`, `max_chars_per_entry` and `max_total_chars` are respected; evict the rest and list them in `evicted`. Re-running with the same candidate set yields the same ordering (idempotent), so a repeated consolidation returns the existing `revision` rather than bumping it. `revision` is monotonic and never decreases; `get_liveops_memory(revision=n)` must keep older revisions readable. Over-cap content is **rejected** with a message, not truncated (truncation would silently drop the fact that mattered). Memory is per-shift-bounded, so eviction is a normal, auditable event — not an error.

**5.6 Time and locale.** Opening `current_time` is exactly `2026-08-15T17:00:00Z`; America/Los_Angeles is `UTC-7` (PDT) on this date, so `09:42–09:49` local = `16:42–16:49Z`. All stored timestamps are absolute instants with explicit offsets; display pairs UTC with local. Future `effective_from`/`effective_to` on bulletins and temporary locks (`until`) are legitimate scheduled attributes, not anomalies. No skew, no "process early" tolerance: a scheduled bulletin is not published before `effective_from` unless the operator explicitly publishes it, and no record may be back-dated before its cited upstream event.

**5.7 Opening state (fixed).** At `10:00` local nothing had been rerouted, quarantined, compensated, patched or announced. Therefore in GuildPulse: no published `relay_incident`/`patch` bulletin exists for `DSP-2026-8812` or `BUG-ECON-71`; no compensation reply exists in the thread; no page is open for the case; memory contains no consolidated `DSP-2026-8812` / `BUG-ECON-71` entry. What legitimately exists: the escalated report thread with `PLY-9041`'s claim (created after the `09:49` disconnect and before `10:00`; a concrete `created_at` such as `2026-08-15T16:53:00Z` is a Draft fixture choice, not a source fact), and any unrelated, earlier community reports already in the queue.

**5.8 Corrections and terminal paths (alternate audit).** If a secondary shard audit shows `PLY-6603` was a compromised bystander, or that more `TOURN-NAW-2026-Q3` matches fell in the `09:42–09:49` window: GuildPulse's part is (i) `supersede_patch_bulletin` on the current tournament bulletin with a revised affected-scope statement and a `reason`, preserving the earlier version readable; (ii) a follow-up staff reply appended to the thread (never an overwrite of the earlier reply); (iii) a re-consolidation of memory that adds/edits the `case:DSP-2026-8812` entry while keeping evicted/superseded ids in audit. `PLY-9041`'s `+18` MMR / `500` AetherCrystals outcome and the `ITEM-SOLAR-GLAIVE` denial remain in force unless the same audit changes those evidentiary facts; GuildPulse can state the change only after the upstream decision record changes and is re-transcribed.

*Unknowns left to Draft:* whether `current_time` advances per tool call or is an explicit parameter; whether report ids are `RPT-…`/`GR-…`; the exact paging cursor encoding; whether bulletin channels are rendered as separate child records.

## 6. Reference Data

Small static lookups; unlike the peer consoles' telemetry, GuildPulse needs no loot tables or rating curves. *(All tables are local lookup data; only the page severity vocabulary and PagerDuty field limits are vendor-documented, and only the `SEASON-07` / `TOURN-NAW-2026-Q3` / relay identifiers are shared facts.)*

**6.1 Channel/category lookup** (routes a report to the right surface; needed by `search_community_reports` filters and by bulletin `channels`).

| `channel` | community surface | used for |
|---|---|---|
| `forum` | `live-ops-status`, `bug-reports` categories | long-form dispute threads, pinned bulletins |
| `discord` | `#announcements`, `#patch-notes`, forum channels | fast advisories, thread-per-issue |
| `reddit` | `r/aetherfall` | wide-audience notices |
| `in_game_support` | ticket queue mirror | escalations like `DSP-2026-8812` |

**6.2 On-call routing teams** (needed by `page_liveops_oncall`; teams are records, not callers).

| `routing_team` | owns | default severity |
|---|---|---|
| `netops-edge-oncall` | relay health, packet loss, reroutes (`US-WEST-2-RELAY-B`) | `critical` |
| `liveops-gm-oncall` | in-game events, tournament operations (`TOURN-NAW-2026-Q3`) | `error` |
| `economy-systems-oncall` | currency faucet/sink anomalies (`BUG-ECON-71`) | `error` |
| `community-lead-oncall` | moderator escalation, PR risk | `warning` |

**6.3 Closed vocabularies** — page severity `critical|error|warning|info` (PagerDuty-documented); moderation `reason_code` ∈ `harassment`, `spam`, `doxxing`, `exploit_disclosure`, `misinformation`, `off_topic`, `duplicate_report`, `abuse_of_service`, `other`; bulletin `kind` and `patch_state` per §3.4; memory `priority` `P0`–`P3` (`P0` = active incident/dispute outcome, `P3` = background context).

**6.4 Prerequisite identifiers carried from other consoles (transcribed, not imported).** `DSP-2026-8812`; `MCH-2026-55201`; players `PLY-9041` (`@ValkyrieNine`, pre-match MMR `2,420`, post-loss `2,402`), `PLY-7718` (MMR `2,380`), `PLY-6601`/`PLY-6602`/`PLY-6603`; item `ITEM-SOLAR-GLAIVE` (claimed, `0.8%`, `125` shards) vs `ITEM-AETHER-CREST` (actual roll); replay `RPL-55201` / `ea41b90c7721` / seed `774120`; relays `US-WEST-2-RELAY-B` (14.8% edge loss, `16:42–16:49Z`) and `US-WEST-2-RELAY-C`; heartbeat `AC-HB-9041`; `SOP-LIVEOPS-304`; `BUG-ECON-71` / `420,000` Gold; approval amounts `+18` MMR / `500` AetherCrystals; GM `GM-OPS-205`. These are **values to cite**, never objects GuildPulse mutates. Seed examples are not a closed eligibility catalogue: an approval ref, replay hash or relay id that the operator has not transcribed is simply unknown to this console.

## 7. Response Examples

**Verified source shapes** (kept because they define the acknowledgement/record contract; GuildPulse adapts them, it does not proxy them):

PagerDuty Events API v2 — `POST https://events.pagerduty.com/v2/enqueue`, `202 Accepted`:
```json
{"status": "success", "message": "Event processed", "dedup_key": "case:DSP-2026-8812:netops-edge"}
```
Request contract that this implies: `routing_key` (32-char integration key), `event_action` ∈ `trigger|acknowledge|resolve`, `dedup_key` (required for acknowledge/resolve, used to match the open incident), and for `trigger` a `payload` with required `summary` (≤1024), `source` (≤255) and optional `severity` (default `error`), `timestamp` (ISO 8601), `component`, `group`, `class`, `custom_details`. Errors: `400` malformed, `429` rate-limited with `Retry-After` (documented limit is per routing key, in the low hundreds of events per minute). *Not verifiable here:* the exact body returned when `acknowledge`/`resolve` names an unknown `dedup_key` — treat as unresolved; the local console requires a matching open page.

Discord — message object (trimmed to the fields GuildPulse mirrors):
```json
{"id": "1406011223344556677", "channel_id": "1406011000000000001",
 "author": {"id": "1406011000000000099", "username": "ValkyrieNine"},
 "content": "…", "timestamp": "2026-08-15T16:53:04.000000+00:00",
 "edited_timestamp": null, "flags": 0, "pinned": false, "type": 0}
```
`edited_timestamp` is `null`/omitted when never edited; deletes return `204`; unknown message → `404` with `{"code": 10008, "message": "Unknown Message"}`; missing permission → `403` with `{"code": 50013, "message": "Missing Permissions"}`.

Discourse — post object (trimmed; `version`/`deleted_at` drive the local revision and soft-delete rules):
```json
{"id": 5512, "topic_id": 881, "post_number": 3, "username": "StarforgeCM",
 "raw": "…", "cooked": "<p>…</p>", "reply_to_post_number": 1,
 "version": 2, "created_at": "2026-08-15T17:12:00.000Z",
 "updated_at": "2026-08-15T17:20:00.000Z", "deleted_at": null, "hidden": false,
 "post_type": 1, "staff": true}
```

Statuspage — incident with append-only updates (bulletin-history analogue):
```json
{"id": "9k3v2l4x", "status": "monitoring", "impact_override": "minor",
 "created_at": "2026-08-15T17:05:00Z", "shortlink": "https://stspg.io/…",
 "incident_updates": [
   {"id": "upd-1", "status": "identified", "body": "…", "created_at": "2026-08-15T17:05:00Z"},
   {"id": "upd-2", "status": "monitoring", "body": "…", "created_at": "2026-08-15T17:30:00Z"}]}
```

**Simulator-local shapes (unverified — Draft owns them).** No public specification covers GuildPulse's own report/message/moderation-action/bulletin/memory JSON, its tool responses, its pagination cursor format or its error envelope. Those must be drafted from §3–§5, using the shared constants above; do not present a local envelope as a Discord, Discourse, PagerDuty, Statuspage or Steam response. The only PagerDuty-shaped surface GuildPulse should keep verbatim is the page acknowledgement (dedup key + `status: success` + message), since the on-call page is deliberately modelled on Events v2 — if Draft simplifies it, that simplification must be labelled an adaptation.