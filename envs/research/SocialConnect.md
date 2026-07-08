## 1. Existing-Environment Analysis

**Domains covered and depth:**

| Domain | Environments | Count |
|--------|-------------|-------|
| Travel | ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard | **11** |
| Finance | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement | **6** |
| Resource | BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM | **5** |
| Security | IAManager | 1 |
| IP | DnsManager | 1 |
| Film | CinemaPro | 1 |
| **Social Media** | — | **0** |
| **Gaming** | — | **0** |
| **Academic** | — | **0** |
| **Legal** | — | **0** |
| **Health** | — | **0** |
| **Business** | — | **0** |
| **Energy** | — | **0** |
| **Environment** | — | **0** |
| **Agriculture** | — | **0** |

**Key gaps:**
- **Social media** is a completely uncovered domain despite being one of the most API-rich domains in practice.
- **Gaming**, **Academic**, **Legal**, **Health**, **Business**, **Energy**, **Environment**, and **Agriculture** have zero coverage.
- Travel and finance are heavily over-represented.

---

## 2. Proposed Research Directions

### Candidate A — Social Media Platform (X/Twitter API)
- **Domain:** social_media
- **System:** A Twitter/X-like social media platform API
- **Why valuable:** Social media is a completely uncovered domain. The X/Twitter API v2 is exceptionally well-documented, with rich entity relationships (users, posts, reposts, likes, bookmarks, lists, trends, spaces, media, polls, DMs), complex state machines (content moderation pipeline, account lifecycle, post edit windows, space lifecycle), tight real-world constraints (character limits, media size limits, rate limits, reply settings), and cross-entity dependencies. No existing environment covers this domain, making it a high-value addition.

### Candidate B — Gaming Platform (Steam-like Store)
- **Domain:** gaming
- **System:** A game distribution and community platform
- **Why valuable:** Gaming has zero coverage. A Steam-like API would include games, achievements, user inventories, trading, reviews, wishlists, friends, matchmaking, storefront, and bundles. However, the API surface is less standardized than social media.

### Candidate C — Academic Course Registration (University SIS)
- **Domain:** academic
- **System:** University student information / course registration system
- **Why valuable:** Rich constraints (prerequisites, time conflicts, waitlists, holds, degree audits). However, less well-documented public API surface to model from.

### COMMITTED DIRECTION

**Name:** SocialConnect

**Domain:** social_media

**Commitment rationale:** Social media is a completely uncovered domain with one of the richest, best-documented API surfaces in the industry (X/Twitter API v2 — 217+ endpoints). The domain offers:
- Rich entity model (User, Post, Media, Poll, Place, List, Space, Trend, Bookmark, DirectMessage, ComplianceJob)
- Deep state machines (post edit window → 30 min / 5 edits max; account lifecycle → active/protected/suspended/deactivated/deleted; content moderation pipeline; compliance event lifecycle)
- Tight real-world constraints (280/4000 character limits per post tier, 4 photos / 1 video / 1 GIF per post, 5MB image / 15MB GIF / 512MB video limits, username 1-15 chars, name 50 chars, bio 160 chars, reply settings)
- Cross-entity dependencies (post references parent via conversation_id, reposts reference original, quotes reference source, likes/posts require user context, media requires upload before post creation)
- Realistic rate limiting (per-endpoint, per-window, separate per-user and per-app)
- Compliance and moderation pipeline (batch compliance jobs with 4 lifecycle states, account suspension/deletion events)

---

## 3. Overview

**SocialConnect** simulates the X (formerly Twitter) API v2 — a social media platform where users can create posts (tweets), share content (reposts/retweets), engage with content (likes, bookmarks, quotes, replies), follow other users, manage lists, participate in live audio spaces, send direct messages, and view trends. The platform enforces content moderation rules, account lifecycle states, time-limited post editing, and strict rate limiting per endpoint.

**Core resources and their relationships:**
- **User** — central identity; owns posts, follows users, creates lists, sends DMs
- **Post** — core content unit; can be original, reply, repost, or quote; has attachments (media/polls), reply settings, edit history; belongs to a conversation thread
- **Media** — images, videos, GIFs uploaded and attached to posts; uploaded via a chunked async flow
- **Poll** — attached to posts; has options, duration, voting status
- **List** — curated collection of users; has members, followers, pinned status
- **Space** — live audio conversation; has lifecycle states (scheduled → live → ended); hosts, speakers, participants
- **Trend** — trending topics for a geographic location (WOEID-based)
- **DirectMessage** — private 1:1 or group conversation events
- **ComplianceJob** — batch job to check post/user IDs for compliance status
- **Bookmark** — user-saved posts, optionally organized in folders

---

## 4. Research Findings

### 4.1 Post (Tweet) Object
- **Default fields:** `id`, `text`, `edit_history_tweet_ids`
- **Additional fields:** `author_id`, `attachments`, `conversation_id`, `created_at`, `entities`, `geo`, `in_reply_to_user_id`, `lang`, `non_public_metrics`, `organic_metrics`, `possibly_sensitive`, `promoted_metrics`, `public_metrics` (retweet_count, reply_count, like_count, quote_count, bookmark_count, impression_count), `referenced_tweets` (type: "replied_to", "retweeted", "quoted"), `reply_settings` ("everyone", "mentioned_users", "followers"), `source`, `withheld`, `note_tweet`, `edit_controls` (editable_until_ms, edits_remaining)
- **Edit constraints:** Posts are editable for 30 minutes from creation, up to 5 times. Ineligible edit types: promoted posts, posts with polls, non-self-thread replies, reposts (but quote tweets ARE editable), community posts, nullcast posts.
- **Character limits:** Standard posts: 280 characters. Note posts (long-form): up to 25,000 characters (but only first ~280 are displayed inline).
- **Referenced tweet types:** `replied_to`, `retweeted`, `quoted` — all stored in `referenced_tweets` array.

### 4.2 User Object
- **Default fields:** `id`, `name`, `username`
- **Additional fields:** `created_at`, `description` (bio, max 160 chars), `entities` (urls, hashtags, mentions in description), `location` (freeform), `pinned_tweet_id`, `profile_image_url`, `profile_banner_url`, `protected` (private account flag), `public_metrics` (followers_count, following_count, tweet_count, listed_count), `url`, `verified`, `verified_type` ("blue", "business", "government"), `withheld`, `connection_status` (following, followed_by, blocking, muting, follow_request_sent/received)
- **Username rules:** 1-15 chars, alphanumeric and underscores, regex `^[A-Za-z0-9_]{1,15}$`
- **Name:** Typically capped at 50 characters

### 4.3 Media Upload
- **Simple upload (images):** Single POST `/2/media/upload` with multipart binary. Max 4 photos per post.
- **Chunked upload (videos, GIFs):** Three-phase protocol:
  1. **INIT** — POST `/2/media/upload/initialize` — reserves media slot, returns `media_id`
  2. **APPEND** — POST `/2/media/upload/:id/append` — upload binary chunks (up to 4MB each), needs `segment_index`
  3. **FINALIZE** — POST `/2/media/upload/:id/finalize` — signals upload complete; for videos, polling required for processing status
- **Media size limits:** Images ≤ 5MB (JPG, PNG, GIF, WEBP); Animated GIFs ≤ 15MB; Videos ≤ 512MB (MP4, max 2:20 runtime)
- **Media categories:** `tweet_image`, `tweet_video`, `tweet_gif`, `dm_image`, `dm_video`, `dm_gif`, `subtitles`
- **Attachments per post:** Up to 4 photos, or 1 animated GIF, or 1 video

### 4.4 Rate Limits (per-endpoint, per 15min unless noted)
Key limits for the environment:
- POST `/2/tweets` — 100/15min per user, 10,000/24hrs per app
- DELETE `/2/tweets/:id` — 50/15min per user
- GET `/2/tweets/:id` — 900/15min per user, 450/15min per app
- POST `/2/users/:id/likes` — 50/15min, 1,000/24hrs per user
- POST `/2/users/:id/retweets` — 50/15min per user
- GET `/2/users/:id/following` — 300/15min per user
- POST `/2/users/:id/following` — 50/15min per user
- POST `/2/dm_conversations` — 15/15min, 1,440/24hrs per user
- POST `/2/lists` — 300/15min per user
- GET `/2/trends/by/woeid/:id` — 75/15min per app
- POST `/2/compliance/jobs` — 150/15min per app
- POST `/2/media/upload` — 500/15min per user, 50,000/24hrs per app
- GET `/2/users/:id/bookmarks` — 180/15min per user

### 4.5 Batch Compliance
- **Job types:** `tweets` (post compliance) or `users` (user compliance)
- **Job lifecycle states:** `created` → `in_progress` → `complete` / `failed`
- **Post compliance events:** `deleted`, `bounced`, `protected`, `suspended`, `scrub_geo`
- **User compliance events:** `deleted`, `suspended`, `protected`, `deactivated`
- **Constraints:** One concurrent job per type; upload URL expires in 15 minutes; download URL expires in 7 days
- **Flow:** Create job → upload ID file (plain text, one ID per line) → poll status → download results

### 4.6 Spaces
- **States:** `scheduled` → `live` → `ended`
- **Fields:** `id`, `state` (default), `title`, `host_ids`, `speaker_ids`, `invited_user_ids`, `participant_count`, `subscriber_count`, `scheduled_start`, `started_at`, `ended_at`, `is_ticketed`, `lang`, `topic_ids`, `creator_id`, `created_at`, `updated_at`
- **Ephemeral:** Spaces become unavailable after they end or are cancelled by the creator

### 4.7 Lists
- **Visibility:** Public or private
- **CRUD:** Create, update (PUT), delete
- **Members:** Add/remove members
- **Follows:** Follow/unfollow a list
- **Pinning:** Pin/unpin lists (max pinned lists limit)
- **Fields:** `id`, `name` (default), `description`, `private`, `follower_count`, `member_count`, `owner_id`, `created_at`

### 4.8 Trends
- **WOEID-based:** Yahoo Where On Earth ID system (e.g., 1 = Worldwide, 23424977 = US, 2459115 = New York, 44418 = London, 1118370 = Tokyo)
- **Response:** Array of trend objects with `trend_name`, `tweet_count`

### 4.9 Bookmarks
- **CRUD:** Create (POST `/2/users/:id/bookmarks`), delete, list (with pagination, max 100 per request)
- **Folders:** Optional folder organization — create/list bookmarks within folders

### 4.10 Direct Messages
- **Event types:** `MessageCreate`, `ParticipantsJoin`, `ParticipantsLeave`
- **Conversation types:** 1:1 and group
- **Attachments:** Media can be attached to DMs

### 4.11 Account Moderation & Compliance
- Protected accounts = private (requires approval to follow)
- Suspended accounts = removed from platform (can appeal)
- Deleted accounts = permanently removed
- Deactivated accounts = temporarily disabled
- Withheld content = country-specific content takedowns

---

## 5. Entities

### User
**Purpose:** Represents a platform account — the central identity that performs all actions.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| id | string | Auto-generated, numeric string (19 chars max) | — | Unique identifier. |
| name | string | 1-50 chars | — | Display name shown on profile. |
| username | string | 1-15 chars, regex `^[A-Za-z0-9_]{1,15}$`, case-insensitive unique | — | Unique handle/screen name. |
| created_at | datetime | ISO 8601 | — | Account creation timestamp. |
| description | string | 0-160 chars | "" | Profile bio/description. |
| location | string | 0-512 chars | "" | Freeform location string. |
| url | string | 0-1024 chars, valid URL | null | Profile URL. |
| profile_image_url | string | Generated URL | — | Profile avatar URL. |
| profile_banner_url | string | Generated URL | null | Profile banner URL. |
| protected | boolean | true/false | false | Whether account Tweets are private. |
| verified | boolean | true/false | false | Legacy verification status. |
| verified_type | string | "blue", "business", "government", null | null | Type of verification badge. |
| pinned_tweet_id | string | Nullable FK to Post | null | ID of pinned post on profile. |
| followers_count | integer | >= 0 | 0 | Public metric. |
| following_count | integer | >= 0 | 0 | Public metric. |
| tweet_count | integer | >= 0 | 0 | Total posts created. |
| listed_count | integer | >= 0 | 0 | Lists user is a member of. |
| withheld | dict | Nullable | null | Country withholding details. |
| status | string | "active", "suspended", "deleted", "deactivated" | "active" | Account lifecycle status. |
| can_dm | boolean | — | true | Whether authenticated user can DM. |

### Post
**Purpose:** Core content unit — original posts, replies, reposts, and quote posts.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| id | string | Auto-generated, numeric string (19 chars max) | — | Unique identifier. |
| text | string | 1-280 chars (standard), or 1-25000 (note post) | — | Content text. |
| author_id | string | FK to User | — | User who created the post. |
| created_at | datetime | ISO 8601 | — | Creation timestamp. |
| conversation_id | string | Auto-set to root post ID | — | ID of the original post in the thread. |
| in_reply_to_user_id | string | FK to User, nullable | null | Author of the post being replied to. |
| referenced_tweets | array[dict] | [{type, id}], type in "replied_to","retweeted","quoted" | [] | References to other posts. |
| reply_settings | string | "everyone", "mentioned_users", "followers" | "everyone" | Who can reply. |
| possibly_sensitive | boolean | true/false | false | Whether content is sensitive. |
| lang | string | BCP47 language tag | null | Detected language. |
| source | string | 0-1024 chars | "SocialConnect API" | Application used to post. |
| attachments | dict | {media_keys, poll_ids} | null | Media and poll IDs attached. |
| public_metrics | dict | {retweet_count, reply_count, like_count, quote_count, bookmark_count, impression_count} | {0,0,0,0,0,0} | Engagement metrics. |
| entities | dict | {urls, hashtags, mentions, cashtags, annotations} | null | Parsed entities from text. |
| geo | dict | {place_id} | null | Tagged location. |
| edit_history_tweet_ids | array[string] | Auto-populated | [id] | All versions of an edited post. |
| edit_controls | dict | {editable_until_ms, edits_remaining} | null | Edit window info (30 min, max 5 edits). |
| note_tweet | dict | {text, entities}, nullable | null | Full text for long-form posts. |
| withheld | dict | {copyright, country_codes, scope} | null | Country withholding details. |
| status | string | "visible", "hidden", "deleted" | "visible" | Moderation/visibility status. |

### Media
**Purpose:** Images, videos, and GIFs uploaded and attached to posts or DMs.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| media_key | string | Auto-generated, format `[0-9]+_[0-9]+` | — | Unique media identifier. |
| type | string | "photo", "video", "animated_gif" | — | Media type. |
| url | string | Generated URL | null | Direct URL to media file. |
| duration_ms | integer | >= 0, for video only | null | Video duration in milliseconds. |
| height | integer | 1-4096 | — | Pixel height. |
| width | integer | 1-4096 | — | Pixel width. |
| preview_image_url | string | Generated URL, for video/GIF | null | Static placeholder preview. |
| alt_text | string | 0-1000 chars | null | Accessibility description for images. |
| file_size_bytes | integer | Image ≤ 5MB, GIF ≤ 15MB, Video ≤ 512MB | — | File size. |
| upload_status | string | "pending", "in_progress", "succeeded", "failed" | — | Processing status (for chunked upload). |
| media_category | string | "tweet_image","tweet_video","tweet_gif","dm_image","dm_video","dm_gif","subtitles" | — | Use case category. |
| public_metrics | dict | {view_count} | null | Video view count. |
| variants | array[dict] | [{bit_rate, content_type, url}] | [] | Playback variants for video. |

### Poll
**Purpose:** Attached to posts for collecting votes.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| id | string | Auto-generated | — | Unique identifier. |
| options | array[dict] | [{position: int, label: string, votes: int}], min 2 options, max 4 | — | Poll choices with vote counts. |
| duration_minutes | integer | 5-10080 (7 days) | 1440 | How long the poll runs. |
| end_datetime | datetime | ISO 8601 | — | When voting closes. |
| voting_status | string | "open", "closed" | "open" | Whether voting is active. |

### List
**Purpose:** Curated collection of user accounts.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| id | string | Auto-generated | — | Unique identifier. |
| name | string | 1-100 chars | — | List name. |
| description | string | 0-500 chars | "" | Brief description. |
| private | boolean | true/false | false | Whether list is private. |
| follower_count | integer | >= 0 | 0 | Number of followers. |
| member_count | integer | >= 0 | 0 | Number of members. |
| owner_id | string | FK to User | — | User who created the list. |
| created_at | datetime | ISO 8601 | — | Creation timestamp. |

### Space
**Purpose:** Live audio conversation room.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| id | string | Auto-generated | — | Unique identifier. |
| state | string | "scheduled", "live", "ended" | — | Current lifecycle state. |
| title | string | 0-300 chars | "" | Space title. |
| creator_id | string | FK to User | — | Creator user ID. |
| host_ids | array[string] | FK to User | [] | Host user IDs. |
| speaker_ids | array[string] | FK to User | [] | Speaker user IDs. |
| invited_user_ids | array[string] | FK to User | [] | Invited speaker IDs. |
| participant_count | integer | >= 0 | 0 | Current participant count. |
| subscriber_count | integer | >= 0 | 0 | Reminder set count. |
| scheduled_start | datetime | ISO 8601 | null | Planned start time. |
| started_at | datetime | ISO 8601 | null | Actual start time. |
| ended_at | datetime | ISO 8601 | null | End time. |
| is_ticketed | boolean | true/false | false | Whether space requires ticket. |
| lang | string | BCP47 | null | Language detected. |
| topic_ids | array[string] | — | [] | Selected topic IDs. |
| created_at | datetime | ISO 8601 | — | Creation timestamp. |
| updated_at | datetime | ISO 8601 | — | Last update timestamp. |

### Trend
**Purpose:** Represents a trending topic at a location.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| trend_name | string | — | — | Name/hashtag of the trending topic. |
| tweet_count | integer | >= 0 | — | Estimated post volume (null when unavailable). |

### DirectMessage
**Purpose:** Private message event within a conversation.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| id | string | Auto-generated | — | Unique event identifier. |
| event_type | string | "MessageCreate", "ParticipantsJoin", "ParticipantsLeave" | — | Type of DM event. |
| text | string | 0-10000 chars | — | Message text. |
| sender_id | string | FK to User | — | Sender user ID. |
| participant_ids | array[string] | FK to User | [] | Participant user IDs. |
| dm_conversation_id | string | Auto-generated, format `{user_id}-{participant_id}` | — | Conversation identifier. |
| created_at | datetime | ISO 8601 | — | Event timestamp. |
| attachments | dict | {media_keys} | null | Attached media. |
| referenced_tweets | array[dict] | [{id}] | [] | Tweets referenced in message. |

### Bookmark
**Purpose:** A post saved by a user for later reference.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| user_id | string | FK to User, part of composite key with tweet_id | — | User who bookmarked. |
| tweet_id | string | FK to Post | — | Post that was bookmarked. |
| folder_id | string | FK to BookmarkFolder, nullable | null | Optional folder grouping. |
| created_at | datetime | ISO 8601 | — | When bookmark was created. |

### BookmarkFolder
**Purpose:** Named folder to organize saved posts.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| id | string | Auto-generated | — | Unique identifier. |
| user_id | string | FK to User | — | Owning user. |
| name | string | 1-50 chars | — | Folder name. |
| created_at | datetime | ISO 8601 | — | Creation timestamp. |

### ComplianceJob
**Purpose:** Batch compliance check for post/user IDs.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| id | string | Auto-generated | — | Unique job identifier. |
| type | string | "tweets", "users" | — | Whether checking posts or users. |
| status | string | "created", "in_progress", "complete", "failed" | "created" | Current job status. |
| name | string | 0-64 chars | "" | Optional human-readable name. |
| upload_url | string | Pre-signed URL, expires in 15 min | — | URL to upload ID file to. |
| download_url | string | Pre-signed URL, expires in 7 days | — | URL to download results from. |
| upload_expires_at | datetime | ISO 8601 | — | Upload URL expiration. |
| download_expires_at | datetime | ISO 8601 | — | Download URL expiration. |
| created_at | datetime | ISO 8601 | — | Job creation timestamp. |
| results | array[dict] | [{id, event_type, created_at}] | [] | Compliance results (populated when complete). |

### Relationship (Follow)
**Purpose:** Maps follower-following connections between users.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| source_user_id | string | FK to User | — | User who is following. |
| target_user_id | string | FK to User | — | User being followed. |
| created_at | datetime | ISO 8601 | — | When follow occurred. |

---

## 6. Tools

### 6.1 User Management

#### create_user
- **Parameters:** `username` (string, 1-15 chars, `^[A-Za-z0-9_]{1,15}$`), `name` (string, 1-50 chars), `description` (string, 0-160 chars, default ""), `location` (string, 0-512 chars, default ""), `url` (string, 0-1024 chars, nullable), `protected` (boolean, default false)
- **Behavior:** Creates a new user account. Validates username uniqueness (case-insensitive). Assigns auto-generated ID. Sets status="active". Returns the created User object.
- **Errors:** `UsernameAlreadyExists` (duplicate username), `InvalidUsername` (does not match pattern), `InvalidParam` (field validation failures)

#### get_user
- **Parameters:** `user_id` (string) or `username` (string)
- **Behavior:** Retrieves a user by ID or username. Returns User object with requested fields. Fails if user is deleted.
- **Errors:** `UserNotFound`, `UserDeleted`

#### update_user
- **Parameters:** `user_id` (string), `name` (string, optional), `description` (string, optional), `location` (string, optional), `url` (string, optional), `protected` (boolean, optional), `pinned_tweet_id` (string, optional)
- **Behavior:** Updates mutable profile fields. Validates character limits. If setting `pinned_tweet_id`, validates the tweet exists and belongs to this user.
- **Errors:** `UserNotFound`, `InvalidParam`, `TweetNotFound` (for pinned_tweet_id), `InvalidPinnedTweet` (tweet not owned by user)

#### delete_user
- **Parameters:** `user_id` (string)
- **Behavior:** Soft-deletes a user. Sets status="deleted". Fails if the user is already deleted. This does NOT cascade-delete posts (they remain but marked as authored by a deleted user).
- **Errors:** `UserNotFound`, `UserAlreadyDeleted`

#### get_authenticated_user
- **Parameters:** None
- **Behavior:** Returns the currently authenticated user's profile (equivalent to `/2/users/me`).
- **Errors:** `AuthenticationError`

### 6.2 Post Management

#### create_post
- **Parameters:** `text` (string, 1-280 chars or up to 25000 with note_tweet), `author_id` (string, FK), `in_reply_to_tweet_id` (string, nullable), `referenced_tweet_id` (string, nullable), `referenced_tweet_type` (string — "replied_to","retweeted","quoted", nullable), `reply_settings` (string — "everyone","mentioned_users","followers", default "everyone"), `possibly_sensitive` (boolean, default false), `media_keys` (array[string], nullable, max 4 for photos, or 1 for video/GIF), `poll_options` (array[string], nullable, 2-4 options), `poll_duration_minutes` (integer, 5-10080, default 1440), `quote_tweet_id` (string, nullable), `for_super_followers` (boolean, default false)
- **Behavior:** Creates a new post. If `in_reply_to_tweet_id` is provided, the new post is a reply and `conversation_id` is inherited from the parent. If `referenced_tweet_type` is "retweeted", the text must be empty and the content mirrors the referenced post. If "quoted", attaches a quote to the referenced post. Validates media keys exist and are in "succeeded" state. Validates poll duration. Sets `edit_controls.editable_until_ms` = now + 30 min, `edit_controls.edits_remaining` = 5. Returns the created Post.
- **Dependencies:** Author must exist and not be suspended. Media keys must be in "succeeded" status. If replying, referenced post must exist. If retweeting, referenced post must not be from a protected account the author doesn't follow (if author doesn't follow). Cannot retweet own post that is already retweeted.
- **Errors:** `UserNotFound`, `UserSuspended`, `TweetNotFound` (referenced), `MediaNotReady`, `MediaLimitExceeded` (more than 4 photos), `DuplicateRetweet`, `ProtectedAccount`, `TweetTextTooLong`, `InvalidParam`

#### get_post
- **Parameters:** `post_id` (string), `expansions` (array[string], optional)
- **Behavior:** Retrieves a single post by ID. Returns Post object. Fails if post status is "deleted".
- **Errors:** `TweetNotFound`, `TweetDeleted`

#### delete_post
- **Parameters:** `post_id` (string), `author_id` (string)
- **Behavior:** Deletes a post. Validates that the author matches the authenticated user. Sets status="deleted". If the post is part of an edit chain, all versions are deleted.
- **Errors:** `TweetNotFound`, `Unauthorized` (wrong author), `TweetAlreadyDeleted`

#### edit_post
- **Parameters:** `post_id` (string), `text` (string), `author_id` (string)
- **Behavior:** Edits a post's text within the 30-minute edit window. Decrements `edits_remaining`. Adds new ID to `edit_history_tweet_ids`. Returns updated Post. Fails if edit window expired (editable_until_ms passed), if no edits remaining, or if post type is ineligible for editing (has poll, is non-self-thread reply, etc.).
- **Errors:** `TweetNotFound`, `EditNotAllowed` (ineligible post type), `EditWindowExpired`, `EditLimitExceeded`, `Unauthorized`

#### search_posts
- **Parameters:** `query` (string, max 512 chars), `max_results` (integer, 10-100, default 10), `start_time` (datetime, optional), `end_time` (datetime, optional), `sort_order` (string — "recency","relevancy", default "recency"), `next_token` (string, optional)
- **Behavior:** Searches recent posts (last 7 days) matching the query. Returns paginated list of Post objects. Supports operators in query (e.g., `from:`, `to:`, `has:media`, `lang:`, `is:verified`).
- **Errors:** `InvalidQuery`, `QueryTooLong`

#### get_user_timeline
- **Parameters:** `user_id` (string), `max_results` (integer, 5-100, default 20), `pagination_token` (string, optional), `exclude` (array[string] — "replies","retweets", optional)
- **Behavior:** Returns posts authored by the specified user (reverse-chronological). Paginated.
- **Errors:** `UserNotFound`, `UserSuspended`, `ProtectedTimeline` (user is protected and requester doesn't follow)

#### get_home_timeline
- **Parameters:** `user_id` (string), `max_results` (integer, 5-100, default 20), `pagination_token` (string, optional)
- **Behavior:** Returns reverse-chronological home timeline — posts from users the authenticated user follows.
- **Errors:** `AuthenticationError`

#### get_mentions
- **Parameters:** `user_id` (string), `max_results` (integer, 5-100, default 20), `pagination_token` (string, optional)
- **Behavior:** Returns posts mentioning the specified user.
- **Errors:** `UserNotFound`

#### hide_reply
- **Parameters:** `tweet_id` (string), `hidden` (boolean)
- **Behavior:** Hides or unhides a reply to a post. Only the author of the parent post can hide replies.
- **Errors:** `TweetNotFound`, `Unauthorized`, `NotReply` (tweet is not a reply)

### 6.3 Media Upload

#### upload_media (simple)
- **Parameters:** `media_data` (binary/base64 string), `media_type` (string — "image/jpeg","image/png","image/gif","image/webp","video/mp4"), `media_category` (string, default "tweet_image")
- **Behavior:** Uploads a media file synchronously for photos. Creates a Media object with status "succeeded". Returns `media_key`.
- **Errors:** `MediaTooLarge` (image > 5MB), `InvalidMediaType`, `MediaLimitExceeded` (account daily limit)

#### initialize_media_upload (chunked)
- **Parameters:** `total_bytes` (integer), `media_type` (string), `media_category` (string — "tweet_video","tweet_gif","dm_video","dm_gif"), `chunked` (boolean, default true)
- **Behavior:** Initiates a chunked media upload reserved for videos and large GIFs. Reserves a media slot. Creates Media with status "pending". Returns `media_id` and expires_at.
- **Errors:** `MediaTooLarge` (video > 512MB), `InvalidMediaType`, `MediaLimitExceeded`

#### append_media_chunk
- **Parameters:** `media_id` (string), `segment_index` (integer, 0-based), `media_data` (binary)
- **Behavior:** Uploads a single chunk (max 4MB) of media. Must be called sequentially for each segment.
- **Errors:** `MediaNotFound`, `InvalidSegmentIndex`, `SegmentTooLarge`, `UploadExpired`

#### finalize_media_upload
- **Parameters:** `media_id` (string)
- **Behavior:** Finalizes a chunked upload. For images/GIFs, transitions status to "succeeded". For videos, transitions to "in_progress" (processing) and returns processing_info with `state` ("pending","in_progress","failed","succeeded"), `check_after_secs`.
- **Errors:** `MediaNotFound`, `UploadIncomplete` (missing segments), `UploadExpired`

#### get_media_upload_status
- **Parameters:** `media_id` (string)
- **Behavior:** Returns the current processing status of a media upload. For videos, returns processing_info including progress percent and estimated remaining time.
- **Errors:** `MediaNotFound`

### 6.4 Engagement (Likes, Reposts, Quotes)

#### like_post
- **Parameters:** `user_id` (string), `tweet_id` (string)
- **Behavior:** Records a like on a post. Increments like_count on the post. Idempotent (re-liking does not error). Fails if the post is from a suspended user.
- **Errors:** `TweetNotFound`, `UserSuspended`, `TweetDeleted`

#### unlike_post
- **Parameters:** `user_id` (string), `tweet_id` (string)
- **Behavior:** Removes a like from a post. Decrements like_count. Idempotent.
- **Errors:** `TweetNotFound`

#### repost_post
- **Parameters:** `user_id` (string), `tweet_id` (string)
- **Behavior:** Creates a repost (retweet) of the target post. Internally creates a new Post with `referenced_tweets=[{type:"retweeted", id:tweet_id}]` and empty text. Increments retweet_count. Fails if the user already retweeted this post.
- **Errors:** `TweetNotFound`, `DuplicateRetweet`, `ProtectedAccount`, `UserSuspended`

#### unrepst_post
- **Parameters:** `user_id` (string), `tweet_id` (string)
- **Behavior:** Removes the user's repost. Decrements retweet_count.
- **Errors:** `NotRetweeted` (user hasn't retweeted this post)

#### quote_post
- **Parameters:** `user_id` (string), `tweet_id` (string), `text` (string, 1-280 chars)
- **Behavior:** Creates a quote tweet — a new post with `referenced_tweets=[{type:"quoted", id:tweet_id}]` and user-provided text. Increments quote_count on the target.
- **Errors:** `TweetNotFound`, `TweetTextTooLong`, `UserSuspended`

### 6.5 Follows

#### follow_user
- **Parameters:** `source_user_id` (string), `target_user_id` (string)
- **Behavior:** Creates a follow relationship. Fails if already following, if target has `protected=true` (follow request sent instead), or if trying to follow self.
- **Errors:** `UserNotFound`, `AlreadyFollowing`, `CannotFollowSelf`, `UserSuspended`

#### unfollow_user
- **Parameters:** `source_user_id` (string), `target_user_id` (string)
- **Behavior:** Removes a follow relationship. Idempotent (unfollowing when not following succeeds silently).
- **Errors:** `UserNotFound`

#### get_followers
- **Parameters:** `user_id` (string), `max_results` (integer, 10-1000, default 100), `pagination_token` (string, optional)
- **Behavior:** Returns a paginated list of users who follow the specified user.
- **Errors:** `UserNotFound`

#### get_following
- **Parameters:** `user_id` (string), `max_results` (integer, 10-1000, default 100), `pagination_token` (string, optional)
- **Behavior:** Returns a paginated list of users the specified user follows.
- **Errors:** `UserNotFound`

### 6.6 Blocks and Mutes

#### block_user
- **Parameters:** `source_user_id` (string), `target_user_id` (string)
- **Behavior:** Blocks the target user for the source user. Automatically unfollows both sides if a follow relationship exists.
- **Errors:** `UserNotFound`, `CannotBlockSelf`

#### unblock_user
- **Parameters:** `source_user_id` (string), `target_user_id` (string)
- **Behavior:** Unblocks a previously blocked user.
- **Errors:** `UserNotFound`, `NotBlocked`

#### get_blocked_users
- **Parameters:** `user_id` (string), `max_results` (integer, 10-1000, default 100), `pagination_token` (string, optional)
- **Behavior:** Returns paginated list of blocked users.
- **Errors:** `UserNotFound`

#### mute_user
- **Parameters:** `source_user_id` (string), `target_user_id` (string)
- **Behavior:** Mutes the target user. Muting does not unfollow.
- **Errors:** `UserNotFound`, `CannotMuteSelf`

#### unmute_user
- **Parameters:** `source_user_id` (string), `target_user_id` (string)
- **Behavior:** Unmutes a previously muted user.
- **Errors:** `UserNotFound`, `NotMuted`

#### get_muted_users
- **Parameters:** `user_id` (string), `max_results` (integer, 10-1000, default 100), `pagination_token` (string, optional)
- **Behavior:** Returns paginated list of muted users.
- **Errors:** `UserNotFound`

### 6.7 Bookmarks

#### create_bookmark
- **Parameters:** `user_id` (string), `tweet_id` (string), `folder_id` (string, nullable)
- **Behavior:** Bookmarks a post for the user. Idempotent. If folder_id provided, validates folder exists and belongs to user.
- **Errors:** `TweetNotFound`, `FolderNotFound`, `TweetDeleted`

#### delete_bookmark
- **Parameters:** `user_id` (string), `tweet_id` (string)
- **Behavior:** Removes a bookmark. Idempotent.
- **Errors:** `TweetNotFound`

#### get_bookmarks
- **Parameters:** `user_id` (string), `max_results` (integer, 10-100, default 20), `pagination_token` (string, optional), `folder_id` (string, nullable)
- **Behavior:** Returns paginated list of bookmarked posts. Optionally filtered by folder.
- **Errors:** `UserNotFound`, `FolderNotFound`

#### create_bookmark_folder
- **Parameters:** `user_id` (string), `name` (string, 1-50 chars)
- **Behavior:** Creates a named folder for organizing bookmarks.
- **Errors:** `InvalidParam`, `DuplicateFolderName`

#### get_bookmark_folders
- **Parameters:** `user_id` (string)
- **Behavior:** Returns all bookmark folders for the user.

### 6.8 Lists

#### create_list
- **Parameters:** `owner_id` (string), `name` (string, 1-100 chars), `description` (string, 0-500 chars, default ""), `private` (boolean, default false)
- **Behavior:** Creates a new list. Returns the created List.
- **Errors:** `InvalidParam`, `DuplicateListName` (for same owner)

#### update_list
- **Parameters:** `list_id` (string), `name` (string, optional), `description` (string, optional), `private` (boolean, optional)
- **Behavior:** Updates list metadata. Only the owner can update.
- **Errors:** `ListNotFound`, `Unauthorized`

#### delete_list
- **Parameters:** `list_id` (string), `owner_id` (string)
- **Behavior:** Deletes a list. Only the owner can delete. Removes all memberships, follows.
- **Errors:** `ListNotFound`, `Unauthorized`

#### get_list
- **Parameters:** `list_id` (string)
- **Behavior:** Returns the list object.
- **Errors:** `ListNotFound`

#### add_list_member
- **Parameters:** `list_id` (string), `user_id` (string)
- **Behavior:** Adds a user as a member of the list. Only the list owner can add members. Idempotent.
- **Errors:** `ListNotFound`, `Unauthorized`, `UserNotFound`, `AlreadyMember`

#### remove_list_member
- **Parameters:** `list_id` (string), `user_id` (string)
- **Behavior:** Removes a user from the list membership.
- **Errors:** `ListNotFound`, `Unauthorized`, `NotAMember`

#### get_list_members
- **Parameters:** `list_id` (string), `max_results` (integer, 10-100, default 100), `pagination_token` (string, optional)
- **Behavior:** Returns paginated list of members.
- **Errors:** `ListNotFound`

#### follow_list
- **Parameters:** `user_id` (string), `list_id` (string)
- **Behavior:** Makes the user follow the list. Idempotent.
- **Errors:** `ListNotFound`

#### unfollow_list
- **Parameters:** `user_id` (string), `list_id` (string)
- **Behavior:** Stops following a list.
- **Errors:** `ListNotFound`

#### get_list_tweets
- **Parameters:** `list_id` (string), `max_results` (integer, 10-100, default 100), `pagination_token` (string, optional)
- **Behavior:** Returns posts from users who are members of the list (reverse-chronological).
- **Errors:** `ListNotFound`

#### pin_list
- **Parameters:** `user_id` (string), `list_id` (string)
- **Behavior:** Pins a list to the user's profile. Max 5 pinned lists.
- **Errors:** `ListNotFound`, `MaxPinnedListsExceeded`

#### unpin_list
- **Parameters:** `user_id` (string), `list_id` (string)
- **Behavior:** Unpins a list. Idempotent.
- **Errors:** `ListNotFound`

#### get_owned_lists
- **Parameters:** `user_id` (string), `max_results` (integer, 10-100, default 100), `pagination_token` (string, optional)
- **Behavior:** Returns lists owned by the user.
- **Errors:** `UserNotFound`

#### get_pinned_lists
- **Parameters:** `user_id` (string)
- **Behavior:** Returns pinned lists for the user.
- **Errors:** `UserNotFound`

### 6.9 Trends

#### get_trends_by_woeid
- **Parameters:** `woeid` (integer)
- **Behavior:** Returns trending topics for the given geographic location. Returns up to 50 trends.
- **Errors:** `InvalidWoeid` (unsupported location), `TrendsNotAvailable`

#### get_trend_locations
- **Parameters:** None
- **Behavior:** Returns the list of available WOEID locations (countries, cities) with their names and WOEIDs.

### 6.10 Direct Messages

#### send_dm
- **Parameters:** `sender_id` (string), `participant_id` (string), `text` (string, 0-10000 chars), `media_keys` (array[string], nullable)
- **Behavior:** Sends a direct message to a user. Creates or continues a 1:1 conversation. If the user is not followed by the recipient, the DM may be routed to the message request folder (modeled as a flag). Fails if recipient has DMs closed for non-followers.
- **Errors:** `UserNotFound`, `CannotDMUser` (recipient has DMs closed), `MediaNotFound`

#### get_dm_conversation
- **Parameters:** `user_id` (string), `participant_id` (string), `max_results` (integer, 10-100, default 50), `pagination_token` (string, optional)
- **Behavior:** Returns DM events for the conversation between the user and participant.
- **Errors:** `UserNotFound`, `ConversationNotFound`

#### get_dm_events
- **Parameters:** `user_id` (string), `max_results` (integer, 10-100, default 50), `pagination_token` (string, optional), `event_types` (array[string] — "MessageCreate","ParticipantsJoin","ParticipantsLeave", optional)
- **Behavior:** Returns all DM events across conversations. Paginated.
- **Errors:** `UserNotFound`

### 6.11 Spaces

#### get_space
- **Parameters:** `space_id` (string)
- **Behavior:** Returns a Space by ID. Respects ephemeral nature — spaces in "ended" state may return 404 if too much time has passed.
- **Errors:** `SpaceNotFound`, `SpaceEnded`

#### search_spaces
- **Parameters:** `query` (string), `state` (string — "live","scheduled","all", default "all"), `max_results` (integer, 10-100, default 20)
- **Behavior:** Searches for Spaces by keyword. Filters by state.
- **Errors:** `InvalidQuery`

#### get_spaces_by_creator
- **Parameters:** `creator_ids` (array[string], max 100)
- **Behavior:** Returns spaces created by specified users.
- **Errors:** `UserNotFound`

### 6.12 Compliance

#### create_compliance_job
- **Parameters:** `type` (string — "tweets","users"), `name` (string, 0-64 chars, default "")
- **Behavior:** Creates a batch compliance job. Generates pre-signed upload_url (expires 15 min) and download_url (expires 7 days). Only one concurrent job per type allowed.
- **Errors:** `JobAlreadyInProgress`, `InvalidJobType`, `TooManyJobs`

#### get_compliance_job
- **Parameters:** `job_id` (string)
- **Behavior:** Returns the current status and details of a compliance job.
- **Errors:** `JobNotFound`

#### list_compliance_jobs
- **Parameters:** `type` (string — "tweets","users"), `status` (string — "created","in_progress","complete","failed", optional)
- **Behavior:** Lists compliance jobs, optionally filtered by type and status.

#### upload_compliance_ids
- **Parameters:** `job_id` (string), `ids` (array[string]) — list of post or user IDs
- **Behavior:** Uploads IDs to the job's upload_url. Triggers processing (status → "in_progress"). Each line contains one ID.
- **Errors:** `JobNotFound`, `JobNotInCreatedState`, `UploadUrlExpired`, `InvalidIds`

#### download_compliance_results
- **Parameters:** `job_id` (string)
- **Behavior:** Downloads the compliance results for a completed job. Returns array of `{id, event_type, created_at}` objects. Only available when job status is "complete".
- **Errors:** `JobNotFound`, `JobNotComplete`, `DownloadUrlExpired`

### 6.13 Search & Discovery

#### search_users
- **Parameters:** `query` (string, max 512 chars), `max_results` (integer, 10-100, default 20), `pagination_token` (string, optional)
- **Behavior:** Searches for users by name or username. Returns matching users.
- **Errors:** `InvalidQuery`

### 6.14 Rate Limit & Usage

#### get_usage_stats
- **Parameters:** None
- **Behavior:** Returns current rate limit usage and remaining quota for the authenticated app/user across common endpoints.
- **Errors:** None

---

## 7. Complexity Design

### Resource Lifecycles and State Machines

**User Lifecycle:**
```
[active] → [suspended] → [deleted]
[active] → [protected]  (toggles private flag)
[active] → [deleted]
[active] → [deactivated] → [deleted]
```
- A suspended user cannot create posts, like, follow, or message.
- A deleted user's posts remain but show "account deleted" attribution.
- Protected accounts require approval for follow requests.

**Post Lifecycle:**
```
[visible] → [deleted]
[visible] → [hidden] (via hide_reply)
```
- Posts are editable within 30 minutes of creation, max 5 edits.
- Editing creates a new version ID; edit_history_tweet_ids tracks all versions.
- Deleting a post deletes all edit versions.
- Ineligible post types for editing: promoted, has poll, non-self-thread reply, repost, community post, nullcast.

**ComplianceJob Lifecycle:**
```
[created] → [in_progress] → [complete]
[created] → [in_progress] → [failed]
```
- Upload URL expires after 15 minutes from job creation.
- Download URL expires after 7 days from job creation.
- Only one concurrent job per type (tweets OR users).
- Creating a new job when one is in_progress fails.

**Space Lifecycle:**
```
[scheduled] → [live] → [ended]
[scheduled] → [ended] (cancelled)
```
- Spaces are ephemeral — after ending they eventually become unavailable.
- Participants join/leave in real-time during the live state.

**Media Upload Lifecycle (chunked):**
```
[pending] → [in_progress] (during chunk upload) → [succeeded] / [failed]
```
- For videos, after finalize, status goes to "in_progress" while processing.
- Polling required with `check_after_secs` interval until succeeded or failed.

### Rules

1. **Edit Window Expiration**: If the current time exceeds `edit_controls.editable_until_ms` (30 min after creation), any attempt to call `edit_post` fails with `EditWindowExpired`. The post's edit controls are removed (edits_remaining = 0, editable_until_ms = null).

2. **Reply Permission Enforcement**: When creating a post with `in_reply_to_tweet_id`, the system checks the parent post's `reply_settings`. If `reply_settings = "followers"`, only users followed by the parent's author can reply. If `reply_settings = "mentioned_users"`, only users mentioned in the parent post or the parent's author can reply. Non-authorized replies are rejected.

3. **Protected Account Gate**: If a user has `protected=true`, their posts are only visible to approved followers. Getting their timeline requires the requester to be a confirmed follower. Follow requests to protected accounts create a "pending" follow relationship that the target must approve.

4. **Self-Retweet Prevention**: A user cannot retweet their own post. Additionally, if a user has already retweeted a post, calling `repost_post` again fails with `DuplicateRetweet`. The user must unretweet first.

5. **Character Limit Enforcement by Tier**: Standard posts are limited to 280 characters. If text exceeds 280 but is 25,000 or fewer, the system automatically creates it as a "note post" (long-form), where the displayed text is the first ~280 chars and the full text is stored in `note_tweet`.

6. **Media Mix Constraint**: A single post can contain up to 4 photos, OR 1 animated GIF, OR 1 video — never a mix of video with photos/GIFs. Attempting to attach 2 videos or a video + photo fails with `MediaLimitExceeded`.

7. **Block Precedence**: If user A blocks user B, then:
   - B cannot follow A (existing follow is auto-removed on block).
   - B cannot reply to A's posts.
   - B cannot mention A in posts.
   - A's posts are hidden from B's timeline.
   - This is checked at post creation time, not post-hoc.

8. **Mute Visibility**: If user A mutes user B, B's posts are hidden from A's home timeline and notifications, but B is not informed of the mute. Muting does not affect follow status.

9. **Concurrent Compliance Job Rule**: Only one compliance job per type (tweets or users) can be in `in_progress` or `created` state at a time. A new job of the same type cannot be created until the existing one reaches `complete` or `failed`.

10. **Upload URL Time-to-Live**: The upload_url returned by `create_compliance_job` expires 15 minutes after job creation. After expiration, IDs cannot be uploaded and the job must be recreated. Similarly, the download_url expires after 7 days.

### Dependencies

1. **Post Creation Depends on User's Active Status**: `create_post` requires the author to have `status = "active"`. If the user is `suspended`, `deleted`, or `deactivated`, the operation fails.

2. **Post Creation Depends on Media Readiness**: If `media_keys` are provided in `create_post`, each referenced media object must have `upload_status = "succeeded"`. Media still processing fails the post creation.

3. **Quote Tweet Depends on Source Existence**: `quote_post` requires the referenced post to exist and be `visible`. If the source was deleted or its author was suspended, the quote fails.

4. **Reply Depends on Conversation Integrity**: When replying, the parent post's `conversation_id` is inherited. If the parent post was deleted, the reply fails. The reply can only be directed at the conversation root or an existing post in that conversation.

5. **Follow Depends on Block Status**: Before creating a follow relationship, the system checks whether either user has blocked the other. If A blocks B, B cannot follow A, and vice versa.

6. **List Management Depends on Ownership**: Only the list owner can add/remove members, update the list, or delete it. Non-owners receive `Unauthorized`.

7. **Pin Tweet Depends on Post Ownership**: Setting `pinned_tweet_id` on a user requires the tweet to exist and be authored by that user. The tweet cannot be a reply (unless the user also authored the parent), a retweet, or deleted.

8. **Delete Depends on No Active References**: When deleting a user, the system must first verify there are no active dependencies (but in practice, posts are soft-deleted with author attribution). For lists, deleting removes all member relationships and follows.

9. **DM Depends on Recipient's DM Settings**: Sending a DM requires the recipient to either follow the sender, or have their DMs open to everyone. If the recipient only accepts DMs from people they follow, and the sender is not followed, the send fails.

10. **Edit Depends on Original Post State**: Editing a post requires it to be `visible`, authored by the editing user, within 30 minutes of creation, have at least 1 edit remaining, and not be an ineligible post type (poll, promoted, etc.).

### Constraints

1. **Username**: 1-15 characters, alphanumeric + underscore only, case-insensitive uniqueness enforced across all accounts (past and present). Regex: `^[A-Za-z0-9_]{1,15}$`.

2. **Post Text Length**: Standard posts max 280 characters. Note posts (long-form) max 25,000 characters. Empty text only allowed for retweets.

3. **Media Attachment Limits**: Max 4 photos per post, OR 1 video, OR 1 animated GIF. Max 10 media uploads per 15 minutes per user. Max file sizes: image 5MB, GIF 15MB, video 512MB.

4. **Poll Options**: 2-4 options per poll. Each option label max 25 chars. Duration 5-10,080 minutes (7 days). Cannot edit a post that has a poll.

5. **Edit Constraints**: Max 5 edits per post. Edit window closes 30 minutes after post creation. Cannot edit: promoted posts, posts with polls, non-self-thread replies, reposts, community posts.

6. **List Limits**: Max 100 list memberships per list. Max 1000 lists per account. Max 5 pinned lists per user.

7. **Follow Limits**: Max 5,000 follows per account (hard limit that triggers action blocks). Max 400 follows per day for new accounts.

8. **DM Limits**: Max 1,000 DMs sent per 24 hours per user. Max 50 recipients per group conversation creation.

9. **Rate Limits Per Endpoint**: Each tool enforces specific per-endpoint rate limits (15-min windows + 24-hr windows as specified in §6). HTTP 429 is returned when exceeded.

10. **Content Size Limits**: Bio (description) max 160 chars. Name max 50 chars. List name max 100 chars. List description max 500 chars. Space title max 300 chars. Bookmark folder name max 50 chars.

11. **Pagination Limits**: Most list endpoints cap `max_results` at 100 per page. Timeline endpoints cap at 100. Search recent caps at 100 max. Pagination tokens expire after ~2 hours.

---

## 8. Reference Data

### WOEID Locations (for Trends)

| Location | WOEID | Country Code |
|----------|-------|-------------|
| Worldwide | 1 | — |
| United States | 23424977 | US |
| United Kingdom | 23424975 | GB |
| Japan | 23424856 | JP |
| Canada | 23424775 | CA |
| Australia | 23424748 | AU |
| India | 23424848 | IN |
| Germany | 23424829 | DE |
| France | 23424819 | FR |
| Brazil | 23424768 | BR |
| Mexico | 23424900 | MX |
| Argentina | 23424747 | AR |
| South Korea | 23424868 | KR |
| Nigeria | 23424908 | NG |
| South Africa | 23424942 | ZA |
| New York | 2459115 | US |
| Los Angeles | 2442047 | US |
| London | 44418 | GB |
| Tokyo | 1118370 | JP |
| Paris | 615702 | FR |

### Context Annotation Domains

| Domain ID | Domain Name | Description |
|-----------|-------------|-------------|
| 10 | Person | Known individuals |
| 20 | Business | Brands, companies |
| 25 | Sports | Athletes, teams, leagues |
| 29 | Events | Real-world events |
| 30 | Entities | Entity Service top-level |
| 35 | TV | Television shows and networks |
| 39 | Gaming | Video games and esports |
| 47 | Brand | Brands and Companies |
| 48 | Product | Consumer products |
| 65 | Interests | User interests |
| 66 | Activities | Hobbies and activities |
| 67 | Behaviors | User behaviors |
| 131 | Unified Taxonomy | Annotated taxonomy |

### Media Categories

| Category | Use | Max File Size |
|----------|-----|---------------|
| tweet_image | Post image attachment | 5 MB |
| tweet_video | Post video attachment | 512 MB |
| tweet_gif | Post animated GIF | 15 MB |
| dm_image | DM image attachment | 5 MB |
| dm_video | DM video attachment | 512 MB |
| dm_gif | DM animated GIF | 15 MB |
| subtitles | Video subtitles/captions | — |

### Default Users (Pre-seeded)

| Username | Name | Verified | Followers |
|----------|------|----------|-----------|
| socialconnect | Social Connect | true | 500000 |
| devteam | Developer Team | true | 250000 |
| newsbot | News Bot | false | 100000 |
| technews | Tech News HQ | false | 75000 |
| weather | Weather Updates | false | 60000 |
| musicdaily | Music Daily | false | 45000 |
| sportscenter | Sports Center | false | 35000 |
| artgallery | Art Gallery | false | 25000 |
| science_mag | Science Magazine | true | 20000 |
| travelbug | Travel Bug | false | 15000 |
| fionalin | Fiona Lin | false | 8000 |
| marco_r | Marco Rossi | false | 6000 |
| akim_j | Akim Johnson | false | 5000 |
| yuki_t | Yuki Tanaka | false | 4000 |
| priya_k | Priya Kapoor | false | 3000 |
| carlos_m | Carlos Mendez | false | 2000 |
| fatima_z | Fatima Zahra | false | 1500 |
| liam_o | Liam O'Brien | false | 1000 |
| zoe_w | Zoe Williams | false | 500 |
| alex_doe | Alex Doe | false | 100 |

### Pre-seeded Posts (Sample)

| ID | Author | Text | Type | Metrics |
|----|--------|------|------|---------|
| post_001 | socialconnect | Welcome to SocialConnect! We're excited to have you here. 🎉 | original | likes: 15000, retweets: 3200, replies: 850 |
| post_002 | socialconnect | Our new features are rolling out now. Check your dashboard! | original | likes: 8500, retweets: 1500, replies: 420 |
| post_003 | devteam | API v2 is now live with enhanced capabilities. Documentation at docs.socialconnect.dev | original | likes: 6200, retweets: 2100, replies: 380 |
| post_004 | newsbot | BREAKING: Major technology conference announces new AI platform | original | likes: 4500, retweets: 8900, replies: 1200 |
| post_005 | technews | Analysis: The rise of edge computing in 2025 and beyond | original | likes: 3200, retweets: 1500, replies: 450 |
| post_006 | weather | Sunny skies across the Midwest today, highs in the mid-70s | original | likes: 1200, retweets: 600, replies: 80 |
| post_007 | musicdaily | New album reviews: Top 10 releases you need to hear this week | original | likes: 2800, retweets: 900, replies: 320 |
| post_008 | sportscenter | Championship finals set for next weekend after thrilling semifinals | original | likes: 5100, retweets: 4200, replies: 1800 |
| post_009 | science_mag | Researchers discover new method for carbon capture at scale | original | likes: 3600, retweets: 2400, replies: 520 |
| post_010 | travelbug | Hidden gems: 5 underrated destinations in Southeast Asia 🌏 | original | likes: 4200, retweets: 1800, replies: 340 |

### Compliance Events (Reference)

| Event | Scope | Description |
|-------|-------|-------------|
| deleted | Post, User | Content was deleted by the user |
| suspended | Post, User | Account was suspended by platform |
| protected | Post, User | Account became protected (private) |
| deactivated | User | Account was deactivated by user |
| bounced | Post | Post failed compliance check |
| scrub_geo | Post | Geo data was removed from post |

---

## 9. Sources

1. **docs.x.com/x-api/fundamentals/data-dictionary** — Comprehensive data dictionary for all X API v2 objects: Post, User, Space, List, Media, Poll, Place, DM events. Provided field names, types, descriptions, and default values for every entity.

2. **x-preview.mintlify.app/x-api/overview** — High-level API overview listing all endpoint categories (Posts, Users, DMs, Spaces, Lists, Likes, Trends, Media, Communities, Compliance, Streaming, Webhooks) and authentication methods.

3. **x-preview.mintlify.app/x-api/fundamentals/rate-limits** — Complete per-endpoint rate limit tables for all 100+ endpoints, organized by category. Provided the rate limit numbers used throughout the report.

4. **github.com/xdevplatform/samples** (llms.txt from repo) — Sample code repository structure, key terminology (Tweet→Post, Retweet→Repost), authentication types (Bearer, OAuth 1.0a, OAuth 2.0 PKCE), and comprehensive endpoint listing.

5. **docs.x.com/x-api/fundamentals/edit-posts** — Edit Post feature specifications: 30-minute edit window, max 5 edits, ineligible post types, edit_history_tweet_ids and edit_controls fields.

6. **x-preview.mintlify.app/x-api/compliance/batch-compliance/introduction** — Batch Compliance API: job types (tweets/users), job lifecycle states (created→in_progress→complete→failed), compliance events (deleted, suspended, protected, deactivated, bounced, scrub_geo), upload/download URL expiration rules.

7. **x-preview.mintlify.app/x-api/media/upload-media** — Media upload endpoints: simple upload for images, chunked INIT/APPEND/FINALIZE flow for videos and GIFs, media categories, file size limits, processing polling.

8. **x-preview.mintlify.app/x-api/media/quickstart/best-practices** — Media specifications: image formats (JPG, PNG, GIF, WEBP), size limits (5MB/15MB/512MB), 4-photo or 1-video/GIF constraint, video codec recommendations.

9. **github.com/plhery/node-twitter-api-v2/issues/629** and **discussions/489** — Real-world reports on account suspension triggers, rate limit behavior, and API moderation enforcement patterns.

10. **github.com/xdevplatform/compliant-client** — Batch compliance client implementation with lifecycle management, upload/download flow, and processing stages.

11. **dev.to/suhemparack/a-guide-to-working-with-the-batch-compliance-endpoints** — Step-by-step guide to batch compliance workflow: create job, upload IDs, poll status, download results.

12. **x-preview.mintlify.app/x-api/spaces/lookup/introduction** — Spaces states (scheduled/live/ended), fields, and lookup endpoints.

13. **x-preview.mintlify.app/x-api/trends/trends-by-woeid/introduction** — Trends by WOEID endpoint, common WOEID table (Worldwide=1, US=23424977, etc.), response format.

14. **github.com/xdevplatform/twitter-api-java-sdk/docs/ListsApi.md** — Complete Lists API method reference: create, update, delete, add/remove members, follow/unfollow, pin/unpin.

15. **docs.tweepy.org/en/stable/client.html** — Tweepy Client reference showing mapping of all v2 endpoints to Python methods, including bookmarks, DMs, lists, compliance, media.

16. **pub.dev/documentation/twitter_api_v2/latest** — Dart API library reference confirming all endpoint categories and method signatures for Posts, Users, Lists, Spaces, DMs, Trends, Compliance, Media.

17. **github.com/Kudusch/twCompliance** — R package for batch compliance, documenting compliance event types and the distinction between post vs. user compliance checking.

18. **devcommunity.x.com** — Multiple discussions confirming rate limit numbers, reply_settings behavior, edit post constraints, and media upload limits.

19. **x-preview.mintlify.app/x-api/enterprise-gnip-2.0/fundamentals/edit-tweets** — Enterprise edit post metadata specification: edit_history structure, edit_controls fields (editable_until_ms, edits_remaining), and ineligible edit types.