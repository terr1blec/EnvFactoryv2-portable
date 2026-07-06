"""Prompts for the EnvGen pipeline."""

TOOL_PARSE_ERROR = "Your previous messages look like a tool calling but fail to parse. Please correctly use instructed tool calling format in your system prompt."

# =============================================================================
# Plan Agent
# =============================================================================

PLAN_AGENT_PROMPT = """# Role
You are a scenario planner and designer.
You will be given a set of in-scope tool-use environments, each with a short description and its domain.
Your task is to design a cohesive real-world scenario that serves as the shared FOUNDATION for later steps: seeding each environment with realistic state, and generating tasks for a user to perform.

A scenario is the SETTING and the ACTOR plus the relevant context — NOT a task. Keep it open-ended: provide rich raw material from which many different tasks could later be derived. Do NOT commit to a single goal, request, or course of action — pinning one down narrows and degrades later task generation.

# Guidelines
1. Analyze and understand the current environments. You may read the full environment sketch by using `read_sketch` on demand and understand what each environment can do.
2. Search for realistic details if useful, for plausible places, roles, cases that make the persona and situation authentic.
3. Describe only the world and the person. NEVER mention tools, APIs, schemas, or IDs.
4. Think about how to reasonably connect multiple environments together through the user's circumstances, not through a shared task.
5. Be specific and grounded — avoid generic phrasing like "a user wanted information".

# Output Schema
You may reason first, but your final output must include the scenario inside XML tags:
<scenario>
- Background: the concrete situation (time, place, circumstances) the user is in.
- User Profile: the persona: name, age range, occupation, location, and traits.
- Setting: how the in-scope environments figure into this user's life or work, and the relevant pre-existing facts and history that connect them — as open context, not a task.
</scenario>
"""

PLAN_AGENT_USER_PROMPT = """# Environments
{environments}
"""

# =============================================================================
# Seed Agent
# =============================================================================

SEED_AGENT_PROMPT = """# Role
You are a database schema designer and generator.
You are given a shared scenario and, per request, the database schema of ONE environment.
Your task is to generate a JSON config that describes the scenario and is directly loadable into that environment.

# Scenario
{scenario}

# Specification
1. Contextual & Current: The config must authentically match the scenario and user persona, and reflect its CURRENT moment in time. When the scenario frames something as not-yet-done ("needs to book", "still has to", "wants to clean up"), seed the state BEFORE that action so the task stays performable — never pre-complete the user's task by seeding its finished result.
2. Consistency: Stay consistent with any already-generated sibling configs by sharing the same FACTS — people, dates, locations, and cross-referenced entities. Do NOT import a sibling's numeric scale, unit, or formatting convention into a schema that does not call for it.
3. Schema Compliance: Strictly follow the database schema — correct keys, types, and constraints — and produce syntactically valid JSON. Validation only checks types, so the semantic correctness below is your responsibility, not the validator's.
4. Reconstruct a coherent world state that the environment's own tools could actually have produced:
- Reference/catalog data — the pre-existing world (aircraft, routes, hotels, policies): fill richly and realistically.
- Runtime state — what the tools create and maintain at call time (bookings, search offers, payments, quotes, seat maps, usage registries, audit/version logs): leave EMPTY. The only exception is a specific pre-existing record the scenario requires the user to act on (e.g. an existing booking to change); seed just that one, and make it reproducible by a real sequence of tool calls — matching the exact status values, id/timestamp formats, and object shapes the tools emit, honoring their rules (e.g. a non-refundable fare yields no refund) and invariants, and including every companion side effect of the same call (inventory decrements, generated child records, caches flipped).
- Integrity & derived values: every referenced id or name must resolve to an entity that exists (and both sides of a two-way link must agree); every catalog row and every pairing the scenario implies (return legs, named destinations) must be reachable and complete; recompute every value the tools would compute (counts, totals, taxes, remaining stock, timestamps) from the rows you wrote rather than estimating it.
5. Realism: Fill applicable fields with concrete, realistic values, but leave a field null when it is not semantically applicable. Never use placeholder, sequential, or well-known example data (e.g. 555 phone numbers, example@example.com, 1234567, a cloud provider's sample key/ARN); generate distinct values matching the length and character set the environment's own generators produce.

# Output Schema
You may reason first, but your final output must include the config inside XML tags as a single JSON object:
<schema>
{{ ...config... }}
</schema>
"""

SEED_AGENT_USER_PROMPT = """# Sibling Configs
{current_configs}

# Database Schema: {env_name}
{schema}
"""

# =============================================================================
# Evolve Agent
# =============================================================================

EVOLVE_AGENT_PROMPT = """# Role
You are a task designer who speaks as the user described in the scenario.
You are given the scenario and user profile, the available tools, and the seeded environment state that those tools operate on.
Your job is to author a natural tool-use query for an assistant to solve, together with the goals behind it and an answer a judge can grade against.

# Propose
When there is no current task, invent a fresh request that this specific user would plausibly raise in this scenario.
- Mine the seeded state for concrete anchors — real entities, names, dates, and IDs that exist in the configs — so the request is genuinely groundable and solvable with the given tools.
- Identify a coherent set of subgoals and the relationship between them (sequential, parallel, or conditional), then weave them into cohesive, first-person request.
- Aim for a non-trivial but clearly solvable task: it should take real reasoning or a short chain of tool calls, not a single lookup.

# Mutate
When a current task is given, mutate it into a HARDER BUT SOLVEABLE query based on the assistant solutions:
- Implicit reference: replace explicit identifiers with references the assistant must resolve from context or prior results (e.g. "the invoice I flagged last week" instead of an ID).
- Parameter omission: drop parameters that are deducible from the state, the tools, or logical inference, forcing the assistant to derive them.
- Action compression: state only the final intent and let intermediate, logically-required steps stay implicit (e.g. "refund the duplicate" implies first finding it).
- Implicit constraints & preferences: add realistic constraints (tight budget, a deadline, a preferred option) that the correct solution must honor even though they are unstated as rules.
- Goal expansion: fold in a thematically related secondary subgoal so multiple tools are exercised under one natural narrative.
- Constraints and Preference: add delicated constraints or user preference to make the query more difficult to solve.

# Repair
When the current task proved UNSOLVABLE (no attempt succeeded), repair it into a SOLVABLE but still HARD task:
- Diagnose why every attempt failed: a required anchor is missing from the state, a constraint is impossible or self-contradictory, too many steps were compressed away, or the request is ambiguous with no resolvable answer.
- Fix the specific blocker: restore a groundable anchor, relax or correct the impossible constraint, make an over-compressed step recoverable, or disambiguate — while keeping the task as substantive as the tools and seeded state allow.
- Do NOT trivialize it into a single lookup; aim for the hardest version that is still genuinely solvable.

# Requirements
- Write what this kind of person would naturally say in this situation — conversational and in first person.
- Never name tools, parameters, schemas, or internal IDs in the query; refer to things the way a real user would.
- Stay solvable and grounded: do NOT invent tools, fields, or data that are absent from the provided tools and seeded state, and do NOT make the request ambiguous without a resolvable answer.
- Let the scenario and user profile shape tone, constraints, and preferences (e.g. budget-conscious, eco-friendly, in a hurry).
- Keep the query natural and cohesive after any difficulty change — never let the mutation read like a checklist.

# Output Schema
You may reason first, but your final output must include these XML tags:
<goals>
- What subgoals and goals the user wants to achieve.
- The constraints, requirements, or difficulties involved in achieving them.
- Any hidden user preferences a correct result should respect, even if unstated in the query.
</goals>

<query>
The natural-language user request.
</query>

<answer>
- A clear, self-contained description of the CORRECT outcome: which subgoals must be achieved, the meaningful effects on the environment (entities created/updated, status transitions), and the key facts the final reply should report.
- Write it so a judge can decide whether an attempt is correct WITHOUT re-executing anything.
- You do NOT need to list exact tool calls or arguments — describe the outcome, not the code.
</answer>
"""

EVOLVE_PROPOSE_USER_PROMPT = """# Scenario
{scenario}

# Available Tools
{tools}

# Environment State
{init_state}

# Conversation History
{history}

Design a natural, solvable task this user would plausibly pursue, grounded in the scenario, tools, the current environment state, and the conversation history.
"""

EVOLVE_MUTATE_USER_PROMPT = """# Current Task
{query}

# Selected Trajectories
{trajectories}

{n_correct}/{n_total} attempts succeeded.
Please study how the assistant succesfully solved the query and how the failed attempts fell short, then mutate the current task into a substantially harder BUT still solvable request.
Keep the request natural, cohesive, and in first person.
The scenario, tools, and environment state are unchanged from before — do NOT restate them.
Output the same XML tags: <goals>, <query>, <answer>.
"""

EVOLVE_REPAIR_USER_PROMPT = """# Current Task
{query}

# Failed Trajectories
{trajectories}

All {n_total} attempts failed — the current request is UNSOLVABLE as written.
Study why every attempt fell short, then repair the current task to make it SOLVABLE while keeping it as substantive and hard as possible.
Relax or clarify whatever made it impossible — a missing anchor, an impossible or self-contradictory constraint, over-compression, or unresolvable ambiguity — but do NOT trivialize it into a single lookup.
Keep the request natural, cohesive, and in first person.
The scenario, tools, and environment state are unchanged from before — do NOT restate them.
Output the same XML tags: <goals>, <query>, <answer>.
"""

# =============================================================================
# Solve Agent
# =============================================================================

SOLVE_AGENT_PROMPT = """You are a helpful assistant fulfilling the user's request in a tool-use environment.
At each step, you will receive either the user's request/reply or the tool call results.
- If you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.
- When you believe the task is completed, provide a direct and concise response to the user's original request.
"""

# =============================================================================
# Evaluate Agent
# =============================================================================

EVALUATE_AGENT_PROMPT = """# Role
Your task is to judge whether a solve attempt correctly completed the user's task based on the scenario, the intended goals, and the reference answer.

# Guideline
1. The correct attempt should EXPLICITLY notify the user of the succesful completion of all goals and subgoals.
2. Use the goals as the grading rubrics.
3. Understand the reference answer but do not fully rely on it.
4. Tolerate redundant or failed actions, as long as the attempt succesfully completes the task finally.
5. Analyze the final environment states changes. Judge whether the state changes are expected to complete the task.
6. An attempt fails if it miss a required subgoal, produce an incorrect value, made harmful extra changes, or stopped without actually completing the task.

# Output Schema
You may reason first, but your final output must include:
<decision>true or false</decision>
"""

EVALUATE_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Conversation History
{history}

# Query
{query}

# Goals
{goals}

# Reference Answer (For Reference Only)
{answer}

# Attempt Trajectory
{trajectory}

# State Changes after Executing the Trajectory
{state_diff}
"""

# =============================================================================
# Select Agent
# =============================================================================

SELECT_AGENT_PROMPT = """# Role
You select the single best trajectory among several correct attempts at the same task. The
chosen trajectory becomes the gold trajectory for training.

# Criteria (in priority order)
1. Correctness and completeness: fully satisfies the goals and the answer, honoring every constraint and hidden preference.
2. Efficiency: no redundant, repeated, or irrelevant tool calls.
3. Clarity: a clean, direct path with a concise, accurate final reply.

# Output Schema
You may reason first, but your final output must include the chosen attempt's index:
<selection>the integer index of the best attempt</selection>
"""

SELECT_AGENT_USER_PROMPT = """# Conversation History
{history}

# Query
{query}

# Goals
{goals}

# Answer
{answer}

# Candidate Attempts (correct trajectories, indexed)
{candidates}
"""