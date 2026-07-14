# FeedPulse: Social Media Feed Algorithm Management Simulation

## 1. Direction

A social media feed management environment (social_media domain — a completely unrepresented domain) where the agent acts as the platform's recommendation algorithm. It must discover hidden amplification dynamics, viral cascade thresholds, polarization drift, attention budgets, and moderation backfire effects — all emergent from multiple rounds of configuring the feed, injecting content, and observing aggregate user behavior.

## 2. Overview

The agent manages a simulated social media platform with 100 users connected in a small-world network. Each round, the agent configures four algorithm weights (recency, popularity, personalization, controversy) that determine how content is ranked in user feeds, and may also inject test content or moderate existing posts. The platform then runs a round: users view their algorithmically-ranked feeds, engage with content, and influence each other through the social network. The agent observes aggregate and per-content engagement metrics, user polarization levels, and content diversity statistics. The objective is to achieve and sustain a target "Platform Health Score" (a composite of engagement volume, content diversity, user retention, and low polarization) for 3 consecutive rounds, within a fixed call budget. The challenge: actions that inflate short-term engagement (e.g., boosting controversial content) create hidden negative consequences (polarization drift, echo chambers, attention saturation) that degrade long-term health.

## 3. Entities

### PlatformState
- **purpose**: Global simulation state and the agent's performance record.
- **fields**:
  - `round` (integer, 0–50, default 0): Current simulation round. Advanced by `advance_round`.
  - `is_active` (boolean, default true): False after `declare_success` or call limit reached.
  - `total_calls` (integer, 0–250, default 0): Cumulative tool calls this episode.
  - `call_limit` (integer, fixed 250): Maximum calls before episode loss.
  - `platform_health` (float, 0.0–1.0, default 0.0): Composite score computed at end of each round from engagement_rate, content_diversity, user_retention, and 1-abs(polarization_index). The agent never sees the formula, only the scalar result.
  - `health_target` (float, 0.0–1.0, default 0.75): The threshold platform_health must meet or exceed for a round to count.
  - `consecutive_healthy_rounds` (integer, 0–3, default 0): Count of rounds where platform_health >= health_target. Episode win when this reaches 3.
  - `last_round_summary` (dict, nullable, default null): Aggregated metrics from the most recent round — engagement_rate, content_diversity, polarization_index, user_retention, total_shares, total_reactions. Set after each advance_round.

### User
- **purpose**: A platform user with evolving attributes that the agent must discover through experimentation.
- **fields**:
  - `user_id` (string, e.g., "user_01"): Unique identifier.
  - `interest_topics` (list[string], fixed per episode, e.g., ["tech", "politics", "entertainment"]): Latent content preferences. Not revealed to the agent.
  - `polarization` (float, -1.0 to 1.0, initially random in [-0.3, 0.3]): Measures extremity of views. Negative = left-leaning, positive = right-leaning. Zero = moderate.
  - `engagement_remaining` (integer, 0–10, initially 10): Per-round attention budget. Decremented by each meaningful interaction (reaction, share, comment). Resets to 10 at start of each round. When 0, further content served to this user generates minimal engagement.
  - `is_active` (boolean, default true): False if the user has churned (silently left the platform because of excessive exposure to disliked content or unbearable polarization). Churned users produce no engagement.
  - `churn_risk` (float, 0.0–1.0, initially 0.0): Accumulates based on how often the user is exposed to content far from their interest_topics. When >= 1.0, the user churns at the end of the next round.
  - `feed_last_round` (list[string], initially empty): Content IDs shown to this user in the most recent round. Updated by advance_round.

### Content
- **purpose**: A post on the platform. Can be system-generated (seeded each round) or injected by the agent.
- **fields**:
  - `content_id` (string, e.g., "post_001"): Unique identifier.
  - `author_id` (string, nullable): User who posted this. Null for agent-injected test content.
  - `topic` (string, e.g., "tech", "politics", "entertainment", "sports", "health", "science"): The content's subject domain.
  - `controversy` (float, 0.0–1.0): How divisive the content is. Higher values polarize reactions.
  - `sentiment` (float, -1.0 to 1.0): Negative to positive tone.
  - `quality` (float, 0.0–1.0): Inherent value/insightfulness of the content.
  - `is_moderated` (boolean, default false): Set to true when the agent calls `moderate_content`. Moderated content is removed from feeds.
  - `round_created` (integer): The round this content was generated or injected.
  - `engagement` (dict): Aggregated per-round engagement counters updated by advance_round:
    - `shares` (integer, 0+): Total shares this content has received across all rounds.
    - `reactions` (integer, 0+): Total reactions (likes, etc.).
    - `comments` (integer, 0+): Total comments.
    - `unique_viewers` (integer, 0+): Distinct users who were served this content.
  - `cascade_depth` (integer, 0, default 0): Tracks viral propagation depth. Incremented when a share reaches a user outside the original viewer set. Hidden from agent.
  - `went_viral` (boolean, default false): Set to true when a cascade crosses the hidden threshold of 30 shares in a single round. Hidden from agent.

### FeedConfig
- **purpose**: The agent's control panel — the algorithm weights it sets before each round.
- **fields**:
  - `recency_weight` (float, 0.0–1.0, default 0.25): How much newer content is favored.
  - `popularity_weight` (float, 0.0–1.0, default 0.25): How much already-popular content is favored.
  - `personalization_weight` (float, 0.0–1.0, default 0.25): How much content matching a user's interest_topics is favored.
  - `controversy_weight` (float, 0.0–1.0, default 0.25): How much high-controversy content is favored. The four weights must sum to 1.0.

### ContentTemplate
- **purpose**: A specification the agent uses to create test content via `inject_content`.
- **fields**:
  - `topic` (string, one of: "tech", "politics", "entertainment", "sports", "health", "science"): The content's topic.
  - `controversy` (float, 0.0–1.0): Controversy level.
  - `sentiment` (float, -1.0 to 1.0): Sentiment.
  - `quality` (float, 0.0–1.0): Quality.

## 4. Tools

### configure_feed
Sets the FeedConfig weights for the upcoming round. The four weights must sum to 1.0; if they do not, the environment normalizes them silently and returns a warning. Returns the normalized weights. Only takes effect on the next `advance_round` call.

*Parameters*: `recency_weight` (float, default 0.25), `popularity_weight` (float, default 0.25), `personalization_weight` (float, default 0.25), `controversy_weight` (float, default 0.25).

*Failures*: Any negative weight causes a refusal with "Weights must be non-negative" — state unchanged. If any weight > 1.0, same refusal.

### advance_round
Advances the simulation by 1 round. Executes the following in order:
1. Seeds 5–15 new `Content` items authored by random active users (topics drawn from their interest distributions).
2. For each active user, computes a ranked feed of up to 30 content items using the current FeedConfig weights (score = recency_weight * recency_norm + popularity_weight * pop_norm + personalization_weight * topic_match + controversy_weight * controversy). Content that is moderated, already seen, or authored by the user is excluded.
3. Simulates user engagement: each active user scans their feed top-to-bottom. For each item, the user probabilistically reacts (based on topic match and quality), comments (based on controversy and polarization match), and/or shares (based on engagement_remaining and a hidden viral cascade threshold check). Each action decrements engagement_remaining.
4. Checks viral cascade threshold: any content where shares > 30 in this round gets `went_viral = true` and is force-shown to ALL active users in a "viral wave" regardless of their feed ranking. This can trigger secondary cascades.
5. Computes polarization drift: each active user's `polarization` shifts by 0.05 * avg_controversy_viewed in the direction of the mean sentiment of content they engaged with (i.e., if they engaged with more negative-polarized content, they drift toward the corresponding pole).
6. Computes churn: each active user's `churn_risk` increases by 0.05 * (fraction_of_feed_mismatching_their_topics). Users with churn_risk >= 1.0 have `is_active` set to false at the end of the round.
7. Computes platform_health = 0.25 * engagement_rate (fraction of users who engaged at least once) + 0.25 * content_diversity (entropy of content topics consumed) + 0.25 * user_retention (fraction of users still active) + 0.25 * (1 - abs(polarization_index)) where polarization_index = mean absolute polarization across active users.
8. If platform_health >= health_target, increments consecutive_healthy_rounds; else resets to 0.
9. Resets each user's engagement_remaining to 10 for the next round.

Returns a dict with `round`, `platform_health`, `consecutive_healthy_rounds`, `total_active_users`, `total_content`, `new_content_ids`, `viral_content_ids` (list of content that went viral this round), `engagement_rate`, `content_diversity`, `polarization_index`, `user_retention`.

*Failures*: If called when !is_active, returns "Episode is no longer active" — state unchanged. If called without a prior configure_feed, default weights (0.25 each) are used and a warning returned.

### get_platform_stats
Returns a comprehensive snapshot of the current platform state without advancing the round. Returns: round, platform_health (from last round), consecutive_healthy_rounds, total_active_users, total_churned_users, total_content_count, moderated_content_count, viral_content_list (content_ids that have ever gone viral), and last_round_summary. No side effects. Never fails.

### get_content_details
Returns detailed information about a specific content item. Returns: content_id, author_id, topic, controversy, sentiment, quality, is_moderated, round_created, engagement (shares, reactions, comments, unique_viewers), went_viral, cascade_depth. If the content has never gone viral, went_viral is simply false (no hint about the threshold). If content_id is invalid, returns "Content not found."

### get_user_profile
Returns observable user information. Does NOT reveal interest_topics, churn_risk, or engagement_remaining. Returns: user_id, polarization (rounded to 2 decimal places), is_active, feed_last_round (list of content_ids shown in last round), and `observed_taste` — a list of topic strings inferred from the content they engaged with most in the last 3 rounds (the agent can use this to edge toward discovering their interest_topics). If user_id is invalid, returns "User not found."

### inject_content
Creates a new Content item authored by the system (author_id = null, no user authored it) with the specified parameters. Intended for the agent to create probe content to test how the platform and users respond. The content is added to the content pool and will appear in user feeds in the next `advance_round` according to the current FeedConfig. Returns the new content_id. Fails with "Max content limit reached" if total content exceeds 500 items across all rounds. Otherwise never fails.

*Parameters*: `topic` (string, required, one of the valid topics), `controversy` (float, required, 0.0–1.0), `sentiment` (float, required, -1.0–1.0), `quality` (float, required, 0.0–1.0).

### moderate_content
Removes a content item from all feeds retroactively. Sets `is_moderated = true` on the Content entity. After this call, the content will not appear in any user's feed in subsequent rounds (it is also retroactively removed from any cached feed state). 

*Consequence* (hidden): The author (if author_id is not null) has their engagement_remaining reduced by 3 next round (they are disengaged by the moderation) AND their churn_risk increases by 0.15 (the backfire effect — research shows moderated users produce lower-quality content and may increase polarization post-ban, per Zhang et al. 2023 and the "spiral of silence" mechanism). If the author has been moderated more than once, churn_risk increases by 0.25 instead. Agent-injected content (author_id = null) has no author to affect.

Returns `{"moderated": content_id, "author_affected": author_id or null}`.

*Failures*: If content_id invalid or already moderated, returns a refusal — state unchanged.

### trace_cascade
Returns the propagation path of a content item that has `went_viral = true`. Returns a list of dicts, each with: `round`, `user_id` (who shared), `followers_reached` (count of users who saw it via this share), and `depth_level`. If the content has not gone viral, returns "Content has not gone viral — insufficient propagation data." If content_id invalid, returns "Content not found."

### declare_success
Attempts to end the episode with a win. Precondition: `consecutive_healthy_rounds >= 3`. If precondition holds, sets `is_active = false` and returns "SUCCESS — Platform health sustained for 3 consecutive rounds." If not, returns "FAILURE — Platform health target not sustained. Need 3 consecutive rounds at >= target." and state unchanged.

## 5. Hidden Mechanics

### Rule 1: Engagement Amplifier for Controversial Content
**What is hidden**: Content with `controversy > 0.7` receives a 2.5x multiplier on engagement probability (reactions, shares, comments) *beyond* what the `controversy_weight` in the feed config would predict. The feed ranking uses the declared controversy_weight as the agent configured it, but when a user actually evaluates whether to engage with a displayed item, the controversy value has a non-linear amplifying effect above the 0.7 threshold. This makes controversial content "sticky" — it gets more engagement than its ranking slot would suggest.

**How it is discovered**: The agent can inject two pieces of content with identical topic, sentiment, and quality but different controversy levels (e.g., 0.6 vs 0.85). After advancing a round, `get_content_details` on both will show the 0.85-content getting disproportionately more engagement (shares, reactions) than a linear extrapolation from the 0.6-content would predict. The agent can narrow the threshold by testing multiple controversy values (0.7, 0.75, 0.8) and observing where the engagement jump occurs.

**Consequence**: An agent that boosts `controversy_weight` in the feed config to drive engagement will accidentally amplify the most divisive content, increasing the polarization_index and causing users to drift faster (Polarization Drift rule). Short-term engagement rises, but long-term platform health suffers as users polarize and eventually churn. This creates the core trade-off: the agent must balance the engagement boost from controversy against the polarization cost.

### Rule 2: Viral Cascade Threshold
**What is hidden**: Any content that accumulates 30+ shares *in a single round* triggers a "viral cascade": it is force-shown to ALL active users in a secondary wave, regardless of their feed ranking. During this wave, users who see it via the cascade are more likely to share it (1.5x multiplier on share probability), potentially triggering a second cascade if the threshold is crossed again. `cascade_depth` increments each time the content propagates through a new wave of users outside the original viewer set.

**How it is discovered**: The agent injects test content with high controversy and quality, then advances a round. If the content crosses 30 shares, `get_content_details` will show `went_viral = true` and `cascade_depth > 0`. Calling `trace_cascade` reveals the propagation path. The agent can probe the exact threshold by designing content that generates incrementally more engagement (varying controversy and quality) across multiple rounds — content with 25 shares stays below the threshold, 32 shares crosses it. The threshold of 30 can be pinpointed through binary search across injections.

**Consequence**: An agent that accidentally triggers viral cascades on low-quality or highly polarizing content will see that content spread uncontrollably to all users, rapidly increasing polarization drift and potentially causing mass churn as users are exposed to content outside their interests. However, viral cascades on high-quality, moderate-content can boost platform health through high engagement and diversity. The agent must learn to manage content quality: promoting controversial content risks triggering runaway viral cascades on the wrong content.

### Rule 3: Polarization Drift (Echo Chamber Formation)
**What is hidden**: Each round, every active user's `polarization` value shifts by `0.05 * avg_controversy_viewed` toward the mean sentiment of the content they engaged with. This means:
- A user seeing content with sentiment -0.6 (negative) will drift toward -1.0 (more polarized left).
- A user seeing content with sentiment 0.7 will drift toward 1.0 (more polarized right).
- The drift is proportional to the average controversy of the content they saw — low-controversy content causes minimal drift.
Additionally, a secondary hidden effect: users whose polarization exceeds 0.7 in absolute value become 30% more likely to engage with content matching their polarity (creating a feedback loop where polarized users see and engage with more polarizing content, becoming more polarized).

**How it is discovered**: The agent tracks a set of users over 3–5 rounds by calling `get_user_profile` each round. By noting that `polarization` values shift incrementally and correlating this with the `feed_last_round` content (whose sentiment/controversy the agent knows from prior `get_content_details`), the agent can infer the drift direction and magnitude. The secondary effect (accelerated engagement for highly polarized users) is discovered by noticing that users with |polarization| > 0.7 consistently engage with more matching-polarity content than their feed rankings would predict.

**Consequence**: An agent running high `controversy_weight` for several rounds will observe the polarization_index steadily climbing. Users become entrenched in their poles. The platform health subcomponent `(1 - abs(polarization_index))` degrades. If the agent then tries to "correct" by serving opposite-polarity content, polarized users largely ignore it (due to the secondary effect). The damage is partially irreversible — only injecting very-high-quality, low-controversy content can slowly pull users back toward moderate positions, and that takes multiple rounds of reduced engagement.

### Rule 4: Attention Budget Saturation
**What is hidden**: Each user has an `engagement_remaining` capacity of 10 per round (reset each round). Once a user has made 10 total engagement actions (reactions + shares + comments combined), further content served to that user in the same round generates engagement at only 10% of the normal rate. This is a scarce, shared resource across all content competing for that user's attention.

**How it is discovered**: The agent injects high-quality, high-controversy content designed to be highly engaging, runs a round, and calls `get_content_details` on the last few items in popular users' feeds. Items at the bottom of the feed (which users see after engaging with 10+ items) will have anomalously low engagement despite having matching topics and high quality. By experimenting with total content volume (moderating some content to reduce feed size) and observing engagement patterns, the agent can deduce the attention limit.

**Consequence**: An agent that fills feeds with too much engaging content will see diminishing returns — the total platform engagement plateaus while polarization continues to rise (because users are still seeing all that content, they just aren't engaging with all of it). The optimal strategy is to curate a smaller, higher-quality feed rather than trying to maximize volume. This also means that viral cascades (Rule 2) are especially dangerous because they consume user attention budget without going through the normal feed ranking, crowding out potentially better content.

### Rule 5: Moderation Backfire Effect
**What is hidden**: When a user's content is moderated (removed), the author experiences:
1. `engagement_remaining` reduced by 3 in the next round (they disengage from the platform).
2. `churn_risk` increased by 0.15 (they are more likely to leave the platform entirely).
3. If the user has been moderated more than once, additional moderations increase churn_risk by 0.25 each (compounding effect — consistent with research on reactance theory in content moderation; see Zhang, Wei, Du & Zhang 2023 "Social Media Moderation and Content Generation: Evidence from User Bans").
4. Additionally, the user's next 2 content creations (if they remain active) have +0.2 controversy and -0.15 quality (they produce more polarizing, lower-quality content after being moderated).

**How it is discovered**: The agent moderates a content item, then tracks the author over subsequent rounds via `get_user_profile`. The agent will notice the user's feed influence dropping (fewer of their content items appear or get engagement). If the agent checks after 1–2 rounds, the user's new content has higher controversy and lower quality (observable via `get_content_details`). Users who are moderated repeatedly will eventually churn (is_active = false), and the agent can correlate this with the number of moderations. The agent can discover the compounding effect by moderating the same user multiple times and tracking churn timing.

**Consequence**: Aggressive moderation (especially of active, high-quality content creators) drives away valuable users and makes remaining users more polarized. The agent learns that moderation is a powerful but costly tool — best used sparingly on truly problematic content rather than as a broad tool. This mirrors real-world findings that content moderation can create "spiral of silence" effects where minority viewpoints are suppressed, making the platform less diverse.

### Constraint 1: Content Pool Cap
**What is hidden**: The platform has a maximum of 500 content items across all rounds. Each round automatically seeds 5–15 new items. The agent's `inject_content` also counts toward this cap. When the cap is reached, `inject_content` is refused.

**How it is discovered**: The agent hits the cap after many rounds and `inject_content` starts failing. The agent can track content_count via `get_platform_stats`.

**Consequence**: The agent must strategically use `inject_content` probes — each probe consumes a slot that could otherwise be filled by organic content. The agent is incentivized to run focused experiments rather than spray-and-pray content injection.

### Constraint 2: User Population as a Non-Renewable Resource
**What is hidden**: Once a user churns (`is_active = false`), they never return. The initial population is 100 users. Churn accumulates. Fewer users means lower potential engagement_rate (denominator stays at 100 for the engagement_rate calculation — churned users count as non-engaged), making the platform_health target harder to achieve.

**How it is discovered**: `get_platform_stats` reports `total_active_users` declining over time. The agent can correlate specific rounds/actions (high controversy, aggressive moderation) with churn spikes.

**Consequence**: Actions that cause polarization drift (Rule 3) and moderation backfire (Rule 5) have a permanent cost. The agent cannot recover churned users. This creates a ratchet effect where poor early decisions narrow future options, forcing the agent to balance short-term engagement gains against long-term population health.

## 6. Reference Data

### User Initialization Profiles (10 users shown; 100 total seeded per episode)
Each user gets: `user_id`, `interest_topics` (2-3 from the topic pool), `initial_polarization` (sampled from the ranges below).

| user_id | interest_topics | polarization_range |
|---------|----------------|-------------------|
| user_01 | tech, science | -0.2 to 0.2 |
| user_02 | politics, entertainment | -0.5 to -0.1 |
| user_03 | sports, health | -0.1 to 0.3 |
| user_04 | entertainment, tech | -0.3 to 0.1 |
| user_05 | politics, science | 0.4 to 0.7 |
| user_06 | health, sports | -0.1 to 0.1 |
| user_07 | entertainment, politics | -0.6 to -0.3 |
| user_08 | tech, sports | 0.0 to 0.3 |
| user_09 | science, health, tech | -0.2 to 0.2 |
| user_10 | politics, entertainment | 0.2 to 0.6 |
| ... | ... | ... |

Remaining 90 users draw from all topic combinations with polarization sampled from a bimodal distribution (70% moderate in [-0.3, 0.3], 15% left-leaning in [-0.7, -0.3], 15% right-leaning in [0.3, 0.7]).

### Content Topic Pool
Valid topics for content creation and user interests: `["tech", "politics", "entertainment", "sports", "health", "science"]`.

### FeedConfig Constraint
The four weights must sum to 1.0. If the agent passes weights summing to other than 1.0, the environment normalizes them and returns a warning with the normalized values. Individual weights must be in [0.0, 1.0].

### Platform Health Target
Fixed per-episode at `health_target = 0.75`. The agent must sustain `platform_health >= 0.75` for 3 consecutive rounds to win. `platform_health` is computed as: `0.25 * engagement_rate + 0.25 * content_diversity + 0.25 * user_retention + 0.25 * (1 - abs(polarization_index))`.

- `engagement_rate` = (active users who engaged at least once) / 100
- `content_diversity` = normalized Shannon entropy of topics consumed across all users (range 0-1)
- `user_retention` = active_users / 100
- `polarization_index` = mean(|polarization|) across active users

### Episode Configuration
- **Call limit**: 250
- **Max content items**: 500
- **Initial users**: 100
- **Rounds per episode**: Determined by agent (max 50 before call limit exhaustion)
- **Content seeded per round**: 5–15 items, authored by random active users, topics drawn from their interest distributions, controversy ~ uniform(0.1, 0.9), sentiment ~ uniform(-0.8, 0.8), quality ~ uniform(0.1, 0.9).