from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VALID_TOPICS = ["tech", "politics", "entertainment", "sports", "health", "science"]
MAX_CONTENT = 500
INITIAL_USERS = 100
CALL_LIMIT = 250
HEALTH_TARGET = 0.75
VIRAL_SHARE_THRESHOLD = 30
ENGAGEMENT_BUDGET = 10
CONTROVERSY_AMPLIFY_THRESHOLD = 0.7
CONTROVERSY_AMPLIFY_MULTIPLIER = 2.5
POLARIZATION_ACCELERATION_THRESHOLD = 0.7
POLARIZATION_ACCELERATION_MULTIPLIER = 1.3
DEFAULT_WEIGHT = 0.25

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class EngagementCounts(BaseModel):
    """Aggregated per-content engagement counters."""
    shares: int = Field(default=0, ge=0, description="Total shares")
    reactions: int = Field(default=0, ge=0, description="Total reactions")
    comments: int = Field(default=0, ge=0, description="Total comments")
    unique_viewers: int = Field(default=0, ge=0, description="Distinct users served")


class Content(BaseModel):
    """A single post on the platform."""
    content_id: str = Field(..., description="Unique identifier e.g. 'post_001'")
    author_id: Optional[str] = Field(default=None, description="User ID of author; null for agent-injected")
    topic: str = Field(..., description="Subject domain")
    controversy: float = Field(..., ge=0.0, le=1.0, description="Divisiveness 0–1")
    sentiment: float = Field(..., ge=-1.0, le=1.0, description="Tone -1 to 1")
    quality: float = Field(..., ge=0.0, le=1.0, description="Inherent value 0–1")
    is_moderated: bool = Field(default=False, description="True after moderate_content")
    round_created: int = Field(..., ge=0, description="Round when created or injected")
    engagement: EngagementCounts = Field(default_factory=EngagementCounts, description="Aggregated counters")
    cascade_depth: int = Field(default=0, ge=0, description="Viral propagation depth")
    went_viral: bool = Field(default=False, description="True if shares crossed hidden threshold in a round")
    round_shares: int = Field(default=0, ge=0, description="Shares accumulated this round (internal)")


class User(BaseModel):
    """A platform user with evolving attributes."""
    user_id: str = Field(..., description="Unique identifier e.g. 'user_01'")
    interest_topics: List[str] = Field(default_factory=list, description="Latent content preferences (hidden)")
    polarization: float = Field(default=0.0, ge=-1.0, le=1.0, description="Extremity -1 left, +1 right")
    engagement_remaining: int = Field(default=ENGAGEMENT_BUDGET, ge=0, le=ENGAGEMENT_BUDGET,
                                      description="Per-round attention budget")
    is_active: bool = Field(default=True, description="False if churned")
    churn_risk: float = Field(default=0.0, ge=0.0, le=1.0, description="Accumulates; >=1.0 -> churn at round end")
    feed_last_round: List[str] = Field(default_factory=list, description="Content IDs shown last round")
    moderation_count: int = Field(default=0, ge=0, description="How many times this user's content was moderated")
    penalty_remaining: int = Field(default=0, ge=0, description="Future posts affected by moderation penalty")
    engagement_penalty_next_round: int = Field(default=0, ge=0,
                                               description="Extra deduction to engagement_remaining at next reset")
    recent_engagement_topics: List[Tuple[int, str]] = Field(default_factory=list,
                                                           description="(round, topic) of engaged content, last 3 rounds")


class FeedConfig(BaseModel):
    """Algorithm weights controlling feed ranking."""
    recency_weight: float = Field(default=DEFAULT_WEIGHT, ge=0.0, le=1.0, description="Recency weight")
    popularity_weight: float = Field(default=DEFAULT_WEIGHT, ge=0.0, le=1.0, description="Popularity weight")
    personalization_weight: float = Field(default=DEFAULT_WEIGHT, ge=0.0, le=1.0, description="Topic-match weight")
    controversy_weight: float = Field(default=DEFAULT_WEIGHT, ge=0.0, le=1.0, description="Controversy weight")


class LastRoundSummary(BaseModel):
    """Aggregated metrics from the most recent round."""
    engagement_rate: float = 0.0
    content_diversity: float = 0.0
    polarization_index: float = 0.0
    user_retention: float = 0.0
    total_shares: int = 0
    total_reactions: int = 0


class CascadePathEntry(BaseModel):
    """One hop in a viral cascade propagation chain."""
    round: int = Field(..., description="Round of this propagation wave")
    user_id: str = Field(..., description="User who shared")
    followers_reached: int = Field(..., ge=0, description="Users who saw via this share")
    depth_level: int = Field(..., ge=0, description="Propagation depth level")


# ---------------------------------------------------------------------------
# Main scenario model
# ---------------------------------------------------------------------------

class FeedPulseScenario(BaseModel):
    """Top-level scenario model holding the full platform state."""

    # PlatformState
    round_num: int = Field(default=0, ge=0, le=50, description="Current simulation round")
    is_active: bool = Field(default=True, description="True while episode is running")
    total_calls: int = Field(default=0, ge=0, le=CALL_LIMIT, description="Cumulative tool calls")
    call_limit: int = Field(default=CALL_LIMIT, ge=1, description="Maximum allowed calls")
    platform_health: float = Field(default=0.0, ge=0.0, le=1.0, description="Composite score from last round")
    health_target: float = Field(default=HEALTH_TARGET, ge=0.0, le=1.0, description="Threshold for success")
    consecutive_healthy_rounds: int = Field(default=0, ge=0, le=3,
                                           description="Consecutive rounds meeting health_target")
    last_round_summary: Optional[Dict[str, float]] = Field(default=None,
                                                          description="Aggregated metrics from most recent round")

    # Users and content
    users: Dict[str, User] = Field(default_factory=dict, description="All users keyed by user_id")
    contents: Dict[str, Content] = Field(default_factory=dict, description="All content items keyed by content_id")

    # Feed configuration (current active weights for next round)
    recency_weight: float = Field(default=DEFAULT_WEIGHT, ge=0.0, le=1.0)
    popularity_weight: float = Field(default=DEFAULT_WEIGHT, ge=0.0, le=1.0)
    personalization_weight: float = Field(default=DEFAULT_WEIGHT, ge=0.0, le=1.0)
    controversy_weight: float = Field(default=DEFAULT_WEIGHT, ge=0.0, le=1.0)

    # Internal determinism helpers
    next_content_id: int = Field(default=1, ge=1, description="Counter for deterministic content IDs")
    rng_seed: int = Field(default=42, description="Seed for deterministic random generator")

    # Viral cascade tracking for trace_cascade
    cascade_paths: Dict[str, List[CascadePathEntry]] = Field(default_factory=dict,
                                                             description="Propagation paths for viral content")

    # Moderation backfire tracking
    author_moderation_count: Dict[str, int] = Field(default_factory=dict,
                                                    description="Number of times each user was moderated")
    author_penalty_remaining: Dict[str, int] = Field(default_factory=dict,
                                                     description="Future posts remaining with quality/controversy penalty")

    # Track whether configure_feed has been called since last advance_round
    feed_configured_this_round: bool = Field(default=False,
                                             description="True if configure_feed called since last advance_round")

    @field_validator("recency_weight", "popularity_weight", "personalization_weight", "controversy_weight")
    @classmethod
    def check_weight_range(cls, v: float) -> float:
        if v < 0.0 or v > 1.0:
            raise ValueError("Weight must be in [0.0, 1.0]")
        return v


DATABASE_SCHEMA = [EngagementCounts, Content, User, FeedConfig, LastRoundSummary, CascadePathEntry, FeedPulseScenario]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class FeedPulse:
    """Social media feed algorithm management simulation."""

    def __init__(self, config: dict) -> None:
        """Initialize the environment; ALL state lives in self.config."""
        cfg = config.copy()
        # If no users provided, generate them
        if "users" not in cfg or not cfg["users"]:
            cfg["users"] = {}
        self.config = FeedPulseScenario(**cfg)
        # Generate initial 100 users if not pre-populated
        if not self.config.users:
            self._generate_initial_users()

    # -----------------------------------------------------------------------
    #   Deterministic helpers
    # -----------------------------------------------------------------------

    def _rng(self) -> random.Random:
        """Return a seeded RNG derived from stored seed + round."""
        return random.Random(self.config.rng_seed + self.config.round_num * 1000)

    def _next_content_id(self) -> str:
        n = self.config.next_content_id
        self.config.next_content_id = n + 1
        return f"post_{n:04d}"

    def _check_active(self) -> Optional[str]:
        """Return an error message if episode is no longer active, else None."""
        if not self.config.is_active:
            return "Episode is no longer active"
        return None

    # -----------------------------------------------------------------------
    #   User generation (deterministic)
    # -----------------------------------------------------------------------

    def _generate_initial_users(self) -> None:
        """Create 100 users with deterministic attributes."""
        rng = random.Random(self.config.rng_seed)

        # First 10 users from reference data
        user_specs: List[Tuple[str, List[str], Tuple[float, float]]] = [
            ("user_01", ["tech", "science"], (-0.2, 0.2)),
            ("user_02", ["politics", "entertainment"], (-0.5, -0.1)),
            ("user_03", ["sports", "health"], (-0.1, 0.3)),
            ("user_04", ["entertainment", "tech"], (-0.3, 0.1)),
            ("user_05", ["politics", "science"], (0.4, 0.7)),
            ("user_06", ["health", "sports"], (-0.1, 0.1)),
            ("user_07", ["entertainment", "politics"], (-0.6, -0.3)),
            ("user_08", ["tech", "sports"], (0.0, 0.3)),
            ("user_09", ["science", "health", "tech"], (-0.2, 0.2)),
            ("user_10", ["politics", "entertainment"], (0.2, 0.6)),
        ]

        for uid, topics, (lo, hi) in user_specs:
            pol = round(rng.uniform(lo, hi), 4)
            self.config.users[uid] = User(
                user_id=uid,
                interest_topics=topics,
                polarization=pol,
                engagement_remaining=ENGAGEMENT_BUDGET,
                is_active=True,
                churn_risk=0.0,
                feed_last_round=[],
                moderation_count=0,
                penalty_remaining=0,
                engagement_penalty_next_round=0,
                recent_engagement_topics=[],
            )

        # Remaining 90 users: bimodal distribution
        for i in range(11, 101):
            uid = f"user_{i:02d}"
            # Draw 2-3 topics
            k = rng.randint(2, 3)
            topics = sorted(rng.sample(VALID_TOPICS, k))

            # Bimodal polarization: 70% moderate, 15% left, 15% right
            pol_roll = rng.random()
            if pol_roll < 0.70:
                pol = rng.uniform(-0.3, 0.3)
            elif pol_roll < 0.85:
                pol = rng.uniform(-0.7, -0.3)
            else:
                pol = rng.uniform(0.3, 0.7)
            pol = round(pol, 4)

            self.config.users[uid] = User(
                user_id=uid,
                interest_topics=topics,
                polarization=pol,
                engagement_remaining=ENGAGEMENT_BUDGET,
                is_active=True,
                churn_risk=0.0,
                feed_last_round=[],
                moderation_count=0,
                penalty_remaining=0,
                engagement_penalty_next_round=0,
                recent_engagement_topics=[],
            )

    # -----------------------------------------------------------------------
    #   Tools
    # -----------------------------------------------------------------------

    @tool
    def configure_feed(self, recency_weight: float = DEFAULT_WEIGHT,
                       popularity_weight: float = DEFAULT_WEIGHT,
                       personalization_weight: float = DEFAULT_WEIGHT,
                       controversy_weight: float = DEFAULT_WEIGHT) -> dict:
        """Set the four FeedConfig weights for the upcoming round.

        Weights must be non-negative and at most 1.0.  If they do not sum to 1.0
        they are normalised silently and a warning is returned.  Only takes effect
        on the next advance_round call.

        Args:
            recency_weight: Weight for recency (0.0–1.0).
            popularity_weight: Weight for popularity (0.0–1.0).
            personalization_weight: Weight for personalization (0.0–1.0).
            controversy_weight: Weight for controversy (0.0–1.0).

        Returns:
            Dictionary with the normalised weights and optional warning message.
        """
        err = self._check_active()
        if err:
            return {"error": err}

        weights = [recency_weight, popularity_weight, personalization_weight, controversy_weight]
        for w in weights:
            if w < 0 or w > 1.0:
                return {"error": "Weights must be non-negative and at most 1.0"}

        total = sum(weights)
        if total == 0:
            w_norm = [DEFAULT_WEIGHT] * 4
        else:
            w_norm = [w / total for w in weights]

        self.config.recency_weight = w_norm[0]
        self.config.popularity_weight = w_norm[1]
        self.config.personalization_weight = w_norm[2]
        self.config.controversy_weight = w_norm[3]
        self.config.feed_configured_this_round = True

        result = {
            "recency_weight": round(w_norm[0], 4),
            "popularity_weight": round(w_norm[1], 4),
            "personalization_weight": round(w_norm[2], 4),
            "controversy_weight": round(w_norm[3], 4),
        }

        if abs(total - 1.0) > 1e-9:
            result["warning"] = "Weights did not sum to 1.0; they have been normalised."

        return result

    @tool
    def advance_round(self) -> dict:
        """Advance the simulation by one round.

        Seeds 5–15 new content items, computes ranked feeds using the current
        FeedConfig, simulates user engagement, checks for viral cascades, updates
        polarisation drift and churn risk, then computes platform_health.

        Returns:
            Dictionary with round, platform_health, consecutive_healthy_rounds,
            total_active_users, total_content, new_content_ids, viral_content_ids,
            engagement_rate, content_diversity, polarisation_index, user_retention.
        """
        err = self._check_active()
        if err:
            return {"error": err}

        rng = self._rng()
        warnings = []

        # Check if feed was configured this round
        if not self.config.feed_configured_this_round:
            warnings.append("No configure_feed call before advance_round; using default weights (0.25 each).")
        self.config.feed_configured_this_round = False

        # ---- 1. Seed 5–15 new content items from random active users ----
        active_users = [u for u in self.config.users.values() if u.is_active]
        if not active_users:
            # No active users — round still advances but everything is zero
            self.config.round_num += 1
            self.config.platform_health = 0.0
            self.config.consecutive_healthy_rounds = 0
            # Reset engagement budgets
            for u in self.config.users.values():
                u.engagement_remaining = ENGAGEMENT_BUDGET
            self.config.last_round_summary = {
                "engagement_rate": 0.0,
                "content_diversity": 0.0,
                "polarization_index": 0.0,
                "user_retention": 0.0,
                "total_shares": 0,
                "total_reactions": 0,
            }
            result = {
                "round": self.config.round_num,
                "platform_health": 0.0,
                "consecutive_healthy_rounds": 0,
                "total_active_users": 0,
                "total_content": len(self.config.contents),
                "new_content_ids": [],
                "viral_content_ids": [],
                "engagement_rate": 0.0,
                "content_diversity": 0.0,
                "polarization_index": 0.0,
                "user_retention": 0.0,
            }
            if warnings:
                result["warning"] = warnings[0]
            return result

        num_new = rng.randint(5, 15)
        new_content_ids: List[str] = []
        for _ in range(num_new):
            if len(self.config.contents) >= MAX_CONTENT:
                break
            author = rng.choice(active_users)
            topic = rng.choice(author.interest_topics)
            cid = self._next_content_id()

            # Moderation penalty for author
            quality = round(rng.uniform(0.1, 0.9), 4)
            controversy = round(rng.uniform(0.1, 0.9), 4)
            if author.penalty_remaining > 0:
                controversy = min(1.0, controversy + 0.2)
                quality = max(0.0, quality - 0.15)
                author.penalty_remaining -= 1

            cnt = Content(
                content_id=cid,
                author_id=author.user_id,
                topic=topic,
                controversy=controversy,
                sentiment=round(rng.uniform(-0.8, 0.8), 4),
                quality=quality,
                is_moderated=False,
                round_created=self.config.round_num + 1,
                engagement=EngagementCounts(),
                cascade_depth=0,
                went_viral=False,
                round_shares=0,
            )
            self.config.contents[cid] = cnt
            new_content_ids.append(cid)

        self.config.round_num += 1
        current_round = self.config.round_num

        # ---- 2. Build ranked feeds for each active user ----
        all_content_items = [c for c in self.config.contents.values()
                             if not c.is_moderated and c.round_created <= current_round]
        # Pre-compute max round for recency normalisation
        max_round = max(c.round_created for c in all_content_items) if all_content_items else current_round
        max_round = max(max_round, 1)

        # Track unique viewers per content
        content_viewers: Dict[str, set] = {}

        for user in active_users:
            scored: List[Tuple[float, Content]] = []
            for c in all_content_items:
                # Exclude: already seen by this user, authored by this user
                if c.content_id in user.feed_last_round:
                    continue
                if c.author_id == user.user_id:
                    continue

                r_norm = c.round_created / max_round
                pop_norm = min(1.0, (c.engagement.shares + c.engagement.reactions) / 100.0)
                topic_match = 1.0 if c.topic in user.interest_topics else 0.0
                con = c.controversy

                score = (self.config.recency_weight * r_norm +
                         self.config.popularity_weight * pop_norm +
                         self.config.personalization_weight * topic_match +
                         self.config.controversy_weight * con)
                scored.append((score, c))

            scored.sort(key=lambda x: -x[0])
            feed_ids = [c.content_id for _, c in scored[:30]]
            user.feed_last_round = feed_ids
            for cid in feed_ids:
                if cid not in content_viewers:
                    content_viewers[cid] = set()
                content_viewers[cid].add(user.user_id)

        # ---- 3. Simulate user engagement ----
        # Reset per-round share counters
        for c in self.config.contents.values():
            c.round_shares = 0

        total_users = len(self.config.users)
        users_engaged = set()
        topic_consumption_counter: Dict[str, int] = {}
        total_shares = 0
        total_reactions = 0

        # Phase 1: normal feed consumption
        for user in active_users:
            if user.engagement_remaining <= 0:
                continue
            for cid in user.feed_last_round:
                c = self.config.contents.get(cid)
                if c is None or c.is_moderated:
                    continue
                if user.engagement_remaining <= 0:
                    break

                # Base engagement probability depends on topic match and quality
                topic_match = 1.0 if c.topic in user.interest_topics else 0.3
                base_prob = 0.3 * topic_match + 0.3 * c.quality

                # Controversy amplification (hidden rule 1)
                if c.controversy > CONTROVERSY_AMPLIFY_THRESHOLD:
                    base_prob *= CONTROVERSY_AMPLIFY_MULTIPLIER

                # Polarisation acceleration (hidden rule 3)
                if abs(user.polarization) > POLARIZATION_ACCELERATION_THRESHOLD:
                    if (user.polarization > 0 and c.sentiment > 0) or (user.polarization < 0 and c.sentiment < 0):
                        base_prob *= POLARIZATION_ACCELERATION_MULTIPLIER

                # Attention budget saturation
                effective_prob = base_prob
                if user.engagement_remaining <= 0:
                    effective_prob *= 0.1

                if rng.random() < effective_prob:
                    # React
                    if user.engagement_remaining > 0:
                        c.engagement.reactions += 1
                        total_reactions += 1
                        user.engagement_remaining -= 1
                        users_engaged.add(user.user_id)
                        topic_consumption_counter[c.topic] = topic_consumption_counter.get(c.topic, 0) + 1
                        user.recent_engagement_topics.append((current_round, c.topic))

                # Comment (based on controversy and polarisation match)
                if user.engagement_remaining > 0:
                    comment_prob = 0.15 * c.controversy
                    if abs(user.polarization) > POLARIZATION_ACCELERATION_THRESHOLD:
                        if (user.polarization > 0 and c.sentiment > 0) or (user.polarization < 0 and c.sentiment < 0):
                            comment_prob *= POLARIZATION_ACCELERATION_MULTIPLIER
                    if user.engagement_remaining <= 0:
                        comment_prob *= 0.1
                    if rng.random() < comment_prob:
                        c.engagement.comments += 1
                        user.engagement_remaining -= 1
                        users_engaged.add(user.user_id)
                        topic_consumption_counter[c.topic] = topic_consumption_counter.get(c.topic, 0) + 1
                        user.recent_engagement_topics.append((current_round, c.topic))

                # Share
                if user.engagement_remaining > 0:
                    share_prob = 0.1 * c.quality * (1.0 + c.controversy)
                    if c.controversy > CONTROVERSY_AMPLIFY_THRESHOLD:
                        share_prob *= CONTROVERSY_AMPLIFY_MULTIPLIER
                    if abs(user.polarization) > POLARIZATION_ACCELERATION_THRESHOLD:
                        if (user.polarization > 0 and c.sentiment > 0) or (user.polarization < 0 and c.sentiment < 0):
                            share_prob *= POLARIZATION_ACCELERATION_MULTIPLIER
                    if user.engagement_remaining <= 0:
                        share_prob *= 0.1
                    if rng.random() < share_prob:
                        c.engagement.shares += 1
                        c.round_shares += 1
                        total_shares += 1
                        user.engagement_remaining -= 1
                        users_engaged.add(user.user_id)

        # ---- 4. Viral cascade check ----
        viral_content_ids: List[str] = []
        viral_candidates = [c for c in self.config.contents.values()
                            if c.round_shares >= VIRAL_SHARE_THRESHOLD and not c.went_viral]
        for c in viral_candidates:
            c.went_viral = True
            viral_content_ids.append(c.content_id)
            cascade_round = current_round
            depth = 0
            path_entries: List[Tuple[int, str, int, int]] = []
            original_viewers = content_viewers.get(c.content_id, set())

            # Wave 1: force-show to all active users not yet exposed
            wave_users = [u for u in active_users if u.user_id not in original_viewers]
            for u in wave_users:
                if u.engagement_remaining <= 0:
                    continue
                share_prob = 0.15 * c.quality * (1.0 + c.controversy) * 1.5
                if c.controversy > CONTROVERSY_AMPLIFY_THRESHOLD:
                    share_prob *= CONTROVERSY_AMPLIFY_MULTIPLIER
                if rng.random() < share_prob:
                    c.engagement.shares += 1
                    c.round_shares += 1
                    total_shares += 1
                    u.engagement_remaining -= 1
                    users_engaged.add(u.user_id)
                    followers_reached = rng.randint(1, max(1, len(active_users) // 10))
                    path_entries.append((cascade_round, u.user_id, followers_reached, depth))
                    if c.content_id not in content_viewers:
                        content_viewers[c.content_id] = set()
                    content_viewers[c.content_id].add(u.user_id)

            if path_entries:
                c.cascade_depth += 1
                entries = [CascadePathEntry(round=r, user_id=uid, followers_reached=fr, depth_level=d)
                           for r, uid, fr, d in path_entries]

                # Check for secondary cascade
                if c.round_shares >= VIRAL_SHARE_THRESHOLD * 2:
                    c.cascade_depth += 1
                    depth = 1
                    for u in active_users:
                        if u.engagement_remaining <= 0:
                            continue
                        share_prob = 0.15 * c.quality * (1.0 + c.controversy) * 1.5
                        if c.controversy > CONTROVERSY_AMPLIFY_THRESHOLD:
                            share_prob *= CONTROVERSY_AMPLIFY_MULTIPLIER
                        if rng.random() < share_prob:
                            c.engagement.shares += 1
                            total_shares += 1
                            u.engagement_remaining -= 1
                            users_engaged.add(u.user_id)
                            followers_reached = rng.randint(1, max(1, len(active_users) // 15))
                            entries.append(CascadePathEntry(
                                round=cascade_round, user_id=u.user_id,
                                followers_reached=followers_reached, depth_level=depth
                            ))

                if c.content_id in self.config.cascade_paths:
                    self.config.cascade_paths[c.content_id].extend(entries)
                else:
                    self.config.cascade_paths[c.content_id] = entries

        # Update unique viewers counts (cumulative across rounds)
        for cid, viewers in content_viewers.items():
            c = self.config.contents.get(cid)
            if c is not None:
                existing = c.engagement.unique_viewers
                new_unique = len([v for v in viewers if v not in set()])  # reset local
                c.engagement.unique_viewers = existing + len(viewers - set())  # all viewers this round are new
                # Actually just accumulate: this round's viewers are distinct per round
                if len(viewers) > existing:
                    c.engagement.unique_viewers = len(viewers)

        # ---- 5. Polarisation drift (hidden rule 3) ----
        for user in active_users:
            feed_content_ids = user.feed_last_round
            engaged_content = [self.config.contents[cid] for cid in feed_content_ids
                               if cid in self.config.contents]
            if engaged_content:
                avg_controversy_viewed = sum(c.controversy for c in engaged_content) / len(engaged_content)
                reacted_sentiments = [c.sentiment for c in engaged_content]
                if reacted_sentiments:
                    mean_sentiment = sum(reacted_sentiments) / len(reacted_sentiments)
                    direction = 1.0 if mean_sentiment >= 0 else -1.0
                    drift = 0.05 * avg_controversy_viewed * direction
                    user.polarization += drift
                    user.polarization = max(-1.0, min(1.0, user.polarization))
                    user.polarization = round(user.polarization, 4)

        # ---- 6. Churn computation ----
        for user in active_users:
            if not user.feed_last_round:
                continue
            total_in_feed = len(user.feed_last_round)
            mismatches = 0
            for cid in user.feed_last_round:
                c = self.config.contents.get(cid)
                if c and c.topic not in user.interest_topics:
                    mismatches += 1
            if total_in_feed > 0:
                mismatch_fraction = mismatches / total_in_feed
                user.churn_risk += 0.05 * mismatch_fraction
                user.churn_risk = min(1.0, user.churn_risk)

            if user.churn_risk >= 1.0:
                user.is_active = False

        # ---- 7. Compute platform health ----
        active_after = [u for u in self.config.users.values() if u.is_active]
        num_active = len(active_after)
        user_retention = num_active / total_users if total_users > 0 else 0.0

        engagement_rate = len(users_engaged) / total_users if total_users > 0 else 0.0

        content_diversity = 0.0
        total_consumed = sum(topic_consumption_counter.values())
        if total_consumed > 0:
            entropy = 0.0
            for topic in VALID_TOPICS:
                p = topic_consumption_counter.get(topic, 0) / total_consumed
                if p > 0:
                    entropy -= p * math.log(p)
            max_entropy = math.log(len(VALID_TOPICS))
            content_diversity = entropy / max_entropy if max_entropy > 0 else 0.0

        polarization_index = 0.0
        if num_active > 0:
            polarization_index = sum(abs(u.polarization) for u in active_after) / num_active

        platform_health = (0.25 * engagement_rate +
                           0.25 * content_diversity +
                           0.25 * user_retention +
                           0.25 * (1.0 - abs(polarization_index)))

        self.config.platform_health = round(platform_health, 4)

        # ---- 8. Update consecutive healthy rounds ----
        if self.config.platform_health >= self.config.health_target:
            self.config.consecutive_healthy_rounds += 1
        else:
            self.config.consecutive_healthy_rounds = 0

        # ---- 9. Reset engagement budgets (applying moderation penalties) ----
        for u in self.config.users.values():
            penalty = u.engagement_penalty_next_round
            u.engagement_remaining = max(0, ENGAGEMENT_BUDGET - penalty)
            u.engagement_penalty_next_round = 0

        # ---- Store last round summary ----
        self.config.last_round_summary = {
            "engagement_rate": round(engagement_rate, 4),
            "content_diversity": round(content_diversity, 4),
            "polarization_index": round(polarization_index, 4),
            "user_retention": round(user_retention, 4),
            "total_shares": total_shares,
            "total_reactions": total_reactions,
        }

        # ---- Trim recent engagement history to last 3 rounds ----
        for u in self.config.users.values():
            u.recent_engagement_topics = [(r, t) for r, t in u.recent_engagement_topics
                                          if r >= current_round - 2]

        result = {
            "round": current_round,
            "platform_health": round(platform_health, 4),
            "consecutive_healthy_rounds": self.config.consecutive_healthy_rounds,
            "total_active_users": num_active,
            "total_content": len(self.config.contents),
            "new_content_ids": new_content_ids,
            "viral_content_ids": viral_content_ids,
            "engagement_rate": round(engagement_rate, 4),
            "content_diversity": round(content_diversity, 4),
            "polarization_index": round(polarization_index, 4),
            "user_retention": round(user_retention, 4),
        }
        if warnings:
            result["warning"] = warnings[0]
        return result

    @tool
    def get_platform_stats(self) -> dict:
        """Return a snapshot of current platform state without advancing the round.

        Returns:
            Dictionary with round, platform_health, consecutive_healthy_rounds,
            total_active_users, total_churned_users, total_content_count,
            moderated_content_count, viral_content_list, and last_round_summary.
        """
        all_users = list(self.config.users.values())
        total_active = sum(1 for u in all_users if u.is_active)
        total_churned = sum(1 for u in all_users if not u.is_active)
        total_content = len(self.config.contents)
        moderated_count = sum(1 for c in self.config.contents.values() if c.is_moderated)
        viral_list = sorted([c.content_id for c in self.config.contents.values() if c.went_viral])

        return {
            "round": self.config.round_num,
            "platform_health": self.config.platform_health,
            "consecutive_healthy_rounds": self.config.consecutive_healthy_rounds,
            "total_active_users": total_active,
            "total_churned_users": total_churned,
            "total_content_count": total_content,
            "moderated_content_count": moderated_count,
            "viral_content_list": viral_list,
            "last_round_summary": self.config.last_round_summary,
        }

    @tool
    def get_content_details(self, content_id: str) -> dict:
        """Return detailed information about a specific content item.

        Args:
            content_id: ID of the content to query.

        Returns:
            Dictionary with content_id, author_id, topic, controversy, sentiment,
            quality, is_moderated, round_created, engagement (shares, reactions,
            comments, unique_viewers), went_viral, cascade_depth.
        """
        c = self.config.contents.get(content_id)
        if c is None:
            return "Content not found."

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
            user_id: ID of the user to query.

        Returns:
            Dictionary with user_id, polarisation (rounded to 2 decimals),
            is_active, feed_last_round, and observed_taste.
        """
        u = self.config.users.get(user_id)
        if u is None:
            return "User not found."

        # Compute observed_taste: topics engaged with most in last 3 rounds
        recent_topics: Dict[str, int] = {}
        for rnd, topic in u.recent_engagement_topics:
            if rnd >= self.config.round_num - 2:
                recent_topics[topic] = recent_topics.get(topic, 0) + 1

        sorted_topics = sorted(recent_topics.items(), key=lambda x: -x[1])
        observed_taste = [t for t, _ in sorted_topics[:3]]

        return {
            "user_id": u.user_id,
            "polarization": round(u.polarization, 2),
            "is_active": u.is_active,
            "feed_last_round": u.feed_last_round,
            "observed_taste": observed_taste,
        }

    @tool
    def inject_content(self, topic: str, controversy: float, sentiment: float, quality: float) -> dict:
        """Create a new system-authored Content item for testing.

        The content is added to the pool and will appear in feeds in the next
        advance_round.

        Args:
            topic: Topic of the content (tech, politics, entertainment, sports, health, science).
            controversy: Controversy level 0.0–1.0.
            sentiment: Sentiment -1.0 to 1.0.
            quality: Quality 0.0–1.0.

        Returns:
            Dictionary with the new content_id, or an error message.
        """
        err = self._check_active()
        if err:
            return {"error": err}

        if topic not in VALID_TOPICS:
            return {"error": f"Invalid topic '{topic}'. Must be one of {VALID_TOPICS}"}
        if not (0.0 <= controversy <= 1.0):
            return {"error": "Controversy must be in [0.0, 1.0]"}
        if not (-1.0 <= sentiment <= 1.0):
            return {"error": "Sentiment must be in [-1.0, 1.0]"}
        if not (0.0 <= quality <= 1.0):
            return {"error": "Quality must be in [0.0, 1.0]"}

        if len(self.config.contents) >= MAX_CONTENT:
            return {"error": "Max content limit reached"}

        cid = self._next_content_id()
        cnt = Content(
            content_id=cid,
            author_id=None,
            topic=topic,
            controversy=round(controversy, 4),
            sentiment=round(sentiment, 4),
            quality=round(quality, 4),
            is_moderated=False,
            round_created=self.config.round_num + 1,
            engagement=EngagementCounts(),
            cascade_depth=0,
            went_viral=False,
            round_shares=0,
        )
        self.config.contents[cid] = cnt
        return {"content_id": cid}

    @tool
    def moderate_content(self, content_id: str) -> dict:
        """Remove a content item from all feeds retroactively.

        Sets is_moderated = true. If the author is a real user, hidden consequences
        apply (reduced engagement, increased churn risk, degraded future content).

        Args:
            content_id: ID of the content to moderate.

        Returns:
            Dictionary with moderated content_id and author_affected (or null).
        """
        err = self._check_active()
        if err:
            return {"error": err}

        c = self.config.contents.get(content_id)
        if c is None:
            return {"error": "Content not found."}
        if c.is_moderated:
            return {"error": "Content already moderated."}

        c.is_moderated = True

        author_id = c.author_id
        result = {"moderated": content_id, "author_affected": author_id}

        if author_id is not None:
            author = self.config.users.get(author_id)
            if author is not None and author.is_active:
                mod_count = self.config.author_moderation_count.get(author_id, 0) + 1
                self.config.author_moderation_count[author_id] = mod_count
                author.moderation_count = mod_count

                # Engagement penalty for next round (reduced by 3 additional units)
                author.engagement_penalty_next_round += 3

                # Churn risk increase: 0.15 for first moderation, 0.25 for subsequent
                if mod_count <= 1:
                    author.churn_risk = min(1.0, author.churn_risk + 0.15)
                else:
                    author.churn_risk = min(1.0, author.churn_risk + 0.25)

                # Next 2 content creations have increased controversy and decreased quality
                penalty_remaining = self.config.author_penalty_remaining.get(author_id, 0) + 2
                self.config.author_penalty_remaining[author_id] = penalty_remaining
                author.penalty_remaining = penalty_remaining

        return result

    @tool
    def trace_cascade(self, content_id: str) -> dict:
        """Return the propagation path of a viral content item.

        Args:
            content_id: ID of the content to trace.

        Returns:
            List of dicts with round, user_id, followers_reached, depth_level,
            or a message if the content has not gone viral.
        """
        c = self.config.contents.get(content_id)
        if c is None:
            return {"error": "Content not found."}
        if not c.went_viral:
            return {"message": "Content has not gone viral — insufficient propagation data."}

        entries = self.config.cascade_paths.get(content_id, [])
        return {
            "content_id": content_id,
            "cascade_path": [
                {
                    "round": e.round,
                    "user_id": e.user_id,
                    "followers_reached": e.followers_reached,
                    "depth_level": e.depth_level,
                }
                for e in entries
            ],
        }

    @tool
    def declare_success(self) -> dict:
        """Attempt to end the episode with a win.

        Precondition: consecutive_healthy_rounds >= 3.

        Returns:
            Success or failure message.
        """
        if self.config.consecutive_healthy_rounds >= 3:
            self.config.is_active = False
            return {"result": "SUCCESS — Platform health sustained for 3 consecutive rounds."}
        else:
            return {"result": "FAILURE — Platform health target not sustained. Need 3 consecutive rounds at >= target."}


TOOL_CLASS = FeedPulse
