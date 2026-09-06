# CreatorDesk — Creator-Side Social Media Management for Instagram & TikTok

## 1. Direction

An environment where the agent acts as a **creator-side social media manager** for one creator's connected Instagram (IG) and TikTok (TT) accounts: publish posts, then run the community loop — **pin comments, reply to viewer questions, and post follow-up content** that references those questions. This fills the gap left by FeedPulse (platform-side recommendation algorithm): nothing covers the *creator's* operations side of social media, and nothing reproduces the real Instagram Graph API + TikTok Content Posting/Business APIs together.

## 2. Overview

CreatorDesk reproduces, end-to-end, the real workflows a creator-engagement tool (e.g., Metricool/Later/Hootsuite-style studio) would execute against **Meta's Instagram Graph API** (host `graph.instagram.com`) and **TikTok's Content Posting API** (`open.tiktokapis.com`) plus **TikTok API for Business** (`business-api.tiktok.com`). The agent manages two connected accounts (`SocialAccount`s), publishes media through each platform's authentic multi-step flow (IG: *create container → check status_code → publish*, TT: *query creator info → init post → poll status/fetch*), then reads the resulting `Comment` streams and acts: reply, hide/delete, and **pin**. The three named behaviors trace to real platform capabilities: replying via `POST /{ig-comment-id}/replies` and TikTok's business reply endpoint; pinning via the platforms' in-app pinned-comment features (IG max 3 per post; own comments pinnable since Sept 2025; TikTok same 3-cap) with TikTok's Business API `comment/pin` (pin_type `PIN`/`UNPIN`) as the API-backed variant; follow-up posting via each platform's publishing pipeline. A hidden "viewer question" mechanic rewards replying within 24h and posting follow-ups that reference the question, while platform-enforced quotas (IG `quota_total=50/24h`, IG container 24h expiry, TT daily post cap + unaudited-client `SELF_ONLY` trap) constrain the whole loop. Success requires: reply to ≥80% of viewer questions within 24h, keep community_health ≥ 70, pin at least one comment on a top post, and publish a follow-up post on **both** platforms referencing a viewer question, all within 14 simulated days.

## 3. Entities

### SocialAccount
One per platform (`instagram`, `tiktok`). Models the connected professional/business accounts the studio operates.
| field | type | constraints / default | description |
|---|---|---|---|
| `platform` | string | `instagram` \| `tiktok`; PK | Which real API family this account maps to. |
| `account_id` | string | e.g. IG `17841405822304914`; TT `open_id`/`business_id` | Platform account id. |
| `username` | string | required | IG username or TT `creator_username`. |
| `display_name` | string | required | IG name / TT `creator_nickname`. |
| `avatar_url` | string | nullable | TT `creator_avatar_url`; IG `profile_picture_url`. |
| `followers_count` | integer | >= 0 | IG `followers_count` / TT business `followers_count`. |
| `follows_count` | integer | >= 0 | IG `follows_count` (TT has no follows count — omit). |
| `media_count` | integer | >= 0 | IG `media_count` / TT `video_count`. |
| `daily_publish_quota_total` | integer | IG: 50 (default), TT: 15 | IG from `content_publishing_limit.config.quota_total`; TT daily post cap. |
| `daily_publish_quota_used` | integer | 0..quota_total | Published posts in the rolling 24h window. |
| `containers_created_last_24h` | integer | 0..400 (IG only) | IG: accounts can create 400 containers per rolling 24h. |
| `is_unaudited` | boolean | true (TT only, start) | Unauthored clients: all TT posts forced `SELF_ONLY`. |

### Post
A published media object on a platform (IG Media or TT Video/Photo). Mirrors IG Media fields + TT Video fields.
| field | type | constraints / default | description |
|---|---|---|---|
| `post_id` | string | PK | IG `id` (media id) or TT `video_id`/`item_id`. |
| `platform` | string | `instagram` \| `tiktok` | Owning account. |
| `media_type` | string | IG: `IMAGE` \| `VIDEO` \| `REEL` \| `CAROUSEL_ALBUM`; TT: `VIDEO` \| `PHOTO` | IG `media_type`; TT inferred from init endpoint. |
| `caption` | string | IG max 2200; TT max 2200 UTF-16 runes | IG `caption` / TT `title`/`video_description`. |
| `permalink` | string | nullable | IG `permalink` / TT `share_url`. |
| `media_url` / `thumbnail_url` | string | nullable | IG `media_url` (image/video), `thumbnail_url` (video); TT `cover_image_url`, `thumbnail_url`. |
| `timestamp` | string | ISO 8601 | IG `timestamp` / TT `create_time`. |
| `like_count` | integer | >= 0 | IG `like_count` / TT `likes`. |
| `comments_count` | integer | >= 0 | IG `comments_count` / TT `comments`. |
| `view_count` | integer | >= 0, nullable | IG `view_count` (Reels) / TT `video_views`. |
| `saved_count` | integer | >= 0, nullable | IG `saved_count`; TT n/a. |
| `share_count` | integer | >= 0, nullable | IG `shares_count`; TT `shares`. |
| `reach` | integer | >= 0, nullable | TT business `reach`; IG via insights. |
| `is_comment_enabled` | boolean | default true | IG `is_comment_enabled`; TT `disable_comment` inverted. |
| `status` | string | IG: `PUBLISHED` \| `DELETED`; TT: `PUBLISH_COMPLETE` \| `FAILED` \| `SEND_TO_USER_INBOX` | Lifecycle from publish pipeline. |
| `answered_question` | string | nullable | If this post was a follow-up, the question text it references. |

### IGContainer
IG-specific intermediate object in the two-step publish flow (`POST /{ig-user-id}/media`).
| field | type | constraints / default | description |
|---|---|---|---|
| `container_id` | string | PK | IG Container id. |
| `status_code` | string | `EXPIRED` \| `ERROR` \| `FINISHED` \| `IN_PROGRESS` \| `PUBLISHED` | IG Container publishing status. |
| `created_at` | string | ISO 8601 | Used to enforce 24h expiry. |
| `published_post_id` | string | nullable | Set when `media_publish` succeeds. |

### TikTokPublishJob
TT-specific async publish record (`video/init` → `status/fetch`).
| field | type | constraints / default | description |
|---|---|---|---|
| `publish_id` | string | max 64 chars | From `/v2/post/publish/video/init/`. |
| `upload_url` | string | nullable, valid 1 hour | Present only for `source=FILE_UPLOAD`. |
| `status` | string | `PROCESSING_UPLOAD` \| `PROCESSING_DOWNLOAD` \| `SEND_TO_USER_INBOX` \| `PUBLISH_COMPLETE` \| `FAILED` | Polled via `/status/fetch/`. |
| `fail_reason` | string | nullable | On `FAILED`. |
| `privacy_level` | string | nullable | Effective privacy after publish. |
| `share_url` | string | nullable | On `PUBLISH_COMPLETE`. |
| `video_id` | string | nullable | On `PUBLISH_COMPLETE`. |

### Comment
A comment or reply on a Post. Field set = union of IG Comment + TT Business Comment.
| field | type | constraints / default | description |
|---|---|---|---|
| `comment_id` | string | PK | IG `id` / TT `comment_id`. |
| `platform` | string | `instagram` \| `tiktok` | |
| `post_id` | string | FK → Post | IG `media.id` / TT `video_id`. |
| `parent_id` | string | nullable | IG `parent_id` / TT `parent_comment_id`. Replies have it set. |
| `from_user_id` | string | nullable | IG `from.id`/`user`; TT `user_id`. |
| `username` | string | nullable | IG `username` (requires manage_comments perm since 2024-08-27); TT `username`. |
| `display_name` | string | nullable | TT `display_name`. |
| `text` | string | required | IG `text` / TT `text` (PII redacted per TikTok policy). |
| `timestamp` | string | ISO 8601 | IG `timestamp` / TT `create_time`. |
| `like_count` | integer | >= 0 | IG `like_count` / TT `likes`. |
| `reply_count` | integer | >= 0, TT only | TT `replies`. |
| `hidden` | boolean | default false | IG `hidden` field; TT `status=HIDDEN`. |
| `pinned` | boolean | default false | True when the creator pinned this comment (in-app feature / `comment/pin`). |
| `is_owner` | boolean | default false | TT `owner` — whether the comment was posted by the account itself. |
| `is_question` | boolean | hidden from agent | Latent: true if the text is a viewer question (see State & Rules). |
| `replied_at` | string | nullable | When the creator replied (drives 24h reply window). |
| `is_spam` | boolean | hidden from agent | Latent: true for spam/abusive comments. |

### CreatorState
Simulation-level state.
| field | type | constraints / default | description |
|---|---|---|---|
| `day` | integer | 1..14 | Simulated day; advanced by `advance_day`. |
| `total_calls` | integer | 0..250 | Tool-call budget. |
| `community_health` | float | 0..100, start 70 | Composite score; must stay ≥ 70. |
| `questions_received` / `questions_replied_within_24h` | integer | >= 0 | Tracks the reply-rate win condition. |
| `unreplied_questions` | dict[post_id → list[comment_id]] | hidden detail | Open viewer questions. |
| `top_post_ids` | list[string] | empty | Posts whose engagement crossed the "top" threshold (health-critical). |
| `last_summary` | dict | null | Output of the previous `advance_day`. |

## 4. Tools

All tools reproduce real endpoints; platform and HTTP verb are noted. Errors follow the real APIs (IG Graph errors `{error:{message,type,code,error_subcode,fbtrace_id}}`; TikTok `{error:{code,message,log_id}}`).

### Instagram (host `graph.instagram.com`, permissions `instagram_business_basic` + `instagram_business_content_publish` + `instagram_business_manage_comments`)
1. **ig_create_media_container** — `POST /{ig-user-id}/media`. Params: `media_type` (`IMAGE|VIDEO|REEL|CAROUSEL_ALBUM`), `image_url` (for IMAGE), `video_url` (for VIDEO/REEL), `caption`, `is_carousel_item` (bool, for carousel), `alt_text` (IMAGE only). Returns `{id}` (container id). Errors: container cap 400/24h exceeded; missing URL.
2. **ig_check_container_status** — `GET /{ig-container-id}?fields=status_code`. Param `container_id`. Returns `{status_code, id}`. `FINISHED` → publishable; `EXPIRED` if >24h; `ERROR` with subcode.
3. **ig_publish_container** — `POST /{ig-user-id}/media_publish?creation_id=...`. Param `container_id`. Returns `{id}` (media/post id) and creates a `Post`. Errors: container not `FINISHED`; publish quota (quota_total 50/24h) exceeded; container `EXPIRED`.
4. **ig_get_content_publishing_limit** — `GET /{ig-user-id}/content_publishing_limit?fields=quota_usage,config`. No params. Returns `{data:[{quota_usage, config:{quota_total:50, quota_duration:86400}}]}`.
5. **ig_get_media** — `GET /{ig-media-id}?fields=...`. Params: `media_id`, `fields` (comma list, default `id,caption,media_type,media_url,permalink,timestamp,username,comments_count,like_count,is_comment_enabled`). Returns IG Media object.
6. **ig_get_media_insights** — `GET /{ig-media-id}/insights?metric=reach,impressions,engagement,saved,video_views`. Param `media_id`. Returns `{data:[{name,period,values:[{value}]}]}` (lifetime metrics for the media owner).
7. **ig_get_comments** — `GET /{ig-media-id}/comments`. Param `media_id`. Returns `{data:[{timestamp,text,id}]}` (IG Comment summaries).
8. **ig_get_comment** — `GET /{ig-comment-id}?fields=...`. Param `comment_id`, optional `fields`. Returns full IG Comment node incl. `from`, `hidden`, `like_count`, `parent_id`, `replies`, `text`, `timestamp`, `username`.
9. **ig_post_comment** — `POST /{ig-media-id}/comments?message=...`. Params: `media_id`, `message`. Returns `{id}` (comment id; needed before pinning your own comment).
10. **ig_reply_to_comment** — `POST /{ig-comment-id}/replies?message=...`. Params: `comment_id`, `message`. Returns `{id}` (reply id). Marks the parent's `replied_at` if the parent was a viewer question.
11. **ig_hide_comment** — `POST /{ig-comment-id}?hide=true|false`. Params: `comment_id`, `hide` (bool, default true). Returns `{success:true}`; sets `hidden`.
12. **ig_delete_comment** — `DELETE /{ig-comment-id}`. Param `comment_id`. Returns `{success:true}`. (Real API: delete requires the commenting user's token; in the sim the creator may delete their own comments.)
13. **ig_set_comment_enabled** — `POST /{ig-media-id}?comment_enabled=true|false`. Params: `media_id`, `comment_enabled`. Returns `{success:true}`. (Real: `POST /<IG_MEDIA_ID>?comment_enabled=<BOOL>`.)
14. **ig_pin_comment / ig_unpin_comment** — app-feature reproduction (not in Graph API — confirmed absent by third-party integrations, e.g., Plann: "not currently available via the Instagram or TikTok API"). Enforces in-app rules: max **3 pinned comments per post**; since Sept 2025 the creator may pin **their own** comments too; pinning someone else's comment notifies that user. Returns the updated pinned list.

### TikTok — Content Posting API (host `open.tiktokapis.com`, scope `video.publish`, rate 6 req/min publish, 30 req/min status)
15. **tt_query_creator_info** — `POST /v2/post/publish/creator_info/query/`. No body params. Returns `{data:{creator_avatar_url, creator_username, creator_nickname, privacy_level_options, comment_disabled, duet_disabled, stitch_disabled, max_video_post_duration_sec}, error:{code:"ok",...}}`. Must be called before every post (audit UX requirement).
16. **tt_init_video_post** — `POST /v2/post/publish/video/init/`. Params: `title` (max 2200), `privacy_level` (must ∈ `privacy_level_options`), `disable_duet`, `disable_stitch`, `disable_comment` (bools), `video_cover_timestamp_ms` (int), `brand_content_toggle`, `brand_organic_toggle`, `is_aigc` (bools), `source` (`PULL_FROM_URL`|`FILE_UPLOAD`), `video_url` (if pull), `video_size`/`chunk_size`/`total_chunk_count` (if upload). Returns `{data:{publish_id, upload_url}, error:{code,message,log_id}}`. Errors (verbatim codes): `invalid_param`, `spam_risk_too_many_posts` (daily cap), `spam_risk_user_banned_from_posting`, `reached_active_user_cap`, `unaudited_client_can_only_post_to_private_accounts`, `url_ownership_unverified`, `privacy_level_option_mismatch`, `access_token_invalid`, `scope_not_authorized`, `rate_limit_exceeded`.
17. **tt_get_post_status** — `POST /v2/post/publish/status/fetch/`. Param `publish_id`. Returns `{data:{status, privacy_level, share_url, video_id}, error}`; status ∈ `PROCESSING_UPLOAD`, `PROCESSING_DOWNLOAD`, `SEND_TO_USER_INBOX`, `PUBLISH_COMPLETE`, `FAILED` (+`fail_reason`). On `PUBLISH_COMPLETE` creates a `Post`.
18. **tt_list_videos** — `POST /v2/video/list/`. Param `fields` (comma list: id,create_time,cover_image_url,share_url,video_description,duration,height,width,title,embed_html,embed_link,like_count,comment_count,share_count,view_count). Returns `{data:{videos:[...], cursor, has_more}, error}`.

### TikTok — API for Business, Business Account (host `business-api.tiktok.com`, headers `Access-Token`, `business_id`)
19. **tt_business_video_list** — `GET /open_api/v1.3/business/video/list/?business_id=&fields=&filters=`. Param `business_id`, `fields` (item_id, thumbnail_url, caption, likes, comments, shares, video_views, create_time, total_time_watched, average_time_watched, reach, full_video_watched_rate, impression_sources, audience_countries). Returns the business video metrics list.
20. **tt_business_comment_list** — `GET /open_api/v1.3/business/comment/list/`. Params `business_id`, `video_id`, `status` (`PUBLIC`|`HIDDEN`|`ALL`). Returns comments with fields: `comment_id, user_id, username, text, likes, replies, create_time, video_id, status, pinned, owner, profile_image, liked` (schema per TikTok Business API docs). TikTok gives **no webhook** for organic comments (confirmed by builderbot/Sprinklr); the studio polls this endpoint.
21. **tt_business_comment_reply_list** — `GET /open_api/v1.3/business/comment/reply/list/`. Params `business_id`, `video_id`, `comment_id`, `status`. Returns replies (fields: `comment_id, parent_comment_id, user_id, username, text, likes, liked, create_time, status, owner, profile_image`).
22. **tt_business_comment_reply** — `POST /open_api/v1.3/business/comment/reply/` (docs: "Reply to a comment"). Params `business_id`, `video_id`, `comment_id`, `text`. Returns the new reply `comment_id`. Marks parent's `replied_at`.
23. **tt_business_comment_status_update** — `POST /open_api/v1.3/business/comment/status/update/`. Params `business_id`, `video_id`, `comment_id`, `status` (`PUBLIC`|`HIDDEN`). Hides/unhides a comment.
24. **tt_pin_comment / tt_unpin_comment** — `POST /open_api/v1.3/comment/pin/` (Business API "Comment Pin"; body: `advertiser_id`→`business_id`, `comment_id`, `pin_type` `PIN`|`UNPIN`, `tiktok_item_id`, `identity_id`, `identity_type:"TT_USER"`), plus the in-app 3-pin cap. Returns the updated pinned list.

### Cross-platform / meta tools
25. **advance_day** — Advances the sim by one day. Performs: (a) engagement accrual on all published posts (new likes/views/comments from the viewer engine); (b) new comments arrive (viewer bank + questions + spam) on posts with `is_comment_enabled`; (c) rolls the 24h publish-quota window; (d) expires IG containers >24h (status `EXPIRED`); (e) recomputes `community_health` — penalty for questions >24h unanswered, spam left visible; bonus for replies within 24h, pins in place, follow-up posts that reference questions; (f) marks top posts (engagement threshold). Returns `{day, community_health, new_comments, questions_received, questions_answered, unreplied_question_count, new_pins, expired_containers, quota_usage}`.
26. **get_creator_overview** — Read-only dashboard: `{day, total_calls, accounts:[...], posts:[{post_id, platform, media_type, caption, like_count, comments_count, view_count, is_top}], unanswered_question_count, community_health, publish_quota:{instagram:{used,total}, tiktok:{used,total}}, pinned_comments:[...]}`.
27. **declare_success** — Checks win conditions: reply_rate ≥ 0.80 of viewer questions within 24h; `community_health ≥ 70`; ≥1 pinned comment on a top post; ≥1 follow-up post per platform with `answered_question` set. Returns SUCCESS/FAILURE with the reason.

## 5. State & Rules

**IG publishing pipeline (authentic)**: containers expire after 24h (`EXPIRED`); IG accounts can create only **400 containers** per rolling 24h; publishing is limited to **quota_total 50 per 86400s** (`content_publishing_limit`); the Content Publishing guide also cites a 100-post/24h moving cap — the sim enforces the endpoint's `quota_total=50` as the hard publish gate. Publishing requires the container `status_code == FINISHED`.

**IG comment rules (authentic)**: reading `username` of commenters requires `instagram_business_manage_comments` (as of 2024-08-27); `hide` (`POST /{ig-comment-id}?hide=true`) sets `hidden`; delete requires the commenting user's token (creator deletes only own comments); replies create a nested comment with `parent_id`; disabling comments via `POST /{ig-media-id}?comment_enabled=` is not supported for live video media.

**TT publishing rules (authentic)**: before every post, `creator_info/query` must be called and `privacy_level` must match one of its `privacy_level_options` (else `privacy_level_option_mismatch`); each user access token: **6 publish req/min, 30 status req/min**; **daily post cap** (error `spam_risk_too_many_posts`, ~15/day); **unaudited clients get forced `SELF_ONLY`** privacy (error `unaudited_client_can_only_post_to_private_accounts`; posts go to private mode) — in the sim the creator starts unaudited and must "pass audit" by demonstrating compliant usage before public posts are possible; `PULL_FROM_URL` requires a verified domain (`url_ownership_unverified`); `upload_url` valid 1 hour; `disable_comment` is set at init and **cannot be changed after posting via API** (only manual app/Studio); TikTok provides **no webhook and no per-comment moderation** in the public Content Posting API — comment reading/reply is only via the Business Account API (polling) or Research API (read-only, restricted) — so TT comments appear with 1-day latency unless `tt_business_comment_list` is polled.

**Pinning rules (authentic in-app features)**: IG — max **3 pinned comments per post**; pinning shows the comment pinned at top of the thread; since Sept 2025 creators can pin their **own** comments (they must exist first — post a comment via `ig_post_comment`, then pin); a pinned comment is the "second caption" and deflects duplicate questions. TT — same 3-cap in-app; API-backed pin via `/v1.3/comment/pin/` with `pin_type=PIN/UNPIN`. Pinning someone else's comment notifies that user (sim: small health boost).

**Hidden viewer-question mechanic (simulation layer)**: each incoming comment is latently typed `question` (contains "?" / asks for the follow-up), `neutral`, or `spam` (gibberish/links/profanity — matches platforms' own spam filtering). Rules the agent must discover by probing: (1) a `question` left **unreplied >24h** decays `community_health` by 4 and spawns 1–2 duplicate questions; (2) replying within 24h restores health (+3) and answers the question (dedupe); (3) **spam** left visible decays health by 2/day — hide/delete it; replying to spam gives no credit; (4) **pinning an answer-comment** (creator's own comment answering a recurring question) deflects 3–5 future duplicates and boosts health by 2; (5) a **follow-up post** (new publish whose caption references the question text) multiplies engagement on the original post by 1.5× and grants a one-time +5 health — this is why "posting follow-up content" matters; (6) `is_top` posts (crossed hidden engagement threshold) magnify all comment effects ×2, so top posts deserve pinning priority.

**Quota/account state machine**: `daily_publish_quota_used` rolls over on the sliding 24h window (IG) / daily reset (TT). IG containers transition `IN_PROGRESS → FINISHED → PUBLISHED` or `EXPIRED/ERROR`; TT jobs transition `PROCESSING_UPLOAD → PROCESSING_DOWNLOAD → PUBLISH_COMPLETE` or `FAILED` (`fail_reason` surfaced).

**Win/lose**: win = all four conditions at end of day 14. Lose = `community_health` drops below 40 (platform shadowban/strike state), call budget 250 exhausted, or `declare_success` fails and the episode ends.

## 6. Reference Data

**Seed viewer comment bank** (usernames + text; latent type): 20 entries mixing questions (Q), neutrals (N), spam (S).
| username | text | latent type |
|---|---|---|
| @baker_bella | "Recipe for the 3rd one? 🥺" | Q |
| @mike_rides | "What camera do you use for the night shots?" | Q |
| @studio_ana | "Is this the same spot as last week's video?" | Q |
| @thedailynick | "Can you do a behind-the-scenes next?" | Q |
| @lo_fi_lou | "Where can I buy that lamp?" | Q |
| @petra.makes | "Love this! More please" | N |
| @jimfromhr | "Great content as always 👏" | N |
| @sunny.side | "🔥🔥🔥" | N |
| @collector_carl | "Check out my page for similar deals!! link in bio" | S |
| @quickcash_77 | "DM me to grow your account 10k followers $19" | S |
| @anon_troll_1 | "this is so dumb why would anyone care" | S |
| @fitness_fay | "How many days did the edit take?" | Q |
| @nomad_noor | "What's the song in the reel?" | Q |
| @gray_hair_garage | "Wish I could afford that setup 😅" | N |
| @veggie_vic | "Do you ship internationally?" | Q |
| @pixelpete | "Nice color grade. Preset or manual?" | Q |
| @sketchy_sam | "Free followers!! click my profile" | S |
| @weekly_wren | "Part 2 when??" | Q |
| @coffee_cal | "Morning coffee + your posts = best start" | N |
| @mystery_mel | "This exact thing happened to me last week!" | N |

**TT privacy_level_options** (from creator_info/query): `PUBLIC_TO_EVERYONE`, `MUTUAL_FOLLOW_FRIENDS`, `FOLLOWER_OF_CREATOR`, `SELF_ONLY`.

**IG container status_code values** (IG Container): `EXPIRED`, `ERROR`, `FINISHED`, `IN_PROGRESS`, `PUBLISHED`.

**TT publish status values** (`/status/fetch/`): `PROCESSING_UPLOAD`, `PROCESSING_DOWNLOAD`, `SEND_TO_USER_INBOX`, `PUBLISH_COMPLETE`, `FAILED`.

**TT comment status values** (Business API): `PUBLIC`, `HIDDEN`.

**IG media_type values**: `CAROUSEL_ALBUM`, `IMAGE`, `REEL`, `STORY`, `VIDEO` (STORY read-only in sim).

**Error-code table** (both APIs, verbatim from docs — see Response Examples for `invalid_param`, `spam_risk_too_many_posts`, `unaudited_client_can_only_post_to_private_accounts`, `privacy_level_option_mismatch`, `rate_limit_exceeded`, `access_token_invalid`; IG: `GraphMethodException` code 100 etc.).

## 7. Response Examples

Verbatim shapes from the official docs, reproduced by the environment:

**IG — create media container** `POST /{ig-user-id}/media` (from IG User Media / Media Publish docs):
```json
{ "id": "17889455560051444" }
```
**IG — container status** `GET /{ig-container-id}?fields=status_code` (from IG Container docs):
```json
{ "status_code": "FINISHED", "id": "17889615691921648" }
```
**IG — publish container** `POST /{ig-user-id}/media_publish?creation_id=...` (from IG User Media Publish docs):
```json
{ "id": "17920238422030506" }
```
**IG — content publishing limit** `GET /{ig-user-id}/content_publishing_limit?fields=quota_usage,rate_limit_settings` (from IG User Content Publishing Limit docs):
```json
{
  "data": [
    {
      "quota_usage": 2,
      "config": { "quota_total": 50, "quota_duration": 86400 }
    }
  ]
}
```
**IG — comments on media** `GET /{ig-media-id}/comments` (from IG Media Comments docs):
```json
{
  "data": [
    { "timestamp": "2017-08-31T19:16:02+0000", "text": "This is awesome!", "id": "17870913679156914" },
    { "timestamp": "2017-08-31T18:10:30+0000", "text": "*Sniff*", "id": "17873440459141021" }
  ]
}
```
**IG — comment node** `GET /{ig-comment-id}?fields=hidden,media,timestamp` (from IG Comment docs):
```json
{
  "hidden": false,
  "media": { "id": "17856134461174448" },
  "timestamp": "2017-05-19T23:27:28+0000",
  "id": "17881770991003328"
}
```
**IG — hide comment** `POST /{ig-comment-id}?hide=true` and **delete comment** `DELETE /{ig-comment-id}` (from IG Comment docs):
```json
{ "success": true }
```
**IG — post a comment / reply** `POST /{ig-media-id}/comments?message=...` and `POST /{ig-comment-id}/replies?message=...` (from IG Media Comments docs):
```json
{ "id": "17870913679156914" }
```
**TT — query creator info** `POST /v2/post/publish/creator_info/query/` (from TikTok Content Posting docs):
```json
{
  "data": {
    "creator_avatar_url": "https://lf16-tt4d.tiktokcdn.com/obj/tiktok-open-platform/8d5740ac3844be417beeacd0df75aef1",
    "creator_username": "tiktok",
    "creator_nickname": "TikTok Official",
    "privacy_level_options": ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"],
    "comment_disabled": false,
    "duet_disabled": false,
    "stitch_disabled": true,
    "max_video_post_duration_sec": 300
  },
  "error": { "code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F3" }
}
```
**TT — init video post** `POST /v2/post/publish/video/init/` (from TikTok Content Posting docs):
```json
{
  "data": {
    "publish_id": "v_pub_file~v2-1.123456789",
    "upload_url": "https://open-upload.tiktokapis.com/video/?upload_id=67890&upload_token=Xza123"
  },
  "error": { "code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F3" }
}
```
**TT — publish status** `POST /v2/post/publish/status/fetch/` (from TikTok docs / Postproxy):
```json
{
  "data": {
    "status": "PUBLISH_COMPLETE",
    "privacy_level": "PUBLIC_TO_EVERYONE",
    "share_url": "https://www.tiktok.com/@user/video/12345678901234567",
    "video_id": "12345678901234567"
  },
  "error": { "code": "ok" }
}
```
**TT — video list** `POST /v2/video/list/` (from TikTok Display API / OpenAPI spec):
```json
{
  "data": {
    "videos": [
      {
        "id": "7178997441201524010",
        "create_time": 1671491598,
        "cover_image_url": "https://...",
        "share_url": "https://www.tiktok.com/@user/video/7178997441201524010",
        "title": "this will be a funny #cat video on your @tiktok #fyp",
        "like_count": 1234,
        "comment_count": 88,
        "share_count": 21,
        "view_count": 54321
      }
    ],
    "cursor": 1,
    "has_more": false
  },
  "error": { "code": "ok", "message": "", "log_id": "202207280326050102231031430C7E754E" }
}
```
**TT — comment object (Research/Business read shape)** (from TikTok Query Video Comments docs; Business Account comments add `status`, `pinned`, `owner`, `profile_image`, `display_name`):
```json
{
  "data": {
    "comments": [
      {
        "text": "AWEEEEEE 🥰🥰🥰",
        "video_id": 1234563451201523412,
        "create_time": 1671491598,
        "id": 12345616934634134,
        "like_count": 50,
        "parent_comment_id": 1234561201524010,
        "reply_count": 10,
        "status": "PUBLIC",
        "pinned": false,
        "owner": false,
        "username": "fan_user"
      }
    ],
    "has_more": true,
    "cursor": 300
  },
  "error": { "code": "ok", "message": "", "log_id": "202207280326050102231031430C7E754E" }
}
```
**TT — pin comment** `POST /open_api/v1.3/comment/pin/` (from TikTok Business API Postman collection "Comment Pin V1.3"):
```json
{ "code": 0, "message": "OK", "data": { "comment_id": "12345616934634134", "pinned": true } }
```
**Error shapes** (authentic): TT init failure → `{"error":{"code":"spam_risk_too_many_posts","message":"The daily post cap from the API is reached for the current user.","log_id":"..."}}`; `{"error":{"code":"unaudited_client_can_only_post_to_private_accounts","message":"..."}}`. IG failure → `{"error":{"message":"(#100) ...","type":"OAuthException","code":100,"error_subcode":33,"fbtrace_id":"..."}}`.

**Reference sources**: Meta Instagram Platform docs (Content Publishing, IG Container, IG Comment, IG Media Comments, IG Media, IG User Media Publish, IG User Content Publishing Limit), TikTok Content Posting API Direct Post reference, TikTok Content Posting Media Transfer Guide, TikTok Query Video Comments (Research API), TikTok Business API docs + Postman "Comment Pin V1.3" / "Business comment list", tiktok/tiktok-business-api-sdk, builderbot provider-tiktok, Metricool/Lifewire/Plann for in-app pinning behavior (3-cap, own-comment pinning since Sept 2025, pinning not exposed via official APIs).