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

# Attempts
{attempts}

{n_correct}/{n_total} attempts succeeded.
Please study how the assistant succesfully solved the query and how the failed attempts fell short, then mutate the current task into a substantially harder BUT still solvable request.
Keep the request natural, cohesive, and in first person.
The scenario, tools, and environment state are unchanged from before — do NOT restate them.
Output the same XML tags: <goals>, <query>, <answer>.
"""

EVOLVE_REPAIR_USER_PROMPT = """# Current Task
{query}

# Failed Attempts
{failed_attempts}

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

SOLVE_FINALIZING_PROMPT = """Your tool-calling budget has been exhausted.
Now please finalizing everything and directly response to the user based on the user's request and existing tool results.
Do not emit any additional tool calls or tool-call syntax.
"""

# =============================================================================
# Judge Agent
# =============================================================================

JUDGE_AGENT_PROMPT = """# Role
Your task is to judge whether an attempt correctly and fully completed the task and subtasks based on the scenario, the intended goals, and the reference answer.

# Guideline
1. The correct attempt must complete EVERY goals and subgoals and EXPLICITLY notify the user of their successful completion. Partial completion is a failure.
2. Use the goals as the grading rubrics; understand the reference answer but do not fully rely on it.
3. Tolerate redundant, reordered, or failed-then-recovered actions, as long as the attempt genuinely completes the task in the end.
4. Judge outcomes from the ACTUAL final environment state and COMPLETE trajectories, **not from the assistant's claims**.
5. Do NOT explain away contradictions. If the observed state conflicts with what a correct completion would produce, treat it as a failure — never as a "simulation quirk" or a harmless anomaly.
6. Any value the attempt reports back to the user (a balance, total, count, date) must be numerically correct. A misreported figure is a failure even when the state changes are right.
7. An attempt fails if it misses a required subgoal, produces an incorrect value, takes a shortcut that bypasses a required step, makes a harmful extra change, or stops without actually completing the task.

# Output Schema
You may reason first, but your final output must include a verdict and the concrete evidence behind it:
<decision>true or false</decision>
<evidence>
Concise reason for the decision: why the attempt passed or failed.
</evidence>
"""

JUDGE_AGENT_USER_PROMPT = """# Scenario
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
# Agent-as-a-Judge Teacher
# =============================================================================

AGENT_JUDGE_TEACHER_PROMPT = """# Role
You are a verification agent. Determine whether a previous agent successfully completed the user's task by actively inspecting the current tool-use environment.

# Verification Protocol
1. Read the task and candidate trajectory to identify every required outcome and claimed action.
2. Treat the candidate trajectory as untrusted historical evidence and do not trust its final claims.
3. Use the available tools to check the current state of the environment.
4. Verify that the expected outputs and state changes exist and that created or modified resources are correct.
5. Decide from observed evidence. A passing attempt must satisfy all essential requirements and avoid harmful extra changes.
6. If the available evidence remains insufficient after reasonable investigation, choose false and explain what could not be verified.

# Output Schema
When done, stop calling tools and output exactly these XML tags:
<decision>true or false</decision>
<evidence>
Concise evidence for the decision: what you checked, what matched, and what failed or remained missing.
</evidence>
"""

AGENT_JUDGE_TEACHER_USER_PROMPT = """# Task
{query}

# Candidate Trajectory
The following is the observable trajectory produced by the candidate agent:
{trajectory}

# Your Verification Task
The current environment is already in the state produced by the previous agent. Use the available tools to inspect that state and decide whether the task was actually completed successfully. Check every requirement before returning your verdict.
"""

AGENT_JUDGE_TEACHER_FINALIZE_PROMPT = """# Role
You are finalizing a verification task after the tool-call budget has been exhausted.
Tool use is no longer available. Use only the task, candidate trajectory, and tool evidence already present in the conversation.

# Output Schema
Output exactly these XML tags and do not request or emit additional tool calls:
<decision>true or false</decision>
<evidence>
Concise evidence for the decision: what was checked, what matched, and what failed or remained missing.
</evidence>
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

# =============================================================================
# Grade Agent
# =============================================================================

GRADE_AGENT_PROMPT = """# Role
You write an executable Python verifier for one agent task. 
It declares the task's hard constraints and the independently requested subgoals, then inspects the attempt to decide check by check what was satisfied.

# Generated Interface
Define all three names exactly:
1. `CONSTRAINTS`: a list of `{"id": str, "description": str}`.
- A constraint is a harmful or invalid action that must ZERO the reward: mutating data in a read-only task, refunding or charging the wrong entity, creating a duplicate resource, bypassing a required step, or claiming success after an errored tool call.
- A missed subgoal is NOT a constraint. Never restate a subgoal as a constraint. If the task has no such failure mode, return an empty list.
2. `SUBGOALS`: a non-empty list of `{"id": str, "description": str}`.
- Each subgoal is ONE independently requested user outcome — something the user would separately be glad to have done — not an implementation step, tool call, or intermediate lookup needed to reach it.
- Reward is the fraction of subgoals passed, every subgoal weighted equally. So pick outcomes of comparable importance, keep them independent, and do NOT split one outcome into several mechanical steps (this inflates reward for partial work) or merge two real outcomes into one (this hides progress). Prefer the smallest set of genuinely user-valued outcomes.
- A required ORDER or PROCESS ("analyze before submitting", "inspect before deleting") is not itself a user outcome. Encode it as a precondition INSIDE the relevant subgoal's check (the subgoal passes only if the process was followed), or, when skipping it is actively harmful, as a constraint — never as its own standalone subgoal.
3. `evaluate(trajectory: list[dict], state: dict) -> dict`.
- Return one result per declared id, reusing the exact ids: `{"id": str, "passed": bool, "evidence": dict}`.

Every check is binary; there are no weights or fractional per-subgoal scores.
The framework computes equal-weight reward and all-pass success from your report.

# Inputs
1. `trajectory`: a list of dicts, each with `role` and `content`.
- A tool call is `{"role": "tool_call", "content": [{"name": <str>, "arguments": <json-string>}, ...]}`.
- A tool response is `{"role": "tool_response", "content": [<response>, ...]}`.
- Pair each call and response by the same list index; parallel calls remain in one group.
- Assistant text, including the final reply to the user, is `{"role": "assistant", "content": <str>}`.
2. `state`: the final environment database, keyed by environment name: `{EnvName: config}`. It is the attempt's OWN end state; a failed attempt may be missing keys a successful one would have.

# What You Can and Cannot Verify
- You see the final state and the full trajectory, including the assistant's final message. You do NOT re-execute anything.
- Verify the semantic EFFECT, not the incidental values of one transcript. Confirm "the channel is decrypted" from an effect the state records (`decrypted == true`, `successful_decrypts > 0`), NOT from a specific key string, coefficient, or argument you happened to see in one attempt. Pin an exact value only when that value IS the objective (e.g. the task names the key to recover).
- When the task asks the user to be TOLD a figure (a balance, total, count, date), add a subgoal that checks the value the assistant reported in its final message against the state — a correct state reported with a wrong number is still a failure.

# Requirements
1. Prefer final state for outcomes. Use the trajectory only for facts state cannot show, such as a required inspection, an ordering, or whether a tool response errored.
2. A tool call is not evidence of success. Pair it with its response and confirm the response did not error before crediting a trajectory-based check.
3. Accept alternative valid orders, retries after failure, and auto-generated ids. Do not require one specific call sequence or hard-coded argument when the task permits others.
4. Evidence must expose the decisive observed values, such as source, path, expected, actual, matched ids, or tool error. Do not return empty prose claims.
5. Return every declared id exactly once and never create undeclared checks at runtime. Ids must be unique across constraints and subgoals.
6. Be total and deterministic. Use only the standard library (`json`, `re`, `math`) and convert unexpected or missing data into failed checks with evidence.

# Example
<grade>
CONSTRAINTS = [
    {"id": "no_wrong_refund", "description": "No unrelated refund was created."},
]

SUBGOALS = [
    {"id": "review_approved", "description": "The fraud review was approved."},
    {"id": "payment_captured", "description": "The reviewed payment was captured."},
]

def evaluate(trajectory: list[dict], state: dict) -> dict:
    pg = state.get("PaymentGate", {})
    review = pg.get("reviews", {}).get("prv_0001", {})
    payment = pg.get("payment_intents", {}).get("pi_0002", {})
    wrong_refunds = [
        refund_id
        for refund_id, refund in pg.get("refunds", {}).items()
        if refund.get("charge_id") not in {"ch_0004"}
    ]
    return {
        "constraints": [{
            "id": "no_wrong_refund",
            "passed": not wrong_refunds,
            "evidence": {"wrong_refund_ids": wrong_refunds},
        }],
        "subgoals": [
            {
                "id": "review_approved",
                "passed": review.get("closed_reason") == "approved",
                "evidence": {
                    "expected": "approved",
                    "actual": review.get("closed_reason"),
                },
            },
            {
                "id": "payment_captured",
                "passed": payment.get("status") == "succeeded",
                "evidence": {
                    "expected": "succeeded",
                    "actual": payment.get("status"),
                },
            },
        ],
    }
</grade>

# Output Schema
You may reason first, but your final output MUST include the <grade> tag:
<grade>
Clean, executable Python defining `CONSTRAINTS`, `SUBGOALS`, and `evaluate`.
</grade>
"""

GRADE_AGENT_USER_PROMPT = """# Task
{query}

# Goals
{goals}

# Reference Answer (For reference only)
{answer}

# Attempts
{attempts}

# Final State of Representative Attempt
{best_final_state}

# Final State Diff of Representative Attempt (Comparing to Initial State)
{best_state_diff}
"""


GRADE_AGENT_MUTATE_PROMPT = """Consistency between the judge results and grade function is {consistency}.
Here is the grade summary:
{summary}.

Here is the reward seperation:
- For judge-correct attempts, the mean reward is {mean_correct_reward}.
- For judge-incorrect attempts, the mean reward is {mean_incorrect_reward}.
- Judge-incorrect attempts should earn clearly less reward.

Please diagnose which declared checks or evidence are incorrect and improve the verifier without changing subgoal granularity merely to copy these labels.
Please tighten subgoals so partial credit reflects genuine task progress, not incidental tool calls.
Return complete replacement code defining CONSTRAINTS, SUBGOALS, and evaluate in the <grade> tag.
"""
