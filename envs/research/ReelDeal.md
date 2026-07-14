# ReelDeal — Movie Production Simulation

## 1. Direction
A film production management simulation for the **film** domain — the only major domain category with no existing environment. It fills the **mechanics gap** of multi-phase creative production where early decisions (crew hires) interact with later phases (post-production, release) through hidden pairwise chemistry, nonlinear budget returns, and sequencing effects that span the entire production lifecycle.

## 2. Overview
The agent plays a film producer managing a mid-budget feature film ($30M–$60M budget) from pre-production through theatrical release. The agent must assemble a cast and crew, allocate a budget across departments, schedule and shoot scenes, run test screenings, edit, set a release date, and launch marketing — all while discovering hidden chemistry between creative pairs, diminishing returns on spending, fatigue from shooting order, and genre-season box-office multipliers. The objective is to achieve both **critical success** (average critic score ≥ 70) and **commercial success** (box office ≥ 2.5× total production + marketing spend). The environment tracks a `FilmQuality` score (0–100) built from scene-level contributions that propagate through editing, and a `BoxOfficeRevenue` computed from quality, genre-season match, marketing spend, and award buzz.

## 3. Entities

### ProductionState
| Field | Type | Default | Description |
|---|---|---|---|
| phase | string | "pre_production" | One of: `pre_production`, `production`, `post_production`, `marketing`, `released`, `failed`. Phases gate which tools are available. |
| total_budget | float | 45000000 | Fixed per episode (millions). Total budget including contingency. |
| spent_so_far | float | 0 | Cumulative spend tracked automatically; accepting a hire or spending on a department deducts here. |
| contingency_remaining | float | 4500000 | 10% of total budget reserved; can be tapped by calling release_contingency. |
| marketing_budget | float | 0 | Allocated separately from production budget. Set by allocate_marketing. |
| days_elapsed | int | 0 | Tracking for scheduling. Production must complete within 45 days; post-production within 90 days. |
| total_calls | int | 0 | Tool call counter. |
| call_limit | int | 250 | Episode ends at 250 if not won. |
| is_active | bool | true | Set false on win or loss. |
| film_quality_score | float | 0 | Computed composite (0–100) after release. Based on scene qualities, editing passes, reshoot adjustments, and test-screening feedback integration. |
| raw_cut_quality | float | 0 | Quality of the rough assembly after all scenes shot (before editing). Updated by shoot_scene and reshoot_scene. |
| editing_passes_used | int | 0 | Count tracked in FinishedFilm. |
| test_screenings_done | int | 0 | Number of test screenings conducted so far. |
| best_test_score | float | null | Highest "top-two-box" percentage observed across screenings. |
| final_critic_score | float | null | Set on release. Weighted average of hidden critic preferences. |
| final_box_office | float | null | Set on release. Computed from quality × season_multiplier × marketing_effect × award_multiplier. |
| award_nominations | list[string] | [] | Categories where the film qualified (hidden threshold). Populated on release. |

### Genre
| Field | Type | Default | Description |
|---|---|---|---|
| genre_id | string | — | One of: `action`, `comedy`, `drama`, `horror`, `sci_fi`, `thriller` |
| season_bonus | dict | — | Hidden per-season multiplier: e.g. drama gets ×1.3 in winter (awards season), action gets ×1.5 in summer, horror gets ×1.4 in fall. Not observable. |

### CrewMember
| Field | Type | Default | Description |
|---|---|---|---|
| crew_id | string | — | e.g. `director_01`, `dp_01`, `composer_01`, `editor_01`, `prod_designer_01` |
| role | string | — | `director`, `dp`, `composer`, `editor`, `production_designer` |
| name | string | — | Display name. |
| base_fee | float | — | Visible. Fee charged when hired. |
| reputation | float | — | Visible. 1–100. Affects marketing boost and award consideration. |
| experience_bonus | float | — | Hidden. Multiplier on how well this crew member converts budget into quality. |
| chemistry_map | dict | — | Hidden. Maps other crew_id → affinity score (-3 to +3). Only director's chemistry with cast is via director_id on CastMember. |
| preferred_genres | list[string] | — | Hidden. Crew member's work is +5% quality per match with the film's genre. |

### CastMember
| Field | Type | Default | Description |
|---|---|---|---|
| cast_id | string | — | e.g. `actor_01`, `actor_02`, `actress_01` |
| name | string | — | Display name. |
| base_fee | float | — | Visible. |
| reputation | float | — | Visible. 1–100. |
| director_chemistry | dict | — | Hidden. Maps director crew_id → affinity score (-3 to +3). Not observable. |
| genre_affinity | float | — | Hidden. Multiplier on acting quality for preferred genres. |
| stamina | float | — | Hidden. Affects quality decay when scene is scheduled late in the shoot. |

### Scene
| Field | Type | Default | Description |
|---|---|---|---|
| scene_id | string | — | e.g. `scene_01` |
| script_quality | float | — | Hidden base potential (40–95). Set at episode start. |
| requires_cast | list[string] | — | Which cast members appear in this scene. |
| emotional_weight | float | — | Hidden 0–1. Heavy scenes scheduled late cause fatigue penalties on subsequent scenes. |
| complexity | float | — | Hidden 0–1. Affects how much budget allocation to Camera and Art departments improves resulting quality. |
| scheduled_day | int | null | Day of principal photography (1–45) when this scene is scheduled. Null until schedule_scenes called. |
| base_quality | float | 0 | Computed after shoot_scene: derived from script_quality × crew_chemistry_bonus × cast_chemistry_bonus × genre_affinity × budget_allocation_effect. |
| reshoot_count | int | 0 | How many times reshoot_scene has been called on this scene. |
| final_quality | float | 0 | Set during editing pass. Combines base_quality, reshoot adjustments, and editing effects. |

### DepartmentAllocation
| Field | Type | Default | Description |
|---|---|---|---|
| dept_id | string | — | `camera`, `art_direction`, `visual_effects`, `sound`, `music`, `costumes` |
| allocated_amount | float | 0 | Budget the agent assigned to this department. |
| efficiency_curve | dict | — | Hidden. Maps spend → quality contribution. Each department has a different curve shape (diminishing returns after a threshold). |

### TestScreeningResult
| Field | Type | Default | Description |
|---|---|---|---|
| screening_number | int | — | Auto-increments. |
| top_two_box_score | float | — | Percentage of audience rating "Excellent" or "Very Good". Visible. |
| definite_recommend | float | — | "Definitely Recommend" percentage. Visible. |
| feedback_categories | dict | — | Visible: maps category names (`pacing`, `characters`, `story_clarity`, `visuals`, `ending`) to "needs_work" / "good" / "strong". |
| generated_after_editing | bool | — | True if screening was conducted after an editing pass. |

### FinishedFilm (computed on release)
| Field | Type | Default | Description |
|---|---|---|---|
| final_quality_score | float | — | Final composite (0–100). |
| critic_score | float | — | Average of hidden critic ratings. |
| box_office_revenue | float | — | Total domestic box office. |
| profit | float | — | Revenue minus (total_spent + marketing_spend). |
| award_nominations | list | — | Award categories earned. |
| audience_score | float | — | CinemaScore-equivalent letter grade derived from test screening trajectory and final quality. |

## 4. Tools

### `hire_crew(crew_id)`
Hires a crew member for their `base_fee`. Deducts fee from budget. Fails if insufficient budget remains or if the crew member is already hired (each role can only have one person — one director, one DP, etc.). Does NOT reveal chemistry_map or experience_bonus or preferred_genres. Returns confirmation with crew_id, role, name, fee_charged, budget_remaining.

### `cast_actor(cast_id)`
Casts an actor for their `base_fee`. Deducts from budget. Fails if insufficient budget. Cast members can be hired up to the film's needs (3–5 cast slots per episode). Does NOT reveal director_chemistry, genre_affinity, or stamina. Returns confirmation with cast details and budget info.

### `allocate_budget(allocations: dict)`
Sets spend across departments: `{"camera": 2000000, "art_direction": 1500000, ...}`. Must be called after crew hired but before shooting. The sum cannot exceed remaining production budget. Each dept's efficiency_curve (hidden) determines how effectively spend converts to scene quality. Returns confirmation with each department's allocation and a qualitative assessment ("moderate funding", "well funded", "lavish") that hints at position on the efficiency curve without revealing the numeric function.

### `schedule_scenes(scene_order: list[str])`
Sets the shooting order of all scenes (a permutation of available scene_ids). Determines the `scheduled_day` for each (1 for first, 2 for second, etc.). Must be called before any shoot_scene call. Fails if scenes already scheduled or if any scene_id is invalid. This order matters because:
- Later days accumulate fatigue for cast members (hidden stamina effect)
- Scenes with high `emotional_weight` shot late cause a small quality penalty to scenes shot the following day
Returns the schedule with each scene mapped to a day.

### `shoot_scene(scene_id)`
Shoots one scene. Requires scene to be scheduled and crew/cast hired. Computes `base_quality` from:
- `script_quality` (base potential)
- Crew chemistry bonus: if director ↔ DP have positive chemistry_map → +quality; negative → −quality
- Cast chemistry bonus: director_chemistry of each actor in the scene with the hired director
- Genre affinity of cast
- Budget allocation effect: how much was spent on Camera (affects visual quality) vs Art Direction (affects set quality) vs Sound (affects audio)
- Fatigue penalty if scheduled late in the schedule

Returns the scene_id and a qualitative quality descriptor ("rough", "adequate", "good", "excellent", "masterful") with no numeric value. Updates raw_cut_quality accumulatively.

### `reshoot_scene(scene_id)`
Reshoots a previously shot scene. Increments `reshoot_count`. Each reshoot adds diminishing quality improvement: first reshoot adds up to +15% of (max_possible − current), second reshoot adds up to +8%, third reshoot adds up to +3%. After third reshoot, further reshoots may slightly *reduce* quality (over-editing / losing spontaneity). Consumes budget ($150,000 per reshoot). Returns qualitative quality change descriptor. Does NOT reveal the numeric formula.

### `conduct_test_screening()`
Shows the current rough cut to a test audience. Requires at least 3 scenes shot. Cannot be called more than 5 times total. Returns a TestScreeningResult with:
- `top_two_box_score` (visible numeric, 0–100)
- `definite_recommend` (visible numeric)
- `feedback_categories`: qualitative feedback per category (e.g. `{"pacing": "needs_work", "ending": "strong", "characters": "good", "story_clarity": "fair"}`)

Hidden behavior: each successive screening yields less novel information (feedback becomes noisier after the 3rd screening). If editing_passes_used is 0, the score reflects the rough cut only.

### `edit_film()`
Performs one editing pass on the rough cut. Improves `raw_cut_quality` by a hidden percentage (10–25% of the gap to maximum, depending on editor's hidden experience_bonus). Consumes 10 days and $200,000. Can be called up to 5 times. Each subsequent pass yields diminishing returns. Returns qualitative description of improvement ("minor polish", "significant improvement", "transformative cut").

### `set_release_date(season: str)`
Sets the release season: one of `winter`, `spring`, `summer`, `fall`. The season interacts with the film's genre to produce a hidden multiplier on box office. Also interacts with award consideration: winter releases have a higher chance of award nominations (hidden threshold is lower). Returns confirmation with season set. Can only be called once.

### `allocate_marketing(amount: float)`
Allocates marketing spend. Can be called multiple times; accumulates. Marketing has hidden diminishing returns:
- First $5M: strong effect (each dollar yields high box-office multiplier)
- $5M–$10M: moderate effect
- $10M–$15M: weak effect
- Beyond $15M: negligible additional effect (saturation)

Returns qualitative assessment ("moderate campaign", "strong campaign", "saturation-level campaign").

### `release_film()`
Finalizes and releases the film. Computes:
- `final_quality_score` from raw_cut_quality, editing_passes (with editor experience_bonus), test screening feedback integration (if screenings were done, quality gets a small hidden boost from feedback incorporation).
- `critic_score`: weighted average based on hidden critic preference weights for genre, director reputation, cast reputation, and final quality. Different critics value different aspects.
- Award qualification: if quality > hidden threshold and winter release → award_nominations populated.
- `box_office_revenue`: final_quality_scaled × genre_season_multiplier × marketing_effect × (1 + award_bonus_if_nominated) × cast_reputation_boost

Sets `phase = "released"`, computes profit, and returns a full report with critic_score, box_office_revenue, audience_score (CinemaScore-equivalent letter), award_nominations, and profit.

### `release_contingency(amount: float)`
Taps into the contingency reserve (10% of total budget). Can only be used if another tool fails due to insufficient budget. Deducts from contingency_remaining. Returns updated budget info.

### `status()`
Returns current phase, budget summary (spent, remaining, contingency), days elapsed, crew and cast hired, scenes shot count, reshoot counts, screening results summary, marketing spend, release date (if set), raw_cut_quality qualitative descriptor, editing_passes_used, and test_screenings_done. No hidden values exposed.

### `declare_success()`
Checks win condition: `critic_score >= 70` AND `box_office_revenue >= 2.5 × (total_budget + marketing_spend)`. If met, sets `is_active = false` and returns success. Otherwise, returns failure message listing which condition(s) not met. Can only be called after `release_film`.

## 5. Hidden Mechanics

### Rules

**1. Crew Chemistry Pairs** — *Hidden pairwise affinity between crew members affects every scene.*

- **What is hidden**: Each pair of crew members who work together (director↔DP, director↔editor, etc.) has a hidden `chemistry_map` score from -3 to +3. Positive pairs add a quality bonus to every scene shot with that combination; negative pairs subtract quality. The director's chemistry with the DP affects every scene's visual quality; the director's chemistry with the editor affects editing pass effectiveness.
- **How discovered**: The agent must hire different crew combinations across scenes (or notice that scene quality descriptors are consistently higher/lower than script quality would suggest). By hiring crew member A, shooting a few scenes, then swapping to crew member B and shooting comparable scenes, the agent can compare qualitative descriptors and infer which pair performs better. The effect is visible only as a trend across multiple scenes — a single scene's descriptor is too coarse.
- **Consequence**: If the agent pairs a director and DP with negative chemistry, all scene qualities suffer a hidden penalty (up to -15%), potentially dooming the film. If the agent tests multiple DPs early (by using contingency to afford swaps), they can discover the optimal pairing — but each swap costs budget.

**2. Cast Director Chemistry** — *Each actor has a hidden affinity with the director that affects their scenes.*

- **What is hidden**: Each CastMember has a `director_chemistry` dict mapping director crew_id to -3 to +3. An actor who loves working with a director produces scenes of notably higher quality.
- **How discovered**: By casting an actor, shooting one or two scenes they appear in, observing qualitative descriptors, and then (if budget allows) replacing the director or casting a different actor for comparison. The effect is scene-specific — only scenes involving that actor show the chemistry effect.
- **Consequence**: A cast of expensive A-listers may underperform if paired with a director they have negative chemistry with. The agent might waste millions on star power that yields diminishing returns, while a cheaper actor with high chemistry could outperform them.

**3. Editing Pass Decay** — *Each successive editing pass yields less improvement, and excessive passes can harm quality.*

- **What is hidden**: First edit pass: +10–25% quality improvement (toward max). Second: +5–15%. Third: +3–8%. Fourth: +1–4%. Fifth: +0–2%. The exact percentages depend on the editor's hidden `experience_bonus`. Furthermore, if the agent does 5+ editing passes and still has a low raw_cut_quality (below 50), there's a hidden risk of "over-editing" where quality actually drops by 1–3 points (trying to polish a fundamentally flawed cut).
- **How discovered**: By calling `edit_film` repeatedly and observing the qualitative descriptors. "Minor polish" after the 3rd pass signals diminishing returns. If the agent ignores the diminishing pattern and keeps editing, they may cross into over-editing territory — observable only because the next `edit_film` descriptor says "no noticeable improvement" or "cut feels overworked."
- **Consequence**: An agent who keeps editing thinking "one more pass will fix it" may waste budget, trigger the over-editing penalty, and lower the final quality. The optimal number of passes (2–4) must be inferred from the pattern of descriptors.

**4. Test Screening Feedback Saturation** — *Beyond 3 screenings, new feedback becomes noisy and unreliable.*

- **What is hidden**: The first 3 test screenings provide useful signal: `top_two_box_score` correlates with eventual audience reception, and `feedback_categories` accurately identify weak areas. The 4th and 5th screenings return scores with ±8% random noise added, and feedback categories become less reliable. The agent doesn't know when saturation kicks in.
- **How discovered**: By conducting 4+ screenings and noticing that subsequent results contradict earlier ones or fluctuate unexpectedly. For example, if screening 1 gives 72% and screening 2 gives 78%, but screening 4 gives 65% despite no changes to the cut, the agent can infer noise.
- **Consequence**: An agent who does 5 screenings might act on misleading 4th/5th-round feedback, making unnecessary reshoots or edits that waste budget and may slightly reduce quality. The agent must learn to stop at 3 screenings.

**5. Shooting Order Fatigue** — *Emotionally heavy scenes scheduled late in principal photography suffer from cast fatigue and also penalize the next day's scene.*

- **What is hidden**: Each scene has an `emotional_weight` (0–1). Scenes scheduled on day > 30 receive a small quality penalty (2–5%) from fatigue. Furthermore, if a high-emotional-weight scene (>0.7) is shot on day D, the scene scheduled on day D+1 receives a "spillover penalty" of 1–3%.
- **How discovered**: By scheduling scenes in different orders across multiple runs or by comparing qualitative descriptors of similar scenes shot at different positions. For example, scene A shot on day 5 gets "excellent" while scene A shot on day 35 gets "good" in a different configuration.
- **Consequence**: An agent who shoots the most dramatic, emotionally intense scenes last may unknowingly degrade their quality. The optimal strategy spaces heavy scenes evenly, with lighter scenes as buffers between them.

### Constraints

**6. Budget Diminishing Returns** — *Each department has a hidden efficiency curve; spending beyond a threshold yields increasingly less quality per dollar.*

- **What is hidden**: Each department has a unique sigmoid-style curve. For example, Camera: first $1M yields 40% of max visual quality contribution, next $1M yields 30%, next $1M yields 15%, beyond $3M yields <5% per additional $1M. VFX: first $500K yields 20%, then the curve steepens — $500K–$2M yields 50%, then flattens past $3M. Art Direction: steady returns up to $2M, then sharply diminishes.
- **How discovered**: By re-running with different `allocate_budget` values and observing qualitative scene descriptors. "Lavish" on Camera + "moderate" on Art Direction with the same total budget produces different scene quality than splitting evenly. The agent must compare outcomes across different runs (since each episode has fixed crew/cast) to infer where the sweet spot lies.
- **Consequence**: An agent who dumps $6M into VFX and starves Art Direction may get excellent effects on a poorly designed set. The film's overall quality suffers from the imbalance, and the wasted VFX spend could have been split more effectively.

**7. Genre-Season Box-Office Multiplier** — *The same film earns different box office depending on release season.*

- **What is hidden**: Each Genre has a hidden multiplier per season. Based on real data (Box Office Mojo 2023–2024): Summer accounts for ~42–45% of annual box office; action/scifi gets ×1.5 in summer, dramas get ×0.8 in summer but ×1.3 in winter (awards season), horror gets ×1.4 in fall, comedy gets ×1.2 in summer.
- **How discovered**: By releasing films with the same genre in different seasons across episodes and comparing box office results, holding quality constant. The effect becomes visible only after 2+ episodes.
- **Consequence**: An agent who releases a drama in summer loses 20% of potential box office. An agent who releases an action film in winter similarly underperforms. The agent must infer the genre-season mapping through deliberate experimentation across episodes.

**8. Marketing Saturation** — *Marketing has three bands of effectiveness; beyond $15M the additional spend is nearly wasted.*

- **What is hidden**: Marketing effectiveness bands: $0–5M (strong, each $1M adds ~8% to box office), $5M–$10M (moderate, each $1M adds ~3%), $10M–$15M (weak, each $1M adds ~1%), >$15M (negligible, <0.5% per $1M).
- **How discovered**: By calling `allocate_marketing` in increments, releasing, and comparing box office against quality. The `status()` call returns qualitative descriptors ("moderate campaign", "strong campaign", "saturation-level campaign") which hint at the band. Cross-episode comparison reveals the saturation point.
- **Consequence**: An agent who spends $20M on marketing for a $45M-budget film wastes $5M+ that could have gone into production quality. The optimal marketing spend (~$8–12M) must be discovered by observing the qualitative labels and correlating with box office outcomes.

**9. Award Consideration Threshold** — *If final quality exceeds a hidden threshold and the film was released in winter, it earns award nominations that multiply box office.*

- **What is hidden**: Threshold is quality >= 78 (of 100). Winter release reduces threshold to >= 72. A nomination adds 15–30% to box office (based on real Oscar bump research: Best Picture nomination adds ~$14M or 15–22% revenue bump).
- **How discovered**: By producing a high-quality film, releasing in winter, and observing `award_nominations` in the release report. If the same quality released in spring gets no nominations, the agent can infer the winter bonus. The exact threshold is discovered only by narrowly missing or hitting it across episodes.
- **Consequence**: An agent who produces an 80-quality drama but releases it in summer misses the award bonus worth millions. An agent who barely misses quality threshold (quality=71 in winter) gets no nominations but could have scraped together one more editing pass to cross 72.

**10. Critic Preference Weights** — *Critics weight different factors with hidden preferences.*

- **What is hidden**: The `critic_score` is a weighted average where different factors contribute with hidden weights. Baseline weights (example): Story/script quality = 35%, Direction = 20%, Acting = 20%, Visuals (Camera + Art) = 15%, Sound/Music = 10%. Some genres shift weights: horror critic score weights Visuals and Sound higher (40% combined), drama weights Story and Acting higher (65% combined). Director reputation and cast reputation add a small halo effect (±5%).
- **How discovered**: By producing films with different profiles (high spend on camera vs. high spend on acting talent) and comparing critic scores against the quality score. If two films have similar quality but different critic scores, the critic weights differ from the quality formula.
- **Consequence**: An agent building a drama can emphasize script and acting over VFX and still earn high critic scores. An agent building a horror film who ignores sound design gets penalized by critics even if visuals are strong. The agent must infer genre-specific critic preferences.

## 6. Reference Data

### Crew Member Roster (10 entries)
| crew_id | role | name | base_fee | reputation |
|---|---|---|---|---|
| director_01 | director | Greta Welles | $3,500,000 | 92 |
| director_02 | director | James Horigun | $4,000,000 | 88 |
| director_03 | director | Ava Chen | $1,800,000 | 74 |
| director_04 | director | David Park | $2,200,000 | 81 |
| dp_01 | dp | Roger Deakins Jr | $1,200,000 | 90 |
| dp_02 | dp | Rachel Li | $800,000 | 78 |
| composer_01 | composer | Hans Klemm | $1,500,000 | 95 |
| composer_02 | composer | Sarah Wakeman | $600,000 | 68 |
| editor_01 | editor | Thelma Smith | $1,000,000 | 91 |
| editor_02 | editor | Michael Kahn II | $700,000 | 79 |

### Cast Member Roster (8 entries)
| cast_id | name | base_fee | reputation |
|---|---|---|---|
| actor_01 | Ethan Drake | $8,000,000 | 95 |
| actor_02 | Marcus Webb | $2,000,000 | 72 |
| actor_03 | Daniel Reyes | $4,500,000 | 85 |
| actress_01 | Celine Moreau | $7,000,000 | 93 |
| actress_02 | Priya Kapoor | $3,000,000 | 78 |
| actress_03 | Tessa Lind | $1,500,000 | 65 |
| actor_04 | Kenji Tanaka | $5,000,000 | 87 |
| actress_04 | Zoe Ramirez | $2,500,000 | 75 |

### Scene Scripts (12 entries, sampled per episode)
| scene_id | script_quality | emotional_weight | complexity | requires_cast |
|---|---|---|---|---|
| scene_01 | 82 | 0.3 | 0.6 | [actor_01, actress_01] |
| scene_02 | 75 | 0.8 | 0.4 | [actor_01] |
| scene_03 | 91 | 0.6 | 0.9 | [actor_01, actress_01, actor_02] |
| scene_04 | 68 | 0.2 | 0.5 | [actress_01, actor_03] |
| scene_05 | 55 | 0.9 | 0.3 | [actor_02] |
| scene_06 | 88 | 0.5 | 0.8 | [actor_01, actress_02] |
| scene_07 | 70 | 0.4 | 0.7 | [actress_01, actress_02] |
| scene_08 | 60 | 0.7 | 0.2 | [actor_03, actress_02] |
| scene_09 | 85 | 0.1 | 0.8 | [actor_01, actor_04] |
| scene_10 | 72 | 0.8 | 0.5 | [actress_01, actor_04] |
| scene_11 | 78 | 0.5 | 0.6 | [actor_02, actor_03] |
| scene_12 | 65 | 0.3 | 0.4 | [actor_04, actress_02] |

### Genre Season Multipliers (hidden reference)
| genre | winter | spring | summer | fall |
|---|---|---|---|---|
| action | 0.85 | 1.05 | 1.50 | 1.00 |
| comedy | 0.90 | 1.10 | 1.20 | 1.05 |
| drama | 1.30 | 0.95 | 0.80 | 1.10 |
| horror | 0.95 | 0.90 | 0.95 | 1.40 |
| sci_fi | 0.80 | 1.00 | 1.40 | 1.10 |
| thriller | 1.10 | 1.00 | 1.10 | 1.20 |

### Budget Efficiency Curve Thresholds (hidden reference per department)
| department | saturation_point ($) | efficiency_shape |
|---|---|---|
| camera | 3,000,000 | Fast start, diminishing after $2M |
| art_direction | 2,500,000 | Steady to $2M, then sharp drop |
| visual_effects | 3,500,000 | Slow start, steep in middle, flat late |
| sound | 1,500,000 | Strong early, flat after $1M |
| music | 1,000,000 | Linear to $800K, then negligible |
| costumes | 800,000 | Fast saturation, flat after $500K |

### CinemaScore to Box-Office Multiplier (hidden reference)
Note: Used for audience_score computation only; derived from real CinemaScore data (Hollywood Reporter, 2011).
| Grade | Opening-to-Total Multiplier |
|---|---|
| A+ | 5.5× |
| A | 4.5× |
| A- | 3.5× |
| B+ | 2.8× |
| B | 2.2× |
| B- | 1.8× |
| C+ | 1.4× |
| C or below | 1.0× |