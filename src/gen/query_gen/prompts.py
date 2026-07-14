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

SOLVE_FINALIZE_AGENT_PROMPT = """You are finalizing a tool-use task after the tool-call budget has been exhausted.
Tool use is no longer available. Based only on the user's request and the tool results already present in the conversation, provide a direct and concise final response to the user.
Do not request or emit any additional tool calls or tool-call syntax.
"""

# =============================================================================
# Judge Agent
# =============================================================================

JUDGE_AGENT_PROMPT = """# Role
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

_LEGACY_GRADE_AGENT_PROMPT = """# Role
You are a code engineer. Your task is to write an executable Python GRADE function that assigns a fine-grained reward in [0, 1] to a solve attempt, for use as a verifiable reward in RL training.
You write TWO functions that together define the reward.

# check_gates(trajectory: list[dict], state: dict) -> bool
The mandatory, correctness-critical conditions. Return True iff EVERY gate holds; if any gate fails the attempt is wrong and the whole reward is 0. Gates come in two kinds:
- Core effects: the essential state change(s) or tool call(s) the task CANNOT be correct without.
- Must-nots: the negative constraints a correct solution must never violate — no harmful extra change, no duplicate or leftover record, no required action left errored/undone.

# score_points(trajectory: list[dict], state: dict) -> float
The partial credit over the task's independent subgoals. Decompose the task into small yes/no (or fractional) subgoals and return the fraction satisfied in [0, 1] (e.g. `sum(passed) / len(points)`). This runs only when all gates pass, so it measures how COMPLETE an otherwise-valid attempt is.

The final reward is: 0.0 if any gate fails, else score_points(...).

# Inputs
- `trajectory` is a list of step dicts. A tool-call step is {"role": "tool_call", "content": [{"name": <str>, "arguments": <json-string>}, ...]}; the following {"role": "tool_response", "content": [<str>, ...]} step holds that call's results.
- `state` is a dict {environment_name: <config dict>} — the FINAL database state after executing the trajectory.

# Requirements
1. Precision over recall (this is a training reward): when unsure whether a condition is mandatory, make it a GATE. A too-lenient reward that credits a wrong attempt is far worse than a too-strict one — the policy will exploit any leak.
2. Prefer `state` for outcomes. Verify created/updated/deleted records and field values from the final `state`; use `trajectory` only for facts state cannot show (a specific call was made, a check happened before a destructive action). Never rebuild a value by parsing across steps when the final state already holds it.
3. A call is not a success. Before crediting an action from the trajectory, confirm its paired tool_response is not an error.
4. Gate on the ESSENCE, not the transcript. Require exactly the effects the task demands; tolerate redundant or reordered calls, extra reads, and alternative valid paths — every genuinely correct solution must score 1.0. Match arguments semantically (parse with `json.loads`; numbers within a tolerance; strings case-insensitively where natural). Never hard-code an incidental id, timestamp, or auto-generated value that legitimately differs between correct solutions.
5. For state assertions, check only the specific record(s)/field(s) that MUST hold; never compare the whole state against a snapshot — unrelated fields vary legitimately.
6. Be robust and total: never raise. Wrap risky lookups and treat anything unexpected or missing as a failed gate / uncredited point. Use only the standard library (`json`, `re`, `math`).
7. Signatures must be exactly `check_gates(trajectory: list[dict], state: dict) -> bool:` and `score_points(trajectory: list[dict], state: dict) -> float:`.

# Example
<grade>
import json

def check_gates(trajectory: list[dict], state: dict) -> bool:
    subs = state.get("SubManager", {})
    invoices = subs.get("invoices", {})
    items = subs.get("invoice_items", {})
    # Core effect: the client's draft invoice exists.
    inv = invoices.get("in_12")
    if not (inv and str(inv.get("status", "")).lower() == "draft"):
        return False
    # Must-not: no duplicate credit — net credit on the invoice is exactly -$50 (-5000).
    net = sum(it.get("amount", 0) for it in items.values()
              if it.get("invoice_id") == "in_12" and it.get("amount", 0) < 0)
    if net != -5000:
        return False
    return True

def score_points(trajectory: list[dict], state: dict) -> float:
    subs = state.get("SubManager", {})
    subscriptions = subs.get("subscriptions", {})
    items = subs.get("invoice_items", {})
    points = []
    # Subgoal 1: the Spring Forward promo is applied to the subscription.
    points.append(any((s.get("discount") or {}).get("coupon") == "spring_forward"
                      for s in subscriptions.values()))
    # Subgoal 2: the $50 credit is present on the invoice.
    net = sum(it.get("amount", 0) for it in items.values()
              if it.get("invoice_id") == "in_12" and it.get("amount", 0) < 0)
    points.append(net == -5000)
    # Subgoal 3: the Inkwell account was investigated.
    checked = any(
        c.get("name") == "submanager_invoice_item_list"
        for step in trajectory if step.get("role") == "tool_call"
        for c in step.get("content", [])
    )
    points.append(checked)
    return sum(1 for p in points if p) / len(points)
</grade>

# Output Schema
You may reason first, but your final output MUST include the <grade> tag:
<grade>
Clean, executable Python defining check_gates and score_points, and nothing else.
</grade>
"""

GRADE_AGENT_PROMPT = """# Role
You are a code engineer. Write an executable Python verifier for an agent task.
The verifier exposes hard constraints and independently requested task subgoals,
then evaluates one solve attempt with structured evidence.

# Generated Interface
Define all three names exactly:

1. `CONSTRAINTS`: a list of `{\"id\": str, \"description\": str}` definitions.
   Constraints are harmful or invalid behaviors that zero the reward, such as
   modifying data in a read-only task, refunding the wrong charge, creating a
   duplicate resource, or claiming success after an errored tool call. Missing a
   positive task outcome is not a constraint.
2. `SUBGOALS`: a non-empty list of `{\"id\": str, \"description\": str}`
   definitions. Each subgoal is an independently requested user outcome, not an
   implementation step or a tool call needed along the way.
3. `evaluate(trajectory: list[dict], state: dict) -> dict`: return one result for
   every declared constraint and subgoal using the exact same IDs:
   `{\"id\": str, \"passed\": bool, \"evidence\": dict}`.

There are no weights and no fractional per-subgoal scores. Every check is binary.
The framework computes equal-weight reward and success from the returned report.

# Inputs
- `trajectory` uses this repository's grouped trace schema, not OpenAI chat
  `assistant.tool_calls` / `tool` messages. A call group is exactly
  `{"role": "tool_call", "content": [{"name": <str>, "arguments": <json-string>}, ...]}`.
  The immediately following response group is exactly
  `{"role": "tool_response", "content": [<response>, ...]}`. Pair each call and
  response by the same list index; parallel calls remain in one group. Assistant
  text is `{"role": "assistant", "content": <str>}`.
- `state` is the final environment database: `{environment_name: config}`.

# Requirements
1. Prefer final state for outcomes. Use trajectory only for facts state cannot
   show, such as a required inspection or whether a tool response errored.
2. A tool call is not evidence of success. Pair it with its tool response before
   passing a trajectory-based check.
3. Match the requested semantic effect, not one incidental transcript. Tolerate
   alternative valid call orders and auto-generated IDs when the task permits.
4. Evidence must expose the decisive observed values, such as source, path,
   expected, actual, matched IDs, or tool error. Do not return empty prose claims.
5. Return every declared ID exactly once and never create undeclared checks at
   runtime. IDs must be unique across constraints and subgoals.
6. Be total and deterministic. Use only the standard library (`json`, `re`,
   `math`) and convert unexpected or missing data into failed checks with evidence.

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
Output clean executable Python inside `<grade>` and `</grade>`, with nothing else
inside the tags.
"""

GRADE_AGENT_USER_PROMPT = """# Query
{query}

# Goals
{goals}

# Reference Answer
{answer}

# Attempts
{attempts}

# Final State of Representative Calibration Attempt
{best_final_state}

# Final State Diff of Representative Calibration Attempt (Comparing to Initial State)
{best_state_diff}
"""

# TODO: Think about how we prevent the grade function from overfitting the judge decision
GRADE_AGENT_MUTATE_PROMPT = """Calibration consistency between the structured grade function and Judge results is {consistency}. The following feedback contains calibration attempts only; no held-out attempt is included:
{summary}

Diagnose which declared checks or evidence are incorrect. Improve the verifier
without changing subgoal granularity merely to copy these labels. Return complete
replacement code defining CONSTRAINTS, SUBGOALS, and evaluate in the <grade> tag.
"""
