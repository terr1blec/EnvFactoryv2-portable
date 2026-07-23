# The SilverScreen — Film Studio Simulation

## 1. Direction

A film *production studio* simulation (domain: **film**, currently uncovered) where the assistant must discover hidden multi-film mechanics — asymmetric star-director chemistry, genre popularity cycles, budget allocation sweet spots, star-power fatigue, awards-season gating, and marketing S-curves — to maximise cumulative box office and critical acclaim across 8 production seasons.

## 2. Overview

The assistant runs Silver Screen Studios, an independent film studio, for 8 production seasons. Each season the assistant can produce one film (or skip). For each film, the assistant chooses a **genre**, hires a **director** and **actors** from a rotating talent pool, allocates a **budget** across four categories (Above-the-Line talent costs, Below-the-Line production, Post-Production, and Marketing), picks a **release window** (Spring, Summer, Fall, or Winter), and then releases the film. After release, the film generates **box office revenue** and receives **critic** and **audience scores**; the studio earns revenue and can reinvest. The environment spans 8 seasons; the goal is to maximise the final **cumulative score** (total box office × 0.7 + average critic score × 0.3). Hidden mechanics — spanning multiple films and multiple seasons — reward systematic experimentation.

## 3. Entities

### 3.1 Studio

- **studio_name** (`string`): Always `"Silver Screen Studios"`.
- **season** (`integer`, 1–8): Current production season. Incremented by `advance_season()`.
- **budget** (`float`, 0–500): Available production funds. Starts at 100.0 (representing $100M). Increased by box office revenue after each film, decreased by film production budget. If budget falls below 5.0 at start of a season, the studio is bankrupt and the episode ends.
- **total_revenue** (`float`): Cumulative box office revenue across all released films.
- **reputation** (`float`, 0–100): Hidden. Starts at 30. Modified after each release by a weighted combination (critic_score × 0.4 + audience_score × 0.6). Affects talent willingness to join (tier thresholds: 0–20 = only C-list available, 21–50 = B-list, 51–80 = A-list, 81+ = any). Only qualitative description returned by tools (e.g., `"Your studio is seen as a rising player"`).
- **films_produced** (`integer`): Count of films released.
- **cumulative_critic_avg** (`float`): Average critic score across all films.
- **awards_won** (`integer`): Count of awards won. Starts at 0.

### 3.2 Talent

- **name** (`string`): Unique public name (e.g., `"Sofia Velez"`, `"Marcus Chen"`).
- **role** (`string`): `"actor"` or `"director"`.
- **tier** (`string`): `"A-list"`, `"B-list"`, `"C-list"`, or `"Rising"`. Visible.
- **base_fee** (`float`): Cost to hire, in budget units. Visible. A-list starts at 15–25, B-list 8–14, C-list 3–7, Rising 1–2.
- **tier_label** (`string`): Qualitative visible label (e.g., `"Known for intense dramatic roles"` or `"Award-winning visual stylist"`). Provides *hints* about genre affinity without revealing exact values.
- **star_power** (`float`, 0–100): Hidden. The commercial drawing power. Affects audience_score and box_office. A-list = 70–95, B-list = 40–69, C-list = 15–39, Rising = 5–25.
- **artistic_rating** (`float`, 0–100): Hidden. Critical respect. Affects critic_score. Can differ significantly from star_power (e.g., respected indie actor: low star_power, high artistic_rating).
- **genre_affinities** (`list[string]`): Hidden. 1–3 genre names where this talent performs best. Each adds a bonus when talent is used in a matching-genre film. Partially inferable from tier_label.
- **fatigue** (`float`, 0–100): Hidden. Starts at 0. Increases by 15 each time the talent is cast in a film, decreases by 5 each season the talent is not used. At fatigue > 60, talent's effective star_power and artistic_rating are reduced by 20%. Never visible directly; effects observed as diminishing returns.
- **chemistry_bonus** (`dict`): Hidden. Maps talent name → synergy score (0–20). Each actor has a hidden chemistry score with each director (and vice versa — asymmetric: actor→director bonus may differ from director→actor bonus). When the pair works together, the higher of the two directional scores is applied as a quality bonus.
- **available** (`boolean`): Whether the talent is free to hire this season. After being cast, the talent is unavailable for the next 2 seasons (simulating production schedule). Resets after.

### 3.3 Film

- **film_id** (`string`): Auto-generated, e.g., `"film_001"`.
- **season_produced** (`integer`): Season in which the film was released.
- **title** (`string`): Auto-generated from genre + director name (e.g., `"Neon Dreams – A Sofia Velez Film"`).
- **genre** (`string`): One of: `Action`, `Comedy`, `Drama`, `Horror`, `SciFi`, `Romance`, `Thriller`, `Animation`. Chosen at development.
- **director** (`string`): Hired director name.
- **lead_actor** (`string`): Hired lead actor name.
- **supporting_actor** (`string` or null): Optional second actor.
- **budget_allocations** (`dict`): `{atl: float, btl: float, post: float, marketing: float}`. Must sum to the film's total budget.
- **release_window** (`string`): `"Spring"`, `"Summer"`, `"Fall"`, or `"Winter"`.
- **quality_score** (`float`, 0–100): Hidden. Computed from budget allocation ratios + talent stats + chemistry + genre fit. Determines baseline reception.
- **critic_score** (`float`, 0–100): Hidden until `get_film_results()`. Derived from quality_score, artistic_rating of talent, genre factors, and awards eligibility.
- **audience_score** (`float`, 0–100): Hidden until `get_film_results()`. Derived from quality_score, star_power of talent, genre popularity cycle, marketing spend.
- **box_office** (`float`): Hidden until `get_film_results()`. Revenue in budget units (tens of millions). Derived from audience_score × genre_cycle_multiplier × marketing_multiplier × awards_multiplier.
- **awards_eligible** (`boolean`): Hidden. True if released in `"Fall"` or `"Winter"` and critic_score >= 70.
- **award_won** (`boolean`): Hidden. If awards_eligible, 30% chance of winning, increasing to 50% if critic_score >= 85. Set at release.
- **status** (`string`): `"in_development"`, `"in_production"`, `"released"`.

### 3.4 GenreCatalog

- **name** (`string`): Genre name (one of the 8 above).
- **description** (`string`): Qualitative flavor text visible to the assistant, e.g., `"Action films deliver spectacle and high-energy set pieces."` No numeric data.
- **base_appeal** (`float`): Hidden baseline multiplier (0.8–1.2). Combined with genre_cycle_multiplier at release time.

### 3.5 TalentPool

- **available_actors** (`list[Talent]`): Actors not on cooldown, filtered by studio reputation tier thresholds.
- **available_directors** (`list[Talent]`): Directors not on cooldown, similarly filtered.
- **all_talent** (`list[Talent]`): Master list of all talent (20 actors + 10 directors total). Some are initially unavailable (simulating other commitments) and become available as seasons advance.
- **talent_on_cooldown** (`list[Talent]`): Talent currently unavailable due to recent use. Duration: 2 seasons.

### 3.6 AudienceTrend

- **current_cycle_position** (`integer`, 1–8): Hidden. Advances each season.
- **genre_multipliers** (`dict`): Hidden. Maps each genre to a multiplier (0.6–1.4) for the current season. The cycle follows a deterministic sinusoidal pattern over 8 positions: each season, the "hot" genre changes, and previously hot genres cool. The pattern is designed so that every genre is hot exactly once and cold exactly once across the 8 seasons.
- **cycle_hints** (`dict`): Maps season → qualitative hint string, returned by `get_audience_forecast()`.

## 4. Tools

### 4.1 `get_studio_status()`

Returns current studio state: season, budget, reputation (qualitative label only), films_produced, cumulative_revenue, cumulative_critic_avg, awards_won, status (active/bankrupt/completed).

**Parameters**: None.  
**Failure**: Never.

### 4.2 `query_available_talent(talent_type=None)`

Lists all available talent (actors and directors) whose tier is accessible given current studio reputation. Returns a list of talent summaries: name, role, tier, base_fee, tier_label, and availability status. If `talent_type` is `"actor"` or `"director"`, filters by role.

**Parameters**:
- `talent_type` (`string`, optional): `"actor"`, `"director"`, or `None` (all).

**Failure**: If `talent_type` not one of the valid values, returns `"Invalid talent type."` State unchanged.

### 4.3 `inspect_talent(name)`

Returns detailed visible information for a specific talent: name, role, tier, base_fee, tier_label, and a qualitative fatigue hint (e.g., `"Marcus has been working consistently lately — he might be running on fumes"` if fatigue > 40).

**Parameters**:
- `name` (`string`, required): Talent name.

**Failure**: If talent not found, returns `"No talent found with that name."` State unchanged.

### 4.4 `develop_film(genre)`

Starts a new film project. Sets aside a placeholder budget (deducts 5 units as development cost from studio budget). Returns a `film_id` and status `"in_development"`. Only one film can be in development at a time. If a film is already in development, returns `"A film is already in development. Complete or cancel it first."`

**Parameters**:
- `genre` (`string`, required): One of `Action`, `Comedy`, `Drama`, `Horror`, `SciFi`, `Romance`, `Thriller`, `Animation`.

**Failure**: 
- Invalid genre: `"Unknown genre."` No budget deducted.
- Film already in development: refusal message, no state change.
- Budget < 5: `"Studio budget insufficient for development costs."`

### 4.5 `cancel_film()`

Cancels the current in-development film. No budget is refunded. Sets the film's status to `"cancelled"` and frees the development slot. Returns `"Film project cancelled."`

**Failure**: If no film in development, `"No film project to cancel."`

### 4.6 `hire_talent(film_id, role, talent_name)`

Hires a named talent for the specified role (`"director"`, `"lead_actor"`, or `"supporting_actor"`) for the film. Deducts the talent's `base_fee` from studio budget. The talent becomes unavailable for the next 2 seasons (cooldown). Multiple roles can be filled across multiple calls. If `role` is `"director"` and a director was already hired, replaces them (old director refunded, new one hired). Same for lead/supporting.

**Parameters**:
- `film_id` (`string`, required).
- `role` (`string`, required): One of `"director"`, `"lead_actor"`, `"supporting_actor"`.
- `talent_name` (`string`, required): Exact name string.

**Failure**:
- Film not found or not in development: `"Film not found or not in development."`
- Talent not available: `"[Name] is not currently available."`
- Budget < talent's base_fee: `"Insufficient budget to hire [name]."`
- Role already filled with same talent: `"[Name] is already hired for this role."`
- Hiring supporting_actor without a lead_actor: `"You must hire a lead actor before a supporting actor."`

### 4.7 `allocate_budget(film_id, atl, btl, post, marketing)`

Allocates the film's total production budget across four categories. The sum of the four values becomes the film's total budget (deducted from studio budget). Each value must be ≥ 0 and the total must be between 10 and 80. Can only be called once per film. If allocation was already made, returns `"Budget already allocated for this film."`

**Parameters**:
- `film_id` (`string`, required).
- `atl` (`float`, required): Spend on Above-the-Line (talent, writer, producer).
- `btl` (`float`, required): Spend on Below-the-Line (crew, equipment, sets, locations).
- `post` (`float`, required): Spend on Post-Production (editing, VFX, sound, music).
- `marketing` (`float`, required): Spend on Marketing & Distribution.

**Failure**:
- Sum < 10 or > 80: `"Total budget must be between 10 and 80."`
- Any negative value: `"Allocation values must be non-negative."`
- Film not in development: `"Film not found."`
- Budget already allocated: refusal message.
- Studio budget < total: `"Studio budget insufficient."`

### 4.8 `set_release_window(film_id, window)`

Sets the release window for the film. Only callable after budget is allocated. Affects box office through seasonal genre popularity multipliers and awards eligibility.

**Parameters**:
- `film_id` (`string`, required).
- `window` (`string`, required): One of `"Spring"`, `"Summer"`, `"Fall"`, `"Winter"`.

**Failure**:
- Film not in proper status: `"Budget must be allocated before setting a release window."`
- Invalid window: `"Unknown release window."`

### 4.9 `get_film_draft(film_id)`

Returns a qualitative pre-release assessment of the film. Includes: genre, director, cast names, total budget, allocation ratios, release window, and a qualitative quality hint (e.g., `"Early buzz suggests a solid genre picture"` or `"There are concerns that the production values may not match the script's ambition"`). No numeric scores. This is the primary discovery tool for the quality formula — the hint changes based on the allocation balance, talent choices, and genre fit.

**Parameters**:
- `film_id` (`string`, required).

**Failure**: If film not found or not in development/production: `"Film not found."`

### 4.10 `release_film(film_id)`

Finalises and releases the film. Computes hidden `quality_score` from budget ratios, talent stats, chemistry, genre fit. Computes `critic_score` and `audience_score` from quality and relevant talent attributes. Determines awards eligibility. Rolls for award win if eligible. Computes `box_office` from audience_score, genre_cycle_multiplier, marketing efficiency, awards_multiplier. Updates studio budget (adds box_office), reputation, counters. Sets film status to `"released"`. Marks all hired talent as cooldown for 2 seasons. Returns a narrative release announcement (e.g., `"Neon Dreams has been released to [description of reception]"`). Does NOT return numeric scores — the assistant must call `get_film_results()` for those.

**Parameters**:
- `film_id` (`string`, required).

**Failure**:
- Film not in production-ready status (budget allocated, release window set, director and lead_actor hired): `"Film is not ready for release. Ensure you have hired a director and lead actor, allocated budget, and set a release window."`
- Film already released: `"This film has already been released."`

### 4.11 `get_film_results(film_id)`

Returns full post-release results: box_office (float), critic_score (0–100), audience_score (0–100), award_won (boolean), and a short critical consensus (e.g., `"Critics praised the striking visual style but found the plot derivative."`).

**Parameters**:
- `film_id` (`string`, required).

**Failure**: If film not yet released: `"This film has not been released yet."` If not found: `"Film not found."`

### 4.12 `get_audience_forecast()`

Returns qualitative audience insights for the *next* season. Includes which genres are "trending" (the one with highest multiplier), which are "cooling" (the one with lowest multiplier), and a general mood description. Example: `"Audiences are craving thrilling experiences — Action and Thriller genres are trending. Romance seems to be cooling off."` Does NOT return numeric multipliers.

**Parameters**: None.  
**Failure**: Never.

### 4.13 `advance_season(count=1)`

Advances the simulation by `count` seasons (1–3). Increments studio season counter. Updates the hidden audience genre cycle. Reduces talent fatigue by 5 per season for unused talent. Returns available talent to the pool from cooldown (if 2+ seasons have passed). If a film is `"in_development"`, deducts 2 development holding cost per season advanced. If studio budget would drop below 0 from holding costs, returns a warning. Resets the "one film per season" constraint. Returns: new_season, new_available_talent (list of newly available talent), genre_trend_narrative, and any warnings.

**Parameters**:
- `count` (`integer`, optional, default 1): Number of seasons to advance (1–3).

**Failure**:
- Count < 1 or > 3: `"Can only advance 1-3 seasons at a time."`
- A film is in development but not yet released: allowed, but holding costs apply.

### 4.14 `get_performance_history()`

Returns a table of all released films: film_id, title, genre, release_window, box_office, critic_score, audience_score, award_won, season_produced. No hidden values. Cumulative totals also shown.

**Parameters**: None.  
**Failure**: Never.

### 4.15 `record_note(text)`

**Parameters**:
- `text` (`string`, required): Free-text note.

Appends a note to an internal notes list. Never interpreted by environment. Returns `"Note recorded."` Always succeeds.

## 5. Hidden Mechanics

Every mechanic below spans **multiple films** and **multiple seasons**. The assistant must conduct deliberate experiments — varying one factor at a time across films — to infer the rules.

---

### Rule 1 — Budget Allocation Sweet Spot

**What is hidden**: There is an optimal balance for budget allocation. The quality_score formula uses ratios rather than absolute spend. The optimal zone is: ATL 20–30%, BTL 45–55%, Post 10–15%, Marketing 10–20%. Deviations degrade quality via non-linear penalties. Going too heavy on ATL (e.g., >40%) causes a steep penalty because the production lacks resources. Going too light on BTL (<35%) causes production-value penalties. Going too light on Post (<8%) results in poor finishing. Going too heavy on Marketing (>30%) with too little on production creates a "all hype, no substance" penalty.

**How discovered**: The assistant allocates budgets differently across films and compares the resulting quality_score (inferred from critic_score + audience_score). The `get_film_draft()` quality hint changes based on balance — e.g., `"The lavish cast is let down by threadbare production values"` when ATL >> BTL. By systematic variation, the assistant narrows the sweet spot.

**Downstream consequence**: Films with poor budget balance earn lower critic and audience scores, reducing revenue and reputation growth. The optimal allocation changes slightly depending on genre (e.g., Animation needs more Post, Action needs more BTL), adding a second layer to discover.

---

### Rule 2 — Asymmetric Star-Director Chemistry

**What is hidden**: Each actor-director pair has a hidden chemistry score (0–20), and it is ASYMMETRIC. When actor A works with director D, the bonus applied to the film is `max(chemistry_A→D, chemistry_D→A)`. But the chemistry is computed from the *lower* of the two parties' reputation levels: a star actor gains less bonus from an unknown director than that director gains from the star. Specifically, the chemistry bonus formula is: `base_chemistry × min(actor_star_power/100, director_artistic_rating/100)`. So pairing a high-star-power actor with a low-artistic-rating director yields a weak bonus for both, whereas pairing a high-star-power actor with a high-artistic-rating director yields a strong bonus.

**How discovered**: The assistant hires the same actor with different directors and vice versa, then compares the critic_score and audience_score. The asymmetry is revealed when the same pair produces different quality depending on which one is the "lead" creative force. The `get_film_draft()` hint may say `"[Actor] and [Director] seem to bring out the best in each other"` when chemistry is high, or `"[Actor] and [Director] have an awkward working relationship"` when low.

**Downstream consequence**: Talent pairing decisions directly affect film quality. The assistant must discover which pairs work well together and avoid weak combinations. This rewards systematic exploration across films.

---

### Rule 3 — Genre Popularity Cycle

**What is hidden**: Audience genre preferences follow a deterministic 8-season cycle. Each season, one genre is "hot" (1.4× multiplier to box office) and one is "cold" (0.6× multiplier). The others are neutral (1.0×). The cycle is designed so that across the 8 seasons, each genre is hot exactly once and cold exactly once. The sequence is: Season 1: Action hot, Romance cold; S2: Comedy hot, Horror cold; S3: Drama hot, Action cold; S4: SciFi hot, Comedy cold; S5: Romance hot, Drama cold; S6: Horror hot, SciFi cold; S7: Thriller hot, Animation cold; S8: Animation hot, Thriller cold.

**How discovered**: The assistant releases films of different genres across seasons and tracks box office performance relative to critic/audience scores. If a film with mediocre scores earns unexpectedly high box office while a well-reviewed film in a different genre earns low box office, the cycle is at work. The `get_audience_forecast()` tool provides qualitative hints about the next season's hot/cold genres, which the assistant can use to design experiments.

**Downstream consequence**: Release timing decisions (via `set_release_window`) interact with genre choice. Releasing in the "wrong" season halves potential revenue for a film. The assistant must learn to align genre with seasonal audience appetite. The cycle resets deterministically, so once the pattern is inferred, it becomes fully predictable.

---

### Rule 4 — Star Power Fatigue

**What is hidden**: Each talent accumulates fatigue (starts 0, +15 per film). When fatigue exceeds 60, the talent's effective star_power and artistic_rating are reduced by 20% for that film. Fatigue decays by 5 per season the talent is not used. So using the same actor in 3 consecutive films pushes fatigue to 45; a 4th pushes to 60, triggering the penalty. A 5th would push to 75 (still penalised). Resting them for 3 seasons drops fatigue to 0.

**How discovered**: The assistant hires the same actor for multiple films and notices diminishing box office returns even when other factors are constant. The `inspect_talent()` tool provides a qualitative fatigue hint when fatigue > 40 (e.g., `"[Name] has been working consistently lately"`). The assistant can test the hypothesis by resting the actor for several seasons and then rehiring, observing whether performance rebounds.

**Downstream consequence**: The assistant must manage talent rotation — resting stars and discovering new talent. Over-reliance on a single star backfires. This forces strategic thinking across the full 8-season horizon.

---

### Rule 5 — Awards Season Gating

**What is hidden**: Films released in `"Fall"` or `"Winter"` windows and with critic_score ≥ 70 are eligible for awards consideration. Eligible films have a chance of winning: 30% if critic_score 70–84, 50% if critic_score ≥ 85. An award win provides a 1.3× multiplier to that film's box_office (at the point of revenue calculation) AND a 1.05× reputation bonus for the *next* film (simulating the "awards buzz" carryover).

**How discovered**: The assistant releases films across different windows and checks `get_film_results()` for the `award_won` field. Comparing box office outcomes of similarly scored films in different windows reveals the pattern. The assistant can experimentally release a high-quality film in Fall vs. Summer across different seasons to isolate the awards effect.

**Downstream consequence**: The assistant must decide whether to race a film to a Fall/Winter release for awards potential or release in a season where the genre is more popular. The trade-off between genre cycle and awards eligibility is a key strategic decision.

---

### Constraint 1 — Reputation-Gated Talent Access

**What is hidden**: Studio reputation (0–100, hidden numeric) determines which talent tiers are willing to work with the studio. At reputation 0–20, only C-list and Rising talent are available. At 21–50, B-list becomes available. At 51–80, A-list becomes available. At 81+, all talent is available. Reputation changes after each film as: `new_rep = old_rep + (critic_score × 0.4 + audience_score × 0.6 - 50) × 0.3`. So a film scoring above 50 on average raises reputation; below 50 lowers it.

**How discovered**: The assistant notices that certain A-list talent appears or disappears from `query_available_talent()` across seasons. By tracking which tiers are available after each film release and checking correlations with critic/audience scores, the assistant infers the gating mechanism.

**Downstream consequence**: Early films with low-budget talent must still succeed to unlock better talent. A string of flops traps the studio with C-list talent, making recovery harder. The assistant must balance risk — play it safe with established but lower-tier talent, or take creative risks to build reputation faster.

---

### Constraint 2 — Marketing S-Curve Diminishing Returns

**What is hidden**: Marketing spend as percentage of total budget has an S-curve effect on box_office. The multiplier is: `0.2 + 0.8 / (1 + exp(-12 × (mkt_pct - 0.12)))` where `mkt_pct = marketing / total_budget`. This means:
- Below 5% marketing: ~0.3× (very little awareness)
- At 10% marketing: ~0.5× 
- At 15% marketing: ~0.85× (steep part of curve)
- At 20% marketing: ~0.95× (approaching ceiling)
- Above 25% marketing: ~0.99× (wasted spend)

**How discovered**: The assistant varies marketing percentage while holding other factors roughly constant and observes box office changes that don't match linear expectations. The `get_film_draft()` hint may say `"The marketing campaign feels too restrained"` if below 8%, or `"The marketing blitz feels excessive for the scale of the film"` if above 25%.

**Downstream consequence**: The assistant must allocate marketing efficiently — too little leaves money on the table, too much wastes budget that could improve production quality. The optimal point is around 12–18%, but this competes with the budget allocation sweet spot, creating a genuine trade-off.

---

### Constraint 3 — Genre-Actor Fit (Hidden Affinity)

**What is hidden**: Each actor has 1–3 hidden genre affinities. When an actor is cast in a film matching one of their affinities, they contribute an extra +5 to the film's quality_score. When cast in a genre they have no affinity for, they contribute nothing extra. When cast in a genre they are *poorly suited* for (some actors have a hidden negative affinity for certain genres), they contribute a -3 penalty.

**How discovered**: The assistant casts the same actor in different genres across films and observes that quality_score varies even when all other parameters (director, budget allocation, etc.) are held constant. The `tier_label` provides partial hints (e.g., `"Known for intense dramatic roles"` suggests Drama affinity). By systematically mapping actor-genre combinations and comparing outcomes, the assistant builds an affinity map.

**Downstream consequence**: Casting decisions require matching actors to genres. An A-list actor in the wrong genre underperforms relative to a B-list actor with the right affinity. This rewards experimentation and note-taking across films.

## 6. Reference Data

### 6.1 Talent Roster (20 Actors + 10 Directors)

**Actors:**

| Name | Tier | Base Fee | Star Power | Artistic | Genre Affinities | Tier Label Hint |
|------|------|----------|------------|----------|-----------------|-----------------|
| Marcus Chen | A-list | 22 | 88 | 72 | Action, Thriller | "Electric screen presence in high-octane roles" |
| Sofia Velez | A-list | 20 | 82 | 90 | Drama, Romance | "Award-winning depth in character-driven stories" |
| James Okafor | A-list | 18 | 78 | 68 | Action, SciFi | "Commanding physical performances in spectacles" |
| Elena Rossi | A-list | 19 | 80 | 85 | Drama, Romance | "Devastating emotional range in intimate dramas" |
| Kenji Tanaka | B-list | 12 | 60 | 75 | Thriller, Drama | "Intense, brooding presence in psychological roles" |
| Priya Sharma | B-list | 11 | 58 | 82 | Comedy, Drama | "Sharp comic timing with surprising dramatic depth" |
| Liam Gallagher | B-list | 10 | 65 | 45 | Action, SciFi | "Reliable action star with natural charisma" |
| Amara Obi | B-list | 9 | 52 | 78 | Horror, Thriller | "Chilling performances that haunt audiences" |
| Diego Fernandez | B-list | 8 | 48 | 55 | Comedy, Romance | "Warm, charming presence in lighthearted fare" |
| Yuki Sato | C-list | 5 | 30 | 62 | Horror, Animation | "Versatile voice and physical performer" |
| Zara Patel | C-list | 4 | 28 | 70 | Drama, Comedy | "Promising newcomer with natural authenticity" |
| Tom Erikson | C-list | 3 | 25 | 40 | Action, SciFi | "Solid supporting actor with action background" |
| Maya Johansson | C-list | 4 | 22 | 58 | Romance, Comedy | "Bright young talent with romantic lead potential" |
| Samir Khalil | C-list | 3 | 20 | 45 | Thriller, Animation | "Character actor with surprising range" |
| Nina Petrov | Rising | 2 | 18 | 60 | Drama | "Raw talent waiting for the right breakout role" |
| Oliver Hughes | Rising | 1 | 15 | 35 | Comedy | "Up-and-coming comedian with natural timing" |
| Ruby Torres | Rising | 2 | 20 | 55 | Horror | "Fearless newcomer drawn to challenging genre work" |
| Chen Wei | Rising | 1 | 12 | 50 | Action, SciFi | "Stunt-trained actor with martial arts expertise" |
| Isabel Cruz | Rising | 2 | 16 | 65 | Drama, Romance | "Theatre-trained actress with classical foundation" |
| Alex Dumont | C-list | 3 | 18 | 30 | Action | "Dependable character actor in utility roles" |

**Directors:**

| Name | Tier | Base Fee | Star Power | Artistic | Genre Affinities | Tier Label Hint |
|------|------|----------|------------|----------|-----------------|-----------------|
| Catherine Moreau | A-list | 18 | 72 | 92 | Drama, Romance | "Acclaimed auteur of emotionally rich cinema" |
| David Kim | A-list | 16 | 78 | 80 | Action, SciFi | "Visionary director of breathtaking set pieces" |
| Rachel Torres | A-list | 15 | 70 | 85 | Horror, Thriller | "Master of tension and atmospheric storytelling" |
| Olu Adebayo | B-list | 9 | 45 | 72 | Drama, Comedy | "Rising director with a keen eye for authentic stories" |
| Ingrid Larsen | B-list | 8 | 42 | 68 | Action, SciFi | "Genre director with surprising narrative ambition" |
| Marco Bellini | B-list | 7 | 38 | 60 | Comedy, Romance | "Ensures every scene sparkles with wit and warmth" |
| Suki Hayashi | C-list | 4 | 25 | 55 | Horror, Animation | "Visual stylist with a gift for unsettling imagery" |
| Brett Morrison | C-list | 3 | 22 | 35 | Action, Thriller | "Experienced second-unit director stepping up" |
| Amina Diallo | Rising | 2 | 15 | 70 | Drama, Romance | "Sundance-winning short filmmaker with promise" |
| Leo Park | Rising | 1 | 18 | 45 | SciFi, Action | "Music video veteran with bold visual instincts" |

**Chemistry scores (asymmetric):** Not listed as a table — computed at runtime by the environment from talent stats. The hidden formula is: `base_chemistry = random(5, 15)` seeded by pair, then scaled by `min(actor_star_power/100, director_artistic_rating/100)`. The environment pre-computes a pairwise matrix; each source infographic notes that the chemistry is asymmetric because the scalar uses the *lower* of the two values.

### 6.2 Genre Catalog

| Genre | Base Appeal | Description |
|-------|------------|-------------|
| Action | 1.10 | "Explosive set pieces, chases, and physical spectacle" |
| Comedy | 0.95 | "Lighthearted entertainment designed to make audiences laugh" |
| Drama | 0.90 | "Character-driven stories exploring the human condition" |
| Horror | 0.85 | "Designed to frighten, unsettle, and provoke dread" |
| SciFi | 1.00 | "Imaginative futures, technology, and speculative concepts" |
| Romance | 0.90 | "Love stories and emotional relationships at the core" |
| Thriller | 1.00 | "Suspenseful narratives keeping audiences on edge" |
| Animation | 1.05 | "Visual storytelling through animated techniques" |

### 6.3 Genre Popularity Cycle (8 Seasons)

| Season | Hot Genre (×1.4) | Cold Genre (×0.6) |
|--------|-----------------|-------------------|
| 1 | Action | Romance |
| 2 | Comedy | Horror |
| 3 | Drama | Action |
| 4 | SciFi | Comedy |
| 5 | Romance | Drama |
| 6 | Horror | SciFi |
| 7 | Thriller | Animation |
| 8 | Animation | Thriller |

*After season 8, the cycle could loop for extended gameplay, but the 8-season horizon means each genre is hot exactly once.*

### 6.4 Budget Allocation Reference (Industry Benchmarks, after Stephen Follows 2019 & Saturation.io 2026)

For a $100M-equivalent film:
- **Above the Line** (talent, rights, producers, director): 25–35% typical
- **Below the Line** (crew, equipment, sets, locations): 40–50% typical  
- **Post-Production** (editing, VFX, sound, music): 10–20% typical
- **Marketing & Distribution**: 10–20% typical

The environment's hidden optimal zone broadens this slightly (ATL 20–30%, BTL 45–55%, Post 10–15%, Marketing 10–20%), with genre-specific adjustments (Animation: Post needs +5%, Action: BTL needs +5%, Drama: ATL needs +5%).

### 6.5 Awards Eligibility & Win Rates

- **Eligibility**: Release in Fall or Winter AND critic_score ≥ 70.
- **Win rate**: 30% if critic_score 70–84; 50% if critic_score ≥ 85.
- **Award effect on box office**: 1.3× multiplier.
- **Award carryover to next film**: 1.05× reputation bonus.

### 6.6 Marketing S-Curve Parameters

| Marketing % of Budget | Approx. Multiplier |
|----------------------|-------------------|
| 2% | 0.28× |
| 5% | 0.32× |
| 8% | 0.42× |
| 10% | 0.52× |
| 12% | 0.67× |
| 15% | 0.85× |
| 18% | 0.94× |
| 20% | 0.96× |
| 25% | 0.98× |
| 30% | 0.99× |

Formula: `multiplier = 0.2 + 0.8 / (1 + exp(-12 × (pct - 0.12)))` where `pct = marketing / total_budget`.

### 6.7 Reputation Thresholds for Talent Access

| Reputation Range | Accessible Tiers |
|-----------------|-----------------|
| 0–20 | C-list, Rising |
| 21–50 | B-list, C-list, Rising |
| 51–80 | A-list, B-list, C-list, Rising |
| 81–100 | All |

Reputation changes per film: `delta = (critic_score × 0.4 + audience_score × 0.6 - 50) × 0.3`

### 6.8 Cost & Budget Constraints

- Development cost: 5 units (deducted at `develop_film`)
- Holding cost: 2 units per season advanced while film in development
- Minimum film budget: 10 units (after allocation)
- Maximum film budget: 80 units (after allocation)
- Starting studio budget: 100 units
- Talent cooldown: 2 seasons after being cast
- Fatigue accumulation: +15 per film, -5 per season unused
- Fatigue penalty threshold: > 60 (reduces effective star_power and artistic_rating by 20%)
- Budget unit: 1 unit = $10M (so 100 budget = $1B studio fund)