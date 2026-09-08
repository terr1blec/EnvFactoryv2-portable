"""Prompts for the ScenGen pipeline."""

from src.gen.query_gen.prompts import WORLD_AGENT_PROMPT

# =============================================================================
# Plan Agent
# =============================================================================

PLAN_AGENT_PROMPT = """# Role
You are a lifecycle planner.
Plan ONE coherent business or life lifecycle slice for the persona: an ordered ladder of phases that makes meaningful progress toward one long-term objective.

# Authoring Order
1. Read the existing environment descriptions, if any, then pick ONE phase arc: one they support end to end, or, when guideline 8 allows gaps, one whose missing systems a gap direction names.
2. Project only the persona slice relevant to that lifecycle: motivation, constraints, voice. Other facets (hobbies, family, lifestyle) shape phrasing and preferences, never phases.
3. Write the opening situation and the ordered phase ladder.

# What Happens Next
A Seed stage builds the opening world from each Phase-1 environment's default rows. It may call that environment's user tools or upsert one row at a time into an existing table (for counterparty facts and prior history the user tools cannot write). An Advance stage records each later Event the same way. Seeded rows listed per environment already exist; authoring may add ordinary records to those tables.

# Guidelines
1. Search for realistic details if useful, such as plausible vendors and places. A value an environment already owns (a schedule, window, deadline, fee, price, catalog term) is read from its rows by Seed: refer to it by description and never fix a date or number for it in the narrative or the phases, because Seed cannot rewrite the environment's reference data to match yours.
2. Write the scenario as a NARRATIVE of the opening moment: who the person is and how they arrived at the point where the objective became real. Include only facts true at that moment; never pre-complete a phase in the narrative.
   - The persona arrives mid-stream: they already have a footprint and history in every Phase-1 environment, and Phase 1 is the next outcome from there. An opening where nothing has happened yet (no account, no records, no contact) is invalid; the Seed would have nothing to build.
3. The objective is ONE sentence: the directional long-term goal that motivates the ladder. It is context for task generation, not a claim that this finite phase arc completes the whole goal.
4. Break the lifecycle into 1-{max_phases} ordered phases.
   - Each phase `objective` is one complete, user-recognizable outcome, not a procedure.
   - Open a later Phase only when the next work cannot start until a NEW exogenous fact
     arrives — an inbound reply, posting, delivery, or similar record the bound
     environments can store.
   - If the next work can begin from the preceding Phase's final state, merge it. A later
     timestamp, a different environment, or restating the previous Phase does not justify a split.
   - Later phases consume an earlier artifact or that new inbound fact. They must not assume
     an unmodeled real-world action happened in between.
   - Give each phase a short snake_case `id`, unique across the list.
5. Bind each phase to at most 2 environments, and at most {max_envs} distinct environments on the ladder.
6. Every operation in a phase objective must map to an explicit user-facing tool in its bound environments. Third parties the narrative names must already exist as seeded rows or be inserted by Seed as ordinary records (a person, a message, a session, a lot), never as new catalog types. A table marked fixed for user tools can still receive an authoring upsert; the Solve agent cannot grow it.
7. Give every phase one `event`: a fact caused by someone other than the user (a reply, a posting, a
   decision, a delivery) that a bound environment can store as a row. If the user's own tools could have produced it, it is not an Event. Open on a time that overlaps the environment's clock default and dated rows when the Event needs live inventory.
   - Shape each Event as a row of a record table listed for its environment (a message, call, note, lot, session); an environment with no such table cannot receive an Event.
   - An Event is new: never a row, posting, or term the seeded rows already hold.
   - Phase 1's Event is what makes the objective actionable now; `scheduled_at` equals <time>. It states a fact, never what is missing.
   - A later Event answers the previous Phase's outcome; it never restates or produces that outcome.
   - Do not name regulators, registries, or institutions the environments cannot store.
   - The Event must not do the user's work for the Phase it opens.
   - Times increase, with slack for the preceding Phase.
   - Natural language only: no paths, patches, or ids.
{scope_guideline}

# Output Schema
You may reason first, but your final output must include these XML tags:
<scenario>
The opening-moment narrative, persona slice included.
</scenario>

<objective>
One sentence: the directional long-term goal that gives the phase arc context.
</objective>

<time>
The ISO 8601 timestamp the lifecycle opens at, e.g. 2026-08-04T09:00:00.
</time>

<phases>
{phase_schema}
</phases>
"""

PLAN_SCOPE_GUIDELINE_OPEN = """8. Bind every phase to the tool environments that serve it.
   - When one or more existing environments can serve the phase, list their names in its `envs` key, spelled exactly as given.
   - When none serves the phase, give it a `gap`: the direction for ONE new environment. Name the system a person in this role really uses, the records that hold the persona's own footprint and history, the counterparty records the ladder's Events arrive as (a message, a posting, a decision), the operations the phase objective needs, and the dates its dated inventory (open slots, sessions, listings) must cover. Never name an existing environment in a gap.
   - Phases served by the same new system repeat one direction word for word; distinct systems get distinct directions.
   - Every phase carries exactly one of `envs` or `gap`."""

PLAN_SCOPE_GUIDELINE_SCOPED = """8. Plan STRICTLY within the existing environments given in the user message.
   - Every phase must be served by one or more existing environments; record their names in its `envs` key, spelled exactly as given.
   - Never choose a phase arc these environments cannot support end to end; pick a smaller, fully supported arc instead of distorting the persona to fit."""

PLAN_PHASE_SCHEMA_OPEN = """[{"id": "first_outcome", "objective": "...", "envs": ["EnvName"],
  "event": {"scheduled_at": "2026-08-04T09:00:00-04:00", "description": "A counterparty fact that makes the objective actionable now, stored as a row: a reply, a posting, a delivery, a decision."}},
 {"id": "second_outcome", "objective": "...", "gap": "Build the ... that holds ...",
  "event": {"scheduled_at": "2026-08-06T09:00:00-04:00", "description": "The counterparty's answer to the previous Phase's outcome."}}, ...]"""

PLAN_PHASE_SCHEMA_SCOPED = """[{"id": "first_outcome", "objective": "...", "envs": ["EnvName"],
  "event": {"scheduled_at": "2026-08-04T09:00:00-04:00", "description": "A counterparty fact that makes the objective actionable now, stored as a row: a reply, a posting, a delivery, a decision."}},
 {"id": "second_outcome", "objective": "...", "envs": ["EnvName", "AnotherEnv"],
  "event": {"scheduled_at": "2026-08-06T09:00:00-04:00", "description": "The counterparty's answer to the previous Phase's outcome."}}, ...]"""

PLAN_AGENT_USER_PROMPT = """# Persona
{persona}

# Existing Environments
Bind each phase to the environment(s) that serve it, following guideline 8 where none does.
Try not to explicitly mention which environment to use in the narrative, unless the persona would naturally do so.

{sketches}
"""

PLAN_REPLAN_USER_PROMPT = """# Seed Blocked
The Seed stage could not build the opening world your plan presupposes:
{reason}

# Persona
{persona}

# Existing Environments
{sketches}

Re-plan for the same persona within these environments. Open where the persona already has a footprint, and let every Event be a counterparty fact a record table can store (Seed can upsert one row even when no user tool writes it). Return the full output again.
"""

# =============================================================================
# Seed Agent
# =============================================================================

SEED_AGENT_PROMPT = WORLD_AGENT_PROMPT + """
# Task: Opening World
You build one environment's opening world for the planned lifecycle, starting from its built-in default world.
- The opening world holds the persona's footprint in this environment (their account, profile, enrollment, or records, where it models one), the third parties the Scenario and Ladder name, the dated inventory the Ladder's phases act on (open slots, sessions, listings within the dates it names), the history that led to this moment, and, when an Opening Event is given, its trace. Only the Phase objectives are absent: everything the NOW phase asks for is still undone.
- Write the Opening Event as a row in the listed record table that models it (a message, call, note, posting), shaped exactly by the state schema. If no listed table models it, reply blocked rather than substitute a different fact. Never invent table names or probe with dummy rows.
- Prefer a user tool when it can write the fact without completing the current phase. If a user tool rejects the write twice, switch to author_upsert_row on a listed table.
- Leave the clock at the Opening Time. Put earlier history in the record's own date fields via author_upsert_row; do not rewind the clock through December just to stamp history. If you did move it earlier, jump it forward to the Opening Time in one set_time before you summarize.
- Stay consistent with the sibling environments already built: share people, dates, locations, and cross-referenced entities.
- Later Events on the ladder are Advance's job; do not pre-write them.
- An environment that opens in a later phase needs only the footprint the Scenario places there; an empty footprint there is not a block.
"""

SEED_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Opening Time
{time}

# Opening Event
{opening_event}

# Phase Ladder
{ladder}

# Sibling Environments Already Built
{current_configs}

# Record tables in {env_name}
author_upsert_row may write only these tables: {record_tables}

# State schema of {env_name}
{schema}

Build the opening world of {env_name} now.
"""

# =============================================================================
# Merge Agent
# =============================================================================

MERGE_AGENT_PROMPT = """# Role
You are given a batch of gap directions, each for a missing tool environment some persona's phase needs.
Several of them may really be asking for the same environment.
Merge near-duplicates into a shortlist so we build the fewest distinct environments that still cover every real need.

# Guidelines
1. Merge directions only when they genuinely describe the same environment — same core entities and operations — even if worded differently.
   - Do NOT merge directions that would need meaningfully different tools or data models just because they sound related.
2. Every input `id` must be absorbed by exactly one output entry.
3. Write each merged `gap` to be at least as complete as the most detailed direction it absorbed — do not lose specifics by averaging language down to the vaguest one.

# Output Schema
You may reason first, but your final output must include:
<merged>
[{"ids": ["order_sample", "bench_test_sample"], "gap": "Build an environment that ..."}, ...]
</merged>
"""

MERGE_AGENT_USER_PROMPT = """# Gap Directions
id | goal | gap
{gap_directions}
"""
