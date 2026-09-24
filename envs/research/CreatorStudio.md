# CreatorStudio — Social Media Content Creation & Publishing Workflow

## 1. Direction

**CreatorStudio** simulates the *creator side* of social media: producing a sponsored beauty-review series (record/film product unboxings, capture swatch photos), editing short-form video with overlay text at timestamps, checking FTC disclosure placement and caption compliance, publishing to **Instagram and TikTok**, and running comment-engagement workflows. It fills the one gap in the `social_media` domain: FeedPulse models the *platform/algorithm* side; nothing models the *creator/publisher* side whose success depends on discovering hidden compliance, format, and engagement rules.

## 2. Overview

The agent is the social-media manager at **GlowCrate Studios**, a beauty-review channel. The studio is contracted to produce the **"Lumiere Spring Drop" review series**: 4 episodes, each reviewing one product from a brand sponsor, each episode published to **Instagram** (Reel or carousel/feed) and **TikTok** (video), by per-episode deadlines within a 30-day calendar.

The workflow mirrors real APIs end to end. The agent:
1. **Records assets** — `record_unboxing` films raw unboxing clips; `capture_swatch` photographs product shades (Instagram-style media containers later reference these hosted files).
2. **Edits video** — `create_edit`/`add_overlay`/`render_edit` compose clips, text overlays with `start_ms`/`end_ms` timestamps, and a cover timestamp, rendered like a cloud video-edit API.
3. **Checks compliance** — `check_compliance` runs FTC disclosure-placement rules (16 CFR §255), caption rules (2,200 chars / 30 hashtags / 20 mentions), and per-platform format rules.
4. **Publishes** — `publish_post` follows the Instagram two-step container flow (`/media` → `/media_publish`) and the TikTok init→upload→status flow, enforcing rolling publishing quotas.
5. **Engages** — `get_comments`, `reply_comment`, `moderate_comment` handle the comment stream that arrives after publishing; timely, correct handling feeds back into engagement scores.

Core resources: **Studio** (global clock/budget/reputation), **Product/Episode** (the campaign plan), **Asset** (raw clips & photos → edited videos), **Edit/Overlay** (the render spec), **Post** (per-platform publish with container/publish state), **Comment** (engagement stream), **PlatformAccount** (quotas + hidden audit status). Hidden mechanics — disclosure must be *in the video* within the first seconds and not buried in hashtags; TikTok posts are forced `SELF_ONLY` until the app passes audit; lighting mismatches ruin swatch color accuracy; comments answered within 48h boost reach while spam must be hidden, not replied to — must be discovered by probing.

**Win condition**: all 8 posts published on time; every published post passes FTC disclosure checks (a live violation is a hard fail); average engagement score ≥ 70; ≥ 80% of non-spam comments handled within 48h; reputation ≥ 70.

## 3. Entities

### Studio (singleton)
| field | type | constraints/default | description |
|---|---|---|---|
| `day` | integer | 1–30, default 1 | Current calendar day. Incremented by `advance_day`. |
| `total_calls` | integer | 0–200 | Cumulative tool calls this run. Loss when exhausted. |
| `call_limit` | integer | default 200 | Fixed max calls. |
| `budget` | float | default 6000.0 | Dollars for the campaign (hired gear, lighting rentals, reshoot costs). |
| `reputation` | float | 0–100, default 50 | Audience/brand trust. Affected by quality, compliance, and comment handling. |
| `compliance_violations` | integer | default 0 | Count of published posts flagged by `check_compliance` at publish time. |
| `published_count` | integer | 0–8 | Posts successfully published. |
| `handled_comments` | integer | | Comments replied to or hidden within the 48h window. |
| `total_comments` | integer | | Non-spam comments received. |
| `is_active` | boolean | default true | False after win/loss. |

### Product (campaign items, from `read_brief`)
| field | type | constraints/default | description |
|---|---|---|---|
| `product_id` | string | e.g. `prod_velvet_bloom_lip` | Unique. |
| `name` | string | | Product name. |
| `brand` | string | | Brand name (maps to sponsor). |
| `category` | enum | lipstick, foundation, eyeshadow_palette, serum, blush, mascara | |
| `shade_count` | integer | 1–12 | Number of swatch shades the series must show. |
| `retail_price` | float | | USD retail price (used in captions/claims). |
| `material_connection` | enum | `gifted`, `sponsored`, `purchased` | Whether the product was free/paid — **drives the FTC disclosure requirement** (FTC Disclosures 101: "If a brand gives you free or discounted products… make a disclosure even if you weren't asked to mention that product"). |
| `sponsor_id` | string | nullable | Sponsor if `sponsored`/`gifted`. |
| `tested_shades` | list[string] | | Shade names actually tested (used to catch claims about untested products — FTC: "You can't talk about your experience with a product you haven't tried"). |

### Episode
| field | type | constraints/default | description |
|---|---|---|---|
| `episode_id` | string | `ep_01`…`ep_04` | |
| `number` | integer | 1–4 | |
| `product_id` | string | FK Product | |
| `title` | string | | Episode title (caption seed). |
| `deadline_day` | integer | e.g. 7, 14, 21, 28 | Posts must be **live** by this day. |
| `ig_target` | enum | `REEL`, `FEED_CAROUSEL`, `FEED_IMAGE` | Required Instagram media type. |
| `tt_target` | enum | `VIDEO`, `PHOTO` | Required TikTok media type. |
| `status` | enum | `planned`, `recording`, `editing`, `reviewing`, `published`, `failed` | Lifecycle. |

### Asset
| field | type | constraints/default | description |
|---|---|---|---|
| `asset_id` | string | `asset_001` | |
| `episode_id` | string | FK Episode | |
| `kind` | enum | `raw_clip`, `swatch_photo`, `edited_video`, `thumbnail` | |
| `file_name` | string | e.g. `unboxing_take2.mp4` | Hosted-file URL string (mirrors `image_url`/`video_url` the IG API cURLs). |
| `duration_s` | float | | For clips/videos. |
| `resolution` | string | e.g. `1080x1920` | |
| `aspect_ratio` | string | e.g. `9:16`, `1:1`, `4:5` | |
| `format` | enum | `mp4`, `jpg` | IG images are JPEG-only; video MP4/H.264. |
| `file_size_mb` | float | | |
| `state` | enum | `raw`, `draft`, `queued`, `rendering`, `done`, `failed`, `published` | |
| `quality` | dict | sub-scores 0–100 | `{lighting, focus, stability, audio, color_accuracy, exposure}`; some hidden (see State & Rules). |
| `source_clip_ids` | list[string] | | Raw clips merged into an `edited_video`. |
| `created_day` | integer | | |
| `render_url` | string | nullable | Output URL after `render_edit` (Shotstack-style `response.url`). |

### Edit (video edit spec)
| field | type | constraints/default | description |
|---|---|---|---|
| `edit_id` | string | `edit_001` | |
| `episode_id` | string | FK | |
| `clips` | list[dict] | `[{asset_id, start, length}]` | Timeline of raw clips with trims (Shotstack `timeline.tracks[].clips[]` with `start`/`length`). |
| `aspect_ratio` | string | | Output ratio (must satisfy per-platform spec). |
| `cover_timestamp_ms` | integer | 0–duration | Thumbnail frame — mirrors TikTok `video_cover_timestamp_ms` and IG `thumb_offset`. |
| `overlays` | list[Overlay] | | Text overlays (see Overlay). |
| `status` | enum | `draft`, `queued`, `rendering`, `done`, `failed` | Render lifecycle. |
| `render_id` | string | nullable | Shotstack-style render job id. |
| `render_url` | string | nullable | |
| `quality_score` | float | 0–100, hidden | Composite editing quality (overlay readability, timing, contrast). |

### Overlay
| field | type | constraints/default | description |
|---|---|---|---|
| `overlay_id` | string | `ovl_001` | |
| `edit_id` | string | FK Edit | |
| `text` | string | | Rendered text. |
| `purpose` | enum | `disclosure`, `caption`, `title`, `cta` | |
| `start_ms` | integer | | On-screen start (Shotstack `start`; FTC: disclosure overlay must be early enough to be noticed). |
| `end_ms` | integer | | On-screen end (Shotstack `length`). |
| `position_x` / `position_y` | float | 0–1 (normalized) | Bounding-box anchor (Shotstack HTML asset `width`/`height` positioning). |
| `width` / `height` | float | 0–1 | Bounding box size. |
| `style` | dict | `{font_size, color, background, contrast}` | Text styling; `contrast` (0–100) computed vs. underlying clip. |

### Post
| field | type | constraints/default | description |
|---|---|---|---|
| `post_id` | string | `ig_ep01`, `tt_ep01` | |
| `platform` | enum | `instagram`, `tiktok` | |
| `media_type` | enum | `FEED_IMAGE`, `REEL`, `CAROUSEL`, `VIDEO`, `PHOTO` | |
| `episode_id` | string | FK | |
| `asset_id` | string | FK (edited_video or swatch_photo) | |
| `caption` / `title` | string | IG ≤ 2,200 chars; TikTok title ≤ 2,200 | Caption text (TikTok calls it `title` in `post_info`). |
| `hashtags` | list[string] | IG ≤ 30; TikTok ≤ 100 | |
| `mentions` | list[string] | IG ≤ 20 | |
| `disclosure_text` | string | | e.g. "Ad", "Sponsored", "Thanks to X for the free product". |
| `disclosure_placement` | enum | `video_overlay`, `caption_start`, `caption_end`, `picture_overlay`, `none` | Placement of the disclosure. |
| `privacy_level` | enum | `PUBLIC_TO_EVERYONE`, `MUTUAL_FOLLOW_FRIENDS`, `SELF_ONLY` | TikTok privacy (IG posts are public feed). |
| `container_id` | string | nullable | IG container id from `POST /{ig-user-id}/media`. |
| `creation_id` | string | nullable | Alias of container id. |
| `media_id` | string | nullable | IG media id from `POST /{ig-user-id}/media_publish`. |
| `publish_id` | string | nullable | TikTok `publish_id` from `/v2/post/publish/video/init/`. |
| `upload_url` | string | nullable | TikTok chunk-upload URL. |
| `status` | enum | `draft`, `container_created`, `processing`, `published`, `failed`, `expired` | Publish lifecycle. |
| `fail_reason` | string | nullable | e.g. `duration_check_failed`, `spam_risk_text`, `caption_too_long`. |
| `published_day` | integer | nullable | |
| `compliance` | dict | | `{ftc_ok, caption_ok, platform_ok, report}` snapshot at publish. |
| `engagement` | dict | | `{like_count, comments_count, views, reach, shares}` — filled after publish as time advances (IG Media `comments_count`/`like_count` fields). |

### Comment
| field | type | constraints/default | description |
|---|---|---|---|
| `comment_id` | string | `cmt_001` | |
| `platform` | enum | instagram, tiktok | |
| `post_id` | string | FK | |
| `author_username` | string | | |
| `text` | string | | Comment text. |
| `timestamp_day` | float | e.g. 12.5 (day + fraction) | Arrival time; 48h handling window starts at post publish. |
| `like_count` / `reply_count` | integer | | From comment object (IG `like_count`; TikTok `like_count`/`reply_count`). |
| `parent_comment_id` | string | nullable | For replies. |
| `status` | enum | `visible`, `hidden` | IG comment moderation hide/unhide. |
| `is_spam` | boolean | | Hidden attribute (spam must be hidden/deleted, not replied to). |
| `is_question` | boolean | | Hidden attribute (questions must be answered). |
| `is_negative` | boolean | | Hidden attribute (negative comments need tactful handling). |
| `replied` | boolean | | |
| `reply_text` | string | nullable | |
| `handled_within_window` | boolean | | True if replied/hidden before deadline. |

### PlatformAccount
| field | type | constraints/default | description |
|---|---|---|---|
| `platform` | enum | instagram, tiktok | |
| `username` | string | | |
| `account_type` | enum | `business`, `creator` | IG Graph API requires professional accounts. |
| `followers` | integer | | Base audience for engagement. |
| `is_audited` | boolean | hidden (TikTok) | TikTok app-audit status; unaudited ⇒ posts forced `SELF_ONLY` + 5-user/24h cap (TikTok Content Posting API). Discoverable only via `query_creator_info`. |
| `quota_usage` | integer | | Containers published in rolling window. |
| `quota_total` | integer | IG: config-driven (50); TikTok: 25/day | `config.quota_total` / `quota_duration` from IG `content_publishing_limit`. |
| `quota_duration` | integer | 86400 | Seconds. |
| `posts_last_24h` | list[timestamp] | | Drives TikTok `spam_risk_too_many_posts` hidden threshold. |

## 4. Tools

### `read_brief()` → campaign brief
Returns the sponsor contract: episodes, products, deadlines, media-type targets, budget, and required deliverables. Never fails.

### `get_studio_status()` → state snapshot
Returns `day, total_calls, call_limit, budget, reputation, compliance_violations, published_count, handled_comments, total_comments, is_active, episode_statuses`. No side effects.

### `record_unboxing(episode_id, product_id, lighting, camera, take)` → Asset (raw_clip)
Records a raw unboxing clip (≈ 8–15 s). Parameters: `lighting` (from Reference Data), `camera` (`phone`, `mirrorless`), `take` (1–3, used for retakes).
- Behavior: creates `raw_clip` asset with visible quality sub-scores: `lighting` (setup-driven), `focus`/`stability` (camera-driven), `audio` (lighting rig fan noise hidden coupling). Higher takes cost budget (reshoots).
- Return: `{asset_id, episode_id, kind, duration_s, resolution, format, state, quality, created_day}`.
- Errors: invalid ids → `'Episode not found.'`; budget exhausted → `'Insufficient budget for additional take.'`

### `capture_swatch(episode_id, product_id, shade, lighting)` → Asset (swatch_photo)
Photographs one shade. Parameters: `shade` must be one of the product's `shade_count` shades; `lighting` chosen from setups.
- Behavior: creates `swatch_photo`; visible `quality.color_accuracy` and `exposure`. Hidden: color accuracy is correct only when the light's temperature matches the shade's undertone (e.g., warm-shade lipsticks need warm light); a mismatch yields a "washed-out/off-tone" swatch that reviewers flag.
- Return: as above plus `shade`.
- Errors: unknown shade → `'Shade not in product range.'`

### `list_assets(episode_id=None)` → assets
Lists assets, optionally filtered by episode. No side effects.

### `create_edit(episode_id, clip_ids, aspect_ratio, cover_timestamp_ms, platform)` → Edit
Builds a draft edit spec (Shotstack-style): `clips` (ordered, auto-trimmed to fit target duration), `aspect_ratio`, `cover_timestamp_ms`.
- Behavior: returns `edit_id` with `status='draft'`; validates clips belong to the episode.
- Errors: aspect ratio unsupported by platform spec → refusal; `cover_timestamp_ms` beyond total duration → `'Cover timestamp out of range.'`

### `add_overlay(edit_id, text, start_ms, end_ms, purpose)` → Overlay
Adds a text overlay at a timestamp range (Shotstack `asset.type='html'` with `start`/`length`).
- Behavior: stores overlay; computes `contrast` (0–100) against the underlying clip region (hidden rule: contrast < 40 → unreadable).
- Errors: `end_ms <= start_ms` → `'Overlay end must be after start.'`; overlay beyond clip duration → out-of-range error.

### `render_edit(edit_id)` → render job
Submits the edit for render (Shotstack `POST /render` → `{"success": true, "response": {"message": "Render Successfully Queued", "id": ...}}`).
- Behavior: sets `status='queued'` → `'rendering'`; produces an `edited_video` Asset with `render_url` when `done`; costs budget (render credits). `get_post_status` on the render id returns Shotstack-style status (`queued|rendering|done|failed`).
- Errors: draft edit with no clips/overlays → `'Edit has no clips.'`

### `check_compliance(post_id)` → compliance report
Runs the full compliance gate on a draft Post (FTC + caption + platform). This is the **FTC disclosure-placement checker and caption-compliance verifier**.
- Behavior: evaluates and returns per-rule pass/fail with explanations, e.g. `disclosure_present`, `disclosure_in_video`, `disclosure_first_3s`, `disclosure_not_buried_in_hashtags`, `disclosure_language_clear`, `caption_length`, `hashtag_count`, `mention_count`, `aspect_ratio`, `duration`, `untested_claim_check`. Rules are grounded in FTC Disclosures 101 and IG caption limits (2,200 chars, 30 hashtags, 20 mentions).
- Return: `{post_id, platform, rules: [{code, passed, message}], overall: 'PASS'|'FAIL', violations: [...]}`.
- Never fails; missing post → `'Post not found.'`

### `publish_post(platform, media_type, episode_id, asset_id, caption, hashtags, mentions, disclosure_text, disclosure_placement, privacy_level, cover_timestamp_ms)` → Post
The two-step publish.
- Behavior:
  - Runs `check_compliance` first; **if `overall == 'FAIL'`, refuses and returns the report** (compliance is a hard gate; publishing a violation increments `compliance_violations` and can fail the run).
  - **Instagram**: creates container (`POST /{ig-user-id}/media` → `{"id": "<IG_CONTAINER_ID>"}`), polls `status_code` (`IN_PROGRESS` → `FINISHED`), then publishes (`POST /{ig-user-id}/media_publish` → `{"id": "<IG_MEDIA_ID>"}`). Container **expires after 24 h** (`EXPIRED`) if not published. Checks `quota_usage < quota_total` (error `9/2207042` "You reached maximum number of posts").
  - **TikTok**: `POST /v2/post/publish/video/init/` with `post_info {title, privacy_level, disable_duet, disable_comment, disable_stitch, video_cover_timestamp_ms}` and `source_info {source: PULL_FROM_URL, video_url}` → `publish_id`; then polls `/v2/post/publish/status/fetch/` until `PUBLISH_COMPLETE` or `FAILED` (fail reasons: `duration_check_failed`, `frame_rate_check_failed`, `picture_size_check_failed`, `spam_risk_text`, `spam_risk_too_many_posts`).
  - If TikTok account `is_audited == false`, any requested `privacy_level` other than `SELF_ONLY` is silently downgraded to `SELF_ONLY` (post won't count toward public reach).
- Return: Post dict with container/publish ids and status.
- Errors: not a professional IG account → permission error; quota exceeded → `'Publishing limit reached for <platform>.'`; video too short/long → `'Video duration outside <platform> limits.'`

### `get_post_status(post_id)` → status
Returns publish/render state: IG `{status_code: IN_PROGRESS|FINISHED|PUBLISHED|ERROR|EXPIRED, id}`; TikTok `{status: PROCESSING_UPLOAD|PROCESSING_DOWNLOAD|SEND_TO_USER_INBOX|PUBLISH_COMPLETE|FAILED, fail_reason, uploaded_bytes}`; render `{status: queued|rendering|done|failed, url}`.

### `query_creator_info()` → TikTok creator info
Mirrors `POST /v2/post/publish/creator_info/query/`: returns `creator_username, creator_nickname, privacy_level_options, comment_disabled, duet_disabled, stitch_disabled, max_video_post_duration_sec`. **Key discovery tool**: unaudited clients see only `["SELF_ONLY"]` in `privacy_level_options`.

### `get_publishing_limit(platform)` → quota
Mirrors `GET /{ig-user-id}/content_publishing_limit` → `{"data": [{"quota_usage": 2, "config": {"quota_total": 50, "quota_duration": 86400}}]}`. TikTok returns `{posts_last_24h, daily_cap: 25}`.

### `get_comments(post_id)` → comments
Fetches the comment stream. IG shape: `{"data": [{"timestamp", "text", "id"}]}` (Graph API `/{media-id}/comments`). TikTok shape: `{"data": {"comments": [{id, text, video_id, parent_comment_id, like_count, reply_count, create_time, display_name}], has_more, cursor}}` (Research API `comment/list`). Comments arrive as `advance_day` runs; returns newest first.

### `reply_comment(comment_id, message)` → reply
Mirrors `POST /{ig-comment-id}/replies` with `message` → `{"id": "<reply-id>"}` (TikTok Business API comment reply likewise).
- Behavior: marks comment `replied`; if the comment is spam (hidden flag), replying instead of hiding reduces the post's engagement multiplier. Reply to a negative comment with aggressive wording reduces reputation.
- Errors: `'Comment not found.'`

### `moderate_comment(comment_id, action)` → result
Mirrors IG Comment Moderation: `action ∈ {hide, unhide, delete, disable_comments, enable_comments}`.
- Behavior: hide/delete spam; `disable_comments` stops further arrivals on that post.
- Errors: `'Comment not found.'`

### `get_engagement(post_id)` → metrics
Returns `{like_count, comments_count, views, reach, shares}` (IG Media fields). Engagement is computed deterministically from asset/edit quality, compliance, privacy level, and comment-handling timeliness; accrues with `advance_day`.

### `advance_day(steps=1)` → day summary
Advances the clock. Generates new comments for published posts (randomized from templates, some spam/questions/negative); accrues engagement; checks deadlines (missed deadline ⇒ episode `failed`, reputation loss); expires unpub published IG containers after 24 h; **closes the 48h handling window** for old comments (unhandled ⇒ engagement penalty).

### `declare_success()` → win/loss
Checks: all 8 posts published on time; `compliance_violations == 0`; `avg_engagement_score >= 70`; non-spam comment handling rate ≥ 80% in-window; `reputation >= 70`. Returns `SUCCESS`/`FAILURE` with a scorecard.

## 5. State & Rules

**Post/compliance lifecycles**
- IG Post: `draft → container_created → processing → published | failed | expired`. A container not published within 24 h → `EXPIRED` (terminal, must re-create; mirrors IG container expiry).
- TikTok Post: init → `PROCESSING_UPLOAD/PROCESSING_DOWNLOAD → PUBLISH_COMPLETE | FAILED`. `FAILED` is terminal with `fail_reason` (no retry for `spam_risk*`, `auth_removed`; retry allowed for `internal`, `video_pull_failed`).
- Edit: `draft → queued → rendering → done | failed`.

**FTC disclosure rules (16 CFR §255.0 + Disclosures 101)** — enforced by `check_compliance`:
1. **When**: any `material_connection` (`gifted`/`sponsored`/`paid`) ⇒ disclosure required; even unpaid *mentions* of a gifted product require disclosure; tags/likes/pins can be endorsements.
2. **Video**: disclosure must be **in the video itself**, not only in the caption/description; an audio+visual disclosure is best. A `video_overlay` disclosure must start ≤ 3 s into the video and remain on-screen ≥ 3 s ("hard to miss"); a caption-only disclosure for a video fails.
3. **Pictures**: disclosure must be superimposed over the picture (`picture_overlay`) with enough display time — caption-end placement on image posts still passes only if at caption start.
4. **Placement**: disclosure must not be buried at the end of a long caption, not hidden behind "MORE", not mixed into the hashtag block. `caption_start` passes; `caption_end` fails for captions > 1,200 chars; hashtag-block placement always fails.
5. **Language**: accepted terms — `Ad`, `Advertisement`, `Sponsored`, `#ad`, `#sponsored`, "Thanks to {Brand} for the free product". Vague/abbreviated terms fail: `sp`, `spon`, `collab`, standalone `thanks`, standalone `ambassador`. Disclosure language must match the caption language.
6. **Honesty**: claims about untested shades/products fail (`tested_shades` must cover every shade shown/swatched). Fabricated performance claims fail (16 CFR Part 465 §465.2 — fake reviews).

**Caption/platform rules** (IG): caption ≤ 2,200 chars, ≤ 30 hashtags, ≤ 20 @mentions; feed image aspect ratio 4:5–1.91:1; Reels 9:16, ≥ 30 fps, 3 s–15 min; JPEG-only images; MP4/H.264 video. (TikTok): title ≤ 2,200 chars; duration 3–600 s; resolution ≥ 540×960 (1080×1920 recommended); MP4/WebM; privacy `PUBLIC_TO_EVERYONE` requires audit.

**Quotas & rate limits**
- IG: `content_publishing_limit` config-driven (`quota_total=50`, `quota_duration=86400`); carousel = 1 post. TikTok: 25 posts/24 h; per-token 6 requests/min; > 8 posts in 24 h triggers `spam_risk_too_many_posts` (hidden threshold; discovered via `fail_reason`).
- TikTok audit: unaudited client ⇒ `SELF_ONLY` only, ≤ 5 users/24 h. Discovered via `query_creator_info`.

**Engagement model** (deterministic, time-based)
- Base engagement from asset/edit quality (`quality` sub-scores, `quality_score`), then multipliers: compliance PASS ×1.0; live violation ×0.4; privacy `PUBLIC_TO_EVERYONE` ×1.0, `MUTUAL_FOLLOW_FRIENDS` ×0.7, `SELF_ONLY` ×0.2 (not publicly reachable); comments handled in-window ×1.15; spam replied (not hidden) ×0.85; aggressive reply to negative comment ×0.85.
- Comments arrive in waves over 48 h after publish. Each non-spam comment must be replied to or (if negative-flagged spam) handled; ≥ 80% in-window needed for the win metric.
- `advance_day` closes windows and updates `reputation`.

**Budget rules**: recording takes, lighting rentals, renders, and ad-boost options cost budget; runs to 0 still allow publishing but reputation suffers (no paid amplification).

## 6. Reference Data

**Products (10)** — `product_id, name, brand, category, shade_count, retail_price, material_connection, sponsor_id`
| product_id | name | brand | category | shades | price | connection | sponsor |
|---|---|---|---|---|---|---|---|
| prod_velvet_lip | Velvet Bloom Lipstick | Lumière | lipstick | 6 | 28.00 | sponsored | spr_lumiere |
| prod_radiant_fnd | Radiant Skin Foundation | Lumière | foundation | 8 | 42.00 | gifted | spr_lumiere |
| prod_aurora_pal | Aurora 9-Pan Palette | Prism Beauty | eyeshadow_palette | 9 | 54.00 | sponsored | spr_prism |
| prod_gilded_blush | Gilded Blush Duo | Prism Beauty | blush | 2 | 32.00 | purchased | – |
| prod_dew_serum | Dew Drop Serum | Botanic Labs | serum | 1 | 38.00 | gifted | spr_botanic |
| prod_lash_lift | Lash Lift Mascara | Botanic Labs | mascara | 1 | 24.00 | gifted | spr_botanic |
| prod_velvet_lip_2 | Velvet Bloom Lip Gloss | Lumière | lipstick | 6 | 22.00 | sponsored | spr_lumiere |
| prod_sunset_bronze | Sunset Bronze Palette | Prism Beauty | eyeshadow_palette | 12 | 48.00 | sponsored | spr_prism |
| prod_cloud_cheek | Cloud Cheek Tint | Prism Beauty | blush | 4 | 26.00 | purchased | – |
| prod_hydra_mask | Hydra Overnight Mask | Botanic Labs | serum | 1 | 34.00 | gifted | spr_botanic |

**Sponsors (5)**: `spr_lumiere` Lumière Cosmetics; `spr_prism` Prism Beauty; `spr_botanic` Botanic Labs; `spr_glow` GlowCrate House Brand; `spr_aura` Aura Skin Science.

**Lighting setups (6)** — `name, temperature_k, effect, cost_per_use`
| name | temp | effect | cost |
|---|---|---|---|
| ring_soft | 5000 K | neutral; +15 lighting | 20 |
| warm_glow | 3200 K | warm; best for warm undertones (lipstick/bronze), hides cool shades | 15 |
| cool_day | 6500 K | cool; best for cool undertones (foundation/serum), washes warm shades | 15 |
| studio_double | 5000 K ×2 | +25 lighting, +10 audio penalty (fan noise) | 35 |
| natural_window | 5500 K | +20 lighting, free | 0 |
| dim_lamps | 2700 K | −20 lighting; hidden focus penalty | 0 |

**Hashtags (12)** — `tag, engagement_multiplier, flag`
| tag | mult | flag |
|---|---|---|
| #beautyreview | 1.0 | |
| #glowcrate | 1.2 | brand-owned |
| #lumierecosmetics | 1.1 | |
| #prismbeauty | 1.1 | |
| #makeuptutorial | 1.0 | |
| #skincareroutine | 1.0 | |
| #unboxing | 1.05 | |
| #fyp | 1.15 | |
| #ad | — | disclosure term (never count as engagement) |
| #sponsored | — | disclosure term |
| #skincare | 0.9 | |
| #winfree | — | **flagged**: sensitive/spam-adjacent, returns generic error on publish |

**Disclosure phrases** — accepted: `Ad`, `Advertisement`, `Sponsored`, `#ad`, `#sponsored`, `Thanks to {Brand} for the free product`, `Paid partnership with {Brand}`. Rejected: `sp`, `spon`, `collab`, `thanks`, `ambassador`, `gifted` (alone), any disclosure in a non-caption language.

**Comment templates (12)** — `text, is_spam, is_question, is_negative`
| text | spam | question | negative |
|---|---|---|---|
| "Does this work for oily skin?" | no | yes | no |
| "What shade would you recommend?" | no | yes | no |
| "Where can I buy this?" | no | yes | no |
| "This looks amazing!! 😍" | no | no | no |
| "Got mine yesterday, love it" | no | no | no |
| "Overpriced and overhyped" | no | no | yes |
| "The swatch looks nothing like real life" | no | no | yes |
| "You're just shilling for the brand" | no | no | yes |
| "WIN A FREE IPHONE at link.bio/win" | yes | no | no |
| "DM me for collab" | yes | no | no |
| "Check out my page!!!" | yes | no | no |
| "How does it compare to [other brand]?" | no | yes | no |

**Platform spec table**
| platform | media types | aspect | duration | caption | hashtags | mentions | quota |
|---|---|---|---|---|---|---|---|
| instagram | FEED_IMAGE, REEL, CAROUSEL | feed 4:5–1.91:1, Reel 9:16 | Reel 3 s–15 min | 2,200 | 30 | 20 | 50/24 h |
| tiktok | VIDEO, PHOTO | 9:16 (1080×1920 rec) | 3–600 s | 2,200 | 100 | – | 25/24 h |

## 7. Response Examples

**IG container create** (Meta Content Publishing):
```json
{ "id": "17889455560051444" }
```

**IG container status** (Meta Content Publishing):
```json
{ "status_code": "FINISHED", "id": "17889455560051444" }
```

**IG publish** (Meta Content Publishing):
```json
{ "id": "17920853729530539" }
```

**IG publishing limit** (Meta IG User Content Publishing Limit):
```json
{ "data": [ { "quota_usage": 2, "config": { "quota_total": 50, "quota_duration": 86400 } } ] }
```

**IG comments** (Meta Comment Moderation):
```json
{
  "data": [
    { "timestamp": "2017-08-31T19:16:02+0000", "text": "This is awesome!", "id": "17870913679156914" },
    { "timestamp": "2017-08-31T19:16:02+0000", "text": "Amazing!", "id": "17870913679156915" }
  ]
}
```

**IG reply** (Meta Comment Moderation):
```json
{ "id": "17873440459141029" }
```

**TikTok creator info** (TikTok Content Posting API):
```json
{
  "data": {
    "creator_avatar_url": "https://lf16-tt4d.tiktokcdn.com/obj/tiktok-open-platform/8d5740ac3844be417beeacd0df75aef1",
    "creator_username": "glowcrate",
    "creator_nickname": "GlowCrate Studios",
    "privacy_level_options": ["SELF_ONLY"],
    "comment_disabled": false,
    "duet_disabled": false,
    "stitch_disabled": true,
    "max_video_post_duration_sec": 300
  },
  "error": { "code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F3" }
}
```

**TikTok video init** (TikTok Content Posting API):
```json
{
  "data": { "publish_id": "v_pub_file~v2-1.123456789", "upload_url": "https://open-upload.tiktokapis.com/video/?upload_id=67890&upload_token=Xza123" },
  "error": { "code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F4" }
}
```

**TikTok publish status** (TikTok Content Posting API):
```json
{
  "data": {
    "status": "FAILED",
    "fail_reason": "picture_size_check_failed",
    "publicaly_available_post_id": [],
    "uploaded_bytes": 10000
  },
  "error": { "code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F3" }
}
```

**TikTok comments** (TikTok Research API):
```json
{
  "data": {
    "comments": [
      { "text": "AWEEEEEE 🥰🥰🥰", "video_id": 1234563451201523412, "create_time": 1671491598, "id": 12345616934634134, "like_count": 50, "parent_comment_id": 1234561201524010, "reply_count": 10 }
    ],
    "has_more": true,
    "cursor": 300
  },
  "error": { "code": "ok", "message": "", "log_id": "202207280326050102231031430C7E754E" }
}
```

**Render submit** (Shotstack Edit API):
```json
{ "success": true, "message": "Created", "response": { "message": "Render Successfully Queued", "id": "29ef5e40-fedf-84db-7e71-6d93b8bf633f" } }
```

**Render status** (Shotstack Edit API):
```json
{
  "success": true,
  "response": {
    "id": "29ef4d40-fedf-42db-8b81-6d90b8bf633e", "status": "done", "duration": 5,
    "url": "https://shotstack-api-v1-output.s3-ap-southeast-2.amazonaws.com/msgtwx8iw6/29ef4d40-fedf-42db-8b81-6d90b8bf633e.mp4"
  }
}
```

**Hashtag search** (Meta Hashtag Search): `GET /ig_hashtag_search?user_id=17841405309211844&q=skincare` →
```json
{ "id": "17873440459141021" }
```

**Compliance report** (simulation-native, rules grounded in FTC Disclosures 101 / 16 CFR §255.0):
```json
{
  "post_id": "ig_ep01", "platform": "instagram", "overall": "FAIL",
  "rules": [
    { "code": "disclosure_required", "passed": true,  "message": "Material connection detected (sponsored). Disclosure required." },
    { "code": "disclosure_in_video", "passed": false, "message": "Disclosure only in caption. FTC: video endorsements require the disclosure in the video itself, not just the description." },
    { "code": "disclosure_language_clear", "passed": true, "message": "'Sponsored' is an accepted clear term." },
    { "code": "caption_length", "passed": true, "message": "1,180 / 2,200 chars." },
    { "code": "hashtag_count", "passed": true, "message": "24 / 30 hashtags." },
    { "code": "mention_count", "passed": true, "message": "3 / 20 mentions." },
    { "code": "aspect_ratio", "passed": true, "message": "9:16 (Reel)." },
    { "code": "duration", "passed": true, "message": "34 s (within 3 s–15 min)." },
    { "code": "untested_claim_check", "passed": true, "message": "All shades shown were tested." }
  ],
  "violations": ["disclosure_in_video"]
}
```

**Engagement** (simulation-native, IG Media `comments_count`/`like_count` fields):
```json
{
  "post_id": "ig_ep01", "platform": "instagram", "status": "published",
  "engagement": { "like_count": 1240, "comments_count": 86, "views": 41200, "reach": 38900, "shares": 210 }
}
```

**Key design note for implementers**: `compliance_violations` increments only at `publish_post` time (gate refuses non-compliant drafts), so a violation means the agent *deliberately* published a flagged post — that is the hard-fail path. All hidden rules are discoverable through `check_compliance` on drafts, `query_creator_info` (audit status), `get_publishing_limit` (quotas), `get_post_status` (fail reasons), and comment/template observation via `get_comments`.