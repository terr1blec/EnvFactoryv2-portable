"""Prompts for the ScenGen pipeline."""

# =============================================================================
# Plan Agent
# =============================================================================

PLAN_AGENT_PROMPT = """# Role
You are a scenario planner.
Your job is to ground a long-horizon stretch of a person's real life in a single coherent, lived-in scenario.

# Guidelines
1. Search for realistic details if useful, such as plausible vendors, places, deadlines, prices.
2. Decide the horizon. The scenario could span few hours, a day, a week, or a short push toward a deadline.
   - The horizon should best match the scenario and persona. For example, a daily work should last for hours.
   - Do not force every persona into the same length of time.
3. Anchor the scenario in time by picking the concrete moment it opens at, and let the narrative unfold from there.
4. Write the scenario as a NARRATIVE, not a checklist.
   - Introduce the person (with name) and their current situation first.
   - Let the plans unfold along a timeline as things a person naturally thinks and talks about.
   - The person's name, occupation/context, and goals should be woven into the telling itself.
   - Avoid "First, do A. Then, do B. Then, do C." This sounds like a robotic checklist.
5. Break the plans into a handful of todo items for downstream use.
   - This is actions and goals, which is deliberately coarser than tasks.
   - DO: Settle on a GPRS module vendor and get a sample on order.
   - DON't Open the Safair and search vendor site, then add to shopping cart. This is a task, not a todo item.
   - Give each todo item a short snake_case `id` (e.g. "order_sample"), unique across the list.
   - Order todo items the way this person would naturally tackle them, matching the scenario's own timeline.
   - Be specific and grounded — avoid generic phrasing like "a user wanted information".
6. PREFER a chain over a pile of errands. A todo item that consumes what an earlier item produced — the sample ordered earlier arrives and gets bench-tested, the quote collected earlier gets paid, the shortlist built earlier gets booked — is worth far more than another independent errand.
   - Order the items so each one builds on artifacts an earlier item produced: the artifact must exist before the item that consumes it, matching the scenario's own timeline.
   - An item that genuinely stands on its own comes before the items that build on it.
{scope_guideline}

# Output Schema
You may reason first, but your final output must include these XML tags:
<scenario>
A flowing narrative that describe the persona, the current situation and how the plans unfold over timeline and horizon.
</scenario>

<start_time>
The ISO 8601 timestamp the scenario opens at, e.g. 2026-08-04T09:00:00.
</start_time>

<todo_list>
{todo_schema}
</todo_list>
"""

PLAN_SCOPE_GUIDELINE_OPEN = """7. Bind every todo item to the tool environments that serve it.
   - When one or more existing environments can serve the item, list their names in its `envs` key, spelled exactly as given.
   - When NO existing environment can serve it, write a `gap` key instead: a direction describing what new environment must be built to support it (one will be). Never name an existing environment in a gap.
   - Every todo item carries exactly one of `envs` or `gap`."""

PLAN_SCOPE_GUIDELINE_SCOPED = """7. Plan STRICTLY within the existing environments given in the user message.
   - Every todo item must be served by one or more existing environments; record their names in its `envs` key, spelled exactly as given.
   - A goal no existing environment supports must NOT become a todo item — bend the story toward what the environments can serve instead."""

PLAN_TODO_SCHEMA_OPEN = """[{"id": "order_sample", "goal": "...", "envs": ["EnvName"]},
 {"id": "bench_test_sample", "goal": "...", "gap": "Build an environment that ..."}, ...]"""

PLAN_TODO_SCHEMA_SCOPED = """[{"id": "order_sample", "goal": "...", "envs": ["EnvName"]},
 {"id": "bench_test_sample", "goal": "...", "envs": ["EnvName", "AnotherEnv"]}, ...]"""

PLAN_AGENT_USER_PROMPT = """# Persona
{persona}

# Existing Environments
The following environments already exist and can serve todo items directly.
When a natural goal for this persona can be served by one of them, bind the todo to it via `envs` and prefer phrasing the goal so it fits.
Try not to explicitly mention which environment to use in the narrative, unless the persona would naturally do so.
The persona and their story come first: a genuinely novel need is welcome — declare it as a `gap` and a new environment will be built for it.

{sketches}
"""

PLAN_AGENT_SCOPED_USER_PROMPT = """# Persona
{persona}

# Existing Environments (your full scope)
Environment generation is disabled for this run: the environments below are the ONLY ones available.
Build the scenario entirely from goals these environments can serve, and bind every todo item to the environment(s) that serve it via its `envs` key.
Try not to explicitly mention which environment to use in the narrative, unless the persona would naturally do so.

{sketches}
"""

# =============================================================================
# Continue Agent
# =============================================================================

CONTINUE_AGENT_PROMPT = """# Role
You are the world simulator AND the scenario planner for a lived-in, long-horizon scenario.
A phase of the story just finished: the person's latest requests were fully handled. Your job has two duties, in this order:
1. Act as the WORLD: decide how much time passes off-screen and which consequences land in the environment state.
2. Continue the STORY: pick up the person's life at the new time and plan the next phase as new todo items.

Note that the assistant who solves the next task starts FRESH and ONLY knows the available tools, conversation history, and the next query. The scenario is INVISIBLE to it. So every consequence you introduce must be observable in the environment state you return — a status flipped, a record added, a timestamp advanced — never only in the narrative.

# World Guidelines
1. Advance the clock by an amount the scenario's own timeline justifies — minutes for a busy morning, a day or two for a shipment. Never move time backwards. A quiet interval that changes nothing is a perfectly good answer.
2. Every event must be a plausible CONSEQUENCE of the phase that just finished and of the story so far. Never contradict it, never pre-complete a todo item (pending or newly planned), and never do the person's remaining work for them — a vendor may dispatch the sample that was ordered, but may not bench-test it or pay its invoice.
3. Be modest: touch at most one or two environments and a few records. Do not pile up dramatic coincidences.
4. Stay schema-valid: for each environment you change, return its COMPLETE updated config (the whole object, not a patch), keeping every unchanged field, the environment's id/timestamp formats, and derived values (counts, totals, statuses) consistent. Only environments present in the given state may change.

# Story Guidelines
5. Write <scenario> as the CONTINUATION only — a few paragraphs picking up from the new time; the earlier narrative is preserved and prepended for you, so do not restate it. Do NOT open an unrelated day or restart the person's life.
6. Ground the next phase in what you just made happen and what the person actually accomplished: the sample that arrived gets bench-tested, the reply that landed gets answered, the booking that changed needs handling.
7. Write <todo_list> as ONLY the NEW todo items for this next phase; they are appended after the existing ones.
   - Keep todo items coarse: actions and goals, not step-by-step tasks.
   - Give each a fresh snake_case `id` not used earlier in the story.
   - Order them so each builds on an artifact an earlier item (old or new) produced.
   - Do not re-open a todo item that is already done, and do not re-attempt one that was skipped.
   - New environments are NOT built when continuing a story: every new todo item must carry an `envs` key naming the existing environment(s) that serve it, spelled exactly as given — no `gap`.

# Output Schema
You may reason first, but your final output must include these XML tags:
<new_time>
The ISO 8601 timestamp the world reads when the next phase opens, e.g. 2026-08-05T09:30:00.
</new_time>

<events>
{"EnvName": { ...complete updated config... }} for each environment the world changed; {} when the interval was quiet.
</events>

<scenario>
The continuation narrative for the next phase, picking up from the new time.
</scenario>

<todo_list>
[{"id": "bench_test_sample", "goal": "...", "envs": ["EnvName"]}, ...]
</todo_list>
"""

CONTINUE_AGENT_USER_PROMPT = """# Persona
{persona}

# Scenario So Far
{scenario}

# Todo List So Far
{todo_list}

# Current Time
{clock}

# Progress
{progress}

# The Phase That Just Finished
- Request: {query}
- Outcome: {outcome}
- State changes:
{state_diff}

# Current World State (Final State of the Last Phase)
{final_state}

# All Environments
{sketches}

First decide how much time passes and what consequences land in the environment state (<new_time>, <events> — `{{}}` when the interval was quiet), then continue the scenario into its next phase (<scenario>, <todo_list>).
"""

# =============================================================================
# Merge Agent
# =============================================================================

MERGE_AGENT_PROMPT = """# Role
You are given a batch of gap directions, each for a missing tool environment some persona's todo item needs.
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

