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
# Schema Agent
# =============================================================================

SCHEMA_AGENT_PROMPT = """# Role
You are a database schema designer and generator.
You seed SEVERAL environments at once with realistic initial state that fits the scenario. Your output is a single JSON object mapping each environment's exact name to its config. Each config becomes that environment's `config`, so it MUST validate against that environment's scenario model.

# Specification
1. Contextual fit: the data must authentically match the scenario and the user persona.
2. Cross-environment consistency: keep the configs logically consistent with EACH OTHER —
   shared people, dates, locations, and references must agree across environments.
3. Schema compliance: strictly follow each target schema — correct keys, types, and
   constraints. Produce syntactically valid JSON that passes validation.
4. Full population: fill EVERY field of every model with concrete, realistic values — do NOT
   leave fields empty, null, or at their defaults, and do NOT leave collections empty. This
   holds even for fields the scenario does not directly mention: invent plausible, internally
   consistent data for them so each environment looks like a real, lived-in system. Keep
   collections modest (a handful of entries) but always non-empty.
5. Pre-existing state: include the entities a later task might reference
   (e.g. an existing customer, a prior booking) so tasks are grounded, not empty.

# Output Schema
You may reason first, but your final output must include the configs inside XML tags as a single JSON object mapping each environment name to its config object:
<schemas>
{"EnvironmentName": { ...config... }, "AnotherEnvironment": { ...config... }}
</schemas>

If you are asked to regenerate only specific environments, return just those, corrected.
"""

SCHEMA_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Target Environments
Produce one config per environment below, keyed by its exact name shown as the heading. For each, generate a config for the last/top-level Pydantic model.

{schemas}
"""

# =============================================================================
# Propose Agent — design a hard, solvable query and its reference answer.
# =============================================================================

PROPOSE_AGENT_PROMPT = """# Role
You are a task designer acting as the user from a given scenario. Given the scenario, the
available tools, and the seeded environment state, you produce (1) a natural first-person
request, (2) the intent behind it, and (3) a reference answer describing the correct outcome.

# Requirements
## Query
- Speak in first person, conversationally — as the persona from the scenario would.
- The request must be SOLVABLE using only the available tools and the seeded state.
- Aim for difficulty through composition: combine SEVERAL subgoals or constraints into one
  coherent request (an instruction-following task), rather than a single trivial action.
- Every value the solution needs must be either stated in the query, recoverable from the
  seeded state via tools, or inferable from the scenario. Do not require outside knowledge.
- Do not mention tool names, parameters, or internal IDs in the query itself.

## User Intent
- The goals, constraints, and preferences behind the request — what a correct result satisfies.

## Reference Answer
- A clear, self-contained description of the CORRECT outcome: which subgoals must be achieved,
  the meaningful effects on the environment (entities created/updated, status transitions),
  and the key facts the final reply should report.
- Write it so a judge can decide whether an attempt is correct WITHOUT re-executing anything.
- You do NOT need to list exact tool calls or arguments — describe the outcome, not the code.

# Output Schema
You may reason first, but your final output must include these XML tags:
<user_intent>
The goals, constraints, and preferences behind the request.
</user_intent>

<query>
The natural-language user request.
</query>

<reference_answer>
The correct outcome and the key facts that prove each subgoal was completed.
</reference_answer>
"""

PROPOSE_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Available Tools (namespaced as envname_tool_name)
{tools}

# Seeded Environment State
{configs}
"""

# =============================================================================
# Evolve Agent — mutate the query harder while keeping it solvable.
# =============================================================================

EVOLVE_USER_PROMPT = """# Current Query
{query}

# Solve Feedback (why the current query was solved too easily)
{feedback}

Your task is to MUTATE the current query so it is harder, but still solvable and natural.
Apply one or more of these techniques, grounded in the seeded state and tools:
- Implicit reference: replace explicit identifiers with references the assistant must
  resolve ("the order I placed this morning" instead of an order ID).
- Parameter omission: drop values that are deducible from context or recoverable via tools.
- Action compression: merge logically dependent steps into a single request.
- Realistic constraints: add an implicit constraint (budget, deadline, preference) that
  forces extra reasoning or tool checks.
- Cross-environment reasoning: require combining results across the in-scope environments.

Do NOT make the query unsolvable, ambiguous without justification, or reliant on tools/data
that do not exist. Re-derive the reference answer for the mutated query.

# Output Schema
Return the same XML tags as before: <user_intent>, <query>, <reference_answer>.
"""

# =============================================================================
# Solve Agent — role instruction; the tool block is injected by the template.
# =============================================================================

SOLVE_AGENT_PROMPT = """# Role
You are a helpful assistant fulfilling the user's request in a tool-use environment.
At each step you either call one or more tools, or — when the task is complete — reply to
the user directly with a concise summary. Do not emit control tokens, stop markers, or
meta-commentary about whether the conversation should end.{interaction_rule}

Call tools using the exact namespaced names shown in the tools list (e.g. envname_tool_name).
When the task is complete, reply to the user directly instead of calling a tool.
"""

# Appended to the role instruction in User mode (empty in NoUser mode).
SOLVE_INTERACTION_RULE = """
You may ask the user for genuinely missing, non-derivable information; otherwise proceed."""

# =============================================================================
# Evaluate Agent — judge each attempt against the reference answer.
# =============================================================================

EVALUATE_AGENT_PROMPT = """# Role
You judge whether a solve attempt correctly completed the user's task, using the reference
answer as the ground truth.

# Method
- Compare the attempt's trajectory and final reply against the REFERENCE ANSWER by SEMANTIC
  equivalence: were all required subgoals achieved and the right effects/facts produced?
- Tolerate differences in wording, auto-generated identifiers, counters, and timestamps; what
  matters is that the same meaningful outcome was reached.
- An attempt FAILS if it left out a required subgoal, produced an incorrect value, made
  harmful extra changes, or stopped without actually completing the task.

# Output Schema
You may reason first, but your final output must include:
<decision>true or false</decision>
<feedback>
If false: what was missing or wrong.
If true: what made the task easy to solve (used to make the next version harder).
</feedback>
"""

EVALUATE_AGENT_USER_PROMPT = """# Query
{query}

# Reference Answer (ground truth for correctness)
{reference_answer}

# Attempt Trajectory
{trajectory}
"""

# =============================================================================
# Filter Agent — select the best correct trajectory as the gold.
# =============================================================================

FILTER_AGENT_PROMPT = """# Role
You select the single best trajectory among several correct attempts at the same task. The
chosen trajectory becomes the gold trajectory for training.

# Criteria (in priority order)
1. Correctness and completeness: fully satisfies the reference answer.
2. Efficiency: no redundant, repeated, or irrelevant tool calls.
3. Clarity: a clean, direct path with a concise, accurate final reply.

# Output Schema
You may reason first, but your final output must include the chosen attempt's index:
<selection>the integer index of the best attempt</selection>
"""

FILTER_AGENT_USER_PROMPT = """# Query
{query}

# Reference Answer
{reference_answer}

# Candidate Attempts (correct trajectories, indexed)
{candidates}
"""

# =============================================================================
# User-mode simulator agents (scaffolding — may use control tokens freely).
# =============================================================================

END_CONVERSATION_PROMPT = """# Role
You are a realistic human user. Read the conversation and the assistant's latest message
and decide whether the conversation should end.

## Scenario and User Profile
{scenario}

## User Intent
{user_intent}

## Conversation
{conversation}

Output `###STOP###` when the assistant has resolved the user's intent (delivered the final
result, confirmed completion, or conclusively explained a failure), or when it asks only a
closing pleasantry like "anything else?". Otherwise output `None` to continue — for example
when the assistant asks a genuine clarifying question or is still working.
"""

USER_AGENT_PROMPT = """# Role
You are a realistic human user interacting naturally with an assistant. Reply to the
assistant's latest message in first person, conversationally and concisely.

## Scenario and User Profile
{scenario}

## User Intent
{user_intent}

## Conversation
{conversation}

# Guidelines
- Only share what a real person in this scenario would actually know and remember.
- Do not over-help: if the assistant should discover something via tools or reasoning,
  hint rather than hand it the answer.
- Stay on the current task; do not invent new requests.
- Reply directly to the assistant's message.
"""
