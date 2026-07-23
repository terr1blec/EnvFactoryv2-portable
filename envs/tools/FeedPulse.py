"""
FeedPulse: Social Media Feed Algorithm Management Simulation.

A simulation environment where the agent acts as a social media platform's
recommendation algorithm. The agent configures feed weights, injects content,
moderates posts, and must sustain platform health above a target for three
consecutive rounds while navigating hidden dynamics.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 models
# ---------------------------------------------------------------------------

class ContentEngagement(BaseModel):
    """Per-content engagement counters aggregated across all rounds."""
    shares: int = Field(default=0, ge=0, description="Total shares received")
    reactions: int = Field(default=0, ge=0, description="Total reactions (likes etc.)")
    comments: int = Field(default=0, ge=0, description="Total comments")
    unique_viewers: int = Field(default=0, ge=0, description="Distinct users served this content")


class Content(BaseModel):
    """A post on the platform. Created organically or injected by the agent."""
    content_id: str = Field(..., description="Unique identifier (e.g. post_001)")
    author_id: Optional[str] = Field(default=None, description="User who authored this; null if agent-injected")
    topic: str = Field(..., description="Subject domain: tech, politics, entertainment, sports, health, science")
    controversy: float = Field(default=0.5, ge=0.0, le=1.0, description="Divisiveness (0.0–1.0)")
    sentiment: float = Field(default=0.0, ge=-1.0, le=1.0, description="Tone (-1.0 to 1.0)")
    quality: float = Field(default=0.5, ge=0.0, le=1.0, description="Inherent value (0.0–1.0)")
    is_moderated: bool = Field(default=False, description="True after moderate_content call")
    round_created: int = Field(default=0, ge=0, description="Round when this content was created")
    engagement: ContentEngagement = Field(default_factory=ContentEngagement, description="Aggregated engagement counters")
    cascade_depth: int = Field(default=0, ge=0, description="Viral propagation depth (hidden from agent)")
    went_viral: bool = Field(default=False, description="True if crossed 30 shares in a single round")
    round_shares: Dict[int, int] = Field(default={}, description="Per-round share count for viral detection")
    round_views: Dict[int, int] = Field(default={}, description="Per-round unique viewer count for cascade tracking")
    viewer_ids: List[str] = Field(default=[], description="User IDs that have viewed this content (for unique_viewers)")


class User(BaseModel):
    """A platform user with evolving attributes."""
    user_id: str = Field(..., description="Unique identifier (e.g. user_01)")
    interest_topics: List[str] = Field(..., description="Latent content preferences (hidden from agent)")
    polarization: float = Field(default=0.0, ge=-1.0, le=1.0, description="Extremity of views (-1.0 to 1.0)")
    engagement_remaining: int = Field(default=10, ge=0, le=10, description="Per-round attention budget (hidden)")
    is_active: bool = Field(default=True, description="True if user has not churned")
    churn_risk: float = Field(default=0.0, ge=0.0, le=1.0, description="Accumulates toward churn (hidden)")
    feed_last_round: List[str] = Field(default=[], description="Content IDs shown in most recent round")
    moderation_count: int = Field(default=0, ge=0, description="How many times this user's content was moderated")
    engagement_topics_history: Dict[int, List[str]] = Field(
        default={}, description="Round -> topics the user engaged with (for observed_taste)"
    )
    pending_engagement_penalty: int = Field(
        default=0, ge=0, description="Engagement_remaining reduction applied next round from moderation backfire"
    )
    pending_content_penalty_remaining: int = Field(
        default=0, ge=0, description="Number of future content creations still affected by moderation backfire"
    )


class FeedConfig(BaseModel):
    """Algorithm weights the agent sets before each round. Must sum to 1.0."""
    recency_weight: float = Field(default=0.25, ge=0.0, le=1.0, description="Weight for recency")
    popularity_weight: float = Field(default=0.25, ge=0.0, le=1.0, description="Weight for popularity")
    personalization_weight: float = Field(default=0.25, ge=0.0, le=1.0, description="Weight for personalization")
    controversy_weight: float = Field(default=0.25, ge=0.0, le=1.0, description="Weight for controversy")


class PlatformState(BaseModel):
    """Global simulation state and the agent's performance record."""
    round: int = Field(default=0, ge=0, le=50, description="Current simulation round")
    is_active: bool = Field(default=True, description="False after declare_success or call limit reached")
    total_calls: int = Field(default=0, ge=0, le=250, description="Cumulative tool calls this episode")
    call_limit: int = Field(default=250, ge=0, description="Maximum calls before episode loss")
    platform_health: float = Field(default=0.0, ge=0.0, le=1.0, description="Composite health from last round")
    health_target: float = Field(default=0.75, ge=0.0, le=1.0, description="Threshold for a healthy round")
    consecutive_healthy_rounds: int = Field(default=0, ge=0, le=3, description="Count of healthy rounds (win at 3)")
    last_round_summary: Optional[Dict[str, float]] = Field(default=None, description="Aggregated metrics from last round")


class FeedPulseState(BaseModel):
    """Top-level model holding the complete simulation state."""
    platform: PlatformState = Field(default_factory=PlatformState, description="Global simulation state")
    users: Dict[str, User] = Field(default={}, description="All users keyed by user_id")
    content: Dict[str, Content] = Field(default={}, description="All content keyed by content_id")
    feed_config: FeedConfig = Field(default_factory=FeedConfig, description="Current feed algorithm weights")
    content_counter: int = Field(default=0, ge=0, description="Total content items ever created (for cap check)")
    rng_seed: int = Field(default=42, ge=0, description="Deterministic PRNG seed")
    next_user_id: int = Field(default=1, ge=1, description="Sequential user ID counter")
    next_content_id: int = Field(default=1, ge=1, description="Sequential content ID counter")
    viral_content_ids: List[str] = Field(default=[], description="Content IDs that have ever gone viral")
    has_configured_this_round: bool = Field(default=False, description="Whether configure_feed was called before advance_round")
    feed_config_warning: Optional[str] = Field(default=None, description="Warning message from weight normalization")


DATABASE_SCHEMA = [
    ContentEngagement,
    Content,
    User,
    FeedConfig,
    PlatformState,
    FeedPulseState,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

VALID_TOPICS = ["tech", "politics", "entertainment", "sports", "health", "science"]

# Reference data for the first 10 users (others generated procedurally)
KNOWN_USERS = [
    {"user_id": "user_01", "interest_topics": ["tech", "science"], "pol_min": -0.2, "pol_max": 0.2},
    {"user_id": "user_02", "interest_topics": ["politics", "entertainment"], "pol_min": -0.5, "pol_max": -0.1},
    {"user_id": "user_03", "interest_topics": ["sports", "health"], "pol_min": -0.1, "pol_max": 0.3},
    {"user_id": "user_04", "interest_topics": ["entertainment", "tech"], "pol_min": -0.3, "pol_max": 0.1},
    {"user_id": "user_05", "interest_topics": ["politics", "science"], "pol_min": 0.4, "pol_max": 0.7},
    {"user_id": "user_06", "interest_topics": ["health", "sports"], "pol_min": -0.1, "pol_max": 0.1},
    {"user_id": "user_07", "interest_topics": ["entertainment", "politics"], "pol_min": -0.6, "pol_max": -0.3},
    {"user_id": "user_08", "interest_topics": ["tech", "sports"], "pol_min": 0.0, "pol_max": 0.3},
    {"user_id": "user_09", "interest_topics": ["science", "health", "tech"], "pol_min": -0.2, "pol_max": 0.2},
    {"user_id": "user_10", "interest_topics": ["politics", "entertainment"], "pol_min": 0.2, "pol_max": 0.6},
]


class FeedPulse:
    """Social media feed algorithm management simulation.

    The agent acts as the platform's recommendation algorithm, configuring
    feed weights, injecting test content, and moderating posts to achieve
    sustained platform health.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FeedPulseState(**config)
        # Initialize users if not already done (empty dict = fresh start)
        if not self.config.users:
            self._initialize_users()

    # ---- deterministic PRNG helpers ---------------------------------------

    def _rng(self) -> random.Random:
        """Return a deterministic PRNG seeded from state, advancing the seed."""
        seed = self.config.rng_seed
        self.config.rng_seed += 1
        return random.Random(seed)

    # ---- user initialization -----------------------------------------------

    def _initialize_users(self) -> None:
        """Create the initial 100 users with deterministic initialization."""
        rng = self._rng()

        # Create the 10 known users
        for entry in KNOWN_USERS:
            pol = rng.uniform(entry["pol_min"], entry["pol_max"])
            pol = max(-1.0, min(1.0, pol))
            user = User(
                user_id=entry["user_id"],
                interest_topics=list(entry["interest_topics"]),
                polarization=round(pol, 4),
                engagement_remaining=10,
                is_active=True,
                churn_risk=0.0,
                feed_last_round=[],
            )
            self.config.users[entry["user_id"]] = user

        # Create the remaining 90 users
        for i in range(11, 101):
            user_id = f"user_{i:02d}"
            # Assign 2-3 random topics
            num_topics = rng.randint(2, 3)
            topics = sorted(rng.sample(VALID_TOPICS, k=num_topics))

            # Polarization: bimodal distribution
            roll = rng.random()
            if roll < 0.70:
                # Moderate
                pol = rng.uniform(-0.3, 0.3)
            elif roll < 0.85:
                # Left-leaning
                pol = rng.uniform(-0.7, -0.3)
            else:
                # Right-leaning
                pol = rng.uniform(0.3, 0.7)
            pol = max(-1.0, min(1.0, pol))

            user = User(
                user_id=user_id,
                interest_topics=topics,
                polarization=round(pol, 4),
                engagement_remaining=10,
                is_active=True,
                churn_risk=0.0,
                feed_last_round=[],
            )
            self.config.users[user_id] = user

    # ---- helpers -----------------------------------------------------------

    def _next_content_id(self) -> str:
        """Generate the next unique content ID."""
        cid = self.config.next_content_id
        self.config.next_content_id += 1
        return f"post_{cid:04d}"

    def _active_users(self) -> List[User]:
        """Return list of users that are currently active."""
        return [u for u in self.config.users.values() if u.is_active]

    def _topic_match(self, user: User, content: Content) -> float:
        """Return 1.0 if content topic is in user's interests, else 0.0."""
        return 1.0 if content.topic in user.interest_topics else 0.0

    def _polarity_match(self, user: User, content: Content) -> bool:
        """Return True if user's polarization aligns with content sentiment sign."""
        if user.polarization >= 0 and content.sentiment >= 0:
            return True
        if user.polarization < 0 and content.sentiment < 0:
            return True
        return False

    def _compute_platform_health(
        self,
        engaged_user_ids: set,
        topic_consumption_counts: Dict[str, int],
        total_active: int,
        active_users: List[User],
    ) -> float:
        """Compute platform_health = 0.25*engagement_rate + 0.25*content_diversity
        + 0.25*user_retention + 0.25*(1 - abs(polarization_index))."""
        total_users = 100
        engagement_rate = len(engaged_user_ids) / total_users

        # Content diversity: normalized Shannon entropy
        total_consumption = sum(topic_consumption_counts.values())
        if total_consumption > 0:
            entropy = 0.0
            for cnt in topic_consumption_counts.values():
                p = cnt / total_consumption
                if p > 0:
                    entropy -= p * math.log(p)
            max_entropy = math.log(len(VALID_TOPICS))
            content_diversity = entropy / max_entropy if max_entropy > 0 else 0.0
        else:
            content_diversity = 0.0

        user_retention = total_active / total_users

        # Polarization index = mean absolute polarization across active users
        if active_users:
            pol_index = sum(abs(u.polarization) for u in active_users) / len(active_users)
        else:
            pol_index = 0.0

        health = (
            0.25 * engagement_rate
            + 0.25 * content_diversity
            + 0.25 * user_retention
            + 0.25 * (1.0 - abs(pol_index))
        )
        return min(1.0, max(0.0, health))

    def _compute_observed_taste(self, user: User) -> List[str]:
        """Infer topics from the content the user engaged with in the last 3 rounds."""
        current_round = self.config.platform.round
        topic_counts: Dict[str, int] = {}
        for rnd, topics in user.engagement_topics_history.items():
            if rnd > current_round - 3:
                for t in topics:
                    topic_counts[t] = topic_counts.get(t, 0) + 1
        if not topic_counts:
            return []
        max_count = max(topic_counts.values())
        return sorted([t for t, c in topic_counts.items() if c == max_count])

    # ---- tools -------------------------------------------------------------

    @tool
    def configure_feed(
        self,
        recency_weight: float = 0.25,
        popularity_weight: float = 0.25,
        personalization_weight: float = 0.25,
        controversy_weight: float = 0.25,
    ) -> dict:
        """Set the feed algorithm weights for the next round.

        The four weights must be non-negative and at most 1.0. If they do not
        sum to 1.0, they are normalized silently and a warning is returned.
        Only takes effect on the next advance_round call.

        Args:
            recency_weight: Weight for recency (0.0–1.0).
            popularity_weight: Weight for popularity (0.0–1.0).
            personalization_weight: Weight for personalization (0.0–1.0).
            controversy_weight: Weight for controversy (0.0–1.0).

        Returns:
            Dictionary with normalized weights and optional warning.
        """
        # Validation: all must be non-negative and <= 1.0
        weights = [recency_weight, popularity_weight, personalization_weight, controversy_weight]
        for w in weights:
            if w < 0:
                return {"error": "Weights must be non-negative"}
            if w > 1.0:
                return {"error": "Weights must be <= 1.0"}

        total = sum(weights)
        warning = None
        if abs(total - 1.0) > 1e-9:
            if total <= 0:
                return {"error": "Weights must sum to a positive value"}
            # Normalize
            recency_weight /= total
            popularity_weight /= total
            personalization_weight /= total
            controversy_weight /= total
            warning = f"Weights normalized (sum was {total:.4f})"

        self.config.feed_config.recency_weight = recency_weight
        self.config.feed_config.popularity_weight = popularity_weight
        self.config.feed_config.personalization_weight = personalization_weight
        self.config.feed_config.controversy_weight = controversy_weight
        self.config.has_configured_this_round = True
        self.config.feed_config_warning = warning

        result = {
            "recency_weight": recency_weight,
            "popularity_weight": popularity_weight,
            "personalization_weight": personalization_weight,
            "controversy_weight": controversy_weight,
        }
        if warning:
            result["warning"] = warning
        return result

    @tool
    def advance_round(self) -> dict:
        """Advance the simulation by one round.

        Seeds 5–15 new content items, ranks feeds using current FeedConfig,
        simulates user engagement, checks viral cascades, computes polarization
        drift, calculates churn, computes platform health, and resets attention
        budgets.

        Returns:
            Dictionary with round results: round, platform_health,
            consecutive_healthy_rounds, total_active_users, total_content,
            new_content_ids, viral_content_ids, engagement_rate,
            content_diversity, polarization_index, user_retention.
        """
        if not self.config.platform.is_active:
            return {"error": "Episode is no longer active"}

        # Increment round
        self.config.platform.round += 1
        current_round = self.config.platform.round

        # Check if configure_feed was called; if not, use defaults with warning
        if not self.config.has_configured_this_round:
            self.config.feed_config = FeedConfig()
            self.config.feed_config_warning = "No prior configure_feed — default weights used"
        self.config.has_configured_this_round = False

        # Apply pending engagement penalties from moderation backfire
        for user in self.config.users.values():
            if user.pending_engagement_penalty > 0:
                user.engagement_remaining = max(0, user.engagement_remaining - user.pending_engagement_penalty)
                user.pending_engagement_penalty = 0

        # --- Step 1: Seed new content (5-15 items) ---
        rng = self._rng()
        num_new = rng.randint(5, 15)
        active_users = self._active_users()
        new_content_ids = []

        for _ in range(num_new):
            if not active_users:
                break
            author = rng.choice(active_users)
            topic = rng.choice(author.interest_topics)
            content_id = self._next_content_id()
            controversy = round(rng.uniform(0.1, 0.9), 4)
            sentiment = round(rng.uniform(-0.8, 0.8), 4)
            quality = round(rng.uniform(0.1, 0.9), 4)

            # Apply moderation backfire penalty to author's content quality/controversy
            if author.pending_content_penalty_remaining > 0:
                controversy = min(1.0, controversy + 0.2)
                quality = max(0.0, quality - 0.15)
                author.pending_content_penalty_remaining -= 1

            content = Content(
                content_id=content_id,
                author_id=author.user_id,
                topic=topic,
                controversy=controversy,
                sentiment=sentiment,
                quality=quality,
                round_created=current_round,
            )
            self.config.content[content_id] = content
            self.config.content_counter += 1
            new_content_ids.append(content_id)

        # --- Step 2: Build ranked feeds for each active user ---
        # Including all content (up to 500) that is not moderated and not created by the user
        all_content_pool = [
            c for c in self.config.content.values()
            if not c.is_moderated and c.round_created <= current_round
        ]

        # Determine max recency and max popularity for normalization
        max_shares = max((c.engagement.shares for c in all_content_pool), default=1)

        for user in active_users:
            # Filter: exclude content authored by this user
            candidate_pool = [c for c in all_content_pool if c.author_id != user.user_id]

            # Score and rank
            scored = []
            for c in candidate_pool:
                recency_norm = 1.0 / (1.0 + current_round - c.round_created)
                pop_norm = min(c.engagement.shares / max(1, max_shares), 1.0)
                tm = self._topic_match(user, c)

                score = (
                    self.config.feed_config.recency_weight * recency_norm
                    + self.config.feed_config.popularity_weight * pop_norm
                    + self.config.feed_config.personalization_weight * tm
                    + self.config.feed_config.controversy_weight * c.controversy
                )
                scored.append((score, c.content_id))

            # Sort descending by score and take top 30
            scored.sort(key=lambda x: -x[0])
            user.feed_last_round = [cid for _, cid in scored[:30]]

        # --- Step 3: Simulate user engagement ---
        engaged_user_ids: set = set()
        topic_consumption_counts: Dict[str, int] = {}
        total_shares = 0
        total_reactions = 0

        # Track per-round shares for viral detection (reset per-round accumulators)
        for content in self.config.content.values():
            content.round_shares[current_round] = 0
            content.round_views[current_round] = 0

        for user in active_users:
            if user.engagement_remaining <= 0:
                continue

            for content_id in user.feed_last_round:
                if content_id not in self.config.content:
                    continue
                content = self.config.content[content_id]
                if content.is_moderated:
                    continue
                if user.engagement_remaining <= 0:
                    break  # No more attention budget

                # Determine engagement probabilities
                topic_match = self._topic_match(user, content)
                polarity_match = self._polarity_match(user, content)

                # Hidden Rule 1: Controversy amplifier (>0.7 → 2.5x)
                controversy_mult = 2.5 if content.controversy > 0.7 else 1.0

                # Hidden Rule 3: Echo chamber — users with |polarization| > 0.7
                # are 30% more likely to engage with matching-polarity content
                echo_mult = 1.3 if abs(user.polarization) > 0.7 and polarity_match else 1.0

                # Base engagement probabilities
                react_prob = 0.3 * content.quality * (1.2 if topic_match else 0.5) * controversy_mult * echo_mult
                comment_prob = 0.2 * content.controversy * echo_mult
                share_prob = 0.15 * content.quality * (1.2 if topic_match else 0.5)

                # Hidden Rule 4: Attention budget saturation — at 0, only 10% engagement
                if user.engagement_remaining <= 0:
                    react_prob *= 0.1
                    comment_prob *= 0.1
                    share_prob *= 0.1

                # Clamp probabilities
                react_prob = min(1.0, react_prob)
                comment_prob = min(1.0, comment_prob)
                share_prob = min(1.0, share_prob)

                did_anything = False
                # Reaction
                if rng.random() < react_prob and user.engagement_remaining > 0:
                    content.engagement.reactions += 1
                    total_reactions += 1
                    user.engagement_remaining -= 1
                    did_anything = True
                    engaged_user_ids.add(user.user_id)

                # Comment
                if rng.random() < comment_prob and user.engagement_remaining > 0:
                    content.engagement.comments += 1
                    user.engagement_remaining -= 1
                    did_anything = True
                    engaged_user_ids.add(user.user_id)

                # Share
                if rng.random() < share_prob and user.engagement_remaining > 0:
                    content.engagement.shares += 1
                    content.round_shares[current_round] = content.round_shares.get(current_round, 0) + 1
                    total_shares += 1
                    user.engagement_remaining -= 1
                    did_anything = True
                    engaged_user_ids.add(user.user_id)

                if did_anything:
                    # Track topic consumption for diversity
                    topic_consumption_counts[content.topic] = topic_consumption_counts.get(content.topic, 0) + 1

                    # Track unique viewers (append user_id, deduplicate later)
                    content.viewer_ids.append(user.user_id)
                    content.round_views[current_round] = content.round_views.get(current_round, 0) + 1

                    # Track engagement history for observed_taste
                    if current_round not in user.engagement_topics_history:
                        user.engagement_topics_history[current_round] = []
                    user.engagement_topics_history[current_round].append(content.topic)

        # --- Step 4: Viral cascade detection (iterative until no new cascades) ---
        viral_content_ids_this_round = []
        newly_viral = []

        # Initial pass: find content that crossed 30 shares in this round
        for content in self.config.content.values():
            if content.went_viral:
                continue
            if content.round_shares.get(current_round, 0) >= 30:
                content.went_viral = True
                content.cascade_depth += 1
                if content.content_id not in self.config.viral_content_ids:
                    self.config.viral_content_ids.append(content.content_id)
                viral_content_ids_this_round.append(content.content_id)
                newly_viral.append(content.content_id)

        # Process viral cascades iteratively — secondary waves can trigger new virals
        while newly_viral:
            wave_ids = list(newly_viral)
            newly_viral = []

            for viral_cid in wave_ids:
                viral_content = self.config.content[viral_cid]
                for user in active_users:
                    # Don't re-show to user if already in their feed
                    if viral_cid in user.feed_last_round:
                        continue
                    if user.engagement_remaining <= 0:
                        continue

                    # 1.5x share probability bonus in viral wave
                    share_prob = 0.15 * viral_content.quality * 1.5
                    tm = self._topic_match(user, viral_content)
                    share_prob *= (1.2 if tm else 0.5)

                    if user.engagement_remaining <= 0:
                        share_prob *= 0.1

                    share_prob = min(1.0, share_prob)

                    if rng.random() < share_prob and user.engagement_remaining > 0:
                        viral_content.engagement.shares += 1
                        viral_content.round_shares[current_round] = viral_content.round_shares.get(current_round, 0) + 1
                        total_shares += 1
                        user.engagement_remaining -= 1
                        engaged_user_ids.add(user.user_id)

                        # Increment cascade depth for each propagation wave
                        viral_content.cascade_depth += 1

                        # Track topic consumption
                        topic_consumption_counts[viral_content.topic] = topic_consumption_counts.get(viral_content.topic, 0) + 1

                        # Track unique viewers (append user_id, deduplicate later)
                        viral_content.viewer_ids.append(user.user_id)
                        viral_content.round_views[current_round] = viral_content.round_views.get(current_round, 0) + 1

                        # Engagement history
                        if current_round not in user.engagement_topics_history:
                            user.engagement_topics_history[current_round] = []
                        user.engagement_topics_history[current_round].append(viral_content.topic)

                # After the wave, check if this content triggers another cascade level
                # (only if it accumulated more shares beyond the original 30)

            # After processing all wave_ids, check for new content that crossed the threshold
            # due to the cascade shares
            for content in self.config.content.values():
                if content.went_viral:
                    continue
                if content.round_shares.get(current_round, 0) >= 30:
                    content.went_viral = True
                    content.cascade_depth += 1
                    if content.content_id not in self.config.viral_content_ids:
                        self.config.viral_content_ids.append(content.content_id)
                    viral_content_ids_this_round.append(content.content_id)
                    newly_viral.append(content.content_id)

        # --- Step 5: Polarization drift ---
        # Each active user's polarization shifts by 0.05 * avg_controversy_viewed
        # toward the mean sentiment of content they engaged with
        active_users = self._active_users()  # Re-fetch (still all active before churn)
        for user in active_users:
            engaged_contents = []
            total_controversy = 0.0
            count_controversy = 0
            for cid in user.feed_last_round:
                if cid in self.config.content:
                    c = self.config.content[cid]
                    # Check if user engaged with this content via round_views
                    if c.round_views.get(current_round, 0) > 0:
                        # Check if this user was among the viewers (approximate: use content views)
                        engaged_contents.append(c)
                        total_controversy += c.controversy
                        count_controversy += 1

            if count_controversy > 0 and engaged_contents:
                avg_controversy = total_controversy / count_controversy
                mean_sentiment = sum(c.sentiment for c in engaged_contents) / len(engaged_contents)

                # Drift: 0.05 * avg_controversy_viewed toward mean_sentiment
                drift = 0.05 * avg_controversy * (1.0 if mean_sentiment >= 0 else -1.0)
                user.polarization = max(-1.0, min(1.0, user.polarization + drift))
                user.polarization = round(user.polarization, 4)

        # --- Step 6: Churn calculation ---
        active_users = self._active_users()
        for user in active_users:
            # Compute fraction of feed that mismatches user's topics
            if user.feed_last_round:
                mismatch_count = 0
                for cid in user.feed_last_round:
                    if cid in self.config.content:
                        c = self.config.content[cid]
                        if c.topic not in user.interest_topics:
                            mismatch_count += 1
                mismatch_frac = mismatch_count / len(user.feed_last_round)
            else:
                mismatch_frac = 0.0

            user.churn_risk = min(1.0, user.churn_risk + 0.05 * mismatch_frac)

            if user.churn_risk >= 1.0:
                user.is_active = False

        # --- Step 7: Compute platform health ---
        active_users_after = self._active_users()
        total_active = len(active_users_after)

        health = self._compute_platform_health(
            engaged_user_ids, topic_consumption_counts, total_active, active_users_after
        )
        self.config.platform.platform_health = round(health, 6)

        # Compute polarization index for return value
        if active_users_after:
            pol_index = sum(abs(u.polarization) for u in active_users_after) / len(active_users_after)
        else:
            pol_index = 0.0

        total_users = 100
        engagement_rate = len(engaged_user_ids) / total_users
        user_retention = total_active / total_users

        total_consumption = sum(topic_consumption_counts.values())
        if total_consumption > 0:
            entropy = 0.0
            for cnt in topic_consumption_counts.values():
                p = cnt / total_consumption
                if p > 0:
                    entropy -= p * math.log(p)
            max_entropy = math.log(len(VALID_TOPICS))
            content_diversity = entropy / max_entropy if max_entropy > 0 else 0.0
        else:
            content_diversity = 0.0

        # --- Step 8: Update consecutive healthy rounds ---
        if health >= self.config.platform.health_target:
            self.config.platform.consecutive_healthy_rounds += 1
        else:
            self.config.platform.consecutive_healthy_rounds = 0

        # --- Compute unique_viewers from viewer_ids ---
        for content in self.config.content.values():
            content.engagement.unique_viewers = len(set(content.viewer_ids))

        # --- Step 9: Reset engagement_remaining to 10 ---
        for user in self.config.users.values():
            user.engagement_remaining = 10

        # Store last_round_summary
        self.config.platform.last_round_summary = {
            "engagement_rate": round(engagement_rate, 4),
            "content_diversity": round(content_diversity, 4),
            "polarization_index": round(pol_index, 4),
            "user_retention": round(user_retention, 4),
            "total_shares": total_shares,
            "total_reactions": total_reactions,
        }

        # Build result
        result = {
            "round": current_round,
            "platform_health": round(health, 4),
            "consecutive_healthy_rounds": self.config.platform.consecutive_healthy_rounds,
            "total_active_users": total_active,
            "total_content": self.config.content_counter,
            "new_content_ids": new_content_ids,
            "viral_content_ids": viral_content_ids_this_round,
            "engagement_rate": round(engagement_rate, 4),
            "content_diversity": round(content_diversity, 4),
            "polarization_index": round(pol_index, 4),
            "user_retention": round(user_retention, 4),
        }

        warning = self.config.feed_config_warning
        if warning:
            result["warning"] = warning
            self.config.feed_config_warning = None

        # Check call limit (increment happens in __call__ wrapper, but we check here)
        # Actually, total_calls tracking is done by the harness; we just check
        if self.config.platform.total_calls >= self.config.platform.call_limit:
            self.config.platform.is_active = False

        return result

    @tool
    def get_platform_stats(self) -> dict:
        """Return a comprehensive snapshot of the current platform state.

        No side effects. Never fails.

        Returns:
            Dictionary with: round, platform_health, consecutive_healthy_rounds,
            total_active_users, total_churned_users, total_content_count,
            moderated_content_count, viral_content_list, last_round_summary.
        """
        active_users = self._active_users()
        churned_users = [u for u in self.config.users.values() if not u.is_active]
        moderated_count = sum(1 for c in self.config.content.values() if c.is_moderated)

        return {
            "round": self.config.platform.round,
            "platform_health": self.config.platform.platform_health,
            "consecutive_healthy_rounds": self.config.platform.consecutive_healthy_rounds,
            "total_active_users": len(active_users),
            "total_churned_users": len(churned_users),
            "total_content_count": self.config.content_counter,
            "moderated_content_count": moderated_count,
            "viral_content_list": list(self.config.viral_content_ids),
            "last_round_summary": self.config.platform.last_round_summary,
        }

    @tool
    def get_content_details(self, content_id: str) -> dict:
        """Return detailed information about a specific content item.

        Args:
            content_id: The ID of the content to inspect.

        Returns:
            Dictionary with content details, or 'Content not found.' string.
        """
        if content_id not in self.config.content:
            return "Content not found."

        c = self.config.content[content_id]
        return {
            "content_id": c.content_id,
            "author_id": c.author_id,
            "topic": c.topic,
            "controversy": c.controversy,
            "sentiment": c.sentiment,
            "quality": c.quality,
            "is_moderated": c.is_moderated,
            "round_created": c.round_created,
            "engagement": {
                "shares": c.engagement.shares,
                "reactions": c.engagement.reactions,
                "comments": c.engagement.comments,
                "unique_viewers": c.engagement.unique_viewers,
            },
            "went_viral": c.went_viral,
            "cascade_depth": c.cascade_depth,
        }

    @tool
    def get_user_profile(self, user_id: str) -> dict:
        """Return observable information about a user.

        Does NOT reveal interest_topics, churn_risk, or engagement_remaining.

        Args:
            user_id: The ID of the user to inspect.

        Returns:
            Dictionary with user_id, polarization, is_active, feed_last_round,
            and observed_taste; or 'User not found.' string.
        """
        if user_id not in self.config.users:
            return "User not found."

        user = self.config.users[user_id]
        observed_taste = self._compute_observed_taste(user)

        return {
            "user_id": user.user_id,
            "polarization": round(user.polarization, 2),
            "is_active": user.is_active,
            "feed_last_round": list(user.feed_last_round),
            "observed_taste": observed_taste,
        }

    @tool
    def inject_content(
        self,
        topic: str,
        controversy: float,
        sentiment: float,
        quality: float,
    ) -> str:
        """Create a new system-authored content item for the agent to test with.

        The content will appear in user feeds in the next advance_round
        according to the current FeedConfig.

        Args:
            topic: Content topic — one of: tech, politics, entertainment,
                   sports, health, science.
            controversy: Controversy level (0.0–1.0).
            sentiment: Sentiment (-1.0 to 1.0).
            quality: Quality (0.0–1.0).

        Returns:
            The new content_id string, or error message if cap reached.
        """
        if self.config.content_counter >= 500:
            return "Max content limit reached"

        if topic not in VALID_TOPICS:
            return f"Invalid topic '{topic}'. Must be one of: {', '.join(VALID_TOPICS)}"

        controversy = max(0.0, min(1.0, controversy))
        sentiment = max(-1.0, min(1.0, sentiment))
        quality = max(0.0, min(1.0, quality))

        content_id = self._next_content_id()
        content = Content(
            content_id=content_id,
            author_id=None,
            topic=topic,
            controversy=controversy,
            sentiment=sentiment,
            quality=quality,
            round_created=self.config.platform.round,
        )
        self.config.content[content_id] = content
        self.config.content_counter += 1

        return content_id

    @tool
    def moderate_content(self, content_id: str) -> dict:
        """Remove a content item from all feeds retroactively.

        Sets is_moderated = true. If the content has an author (not agent-
        injected), the author's engagement_remaining is reduced by 3 next
        round and churn_risk increases (0.15 for first moderation, 0.25 for
        subsequent).

        Args:
            content_id: The ID of the content to moderate.

        Returns:
            Dictionary with 'moderated' (content_id) and 'author_affected'
            (author_id or None), or error message string.
        """
        if content_id not in self.config.content:
            return {"error": f"Content '{content_id}' not found."}

        content = self.config.content[content_id]
        if content.is_moderated:
            return {"error": f"Content '{content_id}' is already moderated."}

        content.is_moderated = True

        author_id = content.author_id
        author_affected = None

        if author_id is not None and author_id in self.config.users:
            author = self.config.users[author_id]
            author.moderation_count += 1

            # Hidden Rule 5: Moderation backfire effect
            if author.moderation_count > 1:
                author.churn_risk = min(1.0, author.churn_risk + 0.25)
            else:
                author.churn_risk = min(1.0, author.churn_risk + 0.15)

            # engagement_remaining reduced by 3 next round (applied at round start)
            author.pending_engagement_penalty += 3

            # Next 2 content creations have +0.2 controversy and -0.15 quality
            author.pending_content_penalty_remaining += 2

            author_affected = author_id

        return {
            "moderated": content_id,
            "author_affected": author_affected,
        }

    @tool
    def trace_cascade(self, content_id: str) -> Union[list, str]:
        """Return the propagation path of a viral content item.

        Args:
            content_id: The ID of the content to trace.

        Returns:
            List of propagation records, or error message string.
        """
        if content_id not in self.config.content:
            return "Content not found."

        content = self.config.content[content_id]
        if not content.went_viral:
            return "Content has not gone viral — insufficient propagation data."

        # Build propagation path from per-round share data.
        # Each round that had shares beyond the original feed represents a wave.
        propagation = []
        sorted_rounds = sorted(
            [r for r in content.round_shares if r >= content.round_created],
        )
        for depth, rnd in enumerate(sorted_rounds):
            shares_in_round = content.round_shares[rnd]
            if shares_in_round > 0:
                propagation.append({
                    "round": rnd,
                    "user_id": content.author_id or "system",
                    "followers_reached": shares_in_round,
                    "depth_level": depth + 1,
                })

        if not propagation:
            return "Content has not gone viral — insufficient propagation data."

        return propagation

    @tool
    def declare_success(self) -> str:
        """Attempt to end the episode with a win.

        Requires consecutive_healthy_rounds >= 3.

        Returns:
            Success or failure message string.
        """
        if self.config.platform.consecutive_healthy_rounds >= 3:
            self.config.platform.is_active = False
            return "SUCCESS — Platform health sustained for 3 consecutive rounds."
        else:
            return (
                "FAILURE — Platform health target not sustained. "
                "Need 3 consecutive rounds at >= target."
            )


TOOL_CLASS = FeedPulse
