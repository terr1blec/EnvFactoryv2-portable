1. **Direction** — **SocialFeed**: a social media platform environment that faithfully reproduces the X/Twitter API v2. It fills the complete gap of an uncovered `social_media` domain, offering a rich set of social interactions — posting, reposting, liking, following, bookmarking, searching users and posts, and trends — that no existing environment provides.

2. **Overview** — SocialFeed reproduces the X API v2 REST endpoints for managing social media content and relationships. The core resource is the **Post** (formerly Tweet), authored by a **User**. Users follow, like, repost, bookmark, reply to, and quote Posts. **Lists** curate collections of Users. **Trends** provide location-based trending topics. A **Media** attachment (image/video/GIF) and **Poll** can be embedded in Posts. The environment enforces content rules (text length, reply permissions, protected accounts), relationship constraints (cannot follow self, cannot like own post), and rate limits per endpoint over sliding time windows (15 min or 24 hr).

3. **Entities** — All entities defined below are based on the [X API v2 Data Dictionary](https://docs.x.com/x-api/fundamentals/data-dictionary).

### Post
The core content unit. Represents a post, reply, repost, or quote.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | pattern `^[0-9]{1,19}$`, auto-generated | — | Unique numeric string identifier. Set on creation and immutable. |
| text | string | max 280 chars (or 4000 for note_tweet) | — | UTF-8 text content of the Post. Required on creation. |
| edit_history_tweet_ids | list[string] | min 1 | [id] | All version IDs of this Post. Single ID for unedited Posts. |
| author_id | string | references User.id | — | The User who authored this Post. Set on creation, immutable. |
| created_at | string (ISO 8601) | immutable | — | Creation time of the Post. |
| conversation_id | string | pattern `^[0-9]{1,19}$` | equals id if no parent | The Post ID of the original Post in the conversation thread. |
| in_reply_to_user_id | string | nullable, references User.id | null | If a reply, the author ID of the parent Post. |
| referenced_tweets | list[object] | default [] | [] | Array of `{type, id}` where type is one of: `retweeted`, `quoted`, `replied_to`. |
| attachments | object | nullable | null | `{media_keys: [string], poll_ids: [string]}` — attached media/poll. |
| public_metrics | object | computed | — | `{retweet_count, reply_count, like_count, quote_count, bookmark_count, impression_count}` — all ≥0 integers, defaults 0 on creation. |
| reply_settings | string | one of: `everyone`, `mentioned_users`, `followers` | `everyone` | Who can reply to this Post. |
| possibly_sensitive | boolean | — | false | Whether content may be sensitive. |
| lang | string | BCP47 tag, nullable | null | Detected language. |
| note_tweet | object | nullable | null | Contains full text for long-form Posts (>280 chars). |
| source | string | max 255 chars | `"SocialFeed"` | Name of the app the Post was created from. |
| withheld | object | nullable | null | Withholding details for geo-restricted content. |

### User
A social media account profile.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | pattern `^[0-9]{1,19}$`, auto-generated | — | Unique numeric string identifier. Immutable. |
| name | string | max 50 chars | — | Display name on profile. |
| username | string | max 15 chars, alphanumeric+underscore, unique | — | The handle/alias. Unique and mutable (but in this env, immutable after creation). |
| created_at | string (ISO 8601) | immutable | — | When the account was created. |
| description | string | max 160 chars, nullable | null | Profile bio. |
| location | string | max 30 chars, nullable | null | Freeform location. |
| url | string | nullable | null | URL in profile. |
| protected | boolean | — | false | If true, Posts are only visible to followers. |
| verified | boolean | — | false | Verified account flag. |
| verified_type | string | one of: `blue`, `business`, `government`, null | null | Type of verification. |
| public_metrics | object | computed | — | `{followers_count, following_count, tweet_count, listed_count}` — all ≥0 integers. |
| profile_image_url | string | nullable | null | URL to profile image. |
| pinned_tweet_id | string | nullable, references Post.id | null | Post pinned to top of profile. |
| connection_status | list[string] | computed for auth user | [] | e.g., `["following", "followed_by", "blocking", "muting"]` |
| subscription_type | string | one of: `None`, `Basic`, `Premium`, `PremiumPlus` | `None` | Premium subscription tier. |

### Media
Image, video, or GIF attached to a Post.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| media_key | string | auto-generated, pattern: `^\d+_\d+$` | — | Unique identifier. Immutable. |
| type | string | one of: `photo`, `video`, `animated_gif` | — | Media content type. |
| url | string | nullable | null | Direct URL to media file (photos only). |
| preview_image_url | string | nullable | null | Static placeholder preview URL (video/GIF). |
| alt_text | string | max 1000 chars | null | Accessibility description for image. |
| width | integer | ≥0 | 0 | Width in pixels. |
| height | integer | ≥0 | 0 | Height in pixels. |
| duration_ms | integer | ≥0, nullable | null | Duration in ms (video only). |
| public_metrics | object | computed | — | `{view_count}` for video. |

### Poll
A poll embedded in a Post.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique identifier. |
| options | list[object] | min 2, max 4 | — | `[{position: int, label: string, votes: int}]` |
| duration_minutes | integer | 5–10080 (7 days) | 1440 | How long the poll runs. |
| end_datetime | string (ISO 8601) | computed | now + duration | When voting ends. |
| voting_status | string | one of: `open`, `closed` | `open` | Whether voting is active. |

### List
A curated collection of Users.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique identifier. Immutable. |
| name | string | max 25 chars | — | List name. |
| description | string | max 100 chars, nullable | null | Brief description. |
| private | boolean | — | false | If true, only owner can see. |
| follower_count | integer | ≥0, computed | 0 | Users following this List. |
| member_count | integer | ≥0, computed | 0 | Users on this List. |
| owner_id | string | references User.id | — | Owner of the List. Set on creation, immutable. |
| created_at | string (ISO 8601) | immutable | — | Creation time. |

### Trend
A trending topic at a location.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| trend_name | string | — | — | The trending hashtag or phrase. |
| tweet_count | integer | ≥0 | — | Estimated volume. |
| woeid | integer | — | — | Yahoo! Where On Earth ID for the location. |

4. **Tools** — All endpoints based on [X API v2 Reference](https://docs.x.com/x-api/overview). The environment assumes a single authenticated user ("the agent") pre-seeded with an ID.

### Post Management

#### `create_post`
Creates a new Post for the authenticated user.

- **Parameters**: text (string, required, 1–280 chars), reply (object|null, `{in_reply_to_tweet_id: string}`), quote_tweet_id (string|null), media (object|null, `{media_ids: [string]}`), poll (object|null, `{options: [string], duration_minutes: int}`), reply_settings (string, default `everyone`), possibly_sensitive (boolean, default false)
- **Behavior**: Creates a Post entity with auto-generated id, `author_id` set to authenticated user, `created_at` now. If `reply.in_reply_to_tweet_id` provided, sets `referenced_tweets` and `conversation_id` from parent. Creates referenced_tweets entry `{type: "replied_to", id}`. If `quote_tweet_id`, creates `{type: "quoted", id}`. Creates referenced Media and Poll entities if provided. Returns the Post object.
- **Return**: `{data: {id, text, ...}}`
- **Errors**: 400 if text empty or too long, if reply_settings invalid, if in_reply_to_tweet_id not found; 403 if replying to a Post that blocks the user or restricts replies
- **Source**: [POST /2/tweets](https://docs.x.com/x-api/posts/create-post)

#### `delete_post`
Deletes a Post owned by the authenticated user.

- **Parameters**: post_id (string, required)
- **Behavior**: Removes the Post entity. Updates parent Post's public_metrics (e.g., decrements reply_count if was a reply). Fails if post_id not owned by authenticated user.
- **Return**: `{data: {deleted: true}}`
- **Errors**: 404 if not found; 403 if not owned by user
- **Source**: [DELETE /2/tweets/:id](https://docs.x.com/x-api/posts/manage-tweets/introduction)

#### `get_post`
Retrieves a single Post by ID.

- **Parameters**: post_id (string, required)
- **Behavior**: Read-only. Returns the Post object.
- **Return**: `{data: Post}`
- **Errors**: 404 if not found; 403 if Post is from a protected user who doesn't follow the auth user
- **Source**: [GET /2/tweets/:id](https://docs.x.com/x-api/posts/lookup/introduction)

#### `search_posts`
Search for Posts matching a query (last 7 days).

- **Parameters**: query (string, required, max 512 chars), max_results (int, 10–100, default 10), next_token (string|null), sort_order (string, one of `recency`|`relevancy`, default `recency`)
- **Behavior**: Searches across visible Posts. Supports search operators (e.g., `from:`, `to:`, `#hashtag`, `lang:en`). Paginated via next_token.
- **Return**: `{data: [Post], meta: {result_count, next_token}}`
- **Errors**: 400 if query empty or invalid
- **Source**: [GET /2/tweets/search/recent](https://docs.x.com/x-api/posts/search/introduction)

### User Operations

#### `get_user`
Look up a User by ID or username.

- **Parameters**: user_id (string|null), username (string|null). Exactly one required.
- **Behavior**: Read-only. Returns user with public_metrics.
- **Return**: `{data: User}`
- **Errors**: 404 if not found
- **Source**: [GET /2/users/:id](https://docs.x.com/x-api/users/lookup/introduction) / [GET /2/users/by/username/:username](https://docs.x.com/x-api/users/lookup/introduction)

#### `get_authenticated_user`
Returns the authenticated user's profile.

- **Parameters**: none
- **Behavior**: Returns the pre-seeded authenticated user, including `connection_status` and `subscription_type`.
- **Return**: `{data: User}`
- **Errors**: none
- **Source**: [GET /2/users/me](https://docs.x.com/x-api/users/lookup/introduction)

#### `search_users`
Search for Users by keyword.

- **Parameters**: query (string, required, min 1 char), max_results (int, 1–1000, default 10)
- **Behavior**: Searches by name, username, or bio content.
- **Return**: `{data: [User], meta: {result_count}}`
- **Errors**: 400 if query empty
- **Source**: [GET /2/users/search](https://docs.x.com/x-api/users/search/introduction)

#### `follow_user`
Causes the authenticated user to follow a target user.

- **Parameters**: target_user_id (string, required)
- **Behavior**: Creates a follow relationship. Increments authenticated user's `following_count` and target's `followers_count`. Cannot follow self, cannot follow already-followed user, cannot follow a protected user without approval (in this env, protected follows are simulated as immediate — the relationship is created).
- **Return**: `{data: {following: true, pending_follow: false}}`
- **Errors**: 400 if target_user_id equals auth user; 403 if already following; 404 if target not found
- **Source**: [POST /2/users/:id/following](https://docs.x.com/x-api/users/follow-user)

#### `unfollow_user`
Causes the authenticated user to unfollow a target user.

- **Parameters**: target_user_id (string, required)
- **Behavior**: Removes the follow relationship. Decrements counts.
- **Return**: `{data: {following: false}}`
- **Errors**: 400 if not following; 404 if target not found
- **Source**: [DELETE /2/users/:source_user_id/following/:target_user_id](https://docs.x.com/x-api/users/unfollow-user)

#### `get_user_timeline`
Returns Posts authored by a specific User.

- **Parameters**: user_id (string, required), max_results (int, 5–100, default 10), exclude (list[string]|null, options: `replies`, `retweets`), pagination_token (string|null)
- **Behavior**: Returns most recent Posts. Respects protected accounts (only returns Posts if auth user follows a protected user).
- **Return**: `{data: [Post], meta: {result_count, next_token, newest_id, oldest_id}}`
- **Errors**: 404 if user not found; 403 if user is protected and not followed
- **Source**: [GET /2/users/:id/tweets](https://docs.x.com/x-api/users/get-posts)

### Social Actions (Likes, Reposts, Bookmarks)

#### `like_post`
Likes a Post on behalf of the authenticated user.

- **Parameters**: post_id (string, required)
- **Behavior**: Creates a like relationship. Increments the Post's `like_count` in public_metrics. Cannot like own Post. Idempotent (second call returns success).
- **Return**: `{data: {liked: true}}`
- **Errors**: 400 if already liked (idempotent - still returns success); 404 if post not found; 403 if liking own post
- **Source**: [POST /2/users/:id/likes](https://docs.x.com/x-api/users/like-post)

#### `unlike_post`
Removes a like from a Post.

- **Parameters**: post_id (string, required)
- **Behavior**: Removes the like relationship. Decrements `like_count`.
- **Return**: `{data: {liked: false}}`
- **Errors**: 400 if not liked; 404 if post not found
- **Source**: [DELETE /2/users/:id/likes/:tweet_id](https://docs.x.com/x-api/users/unlike-post)

#### `get_liking_users`
Returns Users who liked a Post.

- **Parameters**: post_id (string, required), max_results (int, 1–100, default 10)
- **Behavior**: Read-only. Returns up to 100 users.
- **Return**: `{data: [User], meta: {result_count}}`
- **Errors**: 404 if post not found
- **Source**: [GET /2/tweets/:id/liking_users](https://docs.x.com/x-api/posts/likes/introduction)

#### `repost_post`
Reposts (retweets) a Post.

- **Parameters**: post_id (string, required)
- **Behavior**: Creates a new Post with `text` empty and `referenced_tweets` set to `[{type: "retweeted", id: post_id}]`. Increments original Post's `retweet_count`. Cannot repost own post.
- **Return**: `{data: {id: new_post_id, retweeted: true}}`
- **Errors**: 404 if post not found; 403 if reposting own post or if already reposted
- **Source**: [POST /2/users/:id/retweets](https://docs.x.com/x-api/users/repost-post)

#### `unrepost_post`
Undoes a repost.

- **Parameters**: post_id (string, required)
- **Behavior**: Deletes the repost Post entity. Decrements original Post's `retweet_count`.
- **Return**: `{data: {retweeted: false}}`
- **Errors**: 404 if not reposted
- **Source**: [DELETE /2/users/:id/retweets/:tweet_id](https://docs.x.com/x-api/users/unrepost-post)

#### `bookmark_post`
Bookmarks a Post for the authenticated user.

- **Parameters**: post_id (string, required)
- **Behavior**: Adds Post to user's bookmarks. Increments Post's `bookmark_count`.
- **Return**: `{data: {bookmarked: true}}`
- **Errors**: 404 if post not found
- **Source**: [POST /2/users/:id/bookmarks](https://docs.x.com/x-api/users/create-bookmark)

#### `remove_bookmark`
Removes a bookmark.

- **Parameters**: post_id (string, required)
- **Behavior**: Removes Post from user's bookmarks. Decrements `bookmark_count`.
- **Return**: `{data: {bookmarked: false}}`
- **Errors**: 404 if not bookmarked
- **Source**: [DELETE /2/users/:id/bookmarks/:tweet_id](https://docs.x.com/x-api/users/remove-bookmark)

#### `get_bookmarks`
Returns Posts bookmarked by the authenticated user.

- **Parameters**: max_results (int, 1–100, default 10), pagination_token (string|null)
- **Behavior**: Read-only. Returns bookmarked Posts.
- **Return**: `{data: [Post], meta: {result_count, next_token}}`
- **Errors**: none
- **Source**: [GET /2/users/:id/bookmarks](https://docs.x.com/x-api/users/get-bookmarks)

### Lists

#### `create_list`
Creates a new List.

- **Parameters**: name (string, required, 1–25 chars), description (string|null, max 100), private (boolean, default false)
- **Behavior**: Creates a List owned by the authenticated user.
- **Return**: `{data: {id, name, ...}}`
- **Errors**: 400 if name empty or too long
- **Source**: [POST /2/lists](https://docs.x.com/x-api/lists/manage-lists/introduction)

#### `get_list`
Returns a List by ID.

- **Parameters**: list_id (string, required)
- **Behavior**: Read-only.
- **Return**: `{data: List}`
- **Errors**: 404 if not found
- **Source**: [GET /2/lists/:id](https://docs.x.com/x-api/lists/lookup/introduction)

#### `delete_list`
Deletes a List owned by authenticated user.

- **Parameters**: list_id (string, required)
- **Behavior**: Removes the List entity. Errors if not owned by auth user.
- **Return**: `{data: {deleted: true}}`
- **Errors**: 404 if not found; 403 if not owned
- **Source**: [DELETE /2/lists/:id](https://docs.x.com/x-api/lists/manage-lists/introduction)

#### `add_list_member`
Adds a User to a List.

- **Parameters**: list_id (string, required), user_id (string, required)
- **Behavior**: Adds user as member. Increments member_count.
- **Return**: `{data: {is_member: true}}`
- **Errors**: 404 if list or user not found; 403 if not list owner
- **Source**: [POST /2/lists/:id/members](https://docs.x.com/x-api/lists/manage-list-members/introduction)

#### `remove_list_member`
Removes a User from a List.

- **Parameters**: list_id (string, required), user_id (string, required)
- **Behavior**: Removes membership. Decrements member_count.
- **Return**: `{data: {is_member: false}}`
- **Errors**: 404 if not found
- **Source**: [DELETE /2/lists/:id/members/:user_id](https://docs.x.com/x-api/lists/manage-list-members/introduction)

#### `get_list_members`
Returns members of a List.

- **Parameters**: list_id (string, required), max_results (int, 1–100, default 10)
- **Behavior**: Read-only.
- **Return**: `{data: [User], meta: {result_count}}`
- **Errors**: 404 if list not found
- **Source**: [GET /2/lists/:id/members](https://docs.x.com/x-api/lists/list-member-lookup/introduction)

### Trends

#### `get_trends`
Returns trending topics for a WOEID location.

- **Parameters**: woeid (integer, required, default 1 for worldwide)
- **Behavior**: Returns current trending topics for the given location.
- **Return**: `{data: [{trend_name: string, tweet_count: int}]}`
- **Errors**: 400 if woeid invalid/unsupported
- **Source**: [GET /2/trends/by/woeid/:id](https://docs.x.com/x-api/trends/trends-by-woeid/introduction)

### Utility

#### `get_followers`
Returns Users following a given User.

- **Parameters**: user_id (string, required), max_results (int, 1–1000, default 10), pagination_token (string|null)
- **Behavior**: Read-only.
- **Return**: `{data: [User], meta: {result_count, next_token}}`
- **Errors**: 404 if user not found
- **Source**: [GET /2/users/:id/followers](https://docs.x.com/x-api/users/follows-lookup/introduction)

#### `get_following`
Returns Users a given User follows.

- **Parameters**: user_id (string, required), max_results (int, 1–1000, default 10), pagination_token (string|null)
- **Behavior**: Read-only.
- **Return**: `{data: [User], meta: {result_count, next_token}}`
- **Errors**: 404 if user not found
- **Source**: [GET /2/users/:id/following](https://docs.x.com/x-api/users/follows-lookup/introduction)

5. **State & Rules** — Based on [X API v2 fundamentals](https://docs.x.com/x-api/fundamentals/rate-limits) and the [data dictionary](https://docs.x.com/x-api/fundamentals/data-dictionary).

### Resource Lifecycles & State Machines

**Post lifecycle**: A Post is created via `create_post` in state "active". It transitions to "deleted" only via `delete_post` (by its author). Deleted Posts are soft-deleted (cannot be retrieved but referenced_tweets may still point to them). A Post cannot be edited in this environment (edit support is excluded for simplicity).

**User lifecycle**: Pre-seeded. No user creation/deletion tools (the environment assumes a fixed set of seed users, including the authenticated agent user).

**Like/Repost/Bookmark lifecycle**: These are relationships, not entities. They are created (like/repost/bookmark) and destroyed (unlike/unrepost/remove bookmark). Idempotent on create. Idempotent on delete (returns success if already absent).

**List lifecycle**: Created via `create_list` (state: active). Deleted via `delete_list` (state: deleted). Members can be added/removed.

### Cross-Entity Rules

1. **Content rules**: Post.text must be 1–280 chars (or up to 4000 if using note_tweet). References: [X API text rules](https://docs.x.com/x-api/posts/manage-tweets/introduction).
2. **Self-action prohibition**: A user cannot like, repost, or follow their own account/user ID. Cannot follow self. Source: [X API follow constraints](https://docs.x.com/x-api/users/follow-user).
3. **Protected accounts**: If a User has `protected=true`, their Posts are only returned to Users who follow them. Source: [X API user data dictionary](https://docs.x.com/x-api/fundamentals/data-dictionary#user).
4. **Reply rules**: A reply to a Post with `reply_settings=mentioned_users` only succeeds if the author is @mentioned in the reply text. With `reply_settings=followers`, only the author's followers can reply. Source: [X API create post](https://docs.x.com/x-api/posts/create-post).
5. **Repost chain rule**: A Post that is itself a repost (referenced_tweets contains type="retweeted") cannot be reposted again.

### Temporal Rules

1. **Post creation timestamps**: Set to current simulation time on creation, immutable.
2. **Poll expiration**: When a poll's `end_datetime` passes, `voting_status` automatically transitions to `closed`.
3. **Rate limits** (enforced per endpoint over sliding windows):

| Tool | Limit | Window | Scope |
|---|---|---|---|
| create_post | 100 | 15 min | Per user |
| delete_post | 50 | 15 min | Per user |
| search_posts | 300 | 15 min | Per user |
| get_post | 900 | 15 min | Per user |
| get_user | 900 | 15 min | Per user |
| search_users | 900 | 15 min | Per user |
| follow_user / unfollow_user | 50 | 15 min | Per user |
| like_post / unlike_post | 50 (1,000/24hr) | 15 min | Per user |
| repost_post / unrepost_post | 50 | 15 min | Per user |
| bookmark_post / remove_bookmark | 50 | 15 min | Per user |
| get_bookmarks | 180 | 15 min | Per user |
| get_user_timeline | 900 | 15 min | Per user |
| get_followers / get_following | 300 | 15 min | Per user |
| get_liking_users | 75 | 15 min | Per user |
| get_trends | 75 | 15 min | Per app |
| create_list / delete_list | 300 | 15 min | Per user |
| add_list_member / remove_list_member | 300 | 15 min | Per user |

Source: [X API Rate Limits](https://docs.x.com/x-api/fundamentals/rate-limits)

### Hidden Mechanics

1. **Engagement growth**: A newly-created Post begins with all `public_metrics` at 0. When another user (from a pool of background seed users) likes, reposts, replies, or bookmarks the Post, the metrics increment. The environment simulates background activity at variable rates to produce realistic engagement patterns.
2. **Trending discovery**: The `get_trends` endpoint returns real trending topics weighted by a hidden velocity algorithm: topics whose `tweet_count` has increased fastest in the last 15 minutes rank higher.
3. **Content moderation shadow**: Some pre-seeded posts may have `possibly_sensitive=true`. The agent can discover this through post details but cannot override it.

6. **Reference Data** — Based on [X API reference data patterns](https://docs.x.com/x-api/overview) and common WOEID values.

### Seed Users (10 users)

| id | name | username | description | protected | verified | followers_count | following_count | tweet_count |
|---|---|---|---|---|---|---|---|---|
| 1001 | Alex Rivera | alexrivera | Tech journalist covering AI and startups. | false | true | 15200 | 843 | 4560 |
| 1002 | Sam Chen | samchen | Data scientist & Python enthusiast. | false | false | 3400 | 1200 | 2150 |
| 1003 | Jordan Taylor | jt_creates | Digital artist and illustrator 🎨 | false | false | 8900 | 567 | 3200 |
| 1004 | Priya Sharma | priyawrites | Author of "The Algorithmic Heart" | false | true | 28500 | 1020 | 6780 |
| 1005 | Marcus Johnson | mjohnson_dev | Full-stack dev. Building the future. | true | false | 1200 | 890 | 890 |
| 1006 | Lee Watanabe | leewatanabe | Climate researcher. Views my own. | false | true | 42100 | 2340 | 12300 |
| 1007 | Emma Foster | emma_foster | Product manager @ TechCorp | false | false | 5600 | 980 | 1450 |
| 1008 | Carlos Mendez | carlosm | Sports photographer 📸 | false | false | 18200 | 654 | 9800 |
| 1009 |  Agent User | agent_user | The authenticated agent user | false | true | 500 | 200 | 100 |
| 1010 | NewsBot | newsbot_hq | Breaking news and updates 24/7 | false | true | 95000 | 10 | 56000 |

### Seed Posts (12 posts, pre-created)

| id | author_id | text | public_metrics (like,reply,retweet,quote,bookmark,impression) | referenced_tweets |
|---|---|---|---|---|
| 2001 | 1001 | "Just got early access to the new GPT model. First impressions: mind-blowing. Thread incoming 🧵" | {1500, 230, 450, 89, 620, 45000} | [] |
| 2002 | 1002 | "Python tip: use `functools.lru_cache` for memoization. Your recursive functions will thank you." | {890, 45, 230, 34, 410, 23000} | [] |
| 2003 | 1003 | "New piece just finished! Acrylic on canvas, 36x48. 'Digital Dawn' 🎨" | {2100, 67, 450, 120, 890, 67000} | [] |
| 2004 | 1004 | "Chapter 12 done. The protagonist finally confronts the AI that's been haunting her. Only 3 chapters left!" | {3200, 180, 560, 200, 1500, 89000} | [] |
| 2005 | 1005 | "Working on something exciting. Can't say much yet but it involves Rust and web assembly." | {234, 56, 78, 12, 89, 5600} | [] |
| 2006 | 1006 | "New study confirms: Arctic sea ice minimum reached record low this September. We need urgent action." | {4500, 890, 2100, 560, 2300, 156000} | [] |
| 2007 | 1007 | "Great product launch today! The team crushed it. 🚀 Key metric: 40% faster load times." | {670, 89, 156, 34, 210, 18000} | [] |
| 2008 | 1008 | "Incredible shot from last night's game. The lighting was perfect. 📸" | {3400, 120, 890, 230, 760, 95000} | [] |
| 2009 | 1001 | "Replying to: @samchen — Great tip! I'd add that `cachetools` is also excellent for more complex caching patterns." | {45, 12, 8, 0, 15, 1200} | [{type: "replied_to", id: "2002"}] |
| 2010 | 1010 | "BREAKING: Major tech companies announce joint AI safety framework. Details to follow." | {8900, 1500, 3400, 890, 5600, 450000} | [] |
| 2011 | 1004 | "Reposting: @priyawrites — Chapter 12 done. The protagonist finally confronts the AI..." | {450, 23, 0, 67, 120, 15000} | [{type: "retweeted", id: "2004"}] |
| 2012 | 1003 | "Check out @jt_creates' new piece 'Digital Dawn' — absolutely stunning work!" | {890, 34, 230, 45, 310, 28000} | [{type: "quoted", id: "2003"}] |

### WOEID Reference (10 locations)

| Location | WOEID |
|---|---|
| Worldwide | 1 |
| United States | 23424977 |
| United Kingdom | 23424975 |
| Japan | 23424856 |
| Brazil | 23424768 |
| India | 23424848 |
| New York | 2459115 |
| London | 44418 |
| Tokyo | 1118370 |
| San Francisco | 2487956 |

Source: [X API Trends WOEID reference](https://docs.x.com/x-api/trends/trends-by-woeid/introduction)

### Pre-existing Follow Relationships

- User 1009 (agent_user) follows: 1001, 1002, 1003, 1004, 1006, 1010
- User 1001 follows: 1002, 1004, 1009, 1006
- User 1005 (protected) is followed by: 1009
- All other users have the default follow relationships from their `public_metrics`.