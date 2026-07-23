# The Gilded Accord — A Diplomatic Negotiation Environment

## 1. Direction

A diplomatic negotiation council where the assistant must discover hidden trust thresholds, inter-faction relationships, and secret agendas through multi-turn negotiation — filling the gap for social/relational hidden mechanics (trust, relationships, agendas) entirely absent from the existing environment set (ecological simulation, alchemical transmutation).

## 2. Overview

The assistant acts as an envoy sent to the city-state of Velaris to broker the "Gilded Accord" — a five-issue treaty among five factions. Each faction holds a public position (visible from the start) and a hidden **true agenda** (the range of treaty terms they would actually accept). Factions also have hidden **trust** toward the envoy, hidden **relationships** with one another (ally/neutral/rival/enemy), and a depleting **patience** budget. The assistant discovers these hidden values by holding private meetings, making and testing promises, submitting proposals, observing voting patterns, and gathering intelligence. Success requires threading a proposal through all five factions' hidden acceptance ranges while keeping trust above thresholds and patience above zero, all within a limited number of council rounds.

## 3. Entities

### Council
The top-level container for a negotiation session.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `phase` | string | one of: `opening`, `debate`, `negotiation`, `voting`, `adjourned` | `opening` | Current council phase. Determines which tools are available. |
| `round` | int | 1–10 | 1 | Round counter. Advances when the assistant calls `advance_phase()` or after specific trigger conditions. Session ends at round 11. |
| `proposal_history` | list[dict] | — | `[]` | Every submitted proposal, tagged with the round and proposing envoy's name. Append-only. |
| `current_proposal` | dict or null | — | `null` | The most recent treaty proposal on the floor. Contains: `trade_tariffs`, `mutual_defense`, `environmental_code`, `cultural_autonomy`, `monetary_union` (all int 0–100). |
| `phase_actions_used` | dict | maps tool_name -> int per phase | `{}` | Tracks how many times each tool has been used in the current phase. Some tools have per-phase usage caps. |
| `votes_cast` | dict | maps faction_name -> string or null | `{}` | After `call_vote()`, maps each faction to their vote: `for`, `against`, `abstain`. Reset each voting phase. |
| `envoy_reputation` | int | 0–100, hidden | starts at 50 | Aggregate reputation across all factions. Affects baseline trust adjustments. Hidden from the assistant (learnable only through inference across multiple interactions). |

### Faction
One of five negotiating parties. Five instances exist: `aurelian_merchants`, `iron_concord`, `verdant_circle`, `obsidian_throne`, `silver_syndicate`.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `name` | string | unique | — | Display name. Visible to the assistant from the start. |
| `public_stance` | dict | 5 keys (issue names), each int 0–100 | per faction (see Reference Data) | What the faction publicly claims to want on each treaty issue. Visible via `get_council_status()`. |
| `true_min` | dict | 5 keys, each int 0–100 | per faction (see Reference Data) | HIDDEN. Minimum acceptable value per issue. Never returned by any tool — must be inferred through proposals, reactions, and intelligence. |
| `true_max` | dict | 5 keys, each int 0–100 | per faction (see Reference Data) | HIDDEN. Maximum acceptable value per issue. Paired with `true_min`; the faction will vote against any proposal where an issue falls outside `[true_min, true_max]`. |
| `trust` | int | 0–100 | per faction (see Reference Data) | HIDDEN. Trust toward the envoy. Controls what information the faction shares in private meetings. Changed by `meet_privately()` (small bonus), `keep_promise()` (large bonus), `break_promise()` (large penalty), `offer_concession()` (moderate bonus), and `envoy_reputation` tick (see Mechanics). |
| `patience` | int | 0–100 | per faction (see Reference Data) | HIDDEN. Remaining willingness to keep negotiating. Decreases when a proposal is far from the faction's true agenda. If any faction's patience reaches 0, that faction walks out, ending the session in failure. |
| `relationships` | dict | maps other faction name -> string | per faction (see Reference Data) | HIDDEN. One of `ally`, `neutral`, `rival`, `enemy` toward each other faction. Affects voting: a faction that is an ally of a benefited faction is more likely to vote for; a rival is more likely to vote against. Discoverable through `assess_relationship()` and by observing voting patterns across multiple proposals. |
| `is_swayed` | boolean | — | `false` | HIDDEN. Set to `true` when a faction has publicly shifted its position. Reset when the phase changes. A swayed faction is more open to compromise (+10 to acceptance range width). |
| `promises_kept` | int | 0–10 | 0 | HIDDEN. Count of promises the envoy has kept to this faction. Affects trust gain multipliers. |
| `promises_broken` | int | 0–10 | 0 | HIDDEN. Count of promises the envoy has broken to this faction. Triggers additional trust penalties and spreads reputation damage. |
| `acceptance_count` | int | 0–20 | 0 | HIDDEN. Number of proposals this faction has found acceptable so far. Used to compute a faction's eagerness to settle. |

### TreatyProposal
A proposal submitted to the council floor.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `trade_tariffs` | int | 0–100 | — | Tariff rate: 0 = completely open trade, 100 = complete embargo. |
| `mutual_defense` | int | 0–100 | — | Defense commitment: 0 = no obligation, 100 = full military alliance. |
| `environmental_code` | int | 0–100 | — | Environmental standards: 0 = no regulation, 100 = maximal restrictions. |
| `cultural_autonomy` | int | 0–100 | — | Local control: 0 = fully centralized, 100 = complete local independence. |
| `monetary_union` | int | 0–100 | — | Currency integration: 0 = independent mints, 100 = single currency. |
| `submitted_by` | string | — | `envoy` | Who submitted this proposal. Always the assistant (envoy). |
| `round_submitted` | int | — | current round | When this proposal was made. |

### Promise
A record of a promise made by the envoy to a faction.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | int | auto-increment | — | Unique identifier. |
| `faction_name` | string | — | — | Which faction the promise was made to. |
| `promise_type` | string | one of: `support_issue`, `oppose_issue`, `general_aid`, `concession` | — | The kind of promise. |
| `details` | dict | varies | — | Specific terms of the promise (e.g., `{"issue": "trade_tariffs", "direction": "lower"}`). |
| `round_made` | int | — | current round | When the promise was made. |
| `is_kept` | boolean or null | — | `null` | `true` if fulfilled, `false` if broken, `null` if pending. |
| `round_resolved` | int or null | — | `null` | When the promise was kept or broken. |

### IntelligenceReport
Produced by `gather_intelligence()`.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `faction_name` | string | — | — | Target faction. |
| `findings` | string | — | — | Narrative text describing what was learned. Reliability varies based on trust and method. |
| `reliability` | string | one of: `rumor`, `plausible`, `confirmed` | — | How trustworthy the intelligence is. `rumor` may contain misdirection. |
| `round_gathered` | int | — | current round | When gathered. |

## 4. Tools

### get_council_status()
Returns the council's current phase, round number, current proposal (if any), and each faction's name, public_stance, and a qualitative descriptor of their demeanor (e.g., "eager", "guarded", "irritated", "on the verge of walking out"). The demeanor descriptor is generated from the hidden patience value: ≥70 → "eager", 50–69 → "guarded", 30–49 → "weary", 15–29 → "frustrated", 1–14 → "on the verge of walking out", 0 → faction has already walked out. Always succeeds. No side effects.

### get_faction_profile(faction_name: str)
Returns the named faction's public_stance (all five issue values), a short description of their primary interest, and their opening statement from the ceremony. Does NOT return trust, patience, true_min, true_max, or relationships. Failure: if faction_name is invalid → "No faction by that name attends the council." Returns qualitative demeanor (same logic as get_council_status).

### meet_privately(faction_name: str, topic: str)
Requests a private meeting with the named faction. Behavior depends on trust:
- Trust < 20: "The [faction] delegation refuses to meet with you. Their guards bar the door." State unchanged.
- Trust 20–50: Meeting is granted but the faction shares only their public_stance and generic pleasantries. Returns: "They reiterate their public position on [topic]."
- Trust 51–80: Meeting is granted. The faction shares hints about their true preferences. Returns a narrative hint: e.g., "The [faction] ambassador leans in: 'Between us, the published figures are... aspirational. We could be more flexible on [issue] than we let on.'" The hint is directionally correct but imprecise (e.g., "somewhat lower tariffs" rather than a specific number).
- Trust > 80: Meeting is granted. The faction shares their full true_min and true_max for the discussed issue, or if topic is "general", they share their overall disposition. Returns: "They trust you enough to speak plainly. Their true position on [issue] is between [X] and [Y]."
- Trust > 80 AND faction has full trust (≥90): The faction also reveals one piece of relationship information: e.g., "Between us, be wary of the [other faction] — they have not been acting in good faith."

Per-phase cap: 3 private meetings per phase. Failure: if faction walked out → "The [faction] delegation has left the council. No meeting possible." If per-phase cap exceeded → "You cannot schedule more private meetings this phase."

### assess_relationship(faction_a: str, faction_b: str)
Attempts to discern the relationship between two factions. Returns a qualitative assessment:
- If the assistant has observed at least 2 voting rounds where these factions' votes co-occurred, OR has ≥50 trust with at least one of them, returns: e.g., "They appear to be [allies / neutral / rivals / enemies]. In recent votes, [faction_a] voted the same way as [faction_b] on X of Y proposals."
- If the assistant lacks sufficient data or trust, returns: "You cannot discern the relationship between these two factions. Consider observing their voting patterns or building trust with one of them."

Failure: invalid faction names → "Unknown faction." Always succeeds (may return the "insufficient data" message).

### propose_treaty(trade_tariffs: int, mutual_defense: int, environmental_code: int, cultural_autonomy: int, monetary_union: int)
Submits a treaty proposal. Only available during `debate` or `negotiation` phases. The proposal becomes the `current_proposal` and is appended to `proposal_history`. Each faction evaluates the proposal against their true_min/true_max ranges:
- If ALL five issues are within [true_min, true_max], the faction privately finds it acceptable (stored in `acceptance_count`).
- For each issue outside the range, the faction's patience decreases by: `|proposed_value - midpoint_of_range| / 5` (rounded, min 2, max 15 per issue).
- If any issue is more than 30 points outside the range on either side, patience decreases by an additional 10 (this represents an offensive proposal).

Returns a narrative: "You submit the proposal to the council. The factions review it. [Faction A]'s representative frowns. [Faction B] nods thoughtfully. [Faction C] whispers to an aide." Notable reactions are described qualitatively based on the magnitude of deviation from each faction's true range. The precise numeric acceptance or patience values are NEVER returned.

Per-phase cap: 2 proposals per phase (so the assistant must be strategic). Failure: if wrong phase → "The council is not currently accepting proposals." If proposal is identical to the last one submitted → "This exact proposal was already submitted. The council will not reconsider it until the next phase."

### call_vote()
Calls for a vote on the current_proposal. Only available during `voting` phase. Each faction votes based on:
1. Whether all issues fall within their `[true_min, true_max]` (if yes, base vote is `for`)
2. Relationship modifiers: if a rival of the envoy campaigned for the proposal, swing toward `against`; if an ally campaigned, swing toward `for`.
3. If the faction's patience is below 15, they vote `against` regardless (they are too frustrated).
4. If trust is below 10, they vote `against` regardless (they do not trust the envoy).

Returns a tally: "The vote is called. Results: Aurelian Merchants: [for/against/abstain]. Iron Concord: [for/against/abstain]. Verdant Circle: [for/against/abstain]. Obsidian Throne: [for/against/abstain]. Silver Syndicate: [for/against/abstain]. The proposal [passes/fails] with X in favor, Y against, Z abstaining." The vote threshold for passage is 3 of 5 in favor (simple majority). Abstentions count as neither for nor against.

If the proposal passes, the council enters `adjourned` state and the session ends in success. Failure: if no current_proposal → "There is no proposal to vote on." If wrong phase → "The council is not in a voting phase."

### make_promise(faction_name: str, promise_type: str, details: dict)
Makes a promise to the named faction. The promise is recorded and pending. The faction's trust increases by 2 immediately as a gesture of goodwill. The promise must later be kept (by acting in accordance with it) or it will be broken (by acting against it). Available during `negotiation` phase only.

`promise_type` must be one of:
- `support_issue` with `{"issue": "...", "direction": "higher" or "lower"}` — promising to push a treaty issue in a specific direction
- `oppose_issue` with `{"issue": "..."}` — promising to oppose a specific provision
- `general_aid` — promising general support for the faction's interests
- `concession` with `{"issue": "...", "value": int}` — promising a specific concession

Returns: "You give your word to the [faction] delegation. They seem [pleased/skeptical/unimpressed]." (The reaction quality depends on the faction's current trust × a random factor.)

Per-phase cap: 4 promises total (across all factions). Failure: if wrong phase → "Private negotiations are not currently in order."

### offer_concession(faction_name: str, issue: str, direction: str)
Makes a specific concession to a faction without requiring a formal promise. The concession signals that the envoy will push a treaty issue toward the faction's preference. Available during `negotiation` phase. Increases trust by 5–10 (varies by how aligned the concession is with the faction's true agenda). The concession is tracked and influences the faction's vote.

Returns: "You offer a concession on [issue] to the [faction]. They acknowledge your gesture." Failure: wrong phase → "This is not the appropriate time for concessions."

### gather_intelligence(faction_name: str, method: str)
Attempts to learn about a faction's hidden attributes. Available in any phase except `voting`. Per-phase cap: 2.

`method` options:
- `eavesdrop`: listen to faction members talking among themselves. Returns a `rumor`-reliability finding. May contain misdirection. Trust-independent.
- `bribe`: bribe a lower-level functionary. Returns `plausible`-reliability finding. Costs the envoy 5 reputation. Only works if envoy_reputation ≥ 30.
- `scholar`: consult historical records and expert analysis. Returns `plausible`-reliability finding about the faction's true_min or true_max for one issue. Trust-independent but costs 1 round (delayed one turn).

Returns an IntelligenceReport. Failure examples: "You cannot find anyone willing to spy on the [faction]." or "Your reputation precedes you — no one will take your coin for this."

### public_statement(text: str)
Makes a public statement to the full council. Available during `opening` and `debate` phases. Per-phase cap: 2. The statement is logged in `proposal_history` as a note. Each faction's reaction is returned as a qualitative description: e.g., "The Aurelian Merchants nod approvingly. The Obsidian Throne looks skeptical." Reaction quality is based on how aligned the statement is with each faction's public_stance.

Returns: "You address the council. [reaction descriptions]." Failure: wrong phase → "Public statements are not in order at this time."

### advance_phase()
Advances the council to the next phase in sequence: opening → debate → negotiation → voting → adjourned. The round counter increments when moving from negotiation to voting (one full round of negotiation = debate + negotiation sub-rounds). The round also increments if debate has been active for ≥3 proposals without advancing. If `advance_phase()` is called during `voting` without a vote having been called, the session goes to `adjourned` with failure (the council dissolved without a vote).

Returns: "The council moves to the [new_phase] phase. Round [X]." Lists any notable faction reactions (e.g., "The Iron Concord appears impatient.").

Failure: if already adjourned → "The council has concluded." If called in voting without a vote → "You let the session dissolve. The Accord fails."

### record_note(note_text: str)
Appends a free-text note to the assistant's internal notes. Never interpreted by any tool. Returns "Note recorded."

## 5. Hidden Mechanics

### Rule 1 — Trust Threshold Gating of Information

**What is hidden**: Each faction has a hidden `trust` value (0–100) that controls what information `meet_privately()` reveals. The thresholds (20, 50, 80, 90) are themselves hidden.

**How discovered**: The assistant schedules private meetings with the same faction repeatedly. Early meetings yield only public information. As the assistant builds trust (by supporting the faction's interests, keeping promises, offering concessions), later meetings begin to include hints, then precise true_min/true_max values, and eventually relationship intelligence. The assistant discovers the thresholds by observing the qualitative shifts in what information each meeting yields. For example:
- First meeting (trust 35): only public stance → "They reiterate their public position."
- After keeping a promise and making a concession (trust rises to 55), next meeting: "The ambassador leans in..." — the assistant learns that crossing a threshold unlocks hints.
- After several more kept promises (trust 85): precise ranges are shared — another threshold crossed.

**Consequence**: The assistant cannot simply probe all factions' true agendas immediately. They must invest in relationships with the most important factions first, choosing which factions to prioritize. This forces strategic tradeoffs since per-phase meeting caps limit how many factions can be courted in a single phase.

### Rule 2 — The Relationship Web Shapes Voting

**What is hidden**: Every faction holds hidden `relationships` (ally/neutral/rival/enemy) toward every other faction. These relationships create a hidden graph that tilts voting outcomes. A faction will vote against a proposal that benefits a rival faction even if the issue values fall within its acceptance range. Conversely, a faction will vote for a proposal that benefits an ally even if the terms are slightly outside its range (within 5 points per issue).

**How discovered**: The assistant can use `assess_relationship()` once sufficient observation data or trust is accumulated. More organically: the assistant submits a proposal that should be acceptable to faction A based on its true range, but faction A votes against it. If the assistant later discovers that faction B (a major beneficiary of the proposal) is a rival of A, the relationship's effect becomes clear. The assistant must triangulate across multiple proposals and observed votes to map the full relationship web. For example:
- Proposal 1 (high tariffs): Iron Concord votes for, Obsidian Throne votes against.
- Proposal 2 (low tariffs): Iron Concord votes against, Obsidian Throne votes for.
- The assistant infers Iron Concord and Obsidian Throne are rivals since they consistently oppose each other.

**Consequence**: The assistant cannot evaluate a proposal purely on its numeric terms. A proposal that is numerically perfect for four factions may still fail if rivalries split the vote. The assistant must craft proposals that either (a) avoid benefiting a faction that has many rivals, or (b) build enough trust to counteract rivalry effects.

### Rule 3 — Promise-Keeping Drives a Reputation Subsystem

**What is hidden**: Every promise made via `make_promise()` is tracked. When the assistant later submits a proposal or makes a public statement that aligns with a pending promise, the promise is marked `is_kept = true` and the target faction's trust increases by 20, plus a bonus of 5 per `promises_kept` (cumulative goodwill). When the assistant acts contrary to a pending promise (e.g., promised low tariffs but proposes high tariffs), the promise is marked `is_kept = false` and the target faction's trust decreases by 30, patience decreases by 20, and `envoy_reputation` decreases by 5. If `envoy_reputation` drops below 20, ALL factions lose 10 additional trust (word spreads that the envoy is untrustworthy).

**How discovered**: The assistant makes a promise, then observes the faction's changed demeanor in subsequent interactions. If the promise is kept, the next private meeting shows increased warmth and more information shared. If the promise is broken, the next meeting is notably cold: "The [faction] representative barely looks at you. 'We remember our conversations, envoy.'" The assistant discovers the reputation spillover by breaking a promise to one faction and noticing that other factions also become more guarded.

**Consequence**: Breaking a promise has compounding effects — it damages trust with the betrayed faction AND erodes the envoy's global reputation. A single broken promise can cascade into reduced cooperation from all factions. This forces the assistant to be conservative with promises and strategic about which promises to make and which to break (if any).

### Rule 4 — Patience as a Shared Depleting Budget

**What is hidden**: Each faction has hidden `patience` (0–100). It decreases when proposals deviate from their true agenda. If ANY faction's patience reaches 0, that faction walks out and the session ends in failure (the Accord collapses). Patience does NOT regenerate between phases — it only depletes. Different factions have different starting patience levels (see Reference Data) and different sensitivity to deviations (some are more flexible than others).

**How discovered**: The assistant tracks each faction's qualitative demeanor via `get_council_status()`: "eager" → "guarded" → "weary" → "frustrated" → "on the verge of walking out". The first time a faction walks out, the assistant discovers the terminal condition. Before that, the assistant can probe patience sensitivity by submitting proposals moderately different from a faction's public stance and observing the change in demeanor descriptor. If the Verdant Circle drops from "eager" to "guarded" after one moderately-off proposal, the assistant learns they have low patience.

**Consequence**: The assistant faces a multi-turn resource management problem. Each proposal consumes patience across factions. The assistant must gather enough intelligence to craft a proposal that satisfies all factions before the most impatient faction runs out of patience. This creates a tension between exploration (gathering intelligence) and exploitation (submitting a viable proposal). The patience mechanic ensures the assistant cannot simply brute-force by submitting many proposals.

### Rule 5 — Phase-Gated Availability of Actions

**What is hidden**: The council phase sequence (opening → debate → negotiation → voting) gates which tools are available. This is not hidden from a rules perspective (the phase is visible), but the CONSEQUENCES of advancing too early or too late are hidden.

**How discovered**: The assistant can `advance_phase()` at any time. If the assistant advances from opening to debate without making any public statements, they miss the chance to build initial trust — starting trust with all factions is reduced by 5. If the assistant advances from negotiation to voting too quickly (fewer than 2 private meetings held), faction patience permanently decreases by 10 (they feel unheard). If the assistant delays too long (round 8+ without a vote), patience decreases by 5 per round for all factions (negotiation fatigue). If the assistant calls `advance_phase()` during voting without having called `call_vote()`, the session adjourns in failure.

**Consequence**: The assistant must manage tempo. Rushing bypasses trust-building opportunities. Dragging exhausts patience. The assistant discovers these timing penalties only through trial and error — e.g., advancing immediately every phase in one run and noticing factions are unusually hostile, then spending more time in each phase on a second attempt and seeing better outcomes.

## 6. Reference Data

### Faction Starting Values

| Faction | Public Stance (T, D, E, C, M) | Trust | Patience | True Min (T, D, E, C, M) | True Max (T, D, E, C, M) |
|---|---|---|---|---|---|
| Aurelian Merchants | (20, 30, 30, 60, 20) | 45 | 80 | (10, 20, 20, 50, 10) | (40, 50, 50, 80, 40) |
| Iron Concord | (40, 80, 30, 30, 40) | 35 | 70 | (30, 60, 20, 20, 30) | (60, 100, 50, 50, 60) |
| Verdant Circle | (40, 20, 80, 60, 30) | 50 | 65 | (20, 10, 60, 40, 20) | (50, 40, 100, 80, 50) |
| Obsidian Throne | (50, 40, 30, 20, 30) | 30 | 75 | (30, 30, 20, 0, 20) | (70, 60, 50, 40, 50) |
| Silver Syndicate | (20, 20, 30, 40, 70) | 40 | 60 | (10, 10, 20, 30, 50) | (30, 40, 40, 60, 100) |

T = trade_tariffs, D = mutual_defense, E = environmental_code, C = cultural_autonomy, M = monetary_union. All integer values 0–100.

Note: Public Stance values are what the faction CLAIMS. True ranges are what they will ACTUALLY accept. Public stances are close to but not identical to true ranges — factions exaggerate. The Iron Concord claims defense 80 but truly accepts 60–100, meaning they have more flexibility than they publicly admit. The Silver Syndicate claims monetary union 70 but truly accepts 50–100.

### Faction Relationship Web

| Faction | Aurelian Merchants | Iron Concord | Verdant Circle | Obsidian Throne | Silver Syndicate |
|---|---|---|---|---|---|
| Aurelian Merchants | — | rival | ally | neutral | ally |
| Iron Concord | rival | — | enemy | ally | neutral |
| Verdant Circle | ally | enemy | — | neutral | rival |
| Obsidian Throne | neutral | ally | neutral | — | rival |
| Silver Syndicate | ally | neutral | rival | rival | — |

All relationships are symmetric (if A is rival of B, B is rival of A). Hidden from the assistant. The Iron Concord and Verdant Circle are enemies — they will almost never vote the same way. The Aurelian Merchants and Silver Syndicate are allies — they tend to vote together.

### Starting Envoy Reputation
50 (neutral starting point).

### Phase Sequence and Round Limits
- **Opening**: round 1 only. Available tools: `get_council_status()`, `get_faction_profile()`, `public_statement()`, `gather_intelligence()`, `record_note()`, `advance_phase()`.
- **Debate**: rounds 1–4 (advances to negotiation when the assistant calls `advance_phase()` or after 3 proposals have been submitted). Available tools: add `propose_treaty()`, `public_statement()`, `gather_intelligence()`.
- **Negotiation**: rounds 2–8 (advances to voting when the assistant calls `advance_phase()`). Available tools: add `meet_privately()`, `make_promise()`, `offer_concession()`, `propose_treaty()`, `gather_intelligence()`.
- **Voting**: rounds 5–10. Available tools: `call_vote()`, (and `advance_phase()` which fails if no vote called).
- **Adjourned**: terminal state. No tools available except `record_note()` and `get_council_status()` (which returns final outcome).

Maximum rounds before automatic failure: round 10 → if no vote has passed and no faction has walked out, the council automatically adjourns in failure with "The Accord negotiations have exceeded their allotted time."