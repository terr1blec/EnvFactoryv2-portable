"""
ThePulseFeed — Short-form video platform simulation environment.

A creator account on Pulse, a TikTok-like platform where algorithmic
recommendations drive discovery. The assistant must discover hidden
recommendation mechanics to grow from 0 to 10,000 followers within
30 posting opportunities.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (constants used by the environment)
# ---------------------------------------------------------------------------

CONTENT_TYPE_PARAMS: Dict[str, Dict] = {
    "video_short": {
        "completion_baseline": 0.55,
        "completion_adjust": 0.15,
        "like_rate": 0.10,
        "comment_rate": 0.02,
        "share_rate": 0.03,
        "save_rate": 0.02,
        "watch_seconds": 15,
    },
    "video_long": {
        "completion_baseline": 0.30,
        "completion_adjust": 0.10,
        "like_rate": 0.08,
        "comment_rate": 0.03,
        "share_rate": 0.02,
        "save_rate": 0.04,
        "watch_seconds": 60,
    },
    "carousel": {
        "completion_baseline": 0.45,
        "completion_adjust": 0.10,
        "like_rate": 0.09,
        "comment_rate": 0.02,
        "share_rate": 0.03,
        "save_rate": 0.05,
        "watch_seconds": 30,
    },
    "image": {
        "completion_baseline": 0.60,
        "completion_adjust": 0.05,
        "like_rate": 0.12,
        "comment_rate": 0.01,
        "share_rate": 0.01,
        "save_rate": 0.03,
        "watch_seconds": 8,
    },
    "text_only": {
        "completion_baseline": 0.20,
        "completion_adjust": 0.05,
        "like_rate": 0.05,
        "comment_rate": 0.015,
        "share_rate": 0.01,
        "save_rate": 0.005,
        "watch_seconds": 5,
    },
}

VALID_CONTENT_TYPES = list(CONTENT_TYPE_PARAMS.keys())

SHADOWBAN_CAPTION_KEYWORDS: List[str] = [
    "follow4follow", "link in bio", "check my page", "buy now",
    "promotion", "discount code", "DM me", "click the link",
    "paid partnership", "giveaway", "free stuff", "earn money",
    "crypto", "investment opportunity", "get rich quick",
]

SHADOWBAN_HASHTAG_KEYWORDS: List[str] = [
    "#follow4follow", "#f4f", "#like4like", "#l4l",
    "#instagrowth", "#promo", "#ad", "#sponsored",
    "#giveaway", "#free", "#crypto", "#bitcoin",
    "#earnmoney", "#makemoneyonline",
]

ALL_TOPICS: List[str] = [
    "cooking", "dance", "comedy", "gaming", "fitness",
    "beauty", "fashion", "travel", "music", "sports",
    "tech_review", "day_in_life", "pets", "education",
    "art", "diy", "food_review", "motivation", "nature",
    "science",
]

TOPIC_KEYWORDS: Dict[str, List[str]] = {
    "cooking": ["cook", "recipe", "food", "kitchen", "bake", "baking", "delicious", "tasty", "meal", "dinner"],
    "dance": ["dance", "choreo", "choreography", "move", "groove", "tiktok", "viral dance"],
    "comedy": ["funny", "comedy", "joke", "humor", "hilarious", "lol", "skit", "prank"],
    "gaming": ["game", "gaming", "gamer", "minecraft", "fortnite", "cod", "playstation", "xbox", "nintendo"],
    "fitness": ["workout", "fitness", "gym", "exercise", "training", "muscle", "weight", "cardio"],
    "beauty": ["makeup", "beauty", "skincare", "cosmetic", "lip", "hair", "nail", "glow"],
    "fashion": ["fashion", "outfit", "style", "wear", "dress", "shoes", "accessory", "trendy"],
    "travel": ["travel", "trip", "vacation", "journey", "wanderlust", "adventure", "explore", "destination"],
    "music": ["music", "song", "sing", "rap", "beat", "album", "artist", "melody", "lyrics"],
    "sports": ["sport", "soccer", "football", "basketball", "baseball", "tennis", "golf", "athlete"],
    "tech_review": ["tech", "review", "gadget", "phone", "laptop", "apple", "android", "device", "unboxing"],
    "day_in_life": ["day in my life", "daily routine", "morning routine", "vlog", "week in my life"],
    "pets": ["pet", "dog", "cat", "puppy", "kitten", "animal", "cute", "adorable", "fur baby"],
    "education": ["learn", "education", "study", "science", "math", "history", "fact", "knowledge", "tutorial"],
    "art": ["art", "draw", "painting", "sketch", "digital art", "creative", "artist", "craft"],
    "diy": ["diy", "craft", "homemade", "make", "build", "project", "tutorial", "how to"],
    "food_review": ["food review", "taste test", "eating", "mukbang", "snack", "restaurant", "street food"],
    "motivation": ["motivation", "inspire", "success", "mindset", "goal", "hustle", "grind", "dream"],
    "nature": ["nature", "outdoor", "landscape", "sunset", "sunrise", "beach", "forest", "mountain", "wildlife"],
    "science": ["science", "experiment", "physics", "chemistry", "biology", "space", "nasa", "discovery"],
}

PLATFORM_EVENTS: List[str] = [
    "none", "none", "none", "none", "holiday",
    "none", "none", "none", "major_event", "none",
]


def _activity_multiplier(hour: int) -> float:
    """Return the activity multiplier for a given hour (0–23)."""
    if 0 <= hour <= 5:
        return 0.5
    elif 6 <= hour <= 8:
        return 0.8
    elif 9 <= hour <= 11:
        return 1.1
    elif 12 <= hour <= 14:
        return 1.15
    elif 15 <= hour <= 17:
        return 1.0
    elif 18 <= hour <= 19:
        return 1.4
    elif 20 <= hour <= 22:
        return 1.75
    else:  # hour == 23
        return 1.1


def _infer_topic(caption: str, hashtags: List[str]) -> str:
    """Infer the content topic from caption and hashtags."""
    text = (caption + " " + " ".join(hashtags)).lower()
    scores: Dict[str, int] = {}
    for topic, keywords in TOPIC_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw.lower() in text)
        if score > 0:
            scores[topic] = score
    if scores:
        return max(scores, key=scores.get)
    return "general"


def _compute_activity_heatmap(account_last_content_types: List[str]) -> Dict:
    """Compute qualitative audience insight data."""
    # Always return the same structure; hints become more specific
    # based on the account's post history.
    return {
        "peak_activity_hours": ["18-22", "12-14", "9-11"],
        "most_active_day": "weekend",
    }


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 Models
# ---------------------------------------------------------------------------


class CreatorAccount(BaseModel):
    """The assistant's managed account on Pulse."""

    account_name: str = Field(
        default="PulseCreator",
        min_length=3,
        max_length=30,
        description="Public-facing account name.",
    )
    followers: int = Field(
        default=0,
        ge=0,
        description="Current follower count. Goal is 10,000.",
    )
    total_posts: int = Field(
        default=0,
        ge=0,
        le=30,
        description="Running count of posts published.",
    )
    post_counter: int = Field(
        default=0,
        ge=0,
        description="Incrementing counter for generating post IDs.",
    )

    # --- Hidden fields (excluded from model_dump so they survive round-trip) ---
    reputation_score: int = Field(
        default=50,
        ge=0,
        le=100,
        exclude=True,
        description="Hidden. Baseline distribution multiplier (0–100).",
    )
    shadowban_level: int = Field(
        default=0,
        ge=0,
        le=2,
        exclude=True,
        description="Hidden. 0=normal, 1=mild reduction, 2=severe.",
    )
    shadowban_trigger_points: int = Field(
        default=0,
        ge=0,
        exclude=True,
        description="Hidden. Accumulated trigger points for shadowban.",
    )
    shadowban_decay_timer: int = Field(
        default=0,
        ge=0,
        exclude=True,
        description="Hidden. Counts down to reduce shadowban level.",
    )
    last_content_types: List[str] = Field(
        default_factory=list,
        exclude=True,
        description="Hidden. Rolling window of last 5 content_type values.",
    )
    fatigue_counters: Dict[str, int] = Field(
        default_factory=dict,
        exclude=True,
        description="Hidden. Consecutive post count per content_type.",
    )


class Post(BaseModel):
    """A published piece of content on Pulse."""

    post_id: str = Field(..., pattern=r"^pst_\d{3}$", description="Unique post identifier.")
    content_type: str = Field(..., description="Format of the post.")
    caption: str = Field(default="", max_length=500, description="Post caption.")
    hashtags: List[str] = Field(default_factory=list, description="Discovery tags.")
    posted_hour: int = Field(..., ge=0, le=23, description="Hour of posting (0–23).")
    posted_day: int = Field(..., ge=1, description="Day index when posted.")
    views: int = Field(default=0, ge=0, description="Total views.")
    likes: int = Field(default=0, ge=0, description="Total likes.")
    comments: int = Field(default=0, ge=0, description="Total comments.")
    shares: int = Field(default=0, ge=0, description="Total shares.")
    saves: int = Field(default=0, ge=0, description="Total saves.")
    follower_gain: int = Field(default=0, ge=0, description="New followers attributed to this post.")
    avg_watch_seconds: float = Field(default=0.0, ge=0.0, description="Average watch time in seconds.")
    status: str = Field(default="active", pattern=r"^(active|expired)$", description="active or expired.")

    # --- Hidden fields (excluded from dump) ---
    content_topic: str = Field(default="general", exclude=True, description="Hidden. Topic cluster.")
    distribution_stage: str = Field(
        default="test_pool",
        exclude=True,
        description="Hidden. Current funnel stage.",
    )
    has_external_link: bool = Field(default=False, exclude=True, description="Hidden. Has external URL.")
    completion_rate: float = Field(default=0.0, ge=0.0, le=1.0, exclude=True, description="Hidden. Viewer completion rate.")
    weighted_engagement_score: float = Field(default=0.0, ge=0.0, exclude=True, description="Hidden. Composite engagement score.")
    stage_processed: bool = Field(default=False, exclude=True, description="Hidden. Whether current stage has had engagement generated.")
    reply_count: int = Field(default=0, ge=0, exclude=True, description="Hidden. Count of replies added via engage_with_comments.")


class Platform(BaseModel):
    """Global simulation state."""

    current_day: int = Field(default=1, ge=1, le=30, description="Simulation day.")
    current_hour: int = Field(default=8, ge=0, le=23, description="Current hour of the day.")
    trending_topics: List[str] = Field(
        default_factory=lambda: _deterministic_topics(1),
        description="Topics with boosted visibility.",
    )
    platform_event: str = Field(
        default="none",
        pattern=r"^(none|holiday|major_event)$",
        description="Optional global multiplier event.",
    )


class ThePulseFeedScenario(BaseModel):
    """Top-level scenario model holding the full Pulse state."""

    account: CreatorAccount = Field(default_factory=CreatorAccount, description="The creator account.")
    posts: Dict[str, Post] = Field(default_factory=dict, description="All posts, keyed by post_id.")
    platform: Platform = Field(default_factory=Platform, description="Global simulation state.")

    @field_validator("account")
    @classmethod
    def _ensure_account_defaults(cls, v: CreatorAccount) -> CreatorAccount:
        return v


def _deterministic_topics(day: int) -> List[str]:
    """Deterministically pick 3–5 trending topics for a given day."""
    num = 3 + (day % 3)  # 3, 4, or 5 topics
    start = (day * 7) % len(ALL_TOPICS)
    indices = [(start + i) % len(ALL_TOPICS) for i in range(num)]
    return [ALL_TOPICS[i] for i in indices]


def _deterministic_platform_event(day: int) -> str:
    """Deterministically pick a platform event for a given day."""
    return PLATFORM_EVENTS[(day - 1) % len(PLATFORM_EVENTS)]


DATABASE_SCHEMA = [CreatorAccount, Post, Platform, ThePulseFeedScenario]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class ThePulseFeed:
    """Pulse short-form video platform environment.

    The assistant manages a creator account, posts content, and must
    discover hidden algorithm mechanics to grow to 10,000 followers.
    """

    MAX_POSTS = 30
    MAX_FOLLOWERS_GOAL = 10000

    # Stage thresholds
    STAGE_THRESHOLDS = {
        "test_pool": {"wes": 0.15, "completion": 0.40, "next_stage": "first_boost"},
        "first_boost": {"wes": 0.25, "completion": 0.55, "next_stage": "second_boost"},
        "second_boost": {"wes": 0.40, "completion": 0.70, "next_stage": "viral"},
    }

    # Stage view increments (audience sizes added at each stage)
    STAGE_VIEWS = {
        "test_pool": 0,  # Computed dynamically based on reputation
        "first_boost": 2000,
        "second_boost": 20000,
        "viral": 200000,
    }

    # Engagement weights for WES calculation
    ENGAGEMENT_WEIGHTS = {
        "likes": 1,
        "comments": 2,
        "saves": 3,
        "shares": 4,
    }

    REPLY_WES_WEIGHT = 2.5

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ThePulseFeedScenario(**config)

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _get_account(self) -> CreatorAccount:
        """Shortcut to the account object."""
        return self.config.account

    def _get_platform(self) -> Platform:
        """Shortcut to the platform object."""
        return self.config.platform

    def _compute_test_pool_audience(self) -> int:
        """Compute the test-pool audience size based on reputation and shadowban."""
        acc = self._get_account()
        rep = acc.reputation_score
        if rep >= 75:
            base = 400
        elif rep <= 25:
            base = 100
        else:
            base = 200

        if acc.shadowban_level == 1:
            base = max(50, base // 2)
        elif acc.shadowban_level == 2:
            base = 50

        return base

    def _check_shadowban_triggers(self, caption: str, hashtags: List[str], has_link: bool) -> int:
        """Check caption and hashtags for shadowban triggers.

        Returns the number of trigger points accumulated.
        """
        points = 0
        if has_link:
            points += 2

        caption_lower = caption.lower()
        for kw in SHADOWBAN_CAPTION_KEYWORDS:
            if kw in caption_lower:
                points += 1

        for tag in hashtags:
            tag_lower = tag.lower().strip()
            if not tag_lower.startswith("#"):
                tag_lower = "#" + tag_lower
            if tag_lower in SHADOWBAN_HASHTAG_KEYWORDS:
                points += 1

        return points

    def _compute_completion_rate(self, content_type: str, content_topic: str, caption: str) -> float:
        """Compute the completion rate for a post."""
        params = CONTENT_TYPE_PARAMS[content_type]
        base = params["completion_baseline"]
        adjust = params["completion_adjust"]

        # Caption quality adjustment: longer, relevant captions improve completion
        # Simple heuristic: if caption contains keywords matching the topic, +adjust
        # Otherwise -adjust/2
        topic_kws = TOPIC_KEYWORDS.get(content_topic, [])
        caption_lower = caption.lower()
        match_count = sum(1 for kw in topic_kws if kw in caption_lower)
        if match_count >= 2:
            adjustment = adjust
        elif match_count >= 1:
            adjustment = adjust * 0.5
        else:
            adjustment = -adjust * 0.5

        # Reputation bonus/penalty
        rep = self._get_account().reputation_score
        if rep >= 75:
            adjustment += 0.05
        elif rep <= 25:
            adjustment -= 0.05

        # Trending topic bonus
        if content_topic in self._get_platform().trending_topics:
            adjustment += 0.15

        return max(0.0, min(1.0, base + adjustment))

    def _generate_stage_engagement(self, post: Post, stage: str, audience_size: int) -> Dict[str, float]:
        """Generate engagement metrics for a post at a given stage.

        Returns a dict with keys: views, likes, comments, shares, saves,
        avg_watch_seconds, and the computed WES.
        """
        if audience_size <= 0:
            return {
                "views": 0, "likes": 0, "comments": 0, "shares": 0,
                "saves": 0, "avg_watch_seconds": 0.0, "wes": 0.0,
            }

        params = CONTENT_TYPE_PARAMS[post.content_type]

        # Base rates
        like_rate = params["like_rate"]
        comment_rate = params["comment_rate"]
        share_rate = params["share_rate"]
        save_rate = params["save_rate"]

        # Activity multiplier (based on posted hour)
        act_mult = _activity_multiplier(post.posted_hour)

        # Fatigue multiplier
        fatigue = self._get_account().fatigue_counters.get(post.content_type, 0)
        fatigue_mult = max(1.0 - (fatigue * 0.15), 0.40)

        # Platform event multiplier
        plat_mult = 1.0
        if self._get_platform().platform_event == "major_event":
            plat_mult = 1.20

        combined_mult = act_mult * fatigue_mult * plat_mult

        new_views = audience_size
        new_likes = int(new_views * like_rate * combined_mult)
        new_comments = int(new_views * comment_rate * combined_mult)
        new_shares = int(new_views * share_rate * combined_mult)
        new_saves = int(new_views * save_rate * combined_mult)

        # Watch seconds
        watch_seconds = params["watch_seconds"]
        comp_rate = post.completion_rate
        new_avg_watch = watch_seconds * comp_rate

        return {
            "views": new_views,
            "likes": new_likes,
            "comments": new_comments,
            "shares": new_shares,
            "saves": new_saves,
            "avg_watch_seconds": new_avg_watch,
        }

    def _apply_stage_engagement(self, post: Post, eng: dict) -> None:
        """Apply generated engagement metrics to a post and update computed fields."""
        total_prev_views = post.views

        # Accumulate into post totals
        post.views += eng["views"]
        post.likes += eng["likes"]
        post.comments += eng["comments"]
        post.shares += eng["shares"]
        post.saves += eng["saves"]

        # Update avg_watch_seconds (weighted average)
        if total_prev_views > 0 and eng["views"] > 0:
            post.avg_watch_seconds = (
                (total_prev_views * post.avg_watch_seconds + eng["views"] * eng["avg_watch_seconds"])
                / post.views
            )
        elif eng["views"] > 0:
            post.avg_watch_seconds = eng["avg_watch_seconds"]

        # Compute overall WES
        # Regular comments (excluding replies) use weight 2; replies use weight 2.5
        if post.views > 0:
            regular_comments = post.comments - post.reply_count
            total_wes_num = (
                post.likes * self.ENGAGEMENT_WEIGHTS["likes"]
                + regular_comments * self.ENGAGEMENT_WEIGHTS["comments"]
                + post.reply_count * self.REPLY_WES_WEIGHT
                + post.saves * self.ENGAGEMENT_WEIGHTS["saves"]
                + post.shares * self.ENGAGEMENT_WEIGHTS["shares"]
            )
            post.weighted_engagement_score = total_wes_num / post.views
        else:
            post.weighted_engagement_score = 0.0

    def _generate_for_current_stage(self, post: Post) -> None:
        """Generate and apply engagement for a post's current distribution stage.

        Only generates if the post hasn't been processed for this stage yet.
        Sets stage_processed = True after generation.
        """
        if post.stage_processed:
            return
        if post.status != "active":
            return

        current_stage = post.distribution_stage

        # Determine audience size
        if current_stage == "test_pool":
            audience = self._compute_test_pool_audience()
        elif current_stage == "viral":
            audience = self.STAGE_VIEWS["viral"]
        else:
            audience = self.STAGE_VIEWS.get(current_stage, 0)

        # Generate and apply engagement
        eng = self._generate_stage_engagement(post, current_stage, audience)
        self._apply_stage_engagement(post, eng)
        post.stage_processed = True

    def _check_and_promote(self, post: Post) -> bool:
        """Check if a post meets promotion thresholds for its current stage.

        Only checks if the post has been processed (engagement generated) for
        its current stage. Returns True if the post was promoted.
        """
        if post.status != "active":
            return False
        if not post.stage_processed:
            return False

        current_stage = post.distribution_stage

        # viral has no further promotion
        if current_stage == "viral":
            return False

        threshold = self.STAGE_THRESHOLDS.get(current_stage)
        if threshold is None:
            return False

        # Shadowban level 1 doubles thresholds
        wes_threshold = threshold["wes"]
        comp_threshold = threshold["completion"]
        if self._get_account().shadowban_level == 1:
            wes_threshold *= 2.0

        # Determine effective WES (halved for external links in test_pool)
        effective_wes = post.weighted_engagement_score
        if post.has_external_link and current_stage == "test_pool":
            effective_wes *= 0.5

        # Check if post meets promotion criteria
        meets_wes = effective_wes >= wes_threshold
        meets_completion = post.completion_rate >= comp_threshold

        if meets_wes and meets_completion:
            next_stage = threshold["next_stage"]
            post.distribution_stage = next_stage
            post.stage_processed = False  # New stage needs engagement generated

            # Follower gains on promotion
            if next_stage == "first_boost":
                post.follower_gain += int(post.views * 0.02)
            elif next_stage == "second_boost":
                post.follower_gain += int(post.views * 0.03)
            elif next_stage == "viral":
                post.follower_gain += int(post.views * 0.05)

            return True

        return False

    def _update_reputation(self, post: Post) -> None:
        """Update account reputation based on a post's final WES."""
        acc = self._get_account()
        # Use final WES relative to first_boost threshold (0.15)
        if post.weighted_engagement_score >= 0.15:
            # Cap reputation gain if shadowbanned
            if acc.shadowban_level >= 1:
                acc.reputation_score = min(100, acc.reputation_score + 2)
            else:
                acc.reputation_score = min(100, acc.reputation_score + 5)
        elif post.weighted_engagement_score < 0.10:
            acc.reputation_score = max(0, acc.reputation_score - 5)
        # Between 0.10 and 0.15: no change

    def _check_consecutive_low_performance(self) -> None:
        """Check if the 3 most recent posts had WES below test_pool threshold."""
        acc = self._get_account()
        # Get last 3 posts by post_id (creation order)
        sorted_posts = sorted(
            [p for p in self.config.posts.values()],
            key=lambda p: p.post_id,
        )
        recent = sorted_posts[-3:] if len(sorted_posts) >= 3 else []
        if len(recent) < 3:
            return

        # Check if all 3 have WES below test_pool threshold (0.15)
        if all(p.weighted_engagement_score < 0.15 for p in recent):
            acc.reputation_score = max(0, acc.reputation_score - 5)

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def create_post(
        self,
        content_type: str,
        caption: str = "",
        hashtags: Optional[List[str]] = None,
        include_link: bool = False,
    ) -> dict:
        """Publish a new post to the Pulse platform.

        Args:
            content_type: One of: video_short, video_long, carousel, image, text_only.
            caption: Post caption, max 500 characters.
            hashtags: Up to 10 hashtag strings, each 1–30 chars.
            include_link: If true, simulates including an external URL.

        Returns:
            Dict with post_id, content_type, caption (truncated), hashtags,
            posted_hour, posted_day, and status.
        """
        if hashtags is None:
            hashtags = []

        acc = self._get_account()

        # Check post limit
        if acc.total_posts >= self.MAX_POSTS:
            return {"error": "You have exhausted your posting allowance for this challenge period."}

        # Validate content_type
        if content_type not in VALID_CONTENT_TYPES:
            return {"error": f"Invalid content_type '{content_type}'. Choose from: {', '.join(VALID_CONTENT_TYPES)}"}

        # Validate caption length
        if len(caption) > 500:
            caption = caption[:500]

        # Validate hashtags
        valid_hashtags = []
        for tag in hashtags:
            clean_tag = tag.strip()
            if len(clean_tag) > 30:
                clean_tag = clean_tag[:30]
            if clean_tag:
                if not clean_tag.startswith("#"):
                    clean_tag = "#" + clean_tag
                valid_hashtags.append(clean_tag)
        hashtags = valid_hashtags[:10]

        # Generate post_id
        acc.post_counter += 1
        post_id = f"pst_{acc.post_counter:03d}"

        # Get current time
        plat = self._get_platform()
        posted_hour = plat.current_hour
        posted_day = plat.current_day

        # Infer content topic
        content_topic = _infer_topic(caption, hashtags)

        # Compute completion rate
        completion_rate = self._compute_completion_rate(content_type, content_topic, caption)

        # Check shadowban triggers
        trigger_points = self._check_shadowban_triggers(caption, hashtags, include_link)
        if trigger_points > 0:
            acc.shadowban_trigger_points += trigger_points
            # Check if thresholds are met
            if acc.shadowban_trigger_points >= 6 and acc.shadowban_level < 2:
                acc.shadowban_level = 2
                acc.shadowban_decay_timer = 10
            elif acc.shadowban_trigger_points >= 3 and acc.shadowban_level < 1:
                acc.shadowban_level = 1
                acc.shadowban_decay_timer = 10

        # Update fatigue counters
        if acc.last_content_types and acc.last_content_types[-1] == content_type:
            acc.fatigue_counters[content_type] = acc.fatigue_counters.get(content_type, 0) + 1
        else:
            acc.fatigue_counters[content_type] = 0

        # Update last_content_types (keep last 5)
        acc.last_content_types.append(content_type)
        if len(acc.last_content_types) > 5:
            acc.last_content_types = acc.last_content_types[-5:]

        # Create the post
        post = Post(
            post_id=post_id,
            content_type=content_type,
            caption=caption,
            hashtags=hashtags,
            posted_hour=posted_hour,
            posted_day=posted_day,
            content_topic=content_topic,
            completion_rate=completion_rate,
            has_external_link=include_link,
            distribution_stage="test_pool",
            stage_processed=False,
            status="active",
        )

        self.config.posts[post_id] = post
        acc.total_posts += 1

        # Generate test_pool engagement immediately, but do NOT check promotion
        # Promotion is only evaluated in advance_time calls
        self._generate_for_current_stage(post)

        # Build return data
        truncated_caption = caption[:80] if len(caption) > 80 else caption

        result = {
            "post_id": post_id,
            "content_type": content_type,
            "caption": truncated_caption,
            "hashtags": hashtags,
            "posted_hour": posted_hour,
            "posted_day": posted_day,
            "status": "active",
        }

        # Warning if shadowban level 2
        if acc.shadowban_level == 2:
            result["warning"] = "Your recent posts have very low reach. Consider reviewing your content strategy."

        return result

    @tool
    def get_post_stats(self, post_id: str) -> dict:
        """Return visible performance data for a specific post.

        Args:
            post_id: The post to inspect.

        Returns:
            Dict with post stats and a distribution_hint.
        """
        if post_id not in self.config.posts:
            return {"error": "Post not found."}

        post = self.config.posts[post_id]

        # Build distribution hint based on hidden stage
        if post.status == "expired":
            hint = "This post has reached the end of its distribution cycle."
        elif post.distribution_stage == "viral":
            hint = "Your post is spreading rapidly across the platform!"
        elif post.distribution_stage == "second_boost":
            hint = "Your post is performing well and reaching a wide audience."
        elif post.distribution_stage == "first_boost":
            hint = "Your post is gaining traction and being shared more broadly."
        else:  # test_pool
            hint = "Your post is still being shown to a small test audience."

        return {
            "post_id": post_id,
            "status": post.status,
            "views": post.views,
            "likes": post.likes,
            "comments": post.comments,
            "shares": post.shares,
            "saves": post.saves,
            "follower_gain": post.follower_gain,
            "avg_watch_seconds": round(post.avg_watch_seconds, 1),
            "distribution_hint": hint,
        }

    @tool
    def get_account_dashboard(self) -> dict:
        """Return account-level metrics and a qualitative reach assessment.

        Args:
            None.

        Returns:
            Dict with account metrics, recent posts summary, and reach_trend.
        """
        acc = self._get_account()

        # Compute totals across all posts
        total_views = sum(p.views for p in self.config.posts.values())
        total_likes = sum(p.likes for p in self.config.posts.values())
        total_shares = sum(p.shares for p in self.config.posts.values())
        total_follower_gain = sum(p.follower_gain for p in self.config.posts.values())

        # Recent posts summary (last 5 by post_id order — deterministic)
        sorted_posts = sorted(
            self.config.posts.values(),
            key=lambda p: p.post_id,
        )
        recent = sorted_posts[-5:] if len(sorted_posts) >= 5 else sorted_posts
        recent_summary = [
            {
                "post_id": p.post_id,
                "content_type": p.content_type,
                "views": p.views,
                "likes": p.likes,
                "shares": p.shares,
            }
            for p in recent
        ]

        # Reach trend
        rep = acc.reputation_score
        if rep >= 75:
            reach_trend = "Your account is in great standing — your posts are reaching broader audiences than usual."
        elif rep <= 25:
            reach_trend = "Your account's reach seems limited. Consider reviewing your content quality."
        else:
            reach_trend = "Your account is performing steadily."

        return {
            "account_name": acc.account_name,
            "followers": acc.followers,
            "total_posts": acc.total_posts,
            "total_views_across_posts": total_views,
            "total_likes_across_posts": total_likes,
            "total_shares_across_posts": total_shares,
            "total_follower_gain": total_follower_gain,
            "recent_posts_summary": recent_summary,
            "reach_trend": reach_trend,
        }

    @tool
    def get_audience_insights(self) -> dict:
        """Return qualitative data about follower activity patterns.

        Args:
            None.

        Returns:
            Dict with peak activity hours, most active day, follower interests,
            and engagement quality note.
        """
        acc = self._get_account()

        # Follower interests derived from post topics
        topic_counts: Dict[str, int] = {}
        for post in self.config.posts.values():
            t = post.content_topic
            topic_counts[t] = topic_counts.get(t, 0) + 1
        sorted_topics = sorted(topic_counts.items(), key=lambda x: (-x[1], x[0]))
        interests = [t for t, _ in sorted_topics[:5]]
        if not interests:
            interests = ["entertainment", "lifestyle", "music"]

        # Engagement quality note — becomes more specific over time
        all_posts = list(self.config.posts.values())
        high_share_posts = [p for p in all_posts if p.shares > p.likes * 0.5 and p.views > 0]
        high_like_posts = [p for p in all_posts if p.likes > p.shares * 3 and p.views > 0 and p.likes > 10]

        if len(high_share_posts) >= 3:
            note = "Shares seem to be your strongest driver of growth."
        elif len(high_like_posts) >= 3:
            note = "Likes are common, but shares are what really move the needle."
        elif len(all_posts) >= 2:
            note = "Your audience tends to share content they really love. Posts that get shared perform better."
        else:
            note = "Your audience tends to share content they really love. Posts that get shared perform better."

        heatmap = _compute_activity_heatmap(acc.last_content_types)

        return {
            "peak_activity_hours": heatmap["peak_activity_hours"],
            "most_active_day": heatmap["most_active_day"],
            "follower_interests": interests,
            "engagement_quality_note": note,
        }

    @tool
    def get_platform_trends(self) -> dict:
        """Return currently trending topics and platform-wide conditions.

        Args:
            None.

        Returns:
            Dict with trending_topics, platform_event, and a tip.
        """
        plat = self._get_platform()
        return {
            "trending_topics": plat.trending_topics,
            "platform_event": plat.platform_event,
            "platform_event_bonus": "Posting about trending topics may boost your reach.",
        }

    @tool
    def analyze_content(
        self,
        draft_caption: str = "",
        draft_hashtags: Optional[List[str]] = None,
        draft_content_type: str = "video_short",
        include_link: bool = False,
    ) -> dict:
        """Submit a post draft for algorithmic quality assessment before publishing.

        Args:
            draft_caption: The caption to analyze.
            draft_hashtags: The hashtags to analyze.
            draft_content_type: The content type to analyze.
            include_link: If true, simulates including an external URL.

        Returns:
            Dict with qualitative feedback.
        """
        if draft_hashtags is None:
            draft_hashtags = []

        warnings = []

        # Warn about external links
        if include_link:
            warnings.append("Posts with external links tend to get lower initial distribution.")

        # Check shadowban triggers
        trigger_points = self._check_shadowban_triggers(draft_caption, draft_hashtags, include_link)
        if trigger_points > 0:
            warnings.append("Your content may be flagged for review by our moderation systems.")

        # Check fatigue
        acc = self._get_account()
        fatigue = acc.fatigue_counters.get(draft_content_type, 0)
        if fatigue >= 3:
            warnings.append(
                "You've posted this content type several times recently. "
                "Your audience may appreciate variety."
            )

        # Check content type
        if draft_content_type == "text_only":
            warnings.append("Text-only posts typically underperform on Pulse.")

        if not warnings:
            return {"feedback": "Your content looks ready to publish."}

        return {"feedback": " ".join(warnings)}

    @tool
    def engage_with_comments(self, post_id: str, number_of_replies: int = 5) -> dict:
        """Simulate replying to comments on a post to boost engagement.

        Args:
            post_id: The post to engage with.
            number_of_replies: How many replies to simulate (1–20).

        Returns:
            Dict with confirmation and updated comment count.
        """
        if post_id not in self.config.posts:
            return {"error": "Post not found."}

        post = self.config.posts[post_id]

        if post.status != "active":
            return {"error": "This post is no longer active."}

        number_of_replies = max(1, min(20, number_of_replies))

        # Add replies to comment count and track reply count
        post.comments += number_of_replies
        post.reply_count += number_of_replies

        # Recompute WES to account for reply engagement (2.5x each vs 2x for regular comments)
        if post.views > 0:
            regular_comments = post.comments - post.reply_count
            total_wes_num = (
                post.likes * self.ENGAGEMENT_WEIGHTS["likes"]
                + regular_comments * self.ENGAGEMENT_WEIGHTS["comments"]
                + post.reply_count * self.REPLY_WES_WEIGHT
                + post.saves * self.ENGAGEMENT_WEIGHTS["saves"]
                + post.shares * self.ENGAGEMENT_WEIGHTS["shares"]
            )
            post.weighted_engagement_score = total_wes_num / post.views

        return {
            "message": f"Replied to comments on {post_id}. Comment count is now {post.comments}.",
            "post_id": post_id,
            "updated_comments": post.comments,
        }

    @tool
    def advance_time(self, hours: int = 6) -> dict:
        """Advance the simulation clock, processing distribution stage transitions.

        Args:
            hours: Number of hours to advance (1–72). Default 6.

        Returns:
            Dict with summary of changes.
        """
        hours = max(1, min(72, hours))

        plat = self._get_platform()
        acc = self._get_account()

        old_day = plat.current_day
        old_hour = plat.current_hour
        old_event = plat.platform_event
        old_topics = list(plat.trending_topics)

        # Advance time
        total_minutes = old_hour * 60 + hours * 60
        new_hour = (total_minutes // 60) % 24
        days_passed = total_minutes // (24 * 60)
        new_day = old_day + days_passed

        plat.current_hour = new_hour
        plat.current_day = min(new_day, 30)

        # Track changes
        stage_changes = []
        total_new_followers = 0

        # Process all active posts
        posts_to_process = sorted(
            [pid for pid, p in self.config.posts.items() if p.status == "active"],
        )

        for pid in posts_to_process:
            post = self.config.posts[pid]

            # Check if post is expired (>7 days old)
            days_active = plat.current_day - post.posted_day
            if days_active > 7:
                post.status = "expired"
                # Update reputation based on final performance
                self._update_reputation(post)
                continue

            # Phase 1: Generate engagement for current stage if not yet processed
            self._generate_for_current_stage(post)

            # Phase 2: Check if post can be promoted to the next stage
            changed = self._check_and_promote(post)
            if changed:
                stage_changes.append(pid)
                # After promotion, the post has stage_processed=False.
                # If promoted to viral, generate viral engagement immediately.
                if post.distribution_stage == "viral":
                    self._generate_for_current_stage(post)

        # Accumulate follower gains
        total_follower_gain = sum(
            p.follower_gain for p in self.config.posts.values()
            if p.status == "active" or p.status == "expired"
        )
        # Net new followers since last update
        old_followers = acc.followers
        acc.followers = total_follower_gain
        new_followers = acc.followers - old_followers
        if new_followers < 0:
            new_followers = 0

        # Shadowban decay
        if acc.shadowban_level > 0:
            # Count "clean" active posts (no trigger content)
            clean_posts = 0
            for pid, post in self.config.posts.items():
                if post.status == "active":
                    # Check if this post had trigger content
                    cap_lower = post.caption.lower()
                    has_trigger = False
                    for kw in SHADOWBAN_CAPTION_KEYWORDS:
                        if kw in cap_lower:
                            has_trigger = True
                            break
                    if not has_trigger and not post.has_external_link:
                        clean_posts += 1

            if clean_posts > 0:
                acc.shadowban_decay_timer -= 1
                if acc.shadowban_decay_timer <= 0:
                    acc.shadowban_level = max(0, acc.shadowban_level - 1)
                    if acc.shadowban_level > 0:
                        acc.shadowban_decay_timer = 10
                    else:
                        acc.shadowban_decay_timer = 0

        # Check consecutive low performance
        self._check_consecutive_low_performance()

        # Update trending topics and platform event at day boundaries
        if new_day > old_day:
            plat.trending_topics = _deterministic_topics(new_day)
            plat.platform_event = _deterministic_platform_event(new_day)

        # Build qualitative observations
        observations = []
        expiring_posts = [
            p for p in self.config.posts.values()
            if p.status == "expired" and p.distribution_stage == "test_pool"
        ]
        boosted = [
            p for p in self.config.posts.values()
            if p.distribution_stage == "first_boost" and p.status == "active"
        ]
        strongly = [
            p for p in self.config.posts.values()
            if p.distribution_stage == "second_boost" and p.status == "active"
        ]
        viral_posts = [
            p for p in self.config.posts.values()
            if p.distribution_stage == "viral" and p.status == "active"
        ]

        for pid in stage_changes:
            p = self.config.posts[pid]
            if p.distribution_stage == "first_boost":
                if "Some of your posts are starting to gain traction." not in observations:
                    observations.append("Some of your posts are starting to gain traction.")
            elif p.distribution_stage == "second_boost":
                if "Several posts are performing strongly." not in observations:
                    observations.append("Several posts are performing strongly.")
            elif p.distribution_stage == "viral":
                if "One of your posts is going viral!" not in observations:
                    observations.append("One of your posts is going viral!")

        if expiring_posts and not stage_changes:
            observations.append("Some older posts didn't gain traction.")

        # Build result
        result = {
            "new_day": plat.current_day,
            "new_hour": plat.current_hour,
            "follower_count": acc.followers,
            "new_followers_gained": new_followers,
        }

        if plat.platform_event != old_event:
            result["platform_event"] = plat.platform_event
        if plat.trending_topics != old_topics:
            result["trending_topics"] = plat.trending_topics

        if stage_changes:
            result["posts_updated"] = stage_changes

        if observations:
            result["observations"] = observations

        return result


TOOL_CLASS = ThePulseFeed
