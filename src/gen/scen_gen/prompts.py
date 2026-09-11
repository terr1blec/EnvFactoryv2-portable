"""Prompts for the ScenGen pipeline."""

from src.gen.query_gen.prompts import WORLD_AGENT_PROMPT

# =============================================================================
# Plan Agent
# =============================================================================

PLAN_AGENT_PROMPT = """# Role
Design ONE coherent lifecycle that the supplied environment capability can actually
support. Environment truth comes first, task coherence second, and persona flavor third.

# Inputs
- In fixed-env mode, the environment scope has already been selected for this chain.
  In open-world mode, use existing capabilities where suitable and propose missing systems
  as gaps under guideline 8; a persona motivation may guide that choice.
- The persona is a short diversity seed, not a biography or an eligibility contract.
  Use a relevant motivation, preference, or voice cue when natural. Ignore irrelevant
  details. Never turn persona wording into hidden requirements or invented qualifications.
  A persona role, employer type, industry, or location is not a scenario fact unless the
  environment state supports it; when it conflicts with the fixture, omit it from the narrative.
- PersonaHub entries usually omit names. When Seed may establish identity, assign a
  plausible fictional name; otherwise preserve the account identity already owned by the
  environment. A name is flavor, never evidence of eligibility.
- Capability notes summarize what Seed can establish and what later Events can change.
  Published catalogs, dates, prices, locations, and eligibility records remain authoritative.
- If an environment says `Seed may establish: none`, Phase 1's opening Event must already be
  true in its default fixture. Do not require a new message, hold, approval, application,
  identity, or history for Seed to create in that environment.
- Web search is optional and low priority. Use at most one search only when a realistic
  naming convention, title, or light cultural/geographic detail would improve the narrative. Never use
  web results to infer simulator eligibility, policy, prices, dates, inventory, or state.

# Planning Rules
1. Choose a single user-recognizable workflow supported by explicit user tools.
2. Write a short opening narrative containing only facts required by that workflow.
   Leave every phase objective undone. Do not add employers, funding, approvals,
   qualifications, or relationships merely to make the story richer.
   Existing records make a workflow inspectable; they do not prove that an eligibility,
   completeness, or policy prerequisite passes. Leave that determination to the user task.
3. Write one directional objective sentence. It gives context; the finite phase arc
   need not complete a whole career or life goal.
4. Prefer one phase. Add a later phase only when it consumes the previous outcome and
   cannot start until a new external fact arrives. A later timestamp, a different tool,
   or a desire for more complexity does not justify another phase.
5. Each phase objective is an outcome, not a procedure, and every required operation
   maps to an explicit user-facing tool.
6. Every phase has one external `event` representable by the bound environment.
   - Phase 1's Event is already present at opening and `scheduled_at` equals `time`.
   - A later Event is a genuinely new counterparty action caused by the prior outcome.
   - An Event never performs the user's work.
   - A notice must agree with the underlying state transition and linked records.
   - Use natural language, not internal paths or record ids.
7. Use 1-{max_phases} phases, at most 2 environments per phase, and at most
   {max_envs} distinct environments overall.
{scope_guideline}

# Output
Always return exactly one `<plan>` block containing a JSON object.
<plan>
{{
  "scenario": "Short opening-moment narrative.",
  "objective": "One sentence describing the directional goal.",
  "time": "2026-08-04T09:00:00-04:00",
  "phases": {phase_schema}
}}
</plan>
"""

PLAN_SCOPE_GUIDELINE_OPEN = """8. Open-world mode: bind every phase to the tool environments that serve it.
   - When one or more existing environments can serve the phase, list their names in its `envs` key, spelled exactly as given.
   - When none serves the phase, give it a `gap`: the direction for ONE new environment. Name the system a person in this role really uses, the records that hold the persona's own footprint and history, the counterparty records the ladder's Events arrive as (a message, a posting, a decision), the operations the phase objective needs, and the dates its dated inventory (open slots, sessions, listings) must cover. Never name an existing environment in a gap.
   - Phases served by the same new system repeat one direction word for word; distinct systems get distinct directions.
   - Every phase carries exactly one of `envs` or `gap`."""

PLAN_SCOPE_GUIDELINE_SCOPED = """8. Plan strictly within the preselected environment scope.
   Every phase must name one or more supplied environments exactly. The capability was
   selected before the persona, so choose a smaller supported arc whenever needed; never
   manufacture history to justify a broader one."""

PLAN_PHASE_SCHEMA_OPEN = """[{"id": "first_outcome", "objective": "...", "envs": ["EnvName"],
  "event": {"scheduled_at": "2026-08-04T09:00:00-04:00", "description": "A counterparty fact that makes the objective actionable now, represented by supported state effects."}},
 {"id": "second_outcome", "objective": "...", "gap": "Build the ... that holds ...",
  "event": {"scheduled_at": "2026-08-06T09:00:00-04:00", "description": "The counterparty's answer to the previous Phase's outcome."}}]"""

PLAN_PHASE_SCHEMA_SCOPED = """[{"id": "first_outcome", "objective": "...", "envs": ["EnvName"],
  "event": {"scheduled_at": "2026-08-04T09:00:00-04:00", "description": "A counterparty fact that makes the objective actionable now, represented by supported state effects."}},
 {"id": "second_outcome", "objective": "...", "envs": ["EnvName", "AnotherEnv"],
  "event": {"scheduled_at": "2026-08-06T09:00:00-04:00", "description": "The counterparty's answer to the previous Phase's outcome."}}]"""

PLAN_AGENT_USER_PROMPT = """# Environment Capability
{sketches}

# Persona Inspiration
{persona}

Design the workflow from the environment capability. Use the persona only where it
naturally improves motivation, preferences, or phrasing.
"""

PLAN_REPLAN_USER_PROMPT = """# Seed Blocked
The Seed stage could not build the opening world your plan presupposes:
{reason}

# Environment Capability
{sketches}

# Persona Inspiration
{persona}

Return a smaller corrected `<plan>` that stays within the same environment capability.
Preserve grounded opening facts; do not invent history to bypass the Seed failure. When Seed
has no writable paths, choose an opening Event already true in the authoritative default fixture.
"""

# =============================================================================
# Seed Agent
# =============================================================================

SEED_AGENT_PROMPT = WORLD_AGENT_PROMPT + """
# Task: Opening World
Build the whole lifecycle opening from the runtime-timed default fixtures. Bind the scenario's
footprint where the policy permits it. Include only stated supporting history and the opening
event; leave every phase objective undone. Later Events are Advance's job; do not pre-write them.
Keep shared identity, dates and references consistent across environments in this single
transaction. Do not invent prior achievements to make the account eligible. A default world
that already meets the opening contract can remain unchanged. Optional decision enrichment
may be omitted when unsupported or unobservable.
"""

SEED_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Opening Time (already established by runtime)
{time}

# Opening Event
{opening_event}

# Phase Ladder (all user objectives remain undone)
{ladder}

# State schemas
{schema}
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
