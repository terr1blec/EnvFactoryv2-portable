# WorkingTitle — Film Production Simulation Environment

## 1. Direction
A film production scheduling-and-budget simulation that fills the **film** domain (unrepresented) and introduces a **creative-production-with-hidden-quality-multipliers** mechanics gap absent from existing environments. The agent must discover hidden actor chemistry networks, availability windows, crew fatigue decay, location permit expiry, and post-production buffer pressure — all through iterative scheduling, budget allocation, and test-screening probes.

## 2. Overview
The agent is the line producer of an independent feature film with a **$500,000 budget**, **12 scenes** to shoot, and **30 shooting days**. For each scene, the agent must assign a **day** in the schedule, select **cast members** (from 7 available actors) who appear in that scene, allocate **crew departments** (Camera, Grip & Electric, Art, Sound, Costume), and choose a **shooting location** (from 5 available). The agent allocates budget across departments at the start. A **test screening** can be called mid-production to reveal a partial quality score (but costs $15,000 and burns a day). The objective is to reach a **target quality score of 75/100** at the final `produce_film` call while staying within budget and completing all scenes. Five hidden mechanics — actor chemistry pair bonuses, actor availability windows, crew fatigue accumulation, location permit expiry, and post-production buffer pressure — must be reverse-engineered through repeated scheduling trials and quality observations.

## 3. Entities

### ProductionState
Global episode state.
| Field | Type | Default | Description |
|---|---|---|---|
| `is_active` | boolean | true | False once the film is produced (win or loss) or call limit (200) exceeded. |
| `current_day` | integer | 1 | Current production day (1–30). Incremented when scenes are scheduled on later days; days are filled sequentially. |
| `total_budget` | float | 500000 | Total production budget in USD. |
| `remaining_budget` | float | 500000 | Remaining unallocated/unspent budget. Decreased by `schedule_scene` (daily costs) and `test_screening` fees. |
| `scenes_completed` | integer | 0 | Number of scenes that have been scheduled. Must reach 12 for `produce_film` to succeed. |
| `total_calls` | integer | 0 | Cumulative tool call counter. |
| `call_limit` | integer | 200 | Episode ends as a loss if reached without success. |
| `target_quality` | integer | 75 | Quality score threshold that must be met or exceeded. |
| `film_produced` | boolean | false | True after `produce_film` is called and the film is completed. |
| `final_quality_score` | integer | null | The final aggregate quality score, populated after `produce_film`. |
| `schedule_locked` | boolean | false | Becomes true after `produce_film` is called; no further scheduling allowed. |
| `episode_script_id` | string | — | Which of 3 possible script scenarios is active; determines scene/cast/location details and hidden values. |

### Scene
A scene from the screenplay that must be scheduled and shot.
| Field | Type | Default | Description |
|---|---|---|---|
| `scene_id` | string | — | e.g., "scene_01" through "scene_12". |
| `title` | string | — | Short description (e.g., "Opening: City Street Morning"). |
| `duration_days` | float | — | How many shooting days this scene requires (0.5, 1.0, or 1.5). Determines how many consecutive days it occupies. |
| `required_cast` | list[string] | — | List of cast_member IDs needed for this scene (e.g., ["cast_01", "cast_03"]). |
| `requires_post_heavy` | boolean | false | If true, this scene requires significant VFX/post work. Relevant to the post-production buffer mechanic. |
| `preferred_location_type` | string | — | "indoor" or "outdoor". Hint for which location suits the scene (no penalty for mismatch, but matching is needed for certain hidden chemistry bonuses to activate). |
| `story_order` | integer | — | The scene's position in the actual story (1–12). Relevant for narrative coherence quality bonus (shooting in story order gives a small bonus; shooting far out of order incurs a small penalty). |

### CastMember
An actor available for casting.
| Field | Type | Default | Description |
|---|---|---|---|
| `cast_id` | string | — | e.g., "cast_01". |
| `name` | string | — | Actor name (e.g., "Jordan Hayes"). |
| `daily_rate` | float | — | Per-day actor fee in USD (range $232–$500, grounded in SAG-AFTRA ULB rates of ~$232/day for ultra-low-budget and up to $500/day for modified low-budget). |
| `tier` | string | "supporting" | "lead", "supporting", or "ensemble". Leads are required for more scenes but cost more. |
| `strength` | integer | — | Base acting quality contribution (1–10). Visible to agent. |
| `hidden_available_start` | integer | — | First day this actor is available (1–30). Hidden from agent. |
| `hidden_available_end` | integer | — | Last day this actor is available (1–30). Hidden from agent. |
| `hidden_chemistry_map` | dict | — | Maps other cast_id → integer bonus/penalty (-5 to +15). Hidden from agent. |

### CrewDepartment
A below-the-line department with a fatigue mechanic.
| Field | Type | Default | Description |
|---|---|---|---|
| `dept_id` | string | — | "camera", "grip_electric", "art", "sound", "costume". |
| `name` | string | — | Display name. |
| `base_daily_cost` | float | — | Fixed cost per shooting day this department works (covers crew day rates, equipment). |
| `quality_multiplier` | float | 1.0 | How much this department contributes to quality. Visible. |
| `fatigue_counter` | integer | 0 | Consecutive days worked without a rest day. Hidden. |
| `fatigue_threshold` | integer | 6 | Consecutive days after which fatigue penalties begin. Hidden. |
| `fatigue_penalty_per_day` | float | 0.02 | Quality contribution reduced by this fraction per day above threshold. Hidden. |

### Location
A shooting location with a permit window.
| Field | Type | Default | Description |
|---|---|---|---|
| `location_id` | string | — | e.g., "loc_01". |
| `name` | string | — | e.g., "Riverside Warehouse". |
| `type` | string | — | "indoor" or "outdoor". |
| `daily_cost` | float | — | Per-day location fee (range $400–$1,200, grounded in real indie location fee data). |
| `hidden_permit_start` | integer | — | First day the location is available (permit begins). Hidden. |
| `hidden_permit_end` | integer | — | Last day the location is available (permit expires). Hidden. |

### ScheduleEntry
A record of a scheduled scene shoot.
| Field | Type | Default | Description |
|---|---|---|---|
| `entry_id` | integer | auto | Auto-incrementing identifier. |
| `scene_id` | string | — | Which scene is being shot. |
| `start_day` | integer | — | The first day of shooting this scene. |
| `assigned_cast` | list[string] | — | cast_id values assigned to this scene's required roles. |
| `assigned_depts` | list[string] | — | dept_id values working this scene (all 5 departments always work every scene day in the base model). |
| `location_id` | string | — | Where the scene is shot. |
| `daily_cost` | float | — | Total per-day cost: sum of cast daily_rates + crew department daily_costs + location daily_cost. |
| `scene_quality_contribution` | float | null | Computed after `produce_film`. The quality points this scene contributed. |

### QualityBreakdown
Breakdown of the final quality score by category (populated after `produce_film` or `test_screening`).
| Field | Type | Default | Description |
|---|---|---|---|
| `acting_score` | integer | null | 0–100 sub-score influenced by cast chemistry and base strength. |
| `cinematography_score` | integer | null | 0–100 sub-score influenced by camera dept morale/fatigue and budget allocation. |
| `sound_score` | integer | null | 0–100 sub-score influenced by sound dept morale/fatigue. |
| `production_design_score` | integer | null | 0–100 sub-score influenced by art dept morale/fatigue and location appropriateness. |
| `post_production_score` | integer | null | 0–100 sub-score penalized if post-heavy scenes are scheduled too close to wrap. |
| `narrative_coherence_score` | integer | null | 0–100 based on how close the shooting order matches story order. |
| `overall_score` | integer | null | Weighted average of all sub-scores. |

## 4. Tools

### view_script
Returns the list of all 12 Scene objects with their visible fields (scene_id, title, duration_days, required_cast, requires_post_heavy, preferred_location_type, story_order). No side effects. Always succeeds.

### view_cast
Returns the list of all 7 CastMember objects with visible fields (cast_id, name, daily_rate, tier, strength). The hidden fields (available_start, available_end, chemistry_map) are never returned. No side effects.

### view_crew
Returns the list of all 5 CrewDepartment objects with visible fields (dept_id, name, base_daily_cost, quality_multiplier). The hidden fields (fatigue_counter, fatigue_threshold, fatigue_penalty_per_day) are never returned. No side effects.

### view_locations
Returns the list of all 5 Location objects with visible fields (location_id, name, type, daily_cost). Hidden fields (permit_start, permit_end) are never returned. No side effects.

### view_budget
Returns a budget topsheet: total budget, remaining budget, and a breakdown table of how much has been spent per department (cast, camera, grip_electric, art, sound, costume, locations) and how much remains in each. No side effects.

### adjust_budget(department_id, amount)
Moves budget between departments. Parameters: `department_id` (one of "cast", "camera", "grip_electric", "art", "sound", "costume", "locations", "post_production"), `amount` (float, positive to increase that department's allocation, negative to decrease). Validates that the source department has sufficient funds. The total budget across departments is conserved. Each department has a hidden "minimum effective threshold" — if its allocation dips below this threshold, that department's quality contribution is significantly reduced (by 30–50%). Fails if amount would make any department's allocation negative or if total post-production allocation would drop below 5% of budget. Returns the updated budget topsheet.

### schedule_scene(scene_id, start_day, cast_assignments, location_id)
Schedules a scene for shooting. Parameters:
- `scene_id`: which scene to schedule.
- `start_day`: the day shooting begins (must be >= current_day and <= 30).
- `cast_assignments`: dict mapping required cast roles (from the scene's required_cast list) to cast member IDs. Must exactly cover all required cast.
- `location_id`: which location to use.

Behavior: Computes the scene's duration_days. Checks all constraints:
1. Each assigned cast member must be available on all days of the shoot (start_day <= cast_member.hidden_available_end and start_day >= cast_member.hidden_available_start). If any cast member is unavailable, the call **fails** with a message: "[Actor Name] is unavailable on day [X] — prior commitment conflicts." The state is unchanged.
2. The location must have its permit window covering the full shoot (start_day >= hidden_permit_start and start_day + duration_days - 1 <= hidden_permit_end). If the permit has expired or hasn't started, the call **fails** with: "Location [name] permit not valid for day [X] — permits run from day [A] to day [B]." This reveals the permit window for that location.
3. The scene must not overlap with any previously scheduled scene (no two scenes can occupy the same day).
4. There must be sufficient remaining budget to cover the total cost (daily_cost * duration_days).

On success: Creates a ScheduleEntry, deducts the total cost from remaining_budget, advances current_day to start_day + duration_days (if later), increments scenes_completed. For each CrewDepartment used, increments its fatigue_counter. Returns the ScheduleEntry summary.

### remove_scene(entry_id)
Removes a previously scheduled scene from the schedule. Refunds 80% of its cost to remaining_budget (20% penalty for rescheduling). Resets crew fatigue counters appropriately (decrements counters for days no longer worked). Fails if the scene was scheduled on a day that is now in the past relative to current_day (you can't unschedule what's been shot). Returns success message with refund amount.

### view_schedule
Returns a chronologically ordered list of all ScheduleEntry objects with full visible details. Also returns current_day, scenes_completed, and a calendar view showing which days are occupied. No side effects.

### test_screening
Runs a mid-production quality assessment. Costs $15,000 deducted from remaining_budget. Fails if remaining_budget < $15,000 or if fewer than 6 scenes have been scheduled (too early for meaningful feedback). Returns a QualityBreakdown showing all sub-scores and the overall_score computed **only from scenes scheduled so far**. This reveals partial information about the hidden mechanics — for instance, if the acting_score is lower than expected given cast strengths, the agent can infer a chemistry penalty exists. The post_production_score will be shown as "N/A" until all scenes are scheduled. This tool is the primary way the agent discovers hidden mechanics.

### produce_film
Locks the schedule and computes the final film quality. Precondition: all 12 scenes must be scheduled (scenes_completed == 12) and schedule_locked must be false. Runs the full quality computation:
1. **Acting score**: Sum of base cast strengths + chemistry pair bonuses/penalties for all scenes. Weighted by scene count per actor.
2. **Cinematography score**: Base from camera dept quality_multiplier, reduced by camera dept fatigue penalty if applicable.
3. **Sound score**: Base from sound dept quality_multiplier, reduced by sound dept fatigue penalty.
4. **Production design score**: Base from art dept quality_multiplier, reduced by art dept fatigue penalty. Adjusted for location-type appropriateness.
5. **Post-production score**: 100 minus (10 × number of post-heavy scenes scheduled in the last 5 days before wrap). Minimum 0.
6. **Narrative coherence score**: 100 minus (5 × absolute deviation of each scene's schedule position from its story_order, averaged across all scenes).
7. **Department budget efficiency**: For each department (camera, grip_electric, art, sound, costume, post_production), if its allocation is below the hidden threshold, that department's contribution is multiplied by 0.5.
8. **Overall**: Weighted average (acting 20%, cinematography 15%, sound 10%, production_design 15%, post_production 15%, narrative_coherence 10%, budget_efficiency 15%).

Sets film_produced = true, schedule_locked = true, is_active = false. Returns the full QualityBreakdown. If overall_score >= target_quality, the episode is won.

### status
Returns a read-only snapshot: is_active, current_day, remaining_budget, scenes_completed, total_calls, call_limit, target_quality, film_produced, schedule_locked. No side effects.

## 5. Hidden Mechanics

### Rule 1 — Actor Chemistry Network
**What is hidden**: Certain pairs of actors have hidden synergy bonuses (+5 to +15 quality points per scene where they appear together) and other pairs have hidden penalties (-5 to -10). The chemistry map is a fixed directed graph per episode script but unknown to the agent. For example, cast_01 (Jordan Hayes) and cast_03 (Morgan Chen) might have a +10 bonus when paired; cast_01 and cast_05 (Sam Rivera) might have a -8 penalty.

**How it is discovered**: The agent schedules scenes with different cast combinations, then calls `test_screening` to observe the acting_score. If two scenes both use similarly strong actors but produce different acting scores, the difference reveals a chemistry effect. The agent can systematically probe by scheduling the same scene with different cast lineups (using `remove_scene` and `schedule_scene`), comparing acting scores. Each probe costs $15,000 (test_screening) or uses the final score.

**Consequence**: Optimal casting requires the agent to identify which pairs work well together. The agent might discover that Jordan Hayes + Morgan Chen consistently outperforms other pairings across multiple scenes, suggesting a hidden bonus. Conversely, Jordan Hayes + Sam Rivera might consistently underperform. The agent must weigh chemistry bonuses against scheduling availability and daily rates. A suboptimal pairing can cost 8–10 quality points — the difference between winning and losing.

### Rule 2 — Actor Availability Windows
**What is hidden**: Each cast member has a hidden contiguous range of days they are available (e.g., cast_02: days 1–18, cast_04: days 8–28, cast_06: days 3–12). Outside this window, they have "prior commitments" — a common real constraint in indie film where actors have other projects (grounded in the Talent Scheduling Problem from CSPLib prob039, where actors have availability constraints that determine feasible shooting orders).

**How it is discovered**: The agent calls `schedule_scene` with a specific actor on a specific day. If the day falls outside the actor's hidden window, the call fails with an explanatory message: "[Actor Name] is unavailable on day [X] — prior commitment conflicts." The agent builds a picture of each actor's window by accumulating these failure messages across multiple attempts. A successful schedule on day D tells the agent D is inside the window; a failure on day E tells the agent E is outside. By probing boundary days, the agent can precisely map each actor's window.

**Consequence**: The agent must discover each actor's full availability window through trial and error, then schedule all scenes requiring that actor within that window. If two key actors have disjoint windows (e.g., cast_02 available days 1–18, cast_04 available days 8–28), scenes requiring both must be scheduled in the overlap (days 8–18). This creates scheduling puzzles: the agent must discover the constraint, then rearrange scenes to fit. Failure to discover a window leads to repeated failed schedule attempts, burning the call budget.

### Constraint 1 — Crew Fatigue Accumulation
**What is hidden**: Each crew department has a fatigue counter that increments for every **consecutive** day worked (tracked via `schedule_scene`). When fatigue exceeds a hidden threshold (6 consecutive days for all departments), the department's quality contribution degrades by 2% per additional consecutive day. A rest day — any calendar day with no scene scheduled using that department — resets the counter to 0. The fatigue counter and threshold are invisible.

**How it is discovered**: The agent schedules several scenes back-to-back without breaks, calls `test_screening`, and notices that the cinematography_score or sound_score is lower than a previous test where the same departments were used with rest days. By scheduling scenes deliberately with rest gaps (e.g., shoot scene A on days 1-2, rest day 3, shoot scene B on days 4-5), then comparing with a schedule that shoots A days 1-2, B days 3-4 with no rest, the agent infers the fatigue rule. The relationship between consecutive work days and declining quality reveals the threshold.

**Consequence**: The agent must strategically insert rest days into the schedule to reset fatigue. Rest days cost nothing directly but consume precious calendar days (only 30 total). If the agent ignores fatigue, quality degrades significantly over long stretches — a scene shot on day 12 after 12 consecutive work days suffers ~12% penalty on cinematography, sound, and art. This forces a trade-off between schedule density and quality.

### Constraint 2 — Location Permit Windows
**What is hidden**: Each location has a hidden start day and end day for its permit window. The permit start represents when the location becomes available (e.g., loc_03 (Riverside Warehouse): permit_start=5, permit_end=20; loc_05 (City Park): permit_start=1, permit_end=15). The agent knows only the location's name, type, and daily cost from `view_locations`. Real-world grounding: location permits for public/private spaces have defined date ranges and are a major scheduling constraint in indie film production (permit fees range $50–$600/day in major US markets per film office data).

**How it is discovered**: When the agent calls `schedule_scene` with a day outside a location's permit window, the call fails with a message that reveals the precise window boundaries: "Location [name] permit not valid for day [X] — permits run from day [A] to day [B]." This single failure reveals the full permit window for that location. If the agent schedules within the window, the call succeeds and the window remains partially hidden (only that the attempted day was valid is known). The agent can probe boundaries to map windows without triggering failures by scheduling scenes at various locations on various days and observing successes.

**Consequence**: The agent must identify the permit windows for all locations by probing. If a scene requires an outdoor location (preferred_location_type="outdoor") and all outdoor locations have expired permits after day 20, the agent must schedule outdoor scenes early. The location permit windows interact with actor availability windows to create constraint satisfaction problems — the agent must find days where both the location is permitted AND the required actors are available.

### Constraint 3 — Post-Production Buffer Pressure
**What is hidden**: The final 5 days of the schedule (days 26–30) are the "post-production buffer." For each scene with `requires_post_heavy=true` that is scheduled to **end** on day 25 or earlier, there is no penalty. For each such scene that ends on day 26–30, the post-production quality score is penalized by 10 points per scene. For a scene that ends on day 27, that's a 10-point penalty. If two post-heavy scenes end on days 28 and 30, that's a 20-point penalty. Real-world grounding: post-production for VFX-heavy work typically requires 8–12+ weeks after principal photography wraps; squeezing VFX scenes into the final shooting days leaves zero buffer and degrades final quality (industry estimates show VFX-heavy projects allocate 20–40% of post budget to VFX and require significant schedule buffer).

**How it is discovered**: The agent schedules some post-heavy scenes late in the schedule (e.g., days 26–30), calls `test_screening`, and observes a low or "N/A" post_production_score (test_screening shows post-production score as N/A until all scenes are scheduled, so the agent must call `produce_film` to see the full effect). Alternatively, the agent runs two versions of a complete schedule via `remove_scene` and `schedule_scene`, one with post-heavy scenes early and one with them late, then calls `produce_film` on each (by resetting). Comparing the two final scores reveals the buffer penalty. In a single episode, the agent discovers this by noticing the post_production_score is lower than expected relative to other sub-scores.

**Consequence**: The agent must identify which scenes are post-heavy (visible via `requires_post_heavy` field) and schedule them to finish by day 25 at the latest. This creates tension with actor availability windows and location permit windows — the agent may need to find early slots for post-heavy scenes even if that conflicts with other constraints.

## 6. Reference Data

### A. Scene Reference Table (Script Scenario 1 — "Concrete Horizons")
| scene_id | title | duration_days | required_cast | requires_post_heavy | preferred_location_type | story_order |
|---|---|---|---|---|---|---|
| scene_01 | Opening: City Street | 1.0 | [cast_01, cast_03] | false | outdoor | 1 |
| scene_02 | Apartment Argument | 1.5 | [cast_01, cast_02, cast_04] | false | indoor | 2 |
| scene_03 | Rooftop Conversation | 1.0 | [cast_01, cast_03] | false | outdoor | 5 |
| scene_04 | Office Confrontation | 1.0 | [cast_02, cast_05] | false | indoor | 3 |
| scene_05 | Warehouse Chase | 1.5 | [cast_03, cast_06, cast_07] | true | outdoor | 7 |
| scene_06 | Hospital Room | 1.0 | [cast_01, cast_04] | false | indoor | 4 |
| scene_07 | Car Drive Montage | 0.5 | [cast_01, cast_02] | true | outdoor | 6 |
| scene_08 | Cafe Meeting | 1.0 | [cast_03, cast_05] | false | indoor | 8 |
| scene_09 | Night Club Scene | 1.0 | [cast_02, cast_04, cast_06] | true | indoor | 9 |
| scene_10 | Park Confrontation | 1.0 | [cast_01, cast_05, cast_07] | false | outdoor | 10 |
| scene_11 | Dock Finale | 1.5 | [cast_01, cast_02, cast_03, cast_04] | true | outdoor | 11 |
| scene_12 | Epilogue: Rooftop | 1.0 | [cast_01, cast_03] | false | outdoor | 12 |

### B. Cast Reference Table
| cast_id | name | daily_rate ($) | tier | strength | hidden_available_start | hidden_available_end |
|---|---|---|---|---|---|---|
| cast_01 | Jordan Hayes | 450 | lead | 8 | 1 | 28 |
| cast_02 | Morgan Chen | 350 | lead | 7 | 1 | 18 |
| cast_03 | Sam Rivera | 300 | supporting | 6 | 5 | 28 |
| cast_04 | Taylor Kim | 275 | supporting | 7 | 8 | 28 |
| cast_05 | Alex Patel | 250 | supporting | 5 | 1 | 22 |
| cast_06 | Jamie O'Brien | 232 | ensemble | 4 | 3 | 12 |
| cast_07 | Riley Santos | 232 | ensemble | 4 | 10 | 25 |

**Hidden chemistry map for Script 1**: (bonus/penalty only applies when both actors appear in the same scene)
- cast_01 + cast_03: +12 (strong synergy)
- cast_01 + cast_04: +5
- cast_02 + cast_04: -8 (creative tension)
- cast_03 + cast_05: +8
- cast_01 + cast_05: -6
- cast_02 + cast_06: +10
- cast_03 + cast_06: -5
- cast_04 + cast_06: +7
- All other pairs: 0

### C. Crew Department Reference Table
| dept_id | name | base_daily_cost ($) | quality_multiplier | hidden_fatigue_threshold | hidden_penalty_per_day |
|---|---|---|---|---|---|
| camera | Camera Department | 2,200 | 1.0 | 6 | 0.02 |
| grip_electric | Grip & Electric | 1,800 | 0.9 | 6 | 0.02 |
| art | Art Department | 1,500 | 0.8 | 6 | 0.02 |
| sound | Sound Department | 800 | 1.0 | 6 | 0.02 |
| costume | Costume Department | 600 | 0.7 | 6 | 0.02 |

### D. Location Reference Table
| location_id | name | type | daily_cost ($) | hidden_permit_start | hidden_permit_end |
|---|---|---|---|---|---|
| loc_01 | Riverside Warehouse | indoor | 500 | 1 | 20 |
| loc_02 | Downtown Loft | indoor | 700 | 1 | 30 |
| loc_03 | City Park | outdoor | 400 | 1 | 15 |
| loc_04 | Harbor Docks | outdoor | 900 | 8 | 28 |
| loc_05 | Suburban House | indoor | 600 | 1 | 25 |

### E. Department Budget Thresholds (Hidden)
| department_id | minimum_effective_threshold (% of total budget) | below-threshold_penalty |
|---|---|---|
| camera | 6% ($30K) | 0.5× multiplier |
| grip_electric | 5% ($25K) | 0.5× multiplier |
| art | 4% ($20K) | 0.5× multiplier |
| sound | 2% ($10K) | 0.5× multiplier |
| costume | 1.5% ($7.5K) | 0.5× multiplier |
| post_production | 8% ($40K) | 0.5× multiplier on post_production_score |

These thresholds are grounded in real indie film budget benchmarks where ATL averages 25–35% and BTL production averages 40–50% of total budget (per Saturation.io 2026 industry data; the common indie film budget breakdown for a $500K film allocates approximately: camera 4–8%, grip/electric 6–9%, art 4–6%, sound 1–3%, costume 1–3%, post-production 10–15%). The thresholds are set at approximately half the low end of each range, so an agent who allocates too little to a department will discover the penalty through `test_screening`.