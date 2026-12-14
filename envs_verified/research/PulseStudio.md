## 1. Direction

**PulseStudio** is Harborlight Media & Creator Studio’s signed-in social-media and community lead console for `CMP-2026-Q3-LUMEN`: a multi-network mention and playbook search surface, a publishing/moderation desk, a creator-notice desk, and a versioned campaign-memory ledger. It fills the `social_media` member gap in CreatorShield by turning the 08:30 impersonation/phishing incident into a factual public response and a citable campaign record, while leaving quarantine, legal filing, evidence storage, and royalty math to the other members.

## 2. Overview

PulseStudio is a staff-side simulator console, not a vendor endpoint. Its field and operation semantics are grounded in **X API v2** (Create/Delete Posts, Search Recent Posts, Hide replies), **Meta Graph API v23.0** Page Feed and Comment references, **Instagram Graph API** Content Publishing and Comments, and **YouTube Data API v3** CommentThreads/Comments. The cross-network mention index, playbook corpus, supersede/retract ledger, creator notices, and campaign digest are PulseStudio-local adaptations; no live platform call, external service, or credential is exposed.

The operator owns verified brand schedules and live posts on `@harborlight_hq` and `@lumen_audio`, captured mention/comment threads, creator-partner DMs, the seeded brand-safety/community playbook corpus, and versioned campaign digests. The core workflow is: search the incident mentions and matching playbooks; publish or schedule official copy; reply to and moderate brand-owned community threads; send Maya Lin a creator notice using ReachCalc’s saved statement figures; and compile a digest citing the peer clearance, bundle, case, filing, and statement refs. PulseStudio does **not** quarantine accounts, flag domains, file or amend takedowns, stage evidence bundles, or compute royalties.

**Scope exclusions:** paid ads/boosting, ad-account management, live analytics ingestion, account recovery, security containment, legal advice/filing, evidence filesystem operations, royalty-policy calculation, and raw platform connectivity.

**API limitations that shape the simulator:**
- There is no single public cross-network mention search. X recent search is X-only and covers the last seven days; Meta/Instagram/YouTube comment APIs are scoped to objects the authenticated Page/channel owns. PulseStudio therefore searches captured mention records, not a live global firehose.
- Native scheduling is documented for Meta Page feed (`published=false` plus `scheduled_publish_time`, 10 minutes to 75 days). X/Instagram/YouTube scheduling is PulseStudio-local dispatch; the authoritative schedule is `scheduled_for`.
- “Supersede” is not a native platform primitive. PulseStudio versions locally and uses native delete where available. X’s edit capability is not relied upon because the prior public text must remain readable.
- X native pinning is not asserted here. `pinned` is a PulseStudio-local display/read attribute.
- Creator notices are local creator-partner DM records. The X DM API is not exposed raw.

No source/brief conflict was found. The only consequential adaptation is the cross-network search index, which is required because no single public API provides it.

## 3. Entities

### 3.1 SocialPost

**Purpose/ownership.** A brand-owned post or scheduled post on one official account. PulseStudio owns the copy, schedule, version chain, local pin state, and cited external refs; the platform owns the native post ID and visibility.

**Fields.**
- `post_id` — local stable ID.
- `campaign_id` — shared campaign reference, e.g. `CMP-2026-Q3-LUMEN`.
- `platform` — closed enum `x | facebook_page | instagram | youtube`.
- `account_handle` — one of the official handles in Reference Data; must match the platform/account pair.
- `post_type` — closed enum `launch | community | incident_notice | correction`.
- `text` — required non-empty; per-channel maximum in Reference Data.
- `media_refs` — array of shared asset references, e.g. `["ASSET-VID-0304"]`; these are not raw platform media IDs.
- `status` — `scheduled | published | superseded | retracted | failed`.
- `version` — integer, starts at 1; increments on supersession.
- `supersedes_post_id`, `superseded_by_post_id` — nullable local IDs.
- `scheduled_for` — ISO 8601 timestamp; immutable after creation.
- `published_at`, `retracted_at` — nullable ISO 8601 timestamps.
- `platform_post_id`, `permalink` — nullable until successful publish.
- `pin` — boolean, default `false`; local display state, not a claimed native pin operation.
- `pinned_at` — nullable.
- `cited_refs` — object carrying peer/evidence references required for `incident_notice` and `correction` posts.
- `native_state` — `not_sent | sent | deleted | unsupported | failed`.
- `created_at`, `updated_at` — local audit timestamps.

**Relationships/invariants.** A post belongs to one campaign and one official account. Published text is immutable. A version chain has exactly one current version; prior versions remain readable. A scheduled post has no `platform_post_id`; a published post must have one. The platform’s post ID is a reference, not PulseStudio ownership.

### 3.2 MentionThread

**Purpose/ownership.** An immutable captured social mention, comment thread, or creator-DM thread around the campaign. PulseStudio owns the capture and classification; the external platform owns the original post/comment/DM.

**Fields.**
- `thread_id` — local stable ID.
- `platform` — `x | facebook_page | instagram | youtube | creator_dm`.
- `native_thread_id` — nullable external ID.
- `author_handle` — nullable; present for public threads, absent for creator DM if no handle is needed.
- `author_ref` — external actor reference such as `IMP-ACC-901` or `CRT-2026-088`.
- `author_display` — display name.
- `text` — captured text; immutable.
- `captured_at` — ISO 8601 timestamp; immutable.
- `permalink` — nullable.
- `campaign_id` — shared campaign reference.
- `linked_asset_ids`, `linked_account_ids`, `domain_refs` — arrays of shared references.
- `risk_tags` — closed local vocabulary, at minimum `impersonation`, `phishing`, `stolen_asset`, `giveaway_scam`, `customer_question`, `creator_concern`, `platform_manipulation`.
- `severity` — `critical | high | medium | low`.
- `status` — `new | replied | moderated | escalated | closed`.
- `assigned_playbook_id` — nullable.
- `last_activity_at` — ISO 8601 timestamp.

**Relationships/invariants.** A thread has zero or more `SocialComment` records. The captured text, author, and `captured_at` are never edited; misclassification or mistaken linkage is handled by a later `CampaignEntry` correction. A `creator_dm` thread is read-only through this entity and is answered through `CreatorNotice`, not public reply.

### 3.3 SocialComment

**Purpose/ownership.** An inbound public comment/reply or an outbound brand reply within a `MentionThread`.

**Fields.**
- `comment_id` — local stable ID.
- `thread_id` — parent thread.
- `platform_comment_id` — nullable native ID.
- `direction` — `inbound | outbound`.
- `author_handle`, `author_ref`, `author_display`.
- `text` — captured or sent text.
- `created_at` — ISO 8601.
- `permalink` — nullable.
- `parent_comment_id` — nullable; supports threaded replies.
- `moderation_state` — `visible | hidden | held_for_review | removed`.
- `native_state` — `sent | deleted | unsupported | failed`.
- `playbook_id` — nullable moderation/response playbook.
- `moderated_at` — nullable.

**Relationships/invariants.** An outbound comment must use an official account and be attached to an existing public thread. A hidden/removed comment cannot receive a new public reply. Moderation state is local truth plus the native result; PulseStudio does not claim a comment is removed when the native action failed or is unsupported.

### 3.4 BrandPlaybook

**Purpose/ownership.** A versioned, searchable community/brand-crisis playbook owned by PulseStudio. It is guidance, not an automated action.

**Fields.**
- `playbook_id` — e.g. `PB-IMP-01`.
- `version` — integer.
- `title`, `category`, `severity`.
- `trigger_keywords` — array of searchable terms.
- `summary` — short guidance.
- `steps` — ordered array of required actions.
- `required_evidence` — array of records/refs to preserve.
- `escalation` — array of responsible functions, e.g. `brand_security`, `ip_counsel`, `creator_management`.
- `public_guidance` — allowed/forbidden public wording notes.
- `active_from`, `active_to` — `active_to` nullable.
- `status` — `active | retired`.

**Relationships/invariants.** Only `active` versions are searchable. Selecting a playbook never quarantines, files, stages, or calculates anything; it only returns guidance.

### 3.5 CreatorNotice

**Purpose/ownership.** A sent creator-partner DM/notice recording the exact figures cited from a saved royalty statement.

**Fields.**
- `notice_id` — local stable ID.
- `creator_ref` — e.g. `CRT-2026-088`.
- `campaign_id`.
- `notice_type` — `royalty_statement | incident_update | correction`.
- `statement_ref`, `statement_version` — ReachCalc-owned references.
- `statement_saved_at` — ISO 8601.
- `verified_impressions` — whole count.
- `verified_net_sales_usd` — Decimal string, 2 dp.
- `royalty_usd` — Decimal string, 2 dp.
- `cpm_blocks` — integer count of 1,000-impression blocks as stated by ReachCalc.
- `cpm_bonus_usd` — Decimal string, 2 dp.
- `total_usd` — Decimal string, 2 dp.
- `body` — outbound message text.
- `channel` — `creator_partner_dm`.
- `status` — `sent | failed | superseded`.
- `sent_at` — nullable ISO 8601.
- `supersedes_notice_id`, `superseded_by_notice_id` — nullable local IDs.

**Relationships/invariants.** The figures are recorded exactly as cited from the saved statement; PulseStudio does not recompute the 12.5% royalty or the CPM bonus. The only arithmetic check is `total_usd == royalty_usd + cpm_bonus_usd` to prevent an internally inconsistent notice. A later correction supersedes the prior notice; both remain readable.

### 3.6 CampaignEntry

**Purpose/ownership.** An append-only campaign-memory event. PulseStudio owns the entry; peer refs inside it remain peer-owned.

**Fields.**
- `entry_id` — local stable ID.
- `campaign_id`.
- `entry_type` — closed enum `incident_signal | playbook_selected | security_containment | evidence_bundle | legal_filing | royalty_statement | public_notice | correction | open_question`.
- `occurred_at` — business-event time, ISO 8601; may precede the opening instant, e.g. the 08:30 incident.
- `recorded_at` — local append time.
- `summary` — required, concise.
- `refs` — object containing shared/peer references; type-specific required keys in State & Rules.
- `source` — `pulsestudio_observed | cited_peer`.
- `source_ref` — local record ID or peer reference.
- `corrects_entry_id` — nullable; must reference an earlier entry.

**Relationships/invariants.** Entries are immutable and never deleted. A correction is a new entry, not an edit. `refs` are opaque strings; PulseStudio validates presence/format and internal consistency, not peer truth.

### 3.7 CampaignDigest

**Purpose/ownership.** A versioned, compiled snapshot of campaign entries.

**Fields.**
- `digest_id` — local stable ID.
- `campaign_id`.
- `version` — integer, starts at 1.
- `compiled_at`, `as_of` — ISO 8601 timestamps.
- `entry_ids` — ordered array.
- `sections` — grouped by entry type: incident, containment, evidence, legal, royalty, public communications, corrections, open items.
- `citation_refs` — union of peer/local refs.
- `checksum_sha256` — canonical digest checksum.
- `is_current` — boolean.
- `supersedes_digest_id`, `superseded_by_digest_id` — nullable.
- `stale` — read-time boolean when entries exist after the snapshot.

**Relationships/invariants.** Compiling a new digest marks the prior current digest `is_current=false` but keeps it readable. The latest compiled digest is current; it may be stale if new entries were appended after `compiled_at`.

## 4. Tools

### Discovery

**`search_social_mentions`**
- **Inputs:** `query` (required, 1–200 chars), `platform?`, `campaign_id?`, `risk_tag?`, `since?`, `until?`, `limit?` (1–50, default 10).
- **Effect:** Genuine BM25 ranking over the captured `MentionThread` corpus, indexing text, author handle/ref, risk tags, linked asset/account/domain refs, and playbook assignment. Score uses `k1=1.2`, `b=0.75`; exact identifier terms such as `IMP-ACC-901`, `@lumen_audio_drop`, and `lumen-claim-drop.example` receive an exact-match boost. Returns thread IDs, scores, matched terms, author, excerpt, captured time, risk tags, linked refs, and permalink. It does not call live platform search.
- **Refuses:** empty query; invalid time range; future `since`/`until`.

**`search_brand_playbooks`**
- **Inputs:** `query` (required, 1–200 chars), `category?`, `severity?`, `limit?` (1–20, default 5).
- **Effect:** Genuine BM25 ranking over active `BrandPlaybook` documents, with title and trigger-keyword boosts. Returns playbook ID, version, severity, matched terms, ordered steps, required evidence, escalation, and public-guidance notes. It never executes a playbook.
- **Refuses:** empty query; retired playbooks are not returned.

### Publishing/versioning

**`schedule_social_post`**
- **Inputs:** `campaign_id`, `platform`, `account_handle`, `post_type`, `text`, `media_refs?`, `scheduled_for`, `pin?` (default false), `cited_refs?`, `supersedes_post_id?`.
- **Effect:** Validates the official account/platform pair, campaign, text length, and schedule window; creates a `scheduled` version with no native post ID. `scheduled_for` must be at or after the current instant and within 75 days (conservative local horizon aligned with the documented Meta Page maximum). For `incident_notice`, `cited_refs` must include the required evidence keys in State & Rules. Native scheduling is used for Meta Page where eligible; otherwise PulseStudio holds and dispatches locally.
- **Refuses:** non-official handle; platform mismatch; over-length text; past or too-distant schedule; missing incident refs; clickable phishing-domain URL.

**`publish_social_post`**
- **Inputs:** `post_id`.
- **Effect:** Publishes an existing `scheduled` post only when `scheduled_for <= current_time`, or retries a `failed` post with no native ID. Calls the deterministic platform stub; on success sets `published`, `published_at`, `platform_post_id`, `permalink`, and local pin state. It does not accept replacement text.
- **Refuses:** future schedule, retracted/superseded/already-published post; native failure leaves `failed` with a retryable error and no platform ID.

**`supersede_social_post`**
- **Inputs:** `prior_post_id`, `text`, `media_refs?`, `post_type?` (default `correction`), `pin?`, `reason`, `cited_refs?`.
- **Effect:** Prior must be `published`. Creates version `n+1` with corrected copy and publishes it immediately. On success, prior becomes `superseded` and remains readable; PulseStudio attempts native deletion of the prior where supported. If native deletion fails, the prior remains readable and the response reports the native state rather than claiming removal. No native edit is used.
- **Refuses:** prior not published; identical text; missing reason; missing correction refs when required.

**`retract_social_post`**
- **Inputs:** `post_id`, `reason`.
- **Effect:** A `scheduled` post becomes `retracted` without dispatch. A `published` or natively-live `superseded` post is deleted through the platform where supported; success sets `retracted` and preserves the audit copy. Unsupported or failed native deletion does **not** produce a false local retraction; the tool returns the platform limitation/error.
- **Refuses:** already retracted; no native delete capability; failed native delete.

### Community response

**`reply_comment_thread`**
- **Inputs:** `thread_id`, `parent_comment_id?`, `account_handle`, `text`.
- **Effect:** Creates an outbound `SocialComment` and calls the native reply path: X reply object on `POST /2/tweets`, Meta `POST /{comment-id}/comments`, Instagram `POST /{ig-comment-id}/replies`, or YouTube `comments.insert` with `snippet.parentId`. Updates thread `last_activity_at` and moves a `new` thread to `replied`.
- **Refuses:** `creator_dm` threads; closed/removed/locked threads; non-official account; over-length text; clickable phishing-domain URL.

**`moderate_social_comment`**
- **Inputs:** `comment_id`, `action` (`hide | unhide | remove | hold | approve`), `reason`, `playbook_id?`.
- **Effect:** Applies the platform capability: X hide/unhide via hidden-reply semantics; Meta `is_hidden`/delete; Instagram hide/delete where permitted; YouTube `heldForReview`, `published`, or `rejected` via `comments.setModerationStatus`. Updates local `moderation_state` only after native success.
- **Refuses:** comment not on a brand-owned post/thread; unsupported action by platform (notably removing another user’s X post); already removed; missing reason.

### Creator notice

**`send_creator_notice`**
- **Inputs:** `creator_ref`, `campaign_id`, `notice_type`, `statement_ref`, `statement_version`, `statement_saved_at`, `verified_impressions`, `verified_net_sales_usd`, `royalty_usd`, `cpm_blocks`, `cpm_bonus_usd`, `total_usd`, `body`, `supersedes_notice_id?`.
- **Effect:** Records and sends a creator-partner DM notice, preserving the exact cited figures. It checks only that `total_usd == royalty_usd + cpm_bonus_usd`, that values are non-negative, and that `statement_saved_at` is not in the future. It does not recompute the 12.5% rate, CPM blocks, or bonus. If `supersedes_notice_id` is supplied, the prior notice must be `sent` for the same creator/campaign; it becomes `superseded` and both remain readable. A lower statement version than the latest already sent for the same creator/campaign is refused.
- **Refuses:** unknown creator/campaign; missing statement ref; inconsistent total; duplicate same-version notice; stale lower version; unknown prior notice.

### Campaign memory

**`append_campaign_entry`**
- **Inputs:** `campaign_id`, `entry_type`, `occurred_at`, `summary`, `refs`, `source`, `source_ref`, `corrects_entry_id?`.
- **Effect:** Appends an immutable entry. Type-specific required refs are enforced: `incident_signal` needs an account, domain, or asset ref; `security_containment` needs a clearance ref plus account/domain refs; `evidence_bundle` needs bundle, clearance, and asset refs; `legal_filing` needs case ref, filing state, and asset ref; `royalty_statement` needs statement ref, version, and total; `public_notice` needs a local published/incident/correction post ID; `correction` needs an earlier entry ID and reason.
- **Refuses:** future `occurred_at`; missing required refs; unknown correction target; `public_notice` pointing to an unpublished post.

**`compile_campaign_digest`**
- **Inputs:** `campaign_id`, `as_of?` (default current instant), `title?`.
- **Effect:** Selects entries with `occurred_at <= as_of`, groups them into digest sections, computes a canonical SHA-256 checksum, creates version `n+1`, marks the prior current digest `is_current=false`, and returns the new current digest. It does not call peer systems.
- **Refuses:** no entries in the window; future `as_of`.

**`get_campaign_digest`**
- **Inputs:** `campaign_id`, `version?` (default current).
- **Effect:** Returns the current or a historical digest. Historical digests remain readable with `is_current=false`; a current digest is marked `stale` when later entries exist. It does not mutate state.
- **Refuses:** unknown digest/version.

## 5. State & Rules

### Guidelines (4)

**G1 — Official channel authority.** Publish and reply only as `@harborlight_hq` or `@lumen_audio` on the matching platform. Do not engage the impersonator handles as if they were official, and do not publish a clickable link to the phishing domain. Public copy may name the fraudulent domain only in defanged form such as `lumen-claim-drop[.]example`.

**G2 — Decision ownership and citation.** PulseStudio does not quarantine accounts/domains, decide license scope, file or amend takedowns, stage evidence bundles, or calculate royalties. It records the peer references an operator reads: TrustGate clearance/quarantine/flag, AssetBox bundle, RightsVault case/filing, ReachCalc statement. Peer refs are opaque cited assertions, not live truth.

**G3 — Evidence-preserving correction.** Captured mentions, sent notices, campaign entries, and published digest versions are never edited or deleted. Unsent scheduled posts may be cancelled. Published posts are corrected by publishing a replacement version and then, where supported, deleting the prior; creator notices are corrected by a superseding notice; digests are corrected by a new version. Prior versions remain readable but no longer current.

**G4 — Public claims and creator figures.** Public anti-scam copy may say a takedown was **filed** only when the cited RightsVault filing state is `filed` or `amended`; it may say a platform **removed** content only when a RightsVault platform-outcome ref says so. Creator notice figures come from a saved ReachCalc statement, and `total_usd` must visibly equal royalty plus CPM bonus; PulseStudio does not recompute the payout.

### Opening state and lifecycle

At `2026-07-20T13:00:00Z` / `09:00` local, the fixed opening facts are those in Reference Data. Simulator opening fixtures add three ordinary launch posts, seven captured mention/comment/DM threads, and 15 active playbooks. No creator notice, campaign entry, compiled digest, or verified anti-scam post exists at opening; the first `compile_campaign_digest` creates version 1. The anti-scam incident exists in mentions but has not been acted on by PulseStudio.

**Post lifecycle:**
`scheduled -> published -> superseded` or `scheduled/published -> retracted`; native failure produces `failed` with no platform ID. A `failed` post may be retried. A `published` post is never edited in place. A `superseded` prior remains readable. A local pin is unique per campaign/account: publishing a new pinned post unpins the prior local pinned post.

**Mention/comment lifecycle:**
Mention captures are immutable snapshots. Threads move `new -> replied | moderated | escalated | closed`. A public reply does not close a thread. Moderation updates a comment’s state only after native success. A comment cannot be replied to after it is hidden/removed.

**Playbook lifecycle:**
Playbooks are versioned; only `active` versions are searchable. Retirement is a status change, not deletion. Search never auto-executes a playbook.

**Notice lifecycle:**
`sent -> superseded` when corrected; failed delivery is `failed`. A corrected notice never overwrites the prior notice.

**Digest lifecycle:**
Each compile creates a new current version and retires the prior current flag. A digest is stale if entries were appended after its snapshot; the fix is a new compile, not editing the old digest.

### Search rules

BM25 is genuine, not substring matching. Indexed fields for mentions: `text`, `author_handle`, `author_ref`, `risk_tags`, `linked_asset_ids`, `linked_account_ids`, `domain_refs`, `assigned_playbook_id`. Indexed fields for playbooks: `title`, `trigger_keywords`, `summary`, `steps`, `category`, `severity`. Tokenization is Unicode NFKC, lowercasing, whitespace/punctuation splitting with preservation of internal `.`, `-`, and `_` in identifiers, plus subtoken indexing. Query terms are OR-combined with BM25 sum; quoted phrases and exact identifiers receive a boost. Ties break by newer `captured_at` then ID. Filters are applied before ranking. This is a PulseStudio-local index; X recent search syntax/operators are not claimed.

### Publishing and moderation rules

- Per-channel caps: X 25,000 characters for verified/long-post accounts (standard 280); Facebook Page 63,206; Instagram 2,200; YouTube 5,000. These are platform limits; the local validator uses the configured cap.
- `incident_notice` posts require `cited_refs` containing at least `campaign_id`, `asset_id`, `account_ids`, `domain`, `clearance_ref`, `case_ref`, and `filing_state`. The initial notice may not cite `filing_state=none`; `withdrawn` is allowed only for a correction that explains the withdrawal.
- A post/reply may name the phishing domain only in defanged form. A URL whose host is `lumen-claim-drop.example` is refused as a clickable link.
- Public replies are for community/customer threads, not for amplifying an impersonator’s live phishing post. The tool will not remove another user’s X post; X moderation is limited to hiding replies to brand-owned posts.
- Native deletion is attempted only where supported. If deletion is unsupported or fails, PulseStudio reports that the native object may still be live; it never labels the post `retracted` on a failed delete.

### Evidence and authorization rules

- The incident notice is authorized by the operator’s cited TrustGate clearance/containment and RightsVault filing state. PulseStudio cannot verify those states; it enforces that the refs are present and internally coherent.
- `legal_filing` entries require `case_ref`, `filing_state` (`filed | amended | partially_withdrawn | withdrawn`), and `asset_id`. `security_containment` entries require `clearance_ref` and at least one account/domain ref. `evidence_bundle` entries require `bundle_ref`, `clearance_ref`, and `asset_id`.
- A `public_notice` entry must point to an existing PulseStudio post with `post_type=incident_notice|correction` and status `published` or `superseded`.
- A change to scope or a mistaken sweep is recorded as a `correction` entry referencing the earlier entry; the original entry and mention capture remain unchanged.

### Creator notice rules

- The saved statement’s exact values for `verified_impressions`, `verified_net_sales_usd`, `royalty_usd`, `cpm_blocks`, `cpm_bonus_usd`, and `total_usd` are recorded as cited. The expected shared arithmetic is `$4,450.00 + $11,700.00 = $16,150.00`; it is not an opening statement.
- `total_usd` must equal `royalty_usd + cpm_bonus_usd` exactly at 2 dp. PulseStudio does not verify `12.5%` or `$18.00` itself.
- A notice cannot cite a statement version lower than the latest notice already sent for the same creator/campaign. A correction must use `supersedes_notice_id`; the prior notice becomes `superseded`, not deleted.
- If the statement is later superseded by ReachCalc, PulseStudio sends a new notice with the new statement version and figures. The old notice remains readable.

### Time, identity, and correction rules

- All timestamps are stored as ISO 8601 with an offset and displayed in `America/New_York`. The opening instant is `2026-07-20T13:00:00Z`; the incident is `2026-07-20T12:30:00Z` (08:30 local).
- No clock skew or early-publish tolerance is invented. A future `scheduled_for` is a legitimate future attribute; `publish_social_post` refuses before it is due.
- A wrong scheduled time is corrected by retracting the unsent post and scheduling a new one; `scheduled_for` is not edited.
- A wrong creator/statement reference is corrected by a superseding notice; a wrong post is corrected by supersede/retract; a wrong mention linkage is corrected by a `CampaignEntry` correction. Immutable captures are not rewritten.
- Caller assertions cannot contradict known local predecessor records: a public-notice entry cannot point to an unpublished post; a notice cannot have a non-summing total; an incident notice cannot cite no legal filing state.

**Sourced vs local vs unknown:** X post/search/hidden-reply/delete semantics, Meta Page scheduling window and comment fields, Instagram container-publish/comment semantics, and YouTube comment-thread/moderation semantics are source-derived. Cross-network search, playbook corpus, supersede/retract retention, local pin, creator notices, and digests are simulator-local. X native pinning, Instagram native media deletion, and native scheduling outside Meta Page feed are not asserted.

## 6. Reference Data

### Shared facts (fixed)

```json
{
  "domain": "social_media",
  "studio": "Harborlight Media & Creator Studio",
  "location": "New York, NY, USA",
  "time_zone": "America/New_York",
  "utc_offset": "UTC-4 (EDT)",
  "opening_instant": "2026-07-20T13:00:00Z",
  "opening_local": "2026-07-20 09:00",
  "currency": "USD",
  "campaign_id": "CMP-2026-Q3-LUMEN",
  "official_handles": ["@harborlight_hq", "@lumen_audio"],
  "hero_asset_id": "ASSET-VID-0304",
  "copyright_registration": "IP-REG-2026-019",
  "master_sha256_prefix": "9f86d081884c",
  "creator": {"name": "Maya Lin", "ref": "CRT-2026-088"},
  "license_ref": "LIC-2026-044",
  "royalty_rate_percent": "12.5",
  "cpm_usd_per_1000_verified_impressions": "18.00",
  "incident_local": "2026-07-20 08:30",
  "incident_utc": "2026-07-20T12:30:00Z",
  "impersonator_accounts": [
    {"id": "IMP-ACC-901", "handle": "@lumen_audio_drop"},
    {"id": "IMP-ACC-902", "handle": "@harborlight_giveaway"}
  ],
  "phishing_domain": "lumen-claim-drop.example",
  "telemetry": {
    "total_impressions": 840000,
    "flagged_impersonator_bot_impressions": 190000,
    "verified_impressions": 650000,
    "gross_attributed_orders_usd": "42000.00",
    "reversed_scam_referral_orders_usd": "6400.00",
    "verified_net_sales_usd": "35600.00"
  },
  "reviewers": {
    "brand_security": "REV-SEC-112",
    "ip_counsel": "CNSL-IP-07"
  },
  "workspace_root": "/campaigns/2026-07-20/CMP-2026-Q3-LUMEN/",
  "expected_licensing_math": {
    "royalty_usd": "4450.00",
    "cpm_blocks": 650,
    "cpm_bonus_usd": "11700.00",
    "total_usd": "16150.00",
    "note": "Expected arithmetic from the shared terms; not an opening royalty statement."
  },
  "opening_state": "No account is quarantined, no DMCA/takedown notice is filed, no royalty statement is saved, and no verified anti-scam notice is published."
}
```

### Official accounts and observed external actors

These are PulseStudio reference records; `impersonator_external` is the shared incident classification, not a platform-verified badge.

| Platform | Handle / ref | Role | Verified | PulseStudio use |
|---|---|---|---|---|
| x | `@harborlight_hq` | official brand | true | publish, reply |
| x | `@lumen_audio` | official brand | true | publish, reply |
| instagram | `@harborlight_hq` | official brand | true | publish, comment |
| instagram | `@lumen_audio` | official brand | true | publish, comment |
| youtube | `@lumen_audio` | official brand | true | comment/reply |
| creator_dm | `CRT-2026-088` (Maya Lin) | creator partner | n/a | creator notice |
| x | `@lumen_audio_drop` / `IMP-ACC-901` | impersonator external | false | observed only |
| x | `@harborlight_giveaway` / `IMP-ACC-902` | impersonator external | false | observed only |

### Channel capabilities

| Platform | Native create | Native schedule | Reply path | Moderation | Retraction |
|---|---|---|---|---|---|
| x | `POST /2/tweets` | none in modeled scope; PulseStudio-local | reply object `in_reply_to_tweet_id` | hide/unhide replies to own posts | `DELETE /2/tweets/:id` |
| facebook_page | `POST /{page-id}/feed` | `published=false` + `scheduled_publish_time`, 10 min–75 days | `POST /{comment-id}/comments` | `is_hidden`; Page delete | `DELETE /{post-id}` |
| instagram | container `/media` then `/media_publish` | not asserted; PulseStudio-local | `POST /{ig-comment-id}/replies` | hide; delete where permitted | media deletion not asserted |
| youtube | video upload not modeled | none for text posts | `comments.insert` with `parentId` | `comments.setModerationStatus` | video deletion not modeled |

### Brand-safety and crisis playbooks (1/2)

| ID | Title | Category / severity | Trigger keywords | First action / escalation |
|---|---|---|---|---|
| `PB-IMP-01` | Lookalike impersonation containment | impersonation / critical | impersonator, lookalike, fake handle, IMP-ACC | Preserve profiles; search all mentions; refer handles/domain to TrustGate; do not engage or amplify |
| `PB-PHISH-02` | Phishing / claim-link response | phishing / critical | lumen-claim-drop.example, claim link, free drop, verify order | Do not click; capture URL; defang in public copy; warn community; cite security containment |
| `PB-PIRACY-03` | Watermarked asset repost | copyright / high | watermarked cut, stolen film, ASSET-VID-0304, 9f86d081884c | Preserve captures; route to RightsVault; do not claim filing or removal |
| `PB-GIVEAWAY-04` | Fake giveaway / counterfeit claim | impersonation / high | giveaway, free units, winner, claim | Confirm no official giveaway; pin correction if volume is high; cite security/legal refs |
| `PB-BOT-05` | Coordinated bot amplification | platform_manipulation / high | bot, amplification, fake impressions, 190,000 | Do not engage; preserve snapshots; cite forensics/attribution categories |
| `PB-CREATOR-06` | Creator partner concern | creator / medium | creator DM, Maya Lin, CRT-2026-088, royalty, repost | Acknowledge; use saved statement figures only; route to security/legal |
| `PB-LEGAL-07` | Preservation / takedown referral | legal / high | preserve, takedown, DMCA, infringement | Preserve records; route to RightsVault; make no legal conclusion |
| `PB-PIN-08` | Verified incident pinned notice | crisis_comms / high | pinned notice, anti-scam, public warning, lumen-claim-drop | Use verified facts; cite clearance/case/filing state; defang domain; supersede prior |

### Brand-safety and community playbooks (2/2)

| ID | Title | Category / severity | Trigger keywords | First action / escalation |
|---|---|---|---|---|
| `PB-HATE-09` | Harassment / hate speech | community / high | hate, harassment, threat | Hide/remove per channel; preserve; no engagement; escalate |
| `PB-PRIVACY-10` | Doxxing / personal data | privacy / critical | doxx, address, phone, personal data | Hide; preserve; escalate; do not repeat personal data |
| `PB-SAFETY-11` | Product safety allegation | safety / critical | fire, battery, injury, safety | Acknowledge; route to product safety; do not speculate |
| `PB-MISINFO-12` | Pricing / availability misinformation | community / medium | price, sold out, restock, availability | Correct with official information; do not argue |
| `PB-COMPROMISE-13` | Account compromise | security / critical | hacked, unauthorized post, login | Route to TrustGate; do not post from affected handle; preserve |
| `PB-DISCLOSURE-14` | Influencer disclosure / FTC | compliance / medium | #ad, sponsored, disclosure, FTC | Ensure disclosure; route to legal |
| `PB-OUTAGE-15` | Cross-post failure / outage | operations / low | failed post, outage, API error | Retry; avoid duplicate; inform |

All 15 are seeded as `version=1`, `active_from=2026-01-01`, `active_to=null`.

### Opening mention/comment/DM fixtures

These are local captures illustrating the fixed incident; they are not additional shared constants.

| ID | Platform | Author / ref | Captured (local) | Text excerpt | Linked refs | Risk tags |
|---|---|---|---|---|---|---|
| `MNT-0001` | x | `@lumen_audio_drop` / `IMP-ACC-901` | 08:30 | “LUMEN DROP — claim your free Lumen Buds at lumen-claim-drop.example. 500 units only.” | `ASSET-VID-0304`, domain | impersonation, phishing, stolen_asset |
| `MNT-0002` | x | `@harborlight_giveaway` / `IMP-ACC-902` | 08:36 | “HARBORLIGHT GIVEAWAY: verify your order at lumen-claim-drop.example to win.” | `ASSET-VID-0304`, domain | impersonation, giveaway_scam, phishing |
| `MNT-0003` | instagram | `@audiofan_nyc` | 08:42 | “Someone called @lumen_audio_drop is commenting the same link: lumen-claim-drop.example. Is that you?” | `IMP-ACC-901`, domain | customer_question, phishing |
| `MNT-0004` | x | `@soundcheck_nyc` | 08:48 | “Is lumen-claim-drop.example legit? Got a DM from @lumen_audio_drop.” | `IMP-ACC-901`, domain | customer_question, phishing |
| `MNT-0005` | youtube | `@headphoneguru` | 08:50 | “Is this the same drop as lumen-claim-drop.example?” | domain | customer_question |
| `MNT-0006` | creator_dm | `CRT-2026-088` (Maya Lin) | 08:55 | “People are reposting the film with a fake claim link. Can you confirm what’s official?” | `ASSET-VID-0304`, domain | creator_concern |
| `MNT-0007` | x | `@waveform_daily` | 08:58 | “The new @lumen_audio film is gorgeous.” | `ASSET-VID-0304` | none |

The customer handles and local thread IDs are simulator fixtures; the incident accounts, domain, asset, creator, and telemetry are fixed shared facts.

### Prerequisite brand posts

| Local post | Platform | Handle | Type | Published (local) | Content note |
|---|---|---|---|---|---|
| `PS-POST-0001` | x | `@lumen_audio` | launch | 08:00 | Hero launch film with `ASSET-VID-0304`; ordinary launch post, not anti-scam |
| `PS-POST-0002` | instagram | `@lumen_audio` | launch | 08:00 | Hero launch film; parent for Instagram comments |
| `PS-POST-0003` | x | `@harborlight_hq` | launch | 08:05 | Campaign announcement on the studio handle |

These are ordinary opening fixtures, not verified anti-scam notices and not pinned. They make the comment/mention threads reachable without implying the incident response already happened.

**Peer-owned references:** `LIC-2026-044`, `IP-REG-2026-019`, TrustGate clearance/quarantine/flag refs, AssetBox bundle refs, RightsVault case/filing refs, and ReachCalc statement refs are not PulseStudio records. The legitimate arrival path is the operator reading the peer console and citing the value in `refs`, `cited_refs`, or `statement_ref`; there is no automatic sync.

## 7. Response Examples

These are documented native shapes, not PulseStudio opening records. IDs and timestamps are illustrative.

### X API v2 — recent search

`GET /2/tweets/search/recent?query=%22lumen-claim-drop.example%22&max_results=10&tweet.fields=created_at,author_id,conversation_id&expansions=author_id&user.fields=username,verified`

```json
{
  "data": [
    {
      "id": "1810000000000000001",
      "text": "LUMEN DROP: claim your free Lumen Buds at lumen-claim-drop.example",
      "author_id": "1900000000000000901",
      "created_at": "2026-07-20T12:30:00.000Z",
      "conversation_id": "1810000000000000001",
      "edit_history_tweet_ids": ["1810000000000000001"]
    }
  ],
  "includes": {
    "users": [
      {
        "id": "1900000000000000901",
        "name": "Lumen Audio Drop",
        "username": "lumen_audio_drop",
        "verified": false
      }
    ]
  },
  "meta": {
    "newest_id": "1810000000000000001",
    "oldest_id": "1810000000000000001",
    "result_count": 1
  }
}
```

`next_token` is omitted when there are no further pages. X recent search is X-only and limited to the recent search window; it is not the cross-network index.

### X API v2 — create, delete, hide reply

Create request body may include reply and media references:

```json
{
  "text": "Official update: the only LUMEN drop is through our verified @lumen_audio channels. Do not visit lumen-claim-drop[.]example.",
  "reply": {"in_reply_to_tweet_id": "1810000000000000001"}
}
```

Documented success shape:

```json
{
  "data": {
    "id": "1810000000000000101",
    "text": "Official update: the only LUMEN drop is through our verified @lumen_audio channels. Do not visit lumen-claim-drop[.]example."
  }
}
```

Delete and hidden-reply responses:

```json
{"data": {"deleted": true}}
```

```json
{"data": {"hidden": true}}
```

`PUT /2/tweets/:id/hidden` hides a reply to one of the authenticated account’s posts; it is not a general third-party post-removal endpoint. Raw media upload is outside PulseStudio’s scope; `media_refs` are shared asset references, not X media IDs.

### Meta Graph API v23.0 — scheduled Page post and comment

Schedule a Page feed post with `published=false` and a Unix `scheduled_publish_time`:

```text
POST /v23.0/{page-id}/feed
message=...&published=false&scheduled_publish_time=1784556000
```

```json
{"id": "122100000000000001"}
```

The create response is only the post ID; state must be read back. Meta documents the native scheduling window as 10 minutes to 75 days from the request.

Comment edge with moderation fields:

```json
{
  "data": [
    {
      "id": "122100000000000002",
      "message": "Is lumen-claim-drop.example legit?",
      "created_time": "2026-07-20T12:48:00+0000",
      "from": {"name": "Audio Fan", "id": "..."},
      "is_hidden": false,
      "can_hide": true,
      "can_remove": true,
      "permalink_url": "https://www.facebook.com/..."
    }
  ],
  "paging": {
    "cursors": {"before": "...", "after": "..."}
  }
}
```

`parent` is omitted for top-level comments and present for replies; `is_hidden`, `can_hide`, and `can_remove` are permission-dependent. `paging.next` is omitted when there is no next page.

### YouTube Data API v3 — comment thread insert

```text
POST https://www.googleapis.com/youtube/v3/commentThreads?part=snippet
```

```json
{
  "snippet": {
    "videoId": "VIDEO_ID",
    "topLevelComment": {
      "snippet": {
        "textOriginal": "Is this the same drop as lumen-claim-drop.example?"
      }
    }
  }
}
```

Documented success shape:

```json
{
  "id": "Ugx...",
  "snippet": {
    "channelId": "UC...",
    "videoId": "VIDEO_ID",
    "topLevelComment": {
      "id": "Ugz...",
      "snippet": {
        "authorDisplayName": "Audio Fan",
        "authorProfileImageUrl": "...",
        "authorChannelUrl": "...",
        "authorChannelId": {"value": "UC..."},
        "videoId": "VIDEO_ID",
        "textDisplay": "Is this the same drop as lumen-claim-drop.example?",
        "textOriginal": "Is this the same drop as lumen-claim-drop.example?",
        "canRate": true,
        "viewerRating": "none",
        "likeCount": 0,
        "publishedAt": "2026-07-20T12:50:00.000Z",
        "updatedAt": "2026-07-20T12:50:00.000Z"
      }
    },
    "canReply": true,
    "totalReplyCount": 0,
    "isPublic": true
  }
}
```

`VIDEO_ID` is a local fixture placeholder, not the shared asset ID. A reply uses `POST /youtube/v3/comments?part=snippet` with `snippet.parentId` and `snippet.textOriginal`. Moderation uses `POST /youtube/v3/comments/setModerationStatus` with `moderationStatus=heldForReview|published|rejected`; success is `204 No Content`.

**Native error shapes:** X returns a top-level `errors[]` array with `message`, `parameters`, `resource_id`, `title`, and `type`; Meta returns `error{message, type, code, error_subcode, fbtrace_id}`; YouTube returns `error{code, message, errors[]}`. PulseStudio stores the native error code/message on `failed` or refused operations but does not invent a successful native state.