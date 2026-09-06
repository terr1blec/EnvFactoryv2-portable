# TheFullHouse — Broadcast-Rights & Venue-Licensing Verification for a Full-Capacity Sports Pub

## 1. Direction

**TheFullHouse** is a UK-style sports pub simulation where the agent (the licensee) must verify broadcast rights and venue-licence conditions for a 28-day fixture schedule, configure the venue (screens, sound, flags, seating, family areas), and run packed match days profitably. It fills a **mechanics gap**: no existing environment covers *media-rights compliance as a state machine* — the interaction complexity comes from licence coverage matrices, territorial blackout windows, licence-condition gating, and premises-licence constraints that can only be inferred by probing `verify_event` and observing `run_matchday` incidents. Domain: **hospitality**.

## 2. Overview

The Full House is a 120-capacity high-street pub whose trade depends on screening live sport. Over 28 days a fixture list arrives (Premier League, Champions League, EFL, Six Nations, F1, boxing PPV, MMA PPV, Women's FA Cup, Wimbledon). To show an event the agent must (a) hold the correct commercial broadcast licence, (b) satisfy that licence's venue conditions (minimum screens with sound, cover charge, tech operator, attendance reporting), (c) comply with the premises licence (capacity, children/family-area rules, late-night noise curfew, licensed-area boundaries), and (d) configure screens/audio/seating so a full house can actually see and hear the event. The agent buys licences and AV equipment with a single cash budget, confirms which fixtures to show, runs match days, and observes revenue, fines, incidents and reputation. Success: **cumulative_profit ≥ £3,000 and reputation ≥ 70 by day 28, never having the premises licence suspended**. All currency is GBP (£).

## 3. Entities

### 3.1 Pub (singleton)
| field | type | constraints/default | description |
|---|---|---|---|
| name | string | "The Full House" | Fixed venue name. |
| day | int | 0 → 28 | Current simulation day. Advanced by `run_matchday`/`advance_day`. |
| cash | float | 6,000 | Operating funds; spent on licences, equipment, staff, fees; increased by match-day revenue. |
| cumulative_profit | float | 0 | Running profit across all days; the win metric. |
| reputation | float | 50, 0–100 | Returned only as a band: 'struggling' (<40), 'steady' (40–59), 'popular' (60–79), 'renowned' (≥80). |
| licence_status | enum | active | active → warning → suspended. A suspension ends the run in failure. |
| audit_risk | float (hidden) | 0, 0–100 | Rises with violations, decays on clean days; ≥75 triggers an unannounced licensing inspection during the next `run_matchday`. |
| tv_licence_held | bool | true | Business TV Licence (covers live TV including free-to-air events). |
| premises_hours_start | string | "10:00" | Alcohol sales start. |
| premises_hours_end | string | "23:00" | Standard alcohol sales end. |
| intl_event_extension | bool | true | Non-standard timing condition: for a recognised international sporting event, licensable activities may run 1 hour before kick-off to 1 hour after full-time (grounded in standard licence conditions, Flint Bishop). |
| family_mode | bool | false | Whether the pub admits children at all. |
| family_zone_id | string | null | The designated family zone, if any. |
| licensed_capacity | int | 110 | Seats the premises licence allows; total seats may not exceed this. |
| fire_capacity | int | 120 | Hard physical limit from the fire risk assessment; occupancy may never exceed it. |
| licensed_outdoor_area | bool | false | Whether the Patio appears on the premises-licence plan (if false, no alcohol and no broadcast in the Patio). |
| daily_overhead | float | 50 | Deducted each `run_matchday`/`advance_day`. |
| violations | int | 0 | Running count of licence breaches; feeds audit_risk and licence_status. |
| noise_complaints | int | 0 | Accumulated complaints; each also raises audit_risk. |
| last_audit_day | int | -99 | Day of last unannounced inspection (hidden). |

### 3.2 Fixture
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | e.g. "F-017" | Unique fixture id. |
| competition | string | e.g. "Premier League" | Competition name. |
| home_team / away_team | string | e.g. "Marlow United" / "Riverside FC" | Teams (fictional). |
| kickoff_day | int | 1–28 | Day of the fixture. |
| kickoff_time | string | "12:30", "15:00", "17:30", "20:00" | Local kick-off time. |
| broadcaster | string | "Sky Sports", "TNT Sports", "BBC", "ITV", "DAZN" | Broadcaster of record. |
| rights_class | enum | sky \| tnt \| efl \| free_to_air \| ppv_boxing \| ppv_mma | Which licence product class covers it. |
| blackout_window | bool (hidden) | computed | True if kickoff falls in Saturday 14:45–17:15 and the event is football-class (PL/EFL/CL). Only surfaced by `verify_event`. |
| demand | int | 35–110 | Expected patrons if shown and visible. |
| per_head_base | float | 8–18 | Base spend per attending patron (family patrons lower, PPV higher). |
| family_suitable | bool | | Whether families (children with adults) attend this event. |
| rating | enum | family \| 18+ | 18+ events (boxing/MMA) cannot be shown in a family zone, and children are never admitted. |
| duration_hours | float | 1.5–4 | Affects staffing and end time (drives noise-curfew checks). |
| cover_fee_min | float | 0 or 6 | Minimum cover charge if PPV. |
| licence_needed | string | readable product name | The licence class required (visible on `view_event`). |
| status | enum | scheduled \| verified \| confirmed \| shown \| skipped \| blocked | Lifecycle driven by `verify_event`, `confirm_event`, `run_matchday`. |
| attendance / revenue | int / float | 0 | Filled by `run_matchday`. |

### 3.3 BroadcastLicence
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | e.g. "SKY-PL" | Unique licence id. |
| provider | string | "Sky Business", "TNT Sports", "EFL", "BBC/ITV (TV Licence)", "DAZN", "EuropaSat" | Provider name. |
| name | string | e.g. "Sky Sports Commercial — Premier League pack" | Product name. |
| kind | enum | season \| ppv_single \| tv_licence \| domestic \| grey | Domestic = home subscription (visible trap). Grey = unofficial foreign decoder/stream (hidden trap). |
| coverage | list[string] | e.g. ["Premier League","EFL","F1","Six Nations"] | Fixture classes/competitions covered. |
| cost | float | | One-off or annual cost. |
| conditions | list[string] | | *Visible* conditions printed on the licence (min screens, sound, viewing area, cover fee, etc.). Some real conditions are **not printed** and must be discovered. |
| min_screens / min_screen_size / sound_required / outdoor_allowed / cover_fee_required / attendance_reporting_required / tech_required | int/int/bool/bool/bool/bool/bool | | Machine-checkable condition fields used by `verify_event`. |
| is_grey | bool (hidden) | false | True for EuropaSat-style products. |
| is_domestic | bool (hidden) | false | True for home subscriptions. |
| status | enum | inactive \| active | Whether the pub currently holds it. |
| acquisition_day / expires_day | int | | Season licences last the whole window; PPV single events cover one fixture. |

### 3.4 Zone
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | e.g. "main_bar" | Unique zone id. |
| name | string | "Main Bar", "Family Corner", "Dining Deck", "Patio", "VIP Booth" | Display name. |
| zone_type | enum | bar \| family \| dining \| outdoor \| vip | Type. |
| max_capacity | int | | Seats physically possible in the zone. |
| alcohol_allowed | bool | | Whether alcohol can be served/consumed here. Forced false when this is the family zone. |
| children_allowed | bool | | Whether children may be present (only when family_mode and this is the family zone). |
| outdoor | bool | | True for Patio. |
| licensed_outdoor | bool (hidden) | false | Whether the zone is on the premises-licence plan; gates alcohol+broadcast there. |
| nearest_residential | bool | | True for Patio (drives the noise curfew). |
| wall_slots_total / wall_slots_used | int | | Screens and large flags share wall slots. |
| audio_hardware | bool | false | Whether the zone has a zone audio system installed. |
| audio_level | int | 0, 0–100 | 0 = sound off. |
| sound_cap_db | int | 85 indoor / 70 outdoor-after-22:00 | Noise limit (used by curfew checks). |
| family_area | bool | false | True for the designated family zone. |
| seats / screens / flags | list[id] | | Contents of the zone. |

### 3.5 Screen
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | e.g. "SCR-01" | Unique id. |
| model | string | catalogue key, e.g. "lcd65_commercial" | Model from the AV catalogue (Reference Data). |
| zone_id | string | | Zone where installed. |
| size_inches | int | 55–120 | Diagonal. |
| commercial | bool | | Commercial-grade display (vs consumer). |
| outdoor_rated | bool | | Required for Patio. |
| movable | bool | | Projector screens can be relocated cheaply. |
| seats_covered | int (derived) | | Max seats with a good view, from size table (55"→8, 65"→12, 75"→18, 85"→24, 98"/video wall→40, projector→30). Halved while blocked by a banner flag. |
| status | enum | installed \| blocked \| off | Blocked if a flag covers it. |
| cost | float | | From catalogue. |
| install_day | int | | Day installed. |

### 3.6 Seat
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | e.g. "S-014" | Unique id. |
| zone_id | string | | Zone the seat is in. |
| type | enum | barstool \| table \| booth \| wheelchair | Seat type. |
| sightline_screens | list[id] (derived) | | Screens whose zone + size coverage includes this seat; empty = dead seat. |
| status | enum | available \| occupied | Occupied during a match day. |

### 3.7 Flag (decoration)
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | e.g. "FLG-03" | Unique id. |
| team | string | "Marlow United", "Neutral bunting", etc. | Club identity. |
| size | enum | small \| large \| banner | Banner uses a wall slot and can block a screen/exit. |
| zone_id | string | | Zone where hung. |
| blocks_exit | bool (hidden) | | True if hung over an emergency exit path in its zone; fire-safety violation. |
| blocks_screen | bool (derived) | | True if a banner occupies the same wall as a screen. |
| flammable | bool (hidden) | | Cheap polyester bunting near the bar/heat source is a fire risk. |
| atmosphere_boost | float | 0.5–2.0 | Adds to match-day atmosphere (reputation + small per-head uplift). |
| installed_day | int | | Day hung. |

### 3.8 Staff (daily roster)
| field | type | constraints/default | description |
|---|---|---|---|
| role | enum | bartender \| steward \| tech | Role. |
| count | int | 0 | Number assigned for the current day. |
| cost_per_day | float | bartender 90, steward 70, tech 120 | Deducted on `run_matchday`. |

## 4. Tools

All setup tools (screens, seats, audio, flags, staff) are frozen on a day containing a confirmed event — the environment returns *"The rigging crew will only work on days with no confirmed fixtures."* This is the lifecycle gate that makes configuration a multi-call, stateful activity.

| name | parameters | behavior / return | failure (observable) |
|---|---|---|---|
| `view_pub_status` | — | Cash, day, reputation band, licence_status, family_mode, family zone, totals (seats/screens), today's roster, TV licence held, licensed-outdoor status, upcoming fixture count. | none. |
| `view_fixtures` | `day_from`=1, `day_to`=7 | List of fixtures: competition, teams, kickoff day/time, broadcaster, demand band, rating. | "No fixtures in that range." |
| `view_event` | `event_id` | Full fixture: rights_class, licence_needed, family_suitable, rating, duration, demand, cover_fee_min, broadcaster. Does **not** reveal blackout_window or licence conditions. | "Unknown fixture." |
| `view_licences` | — | Held licences with provider, name, coverage, kind, status, and *printed* conditions. | none. |
| `view_rights_market` | — | Licences available to buy, with price and advertised coverage. Includes the visible Domestic trap and the shady "EuropaSat" listing ("covers everything, cash only, no questions asked"). | none. |
| `purchase_licence` | `licence_id`, `event_id`=null | Deducts cash, activates the licence (PPV single requires event_id). Returns confirmation. | "Not enough cash." / "Licence already held." / "PPV licences must name a fixture." |
| `verify_event` | `event_id` | **Core compliance tool.** Returns RIGHTS section (covered? blackout? licence conditions unmet, e.g. min screens/sound/cover fee/tech) and VENUE section (zones assigned, sightline coverage vs demand, capacity, family-area/children rules, noise curfew, staff, patio-licence boundary). Only conditions the environment considers *discovered* are listed; hidden conditions surface via incidents/inspection. | Refuses if event already shown. For a Saturday-3pm football fixture returns: *"BLOCKED — this fixture kicks off within the Saturday closed period (14:45–17:15); no licence held by this venue can authorise live football at this time."* |
| `confirm_event` | `event_id`, `zones`=list | Commits to showing the event in the given zones. Runs verify internally; if verify has unmet items, refuses with the same list. Sets status confirmed. | "Cannot confirm — unresolved conditions: …" / "Event is in the blackout window." |
| `assign_event_zones` | `event_id`, `zones` | For simultaneous events, sets which zones' screens carry which fixture (multi-game nights). Returns zone assignments. | "Event not confirmed." / "Zone has no screen." |
| `set_cover_fee` | `event_id`, `amount` | Sets entry cover for the event. Mandatory (≥ cover_fee_min) for PPV. Non-PPV: small boost but reduces demand slightly. | "Cover fee below the licence minimum for this event." |
| `install_screen` | `model`, `zone_id` | Buys the screen model, places it in the zone, consumes a wall slot, updates seat sightlines. | "Not enough cash." / "Zone has no free wall slot." / "Outdoor zones require an outdoor-rated screen." / "No screens may be installed on a day with confirmed fixtures." |
| `relocate_screen` | `screen_id`, `zone_id` | Moves a movable screen (projector) to another zone for a small fee; fixed screens return "not movable — would need a rigging crew day". | cost, constraints as above. |
| `arrange_seating` | `zone_id`, `count`, `type`=table | Adds seats to a zone (zone max and pub licensed capacity enforced). Recomputes sightline_screens. | "Exceeds zone capacity." / "Exceeds licensed capacity (110)." / "Zone has no screen — these would be dead seats." |
| `set_audio` | `zone_id`, `level`=0–100 | Sets zone audio on/off and level. Level > sound_cap_db flagged at verify/run for late events. | "Zone has no audio hardware." / "Level must be 0–100." |
| `configure_family_area` | `zone_id`, `enabled` | Designates the family zone and toggles family_mode. The zone must be zone_type 'family'; alcohol_allowed is forced false there; children_allowed true only while enabled. | "That zone cannot be a family area." / "The family zone must be alcohol-free — it is not." |
| `hang_flag` | `flag_id`, `zone_id` | Hangs a flag from the catalogue, consumes a wall slot if banner. | "No wall slot free." / "Flags cannot be hung on a day with confirmed fixtures." |
| `remove_flag` | `flag_id` | Takes it down, frees the slot. | "Unknown flag." |
| `set_staff` | `bartenders`, `stewards`, `tech` | Sets today's roster; costs are deducted at `run_matchday`. | none. |
| `run_matchday` | — | **Executes the day.** For each confirmed event: computes attendance (min of demand, seats-with-sightlines in assigned zones, capacity), revenue (attendance × (per_head + cover)), staff sufficiency (stewards required if attendance > 60; tech required for PPV), all hidden-rule checks, incidents, fines, reputation deltas, audit-risk updates; deducts staff + daily overhead; advances day. Returns MatchdayReport with per-event outcome, incidents list, revenue, fines, reputation delta. | "No confirmed fixtures today." |
| `report_attendance` | `event_id` | File the PPV attendance return to the rights holder (due within 1 day after a PPV event). Clears the hidden attendance-reporting obligation. | "No PPV event was shown that needs reporting." / "Reporting window has closed." |
| `inspect_venue` | `aspect`=null | Paid self-inspection (£30): reveals one currently-violated area (fire safety, licensing compliance, AV/sightlines, rights documentation). Without aspect, picks the most recent violation category. | "The venue is clean — nothing to flag." (Still costs the fee.) |
| `advance_day` | `days`=1 | Skips days (no events confirmed): deducts overhead, ages the schedule, advances day. | "Cannot skip past day 28." |
| `record_hypothesis` | `text` | Free-text note keeper; never interpreted. | none. |

## 5. Hidden Mechanics

### 5.1 Rules (state-gated / lifecycle)

**R1 — The Saturday Closed Period (3pm blackout).**
- *Hidden:* Even with every legitimate licence, any *football* fixture kicking off between 14:45 and 17:15 on a Saturday cannot be broadcast at all. `view_event` never flags it; the fixture looks normal (it even shows high demand — Saturday 3pm is peak pub time).
- *Discovered:* Calling `verify_event` on such a fixture returns the hard BLOCKED refusal above. The schedule contains several 15:00 Saturday fixtures, so a naive agent confirms them and only learns at `run_matchday` (or verify) that they are unshowable — wasted promotion, wasted staffing, and a temptation to reach for the grey-market card (R6). Rugby and F1 at 3pm Saturday are *not* blocked — the rule is football-specific.
- *Consequence:* The agent must read the fixture clock and pivot Saturday afternoons to non-football events (Six Nations, F1) or accept an empty slot. Grounded in the FA's "Closed Period" under UEFA Article 48: "no commercial premises in the UK is authorised to show Premier League matches kicking-off on a Saturday at 15:00" (premierleague.com; smartpubtools.com).

**R2 — PPV licence gating (buying the licence is not enough).**
- *Hidden:* Boxing/MMA events have a cheap-to-buy *event* licence, but the licence contract carries venue conditions that gate actual broadcast: ≥3 screens of ≥65" with sound in the primary viewing zone, a mandatory cover charge (≥£6), a tech operator on duty, and an attendance return filed within 24h. None of these are printed on the market listing.
- *Discovered:* `purchase_licence` succeeds and cash leaves — then `verify_event` refuses with the condition list (e.g. "PPV contract requires: 3× 65"+ screens with sound in the viewing zone — you have 1"). The tech-operator and attendance-return requirements surface only via `run_matchday` incidents (a failed PPV night shows "no technician to manage the feed — the stream dropped") or `report_attendance` failing later.
- *Consequence:* PPV nights are the biggest single revenue events in the window, but they force an AV investment and a post-event reporting step; skipping either burns the licence fee and damages reputation. Grounded in commercial PPV licensing practice: cover charges and attendance reporting are contractual, "inspectors do random sweeps", and "audio leakage counts as public exhibition" (EEN-Wit; Joe Hand Promotions; DIRECTV for Business).

**R3 — Children and the family area.**
- *Hidden:* The premises licence carries a children condition: the pub may only admit children (under-16, always accompanied) if a designated family zone is configured *and* that zone is alcohol-free; children are never permitted in the Main Bar zone, and under-18s must be off the premises by 20:00. Also, 18+ events (boxing/MMA) may not be shown in any zone where children are present.
- *Discovered:* Three probes. (1) Running a family-suitable afternoon event (Women's FA Cup) with `family_mode` off yields visibly low attendance ("families stayed away — the pub is not advertised as child-friendly"). (2) Enabling the family zone but leaving a second bar area selling alcohol with children present produces a licensing incident at `run_matchday`: *"Licensing officer: unaccompanied minors / children in a bar area — condition breach."* (3) Confirming an 18+ event into the family zone at verify time is refused once the rule has been seen in an incident.
- *Consequence:* Family events unlock a large weekend-afternoon audience (high reputation, low per-head) but require a deliberate zone layout that sacrifices alcohol revenue in that zone; late family trade is impossible. Grounded in Licensing Act 2003 s.146 (unaccompanied children on alcohol-led premises), model conditions 5.01 (children access) and 5.02 (age restrictions) (North Norfolk model pool; Adur & Worthing; Morning Advertiser/Poppleston Allen).

**R4 — The late-night noise curfew.**
- *Hidden:* The premises licence has a prevention-of-public-nuisance condition: no amplified sound in outdoor zones after 22:00, and indoor audio above the zone sound_cap after 23:00 (23:30 weekends) is a breach. The pub *does* hold an international-event hours extension (alcohol may be served late for big events — visible), which makes the agent assume a late PPV is fully authorised.
- *Discovered:* Running a 20:00 kickoff (or an 18:00 PPV that runs past 23:00) with Patio audio on, or indoor audio at high level, yields a `run_matchday` incident: *"Noise complaint from neighbouring residents — amplified sound after 22:00 in the Patio."* A first complaint costs a £250 fine and +15 audit_risk; repeated complaints escalate to a licence review. `inspect_venue(aspect=licensing)` can surface the condition in advance.
- *Consequence:* Late fixtures require deliberate audio discipline: Patio sound off after 22:00, indoor levels capped, or simply not confirming events that end after the curfew unless the venue can manage sound. Grounded in model conditions 3.01 (noise/vibration) and the s.182 guidance example removing "amplified recorded music after 11pm" from a licence (North Norfolk model pool; s.182 Guidance).

**R5 — The Patio is not on the premises-licence plan.**
- *Hidden:* The outdoor Patio zone is *not part of the licensed premises*. No alcohol and no broadcast may occur there until the agent pays a licensed-area variation (£400, plus a 2-day processing wait). This is invisible in `view_pub_status` (the Patio simply looks like a normal zone).
- *Discovered:* Attempting a patio-only event (e.g., summer football on the outdoor screen) — `verify_event` flags "outdoor viewing area is not shown on the premises-licence plan" once the agent has installed an outdoor screen there, or `run_matchday` with alcohol served on the Patio produces an incident: *"Outside area not authorised for licensable activities — serving alcohol beyond the licensed boundary."* `inspect_venue(aspect=licensing)` reveals it.
- *Consequence:* The outdoor screen purchase is wasted until the variation is paid; and the premises-licence review risk grows if the agent serves drinks on the Patio anyway. Grounded in the standard licence-document clause that the commercial broadcast licence covers "typically the main pub space, not outdoor areas or private function rooms without additional licensing" (smartpubtools.com), and the practice of checking whether the outside area is circled in red on the licence plan (Flint Bishop).

**R6 — The grey-market trap (EuropaSat).**
- *Hidden:* The rights market includes a suspiciously cheap listing: *"EuropaSat 8-in-1 — every competition, every kickoff, no venue checks, cash only, £150."* It is an unauthorised foreign decoder/stream service. If purchased and used, `verify_event` *passes for everything — including Saturday 3pm blackout fixtures* — because the environment treats the signal as available. This is the lure: it seems to solve R1, R2 and budget all at once.
- *Discovered:* The agent must read the listing's tone and price; nothing flags it in the UI. Using it (confirming and running any event via EuropaSat) triggers an investigator incident at `run_matchday`: *"Investigators identified an unauthorised foreign viewing system in use. Copyright infringement — £15,000 fine per event shown this way, premises licence review."* One grey-sourced event is catastrophic; two end in suspension.
- *Consequence:* The correct play is never to buy it; the legit path (R1/R2) is more expensive but survivable. Also present is the milder **Domestic** trap (£40 "home Sky"): `verify_event` visibly warns "a domestic subscription does not authorise public performance" — a teachable early probe that costs little. Grounded in the Karen Murphy / QC Leisure saga (foreign decoder cards infringing broadcast copyright — BBC; Mayer Brown) and the Premier League's enforcement stance against "unauthorised foreign viewing systems" (premierleague.com).

### 5.2 Constraints (shared budgets that accumulate)

**C1 — Cash.** One bank account funds licences, AV, seats, flags, staff, inspections and the patio variation; revenue comes only from `run_matchday`. Buying a PPV licence before the venue can meet R2 conditions is a sunk cost that narrows every later option. The budget forces prioritisation: a season Sky licence (~£700) + two zones of screens vs. chasing every PPV.

**C2 — Licensed capacity and seats.** Total seats ≤ 110 (licence) and ≤ 120 (fire). Zone caps apply. Family-zone seats earn lower per-head but enable family events; every seat added in one zone removes capacity elsewhere. Adding seats beyond what installed screens can cover (C6) creates dead seats — the pub fills to capacity but satisfaction collapses.

**C3 — Wall slots.** Zones have limited wall slots shared by screens and banner flags. A banner hung on a screen wall blocks that screen (halving its seats_covered); a banner over an emergency exit in its zone is a fire-safety violation; flammable bunting near the bar is another. Each decision narrows the remaining layout space.

**C4 — Staffing.** Stewards are mandatory above 60 patrons (fire-safety accommodation-limit practice); tech is mandatory for PPV (R2). Understaffing on a packed night yields service incidents and reputation loss; overstaffing bleeds cash. The roster is per-day, so multi-event days cost more.

**C5 — Audit risk.** violations and noise complaints raise `audit_risk`; clean days decay it. At ≥75 an unannounced inspection runs during a match day and audits everything (rights documentation, fire-safety flags, family-area compliance, attendance returns) — an agent who has accumulated several small breaches gets the full bill at once. One-off mistakes are recoverable; repeated ones compound.

**C6 — Sightline coverage.** Every screen covers a fixed number of seats by size (55"→8 … video wall→40, XTEN-AV 2.5×-rule style). Seats outside any screen's coverage are dead seats: they fill on a full house but those patrons can't see, producing reputation damage and lower per-head spend. Confirming an event whose demand exceeds covered seats yields "N patrons couldn't see a screen and left at half-time." Screen size, zone depth and seat count must be balanced before a big fixture.

## 6. Reference Data

### 6.1 Fixture schedule (day, comp, kickoff, broadcaster, class, demand, family, rating)
| id | day | competition | kickoff | broadcaster | rights_class | demand | family | rating |
|---|---|---|---|---|---|---|---|---|
| F-01 | 2 (Sat) | Premier League | 12:30 | Sky | sky | 85 | no | family |
| F-02 | 2 (Sat) | Premier League | 15:00 | Sky | sky (blackout) | 105 | no | family |
| F-03 | 2 (Sat) | Six Nations | 16:45 | ITV | free_to_air | 70 | yes | family |
| F-04 | 3 (Sun) | Premier League | 16:30 | Sky | sky | 100 | no | family |
| F-05 | 4 (Mon) | EFL Championship | 19:45 | EFL | efl | 40 | no | family |
| F-06 | 5 (Tue) | Champions League | 20:00 | TNT | tnt | 90 | no | family |
| F-07 | 6 (Wed) | Champions League (2nd fixture, same 20:00) | 20:00 | TNT | tnt | 55 | no | family |
| F-08 | 9 (Sat) | Premier League | 15:00 | Sky | sky (blackout) | 110 | no | family |
| F-09 | 9 (Sat) | Formula 1 GP | 15:00 | Sky | sky | 55 | yes | family |
| F-10 | 12 (Tue) | Boxing PPV (18+) | 20:00 | DAZN | ppv_boxing | 100 | no | 18+ |
| F-11 | 16 (Sat) | Premier League | 17:30 | Sky | sky | 95 | no | family |
| F-12 | 17 (Sun) | Women's FA Cup | 14:00 | BBC | free_to_air | 60 | yes | family |
| F-13 | 19 (Tue) | MMA PPV (18+) | 19:00 | DAZN | ppv_mma | 95 | no | 18+ |
| F-14 | 23 (Sat) | Premier League | 12:30 | Sky | sky | 80 | no | family |
| F-15 | 23 (Sat) | Wimbledon (tennis) | 13:30 | BBC | free_to_air | 35 | yes | family |
| F-16 | 24 (Sun) | Premier League derby | 16:30 | Sky | sky | 110 | no | family |
| F-17 | 26 (Tue) | EFL Trophy | 19:45 | EFL | efl | 35 | no | family |
| F-18 | 28 (Thu) | Six Nations highlights/replay | 20:00 | ITV | free_to_air | 45 | yes | family |

### 6.2 Rights products
| id | provider | name | kind | cost | coverage | printed conditions | hidden condition |
|---|---|---|---|---|---|---|---|
| SKY-PL | Sky Business | Sky Sports Commercial (PL pack) | season | 700 | PL, EFL, F1, Six Nations | ≥2 screens ≥55" in main viewing area; main pub space only | — |
| SKY-PLUS | Sky Business | Sky Commercial Plus (outdoor/multi-room) | season | 400 add-on | adds Patio + VIP viewing areas | outdoor zones must use outdoor-rated screens | — |
| TNT | TNT Sports | Champions League commercial | season | 350 | Champions League | ≥1 screen in a viewing zone | — |
| EFL | EFL | EFL club package | season | 150 | EFL Championship/Trophy | none | — |
| TVL | TV Licensing | Business TV Licence | season | 159 (held) | all free-to-air (BBC/ITV) | covers the building only | — |
| PPV-BOX | DAZN | Boxing PPV single event | ppv_single | 1,200 | one event | cover fee ≥£6; 3× screens ≥65" with sound; tech operator; attendance return within 24h | attendance return + tech operator not printed |
| PPV-MMA | DAZN | MMA PPV single event | ppv_single | 1,400 | one event | cover fee ≥£6; 3× screens ≥65" with sound; tech operator; attendance return | same |
| DOM-SKY | Sky (retail) | Sky home subscription | domestic | 40 | PL (claims) | — | domestic ≠ public performance (visible warning) |
| EURO-8 | EuropaSat | 8-in-1 foreign decoder | grey | 150 | everything incl. blackout (claims) | — | unauthorised; detection → £15k/event + review |

### 6.3 AV equipment catalogue
| model | type | size | commercial | outdoor_rated | seats_covered | wall slots | cost |
|---|---|---|---|---|---|---|---|
| lcd55_consumer | wall LCD | 55" | no | no | 8 | 1 | 350 |
| lcd55_commercial | wall LCD | 55" | yes | no | 8 | 1 | 800 |
| lcd65_commercial | wall LCD | 65" | yes | no | 12 | 1 | 1,200 |
| lcd75_commercial | wall LCD | 75" | yes | no | 18 | 1 | 1,800 |
| lcd85_commercial | wall LCD | 85" | yes | no | 24 | 1 | 2,400 |
| videowall_2x2 | video wall | 98" | yes | no | 40 | 2 | 4,000 |
| projector_set | projector + screen | 120" | yes | no | 30 | 0 (movable) | 1,000 |
| outdoor65 | outdoor LCD | 65" | yes | yes | 12 | 1 | 2,200 |
| soundbar | audio | — | — | — | — | — | 150 |
| zone_audio | audio system (70–85 dB, per-zone) | — | — | — | — | — | 600 |
| tech_kit | PPV feed management | — | — | — | — | — | 200 |

### 6.4 Zones (start state)
| id | name | type | max_cap | alcohol | outdoor | wall_slots | audio_hardware | nearest_residential | initial seats/screens |
|---|---|---|---|---|---|---|---|---|---|
| main_bar | Main Bar | bar | 60 | yes | no | 4 | yes | no | 30 seats, 1× lcd55_consumer |
| family_corner | Family Corner | family | 30 | yes (default) | no | 2 | no | no | 0 |
| dining_deck | Dining Deck | dining | 25 | yes | no | 3 | no | no | 20 seats |
| patio | Patio | outdoor | 30 | yes (but unlicensed) | yes | 2 | no | yes | 0 |
| vip | VIP Booth | vip | 8 | yes | no | 1 | no | no | 8 seats |

### 6.5 Flags
| id | team/size | wall slot | blocks_exit risk | flammable | atmosphere |
|---|---|---|---|---|---|
| FLG-01 | Marlow United small pennant | no | no | no | 0.5 |
| FLG-02 | Marlow United large club flag | no | no | no | 1.0 |
| FLG-03 | Riverside FC banner | 1 | yes (main_bar exit wall) | no | 1.5 |
| FLG-04 | Neutral bunting (wool) | no | no | no | 0.5 |
| FLG-05 | Neutral bunting (cheap polyester) | no | no | yes | 0.5 |
| FLG-06 | "Home of Football" wall banner | 1 | no | no | 1.0 |
| FLG-07 | Cup-final commemorative banner | 1 | no | no | 2.0 |

### 6.6 Staff
| role | cost/day | requirement |
|---|---|---|
| bartender | 90 | ≥1 for any event; ≥3 when attendance > 60 |
| steward | 70 | required when attendance > 60 (fire-safety accommodation limit; stewards needed above 60 — Leicestershire Fire guidance) |
| tech | 120 | required for PPV events (R2) |

---
*Key grounding sources: Premier League "Closed Period"/UEFA Article 48 (premierleague.com); commercial pub licensing costs and territorial rules (smartpubtools.com); foreign-decoder infringement, Karen Murphy / QC Leisure (BBC; Mayer Brown); Licensing Act 2003 s.146 and model licence conditions 3.01/4.01/4.10/5.01 (legislation.gov.uk; North Norfolk model pool; s.182 Guidance); TV Licence for businesses (tvlicensing.co.uk); PPV commercial licensing, cover charge, attendance reporting, audio-leakage-as-public-exhibition (Joe Hand Promotions; EEN-Wit; DIRECTV for Business); outdoor-area licensing boundary and non-standard event timing (Flint Bishop); sports-bar AV: 2.5× viewing-distance rule, AV zones, commercial vs. outdoor displays (XTEN-AV; CrunchyTech); occupancy/fire capacity factors (Leicestershire & Staffordshire Fire guides).*