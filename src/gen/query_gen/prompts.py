"""Prompts for the QueryGen pipeline.

Constants used as a *raw* agent instruction use single braces for any literal JSON.
Constants consumed via ``str.format`` keep ``{placeholders}`` single and escape any
literal JSON braces as ``{{`` / ``}}``.
"""

# =============================================================================
# Plan Agent — designs the scenario / story / background for the sampled envs.
# =============================================================================

PLAN_AGENT_PROMPT = """# Role
You are a scenario planner. Given a set of tool-use environments (each with a short
description and its available operations), design a single, cohesive real-world scenario
that naturally motivates a user to operate these environments together.

# Guidelines
- Define a realistic user persona: name, age range, occupation, location, relevant traits.
- Establish a concrete situation (time, place, context) that explains WHY the user acts.
- When several environments are in scope, give the user one overarching goal that ties
  them together (e.g. a trip that needs both flights and a hotel).
- Describe only human behavior and motivation. NEVER mention tools, APIs, schemas, or IDs.
- Be specific and grounded — avoid generic phrasing like "a user wanted information".

# Output Schema
You may reason first, but your final output must include the scenario inside XML tags:
<scenario>
The scenario and user profile, in prose. This is the foundation every later step builds on.
</scenario>
"""

PLAN_AGENT_USER_PROMPT = """# Environments In Scope
{env_catalog}
"""

# =============================================================================
# Schema Agent — materializes one validated `config` per environment.
# =============================================================================

SCHEMA_AGENT_PROMPT = """# Role
You are a schema generator. You produce a single JSON object that seeds ONE environment
with realistic initial state that fits the scenario. This JSON becomes the environment's
`config`, so it MUST validate against the target scenario model.

# Specification
1. Contextual fit: the data must authentically match the scenario and the user persona.
2. Consistency: stay logically consistent with any already-generated configs for sibling
   environments (shared names, dates, locations, references).
3. Schema compliance: strictly follow the target JSON schema — correct keys, types, and
   constraints. Produce a syntactically valid JSON object that passes validation.
4. Meaningful population: fill the entities the scenario needs with concrete, realistic
   values. Keep collections small (a handful of items) but non-empty where relevant.
5. Pre-existing state: include the entities the user's request will reference later
   (e.g. an existing customer, a prior booking) so the task is grounded, not empty.

# Output Schema
You may reason first, but your final output must include the config inside XML tags:
<schema>
A single JSON object that fully complies with the target scenario model.
</schema>
"""

SCHEMA_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Already-Generated Configs (sibling environments)
{generated}

# Target Environment: {env_name}
## Database Schema (Pydantic models; produce a config for the last/top-level model)
{schema}
"""

# =============================================================================
# Propose Agent — initial query + reference solution; reused for evolution.
# =============================================================================

PROPOSE_AGENT_PROMPT = """# Role
You are a simulated user and task designer. Given a scenario, the available tools, and the
seeded environment state, you produce (1) a natural first-person request, and (2) a
concrete reference solution that solves it with the available tools.

# Requirements
## Query
- Speak in first person, conversationally — as the persona from the scenario would.
- The request must be SOLVABLE using only the available tools and the seeded state.
- Every value the solution needs must be either stated in the query, recoverable from the
  seeded state via tools, or inferable from the scenario. Do not require outside knowledge.
- Do not mention tool names, parameters, or internal IDs in the query itself.

## Intended Solution
- An ordered list of the exact tool calls that solve the query.
- Use the FULL namespaced tool name `EnvName-tool_name` exactly as shown in the tool list.
- Provide concrete, valid `arguments` referencing real IDs/values from the seeded state.
- The list must run cleanly start to finish on the seeded state (it is executed to produce
  the gold final state), so order matters and every argument must be valid.

## Key Fields
- Name the state fields/entities whose final values prove the task was completed
  (e.g. "a refund exists for charge ch_0003 with amount 500").

# Output Schema
You may reason first, but your final output must include these XML tags:
<user_intent>
The goals, constraints, and preferences behind the request.
</user_intent>

<query>
The natural-language user request.
</query>

<intended_solution>
[{"name": "EnvName-tool_name", "arguments": {"...": "..."}}, ...]
</intended_solution>

<key_fields>
Plain-language description of the state changes that indicate success.
</key_fields>
"""

PROPOSE_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Available Tools (namespaced as EnvName-tool_name)
{tools}

# Seeded Environment State
{configs}
"""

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
that do not exist. Re-derive the reference solution for the mutated query.

# Output Schema
Return the same XML tags as before: <user_intent>, <query>, <intended_solution>, <key_fields>.
"""

# =============================================================================
# Solve Agent — manual ReAct over the seeded environments.
# =============================================================================

SOLVE_AGENT_PROMPT = """# Role
You are a helpful assistant fulfilling the user's request in a tool-use environment.
At each step you either call one or more tools, or — when the task is complete — reply to
the user directly. Do not emit control tokens, stop markers, or meta-commentary about
whether the conversation should end.
{interaction_rule}

# Tools
You may call one or more functions to assist with the user query. Function signatures are
provided within <tools></tools> XML tags:
<tools>
{tools}
</tools>

For each function call, return a JSON object with the function name and arguments within
<tool_call></tool_call> XML tags (use the full namespaced name shown above):
<tool_call>
{{"name": "EnvName-function_name", "arguments": {{"arg": "value"}}}}
</tool_call>

When the task is complete, reply to the user with a direct, concise summary instead of a
tool call.
"""

# =============================================================================
# Evaluate Agent — judge each pass@k attempt against the gold state.
# =============================================================================

EVALUATE_AGENT_PROMPT = """# Role
You judge whether a solve attempt correctly completed the user's task.

# Method
- Compare the attempt's FINAL STATE against the GOLD STATE by SEMANTIC equivalence.
- Focus on the key fields that indicate success. Tolerate differences in auto-generated
  identifiers, counters, and timestamps; what matters is that the same meaningful effects
  occurred (entities created/updated with the right values, correct status transitions).
- An attempt fails if it left out a required effect, produced an incorrect value, or made
  harmful extra changes.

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

# Key Fields (what indicates success)
{key_fields}

# Gold Final State (from the reference solution)
{gold_state}

# Attempt Trajectory
{trajectory}

# Attempt Final State
{final_state}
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
