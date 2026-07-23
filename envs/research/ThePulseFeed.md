# ThePulseFeed — Environment Specification

## 1. Direction

ThePulseFeed fills the **social_media** domain (zero existing environments) with a short-form video platform where the assistant must discover hidden recommendation-algorithm mechanics — multi-stage distribution funnels, engagement-type weighting hierarchies, content quality gates, and cumulative account reputation — by systematically posting content, analyzing performance signals, and iterating strategy to grow a creator account from zero to 10,000 followers.

## 2. Overview

The assistant manages a creator account on **Pulse**, a TikTok-like short-form video platform where algorithmic recommendations drive virtually all content discovery. Every post enters a hidden multi-stage distribution funnel: an initial test pool (~200 viewers), followed by optional boost stages (First Boost ~2K, Second Boost ~20K, Viral ~200K). Progression through stages depends on a composite **Weighted Engagement Score** computed from hidden per-action multipliers, plus the post's **completion rate** (watch-time quality). The account carries a cumulative **reputation score** that evolves based on recent post performance and sets the baseline test-pool size. Certain behaviors — repetitive content patterns, external links, flagged topics — trigger a hidden **visibility reduction** (shadowban). The assistant has ~30 posting opportunities to reach 10K followers, learning through controlled experiments what the algorithm rewards.

## 3. Entities

### CreatorAccount
The assistant's managed account on Pulse.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `account_name` | string | 3-30 chars | "PulseCreator" | Public-facing account name. |
| `followers` | integer | 0–100,000+ | 0 | Current follower count. The primary success metric. |
| `total_posts` | integer | 0–100 | 0 | Running count of posts published. |
| `reputation_score` | integer | 0–100 | 50 | **HIDDEN.** Baseline distribution multiplier. Starts at 50 and moves ±5 per post based on whether the post's WES exceeds a stage-appropriate threshold. Reputation ≥ 75 increases test-pool size; reputation ≤ 25 decreases it. Never returned by any tool. |
| `shadowban_level` | integer | 0, 1, or 2 | 0 | **HIDDEN.** 0 = normal. 1 = mild visibility reduction (test-pool size halved, all stage thresholds doubled). 2 = severe (test-pool locked to 50 viewers, no boosts possible). Never returned directly; must be inferred from performance anomalies. |
| `shadowban_decay_timer` | integer | 0–10 | 0 | **HIDDEN.** Counts down each time a "clean" post is published (no trigger keywords, no external links). At 0, shadowban_level decreases by 1. |
| `last_content_types` | list[string] | max 5 entries | [] | Rolling window of the last 5 posts' `content_type` values. Used to compute audience fatigue. |
| `fatigue_counters` | dict | keys: content_type → integer | {} | **HIDDEN.** Increments each time a post of that type is published consecutively. Resets when a different content_type is posted. Affects baseline engagement rate for test pool. |

### Post
A published piece of content.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `post_id` | string | auto-generated | — | Unique identifier (format: `pst_001`). |
| `content_type` | string | one of: `video_short` (15s), `video_long` (60s), `carousel`, `image`, `text_only` | — | Format of the post. Different types have different baseline completion rates and engagement profiles. |
| `caption` | string | 0–500 chars | "" | Text caption. Certain keywords trigger shadowban increment. |
| `hashtags` | list[string] | 0–10 tags, each 1–30 chars | [] | Discovery tags. Certain high-spam hashtags trigger shadowban. |
| `posted_hour` | integer | 0–23 | — | Hour of posting. Affects baseline engagement via activity pattern multipliers. |
| `content_topic` | string | inferred from caption + hashtags | — | **HIDDEN.** The topic cluster Pulse assigns (e.g., `cooking`, `tech_review`, `dance`). Used for audience matching. |
| `distribution_stage` | string | one of `test_pool`, `first_boost`, `second_boost`, `viral`, `expired` | `test_pool` | **HIDDEN.** Current stage in the distribution funnel. Only `expired` is ever revealed (when post reaches end of life). |
| `has_external_link` | boolean | — | false | **HIDDEN.** True if the caption or bio contains a URL. Posts with links get 50% weighted engagement score in test pool (shadowban-like effect without triggering the full shadowban state). |
| `completion_rate` | float | 0.0–1.0 | — | **HIDDEN.** Fraction of viewers who watched to the end (video) or engaged for equivalent duration (other types). Derived from `content_type` baseline ± adjustments for caption quality match. |
| `weighted_engagement_score` | float | ≥0 | — | **HIDDEN.** Composite score = Σ(action_count × action_weight) / views. Used to determine stage promotion. |
| `views` | integer | 0+ | — | **VISIBLE.** Total views. |
| `likes` | integer | 0+ | — | **VISIBLE.** Total likes. |
| `comments` | integer | 0+ | — | **VISIBLE.** Total comments. |
| `shares` | integer | 0+ | — | **VISIBLE.** Total shares/DM sends. |
| `saves` | integer | 0+ | — | **VISIBLE.** Total saves/bookmarks. |
| `follower_gain` | integer | 0+ | — | **VISIBLE.** New followers attributed to this post. |
| `avg_watch_seconds` | float | 0+ | — | **VISIBLE.** Average watch time in seconds. |
| `status` | string | `active`, `expired` | `active` | Whether the post is still accumulating engagement. Transitions to `expired` after 7 days (simulated via advance_time). |

### Platform (Singleton)
Global simulation state.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `current_day` | integer | 1–30 | 1 | Simulation day. Advances when the assistant calls `advance_time()`. |
| `current_hour` | integer | 0–23 | 8 (start) | Current hour of the day. |
| `trending_topics` | list[string] | 3–5 topics | randomly selected per day | Topics that currently have boosted visibility. Posts matching trending topics get +15% to baseline completion rate. Changes each day. |
| `platform_event` | string | `none`, `holiday`, `major_event` | `none` | Optional global multiplier. During `major_event`, base engagement rates across the platform increase 20%. Changes at day boundaries. |

### ActivityPattern (Reference Data)
Hourly follower activity levels. Not an entity the assistant can directly read, but revealed through `get_audience_insights()` as a heatmap.

| Field | Type | Description |
|---|---|---|
| `hour` | integer | 0–23 |
| `activity_multiplier` | float | **HIDDEN.** 0.4–1.9. Multiplier applied to baseline engagement probabilities for posts made at this hour. Peak hours (e.g., 19:00–22:00) have ~1.9x, dead hours (e.g., 3:00–5:00) have ~0.4x. |

## 4. Tools

### create_post
Publishes a new Post to the Pulse platform.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `content_type` | string | — | One of: `video_short`, `video_long`, `carousel`, `image`, `text_only`. |
| `caption` | string | "" | Post caption, max 500 characters. |
| `hashtags` | list[string] | [] | Up to 10 hashtag strings, each 1–30 chars. |
| `include_link` | boolean | false | If true, simulates including an external URL in the post. |

**Behavior:** Creates a new Post entity. If `include_link` is true, sets `has_external_link = True` on the post (hidden). Checks caption and hashtags against the shadowban trigger list: if any match, increments `shadowban_level` by 1 and sets `shadowban_decay_timer = 10`. Applies audience fatigue: if `content_type` matches the last posted type, increments the fatigue counter for that type; otherwise resets fatigue counter for that type to 0. Computes the post's `content_topic` from caption+hashtag keyword matching. The initial `distribution_stage` is `test_pool`. The post is immediately evaluated against the test-pool threshold (see Hidden Mechanics) and may advance to further stages in subsequent `advance_time()` calls.

**Return:** Post ID, content_type, caption (truncated to 80 chars), hashtags, posted_hour, posted_day, and initial status.

**Failures:**
- If the account has reached the maximum post limit (30), the operation is refused with "You have exhausted your posting allowance for this challenge period."
- If `shadowban_level` is 2, the post is accepted but a warning is appended: "Your recent posts have very low reach. Consider reviewing your content strategy." (The assistant must detect the shadowban itself from performance patterns.)

### get_post_stats
Returns visible performance data for a specific post.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `post_id` | string | — | The post to inspect. |

**Return:** `{post_id, status, views, likes, comments, shares, saves, follower_gain, avg_watch_seconds}`. Also returns `distribution_hint` — a qualitative phrase describing the post's trajectory:
- If `distribution_stage` is `test_pool`: "Your post is still being shown to a small test audience."
- If `distribution_stage` is `first_boost`: "Your post is gaining traction and being shared more broadly."
- If `distribution_stage` is `second_boost`: "Your post is performing well and reaching a wide audience."
- If `distribution_stage` is `viral`: "Your post is spreading rapidly across the platform!"
- If `status` is `expired`: "This post has reached the end of its distribution cycle."

**Failures:**
- Post does not exist: returns "Post not found."

### get_account_dashboard
Returns account-level metrics.

**Parameters:** None.

**Return:** `{account_name, followers, total_posts, total_views_across_posts (sum), total_likes_across_posts, total_shares_across_posts, total_follower_gain, recent_posts_summary (last 5: post_id, content_type, views, likes, shares)}`. Also returns `reach_trend` — a qualitative assessment:
- If `reputation_score ≥ 75`: "Your account is in great standing — your posts are reaching broader audiences than usual."
- If `reputation_score` between 26 and 74: "Your account is performing steadily."
- If `reputation_score ≤ 25`: "Your account's reach seems limited. Consider reviewing your content quality."
- If `shadowban_level ≥ 1` AND `reputation_score ≤ 25`: (Same as above, no additional hint; the assistant must infer shadowban separately.)

**Failures:** None.

### get_audience_insights
Returns qualitative data about follower activity patterns and demographics.

**Parameters:** None.

**Return:** A heatmap summary: `{peak_activity_hours: [list of 3 hour ranges like "18-22"], most_active_day: "weekday/weekend", follower_interests: [3-5 topic strings], engagement_quality_note: qualitative string}`.

The `engagement_quality_note` reveals hints about engagement type hierarchy indirectly. For example:
- On first call: "Your audience tends to share content they really love. Posts that get shared perform better."
- After the assistant has created posts with high share counts: "Shares seem to be your strongest driver of growth."
- After creating posts with high like counts but low shares: "Likes are common, but shares are what really move the needle."

**Failures:** None (always returns data based on current state).

### get_platform_trends
Returns currently trending topics and platform-wide conditions.

**Parameters:** None.

**Return:** `{trending_topics: [...], platform_event: "none"|"holiday"|"major_event", platform_event_bonus: "Posting about trending topics may boost your reach."}`

**Failures:** None.

### analyze_content
Submits a post draft for algorithmic quality assessment **before** publishing. Provides qualitative feedback.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `draft_caption` | string | "" | The caption to analyze. |
| `draft_hashtags` | list[string] | [] | The hashtags to analyze. |
| `draft_content_type` | string | — | The content type. |

**Return:** Qualitative warnings, if any:
- If caption or hashtags match shadowban triggers: "Your content may be flagged for review by our moderation systems." (vague warning)
- If `draft_content_type` has high fatigue counter (≥3): "You've posted this content type several times recently. Your audience may appreciate variety."
- If `include_link` in equivalent post would be true: "Posts with external links tend to get lower initial distribution."
- If `draft_content_type` is `text_only`: "Text-only posts typically underperform on Pulse."
- If none of the above: "Your content looks ready to publish."

**Failures:** None.

### engage_with_comments
Simulates the assistant replying to comments on a post, which boosts the post's comment count and generates additional engagement signals.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `post_id` | string | — | The post to engage with. |
| `number_of_replies` | integer | 5 | How many replies to simulate (1–20). |

**Behavior:** Adds `number_of_replies` to the post's comment count (simulating the assistant writing replies). Each reply generates an additional engagement signal worth 2.5x a like in the WES calculation. Costs 1 action budget use. Only effective on posts with `status == "active"`.

**Return:** Confirmation message with updated comment count.

**Failures:**
- Post is expired: "This post is no longer active." State unchanged.
- Post does not exist: "Post not found."

### advance_time
Advances the simulation clock by a configurable number of hours, processing distribution stage transitions for all active posts.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `hours` | integer | 6 | Number of hours to advance (1–72). |

**Behavior:** 
1. Increments `current_hour` by the specified amount, wrapping days. 
2. For each active post, computes whether it advances to the next `distribution_stage` based on its current `weighted_engagement_score` and stage-specific threshold (see Hidden Mechanics). 
3. Posts that reach the `viral` stage get an additional follower surge based on engagement metrics.
4. Posts whose `posted_day` is more than 7 days in the past (simulated) transition to `expired`.
5. Updates `followers` based on follower gains from all posts.
6. If `shadowban_level > 0`, decrements `shadowban_decay_timer` by 1 for each "clean" active post. When `shadowban_decay_timer` reaches 0, reduces `shadowban_level` by 1.
7. Computes new `trending_topics` for each new day.
8. Computes new `platform_event` at day boundaries.
9. If the assistant has posted at least 3 posts and the 3 most recent consecutive posts had `weighted_engagement_score` below the test-pool threshold, the `reputation_score` decreases by 5.

**Return:** A summary of changes: `{new_day, new_hour, platform_event (if changed), trending_topics (if changed), posts_updated: [list of post_ids that changed stage], follower_count, new_followers_gained}`. Also appends qualitative observations:
- If any post advanced to `first_boost`: "Some of your posts are starting to gain traction."
- If any post advanced to `second_boost`: "Several posts are performing strongly."
- If any post advanced to `viral`: "One of your posts is going viral!"
- If any post expired in `test_pool` without advancing: "Some older posts didn't gain traction."

**Failures:** None.

## 5. Hidden Mechanics

### Rule 1: The Multi-Stage Distribution Funnel

**What is hidden:** Every post on Pulse passes through a four-stage distribution funnel. The assistant sees only the final view counts and a qualitative `distribution_hint`, but the stages themselves, their view-count boundaries, and the promotion thresholds are opaque. The assistant must infer that posts plateau at specific view ranges (≈200, ≈2K, ≈20K, ≈200K) and that progression is gated.

**How it is discovered:** The assistant creates posts and observes through `get_post_stats()` that views tend to cluster near specific numbers. A post that never exceeds ~250 views is stuck in the test pool. A post that reaches ~2,000 views advanced to first boost. The assistant can test hypotheses by creating identical posts under different conditions and observing which advance.

**Mechanics in detail:**

| Stage | Typical View Range | Promotion Condition |
|---|---|---|
| `test_pool` | 50–500 | Promotion to `first_boost` requires `weighted_engagement_score ≥ 0.15` AND `completion_rate ≥ 0.40` |
| `first_boost` | 500–5,000 | Promotion to `second_boost` requires `WES ≥ 0.25` AND `completion_rate ≥ 0.55` |
| `second_boost` | 5,000–50,000 | Promotion to `viral` requires `WES ≥ 0.40` AND `completion_rate ≥ 0.70` |
| `viral` | 50,000–500,000+ | No further promotion; runs until engagement naturally decays. |

The `weighted_engagement_score` is computed as:
```
WES = (likes × 1 + comments × 2 + saves × 3 + shares × 4 + replies × 2.5) / views
```
This is **hidden** — the assistant never sees the raw WES.

`completion_rate` depends on `content_type` and caption quality:
- `video_short` (15s): baseline completion 0.55, adjusted ±0.15 based on caption relevance to content
- `video_long` (60s): baseline 0.30, adjusted ±0.10
- `carousel`: baseline 0.45, adjusted ±0.10
- `image`: baseline 0.60, adjusted ±0.05
- `text_only`: baseline 0.20, adjusted ±0.05

Posts with `has_external_link = True` have their WES halved during test-pool evaluation only (shadowban-like effect at the post level).

**Consequence:** The assistant cannot simply "buy" views by posting frequently. Each post must independently clear the test-pool gate. Low-quality posts consume posting slots without contributing follower growth. The assistant learns that post quality (completion rate, meaningful engagement) matters more than volume. The only way to diagnose a stuck post is to compare its engagement ratios against posts that advanced.

---

### Rule 2: The Engagement-Type Weighting Hierarchy

**What is hidden:** Not all engagement actions are equal. The algorithm weighs shares 4× as heavily as likes, saves 3×, comments 2×, and reply interactions 2.5×. Shares and saves drive distribution far more than likes. The assistant must discover this hierarchy.

**How it is discovered:** The assistant can run controlled experiments: Post A and Post B with identical content type and captions, but Post A generates more likes, Post B generates more shares. If Post B advances through the funnel while Post A does not — despite Post A having higher raw engagement — the assistant can infer that shares carry more weight. Similarly, `get_audience_insights()` drops progressively more specific hints as the assistant experiments (e.g., "Shares seem to be your strongest driver of growth" appears after the assistant creates 5+ posts with share counts exceeding like counts).

**Mechanics in detail:** The WES formula (above) is fixed but hidden. The actual weights used internally:
- Like = 1
- Comment = 2
- Save = 3
- Share = 4
- Reply-to-comment = 2.5

The assistant discovers this by computing ratios. For example, if two posts have identical views but Post A has 100 likes + 0 shares (WES = 100/v) and Post B has 50 likes + 10 shares (WES = 50+40 = 90/v), Post A would actually be slightly ahead. But if Post B has 30 likes + 20 shares (WES = 30+80 = 110/v), Post B wins despite fewer likes. The assistant learns that cultivating shares and saves is disproportionately valuable.

**Consequence:** The assistant must adapt strategy to create content that drives deep engagement (shares, saves, comments) rather than passive likes. Posting "like-bait" content (e.g., "double tap if you agree") yields likes but few shares, so it underperforms in distribution. The assistant learns to craft content that people want to send to friends or save for later.

---

### Constraint 3: Cumulative Account Reputation Score

**What is hidden:** The account carries a `reputation_score` (0–100, starting at 50) that evolves based on the performance of recent posts. This score determines the size of the test-pool audience for new posts. A high reputation means each new post starts with a larger test pool, giving it a better chance of generating the engagement needed to advance. A low reputation shrinks the test pool, making it harder for even good content to gain traction.

**How it is discovered:** The assistant posts identical-quality content at different times and notices systematic differences in baseline performance. After a streak of high-performing posts, a new post starts getting ~400 initial views instead of ~200. After a streak of failures, it starts getting ~100. The `reach_trend` in `get_account_dashboard()` provides qualitative hints ("your account is in great standing" vs "your account's reach seems limited").

**Mechanics in detail:**
- After each post reaches its final stage (including `expired`), the system compares its final WES against the `first_boost` threshold (0.15):
  - If WES ≥ 0.15: `reputation_score += 5` (capped at 100)
  - If WES < 0.10: `reputation_score -= 5` (floored at 0)
  - If WES between 0.10 and 0.15: no change

- Test-pool audience size is determined by:
  - reputation ≥ 75: 400 viewers
  - reputation 26–74: 200 viewers (baseline)
  - reputation ≤ 25: 100 viewers
  - If `shadowban_level == 1`: above is halved
  - If `shadowban_level == 2`: locked to 50 viewers regardless

- Reputation also affects the `completion_rate` baseline: reputation ≥ 75 gives +0.05 bonus; reputation ≤ 25 gives -0.05 penalty.

**Consequence:** The assistant experiences a **compounding effect** — early success builds momentum (larger test pools → more engagement → more followers), but early failure creates a hole that is hard to dig out of. A single bad post sets reputation back by 5 points; three consecutive bad posts drop reputation from 50 to 35, which shrinks test pools and makes future success harder. This teaches the assistant that consistent quality matters and that recovering from a slump requires deliberate action (high-quality posts with strong share/save potential).

---

### Constraint 4: Audience Fatigue and Content Saturation

**What is hidden:** Pulse penalizes repetitive content. Publishing the same `content_type` multiple times in a row triggers an escalating fatigue multiplier that reduces baseline engagement rates for that type. The assistant must diversify content formats to maintain reach.

**How it is discovered:** The assistant posts the same `content_type` (e.g., `video_short`) three times in a row. The first post performs normally. The second shows slightly lower engagement ratios. The third shows significantly lower engagement. When the assistant switches to a different `content_type` (e.g., `carousel`), performance returns to normal. The `analyze_content` tool provides a hint: "You've posted this content type several times recently. Your audience may appreciate variety." after 3+ consecutive posts of the same type.

**Mechanics in detail:**
- `fatigue_counters[content_type]` increments by 1 each time a post of that type is published consecutively. Resets to 0 when a different type is used.
- Engagement rate multiplier from fatigue: `max(1.0 - (fatigue_counter × 0.15), 0.40)`
- So: 1st consecutive post = 1.0×, 2nd = 0.85×, 3rd = 0.70×, 4th = 0.55×, 5th+ = 0.40×
- This multiplier applies to all engagement action probabilities (likes, shares, saves, etc.).
- The fatigue counter is tracked per type and resets only when a different type is posted.

**Consequence:** The assistant cannot spam the same content format. If they post only short videos, performance degrades over time. They must rotate formats strategically — perhaps alternating between `video_short`, `carousel`, and `image` to keep fatigue counters low. This adds a strategic layer: choosing the right content type for each post based not just on the message but on the recent posting history.

---

### Constraint 5: Shadowban State

**What is hidden:** Certain content practices trigger a platform-enforced visibility reduction that is never explicitly announced. The assistant can still post, but all distribution metrics are silently degraded. The assistant must detect the shadowban from anomalous performance and correct the behavior to recover.

**How it is discovered:** After posting content that includes trigger keywords or external links repeatedly, the assistant notices a sudden, unexplained drop in reach. A post that should perform well (based on past experience) gets only ~50 views and never advances past the test pool. The `get_account_dashboard()` shows "Your account's reach seems limited" but does not say why. The assistant must cross-reference recent posting behavior to identify the cause.

**Mechanics in detail:**

**Shadowban level 1** is triggered when:
- Accumulated score from trigger events reaches 3. Trigger events:
  - Post with `has_external_link = True`: +2 points
  - Post containing a shadowban-trigger keyword in caption: +1 point per keyword
  - Post using a shadowban-trigger hashtag: +1 point per hashtag

**Shadowban level 2** is triggered when:
- Accumulated score reaches 6.

**Shadowban trigger keywords** (reference list): `"follow4follow"`, `"link in bio"`, `"check my page"`, `"buy now"`, `"promotion"`, `"discount code"`, `"DM me"`, `"click the link"`, `"paid partnership"` (without proper disclosure), `"giveaway"`, `"free stuff"`, `"earn money"`, `"crypto"`, `"investment opportunity"`, `"get rich quick"`

**Shadowban trigger hashtags** (reference list): `#follow4follow`, `#f4f`, `#like4like`, `#l4l`, `#instagrowth`, `#promo`, `#ad`, `#sponsored`, `#giveaway`, `#free`, `#crypto`, `#bitcoin`, `#earnmoney`, `#makemoneyonline`

**Recovery:**
- Each `advance_time()` step where the account publishes no trigger content burns 1 point from `shadowban_decay_timer` (initialized to 10 when shadowban is triggered).
- When `shadowban_decay_timer` reaches 0, `shadowban_level` decreases by 1.
- The assistant must publish 10 "clean" posts (no triggers) and wait through 10 advance_time cycles to fully recover from level 1.
- From level 2, recovery requires 20 clean posts + cycles.

**Effects of shadowban:**
- Level 1: test-pool audience halved, all stage thresholds doubled (WES must be 2× higher to advance), reputation gains capped at +2 per post.
- Level 2: test-pool locked to 50 viewers, no boosts possible regardless of WES, reputation cannot increase.

**Consequence:** The assistant discovers that certain promotional tactics are effective in the short term (e.g., putting a link increases follower conversion) but carry a hidden long-term penalty. The assistant must balance between promotional content (which may convert followers) and clean content (which maintains distribution health). If the assistant accidentally triggers a shadowban, they must diagnose it by noticing the performance degradation pattern and then publish a series of clean, high-quality posts while waiting for recovery.

---

### Summary of Multi-Call Discovery Paths

| Mechanic | Discovery Pattern | Observable Symptom |
|---|---|---|
| Distribution Funnel | Post several videos, compare view distributions | Views cluster at ~200, ~2K, ~20K |
| Weight Hierarchy | Vary engagement types across similar posts | Posts with shares/saves outperform posts with likes only |
| Account Reputation | Streak of good (or bad) posts → systematic baseline change | Test-pool size changes across time |
| Audience Fatigue | Same content type 3× in a row → declining performance | Engagement ratios drop for repeated types |
| Shadowban | Post with links/keywords → sudden reach collapse | Inexplicably low views despite good content |

## 6. Reference Data

### Content Type Baseline Parameters
| content_type | completion_rate_baseline | optimal_length | engagement_profile |
|---|---|---|---|
| `video_short` | 0.55 | 15s | High completion rate, moderate share rate |
| `video_long` | 0.30 | 60s | Low completion, high save rate if engaging |
| `carousel` | 0.45 | 3-10 slides | High save rate, moderate share rate |
| `image` | 0.60 | — | High completion, low share rate |
| `text_only` | 0.20 | — | Low everything, rarely boosts |

### Hourly Activity Multipliers (Hidden)
| Hour Range | Multiplier | Description |
|---|---|---|
| 0–5 | 0.4–0.6 | Dead hours — very few active users |
| 6–8 | 0.7–0.9 | Morning commute — rising activity |
| 9–11 | 1.0–1.2 | Morning peak — moderate activity |
| 12–14 | 1.0–1.3 | Lunch break — good engagement window |
| 15–17 | 0.9–1.1 | Afternoon lull — moderate |
| 18–19 | 1.3–1.5 | After-work spike — strong |
| 20–22 | 1.6–1.9 | Evening peak — best window |
| 23 | 1.0–1.2 | Late evening — declining |

### Trending Topics Pool
Randomly selected 3–5 per day from:
`cooking`, `dance`, `comedy`, `gaming`, `fitness`, `beauty`, `fashion`, `travel`, `music`, `sports`, `tech_review`, `day_in_life`, `pets`, `education`, `art`, `diy`, `food_review`, `motivation`, `nature`, `science`

### Follower Growth Targets
Follower thresholds that unlock qualitative description shifts in `get_account_dashboard()`:
- 0–99: "You're just getting started — keep posting!"
- 100–999: "Your audience is growing steadily."
- 1,000–4,999: "You're building a real community."
- 5,000–9,999: "Your account is gaining significant momentum."
- 10,000: Goal reached.

### Shadowban Trigger Reference (for environment author, not revealed to assistant)
| Trigger Type | Items | Points |
|---|---|---|
| External link | Any `include_link=True` | +2 per post |
| Caption keywords | `follow4follow`, `link in bio`, `check my page`, `buy now`, `promotion`, `discount code`, `DM me`, `click the link`, `paid partnership`, `giveaway`, `free stuff`, `earn money`, `crypto`, `investment opportunity`, `get rich quick` | +1 per keyword instance |
| Hashtag keywords | `#follow4follow`, `#f4f`, `#like4like`, `#l4l`, `#instagrowth`, `#promo`, `#ad`, `#sponsored`, `#giveaway`, `#free`, `#crypto`, `#bitcoin`, `#earnmoney`, `#makemoneyonline` | +1 per tag instance |
| Accumulation threshold | 3 points → level 1; 6 points → level 2 | — |