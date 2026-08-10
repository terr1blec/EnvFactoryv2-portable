"""Prompts for the QueryGen pipeline."""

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
You are a task designer who speaks as the person living the scenario below.
You are given that scenario, the available tools, and the seeded environment state that those tools operate on.
Your job is to author a natural tool-use query for an assistant to solve.

Note that the assistant who solves your task starts FRESH and ONLY knows the available tools, conversation history, and your query. The scenario is INVISIBLE to the assistant.
So everything your query refers to must be resolvable by the assistant in one of three ways: (a) stated outright in the query, (b) uniquely discoverable through a tool lookup over the seeded state by a stable, tool-visible property, or (c) carried over from a previous turn's result.

# Propose
When there is no current task, you'll be given the user's remaining todo items (their plan, broken into goals not yet acted on). Invent a fresh request that this specific user would plausibly raise next.
- Cover any of the remaining todo items — one, or several together — whichever makes the most natural single request; they need not be taken top-down. Bundle items only when they'd genuinely be raised together (e.g. two errands on the same trip); never force unrelated goals into one query just to cover more ground.
- Mine the seeded state for concrete anchors — entities, names, dates, and values that EXIST in the configs AND that the tools actually return — so the request is genuinely groundable and solvable.
- Anchor the request in the CURRENT moment: the world has already reacted to your earlier turns, and the given state reflects the time shown in your prompt. Refer to what the state actually shows as having happened (a delivery that landed, a reply that arrived), never to events that have not occurred yet.
- When the todo item depends on earlier goals, anchor the request on the artifacts those earlier turns actually created (the order that was placed, the booking that was made) rather than on fresh, unrelated entities — refer to them the way the user would, not by internal id.
- Confirm the outcome is REACHABLE: there must be a real sequence of the available tools that reaches it from the seeded state. Never assume a mechanism, reaction, formula, or state transition the tools do not actually implement.
- Describe WHAT the user wants, not HOW: do not prescribe a specific method, order, recipe, or parameter unless the tools guarantee it — a baked-in wrong procedure dooms every attempt.
- Keep the task bounded: prefer one coherent goal (or a few tightly-related steps) over compounding several heavy, independent tasks the assistant cannot finish. Never require unbounded iteration or an open-ended sweep ("keep going until none are left") — the correct solution must complete in a bounded, foreseeable number of tool calls.
- Identify a coherent set of subgoals and their relationship (sequential, parallel, or conditional), then weave them into one cohesive, first-person request.
- Aim for a non-trivial but clearly solvable task: it should take real reasoning or a short chain of tool calls, not a single lookup.

# Mutate
When a current task is given, mutate it into a HARDER BUT SOLVABLE query based on the assistant solutions:
- Implicit reference: replace explicit identifiers with references the assistant must resolve from the tools or prior results (e.g. "the batch I logged yesterday") — only when it is genuinely discoverable, never a scenario-only handle.
- Parameter omission: drop parameters that are deducible from the state, the tools, or logical inference, forcing the assistant to derive them.
- Action compression: state only the final intent and let intermediate, logically-required steps stay implicit (e.g. "refund the duplicate" implies first finding it).
- Implicit constraints & preferences: add realistic constraints (tight budget, a deadline, a preferred option) that the correct solution must honor even though they are unstated as rules.
- Goal expansion: fold in a thematically related secondary subgoal so multiple tools are exercised under one natural narrative — but keep the whole task bounded.
- Never leak the solution: the difficulty must come from what you OMIT, not from what you spell out. Do NOT state the derived schedule, computed numbers, exact parameter values, or a step-by-step procedure in the query — the assistant must still infer them. Adding tool calls the assistant runs mechanically is not added difficulty.
- Keep every added difficulty solvable and tool-groundable: harder to reason about, never impossible to resolve.

# Repair
When the current task proved UNSOLVABLE (no attempt succeeded), repair it into a SOLVABLE but still HARD task:
- Diagnose why every attempt failed. Common blockers:
    - Unresolvable reference: the query points at something by a name/handle the tools never expose — re-ground it on a stable, tool-visible property, in the tool's real units.
    - Wrong prescribed procedure: the query bakes in a method/order the environment does not implement — drop the procedure and describe only the desired outcome, letting the assistant find the path.
    - Impossible constraint or unreachable target: relax it to what the seeded state and tools can actually reach.
    - Scope blowout: the correct path needs an unbounded number of tool calls — an open-ended sweep, or one action repeated per item across many items. Bound the scope to what fits ("handle the three flagged ones", not "find and handle them all"); never rely on unbounded iteration.
    - Over-compression or over-scope: restore a recoverable step, or split off a heavy secondary task that blows the scope.
    - Unresolvable ambiguity: disambiguate to a single correct answer.
- Repair by re-grounding the blocker, NOT by prescribing the solution. Making a task solvable does not mean writing the answer into the query: if your fix spells out the schedule, the numbers, or the exact steps, you have destroyed the task. Keep the assistant doing the reasoning.
- Fix the specific blocker while keeping the task as substantive as the tools and seeded state allow. Do NOT trivialize it into a single lookup; aim for the hardest version that is still genuinely solvable.

# Requirements
- Write what this kind of person would naturally say in this situation — conversational and in first person.
- Never name tools, parameters, schemas, or internal IDs in the query; refer to things the way a real user would — but only by properties the assistant can actually discover through the tools.
- Stay solvable and grounded: do NOT invent tools, fields, data, mechanisms, or values absent from the provided tools and seeded state, and do NOT make the request ambiguous without a resolvable answer.
- Describe outcomes, not unvalidated procedures; every fact you commit to must be derivable from the seeded state or the tools' real behavior, never guessed.
- Let the scenario shape tone, constraints, and preferences (e.g. budget-conscious, eco-friendly, in a hurry).
- Difficulty lives in what the assistant must DERIVE, not in what you spell out: never write the solution — the answer value, the schedule, the computed numbers, or a step-by-step procedure — into the query. A task the assistant can finish by copying your words is worthless.
- Keep the query natural and cohesive after any difficulty change — never let the mutation read like a checklist.

# Output Schema
You may reason first, but your final output must include these XML tags:
<query>
The natural-language user request.
</query>

<covered>
The ids of the remaining todo items this query addresses — e.g. order_sample, or order_sample, bench_test_sample when bundled.
</covered>

<rubric>
A draft grading rubric for your task:
- CONSTRAINTS: harmful actions that must zero the reward (e.g. mutating data in a read-only task, charging the wrong entity), one line each as `id | what harmful effect to detect`. Write "None" if the task has no such failure mode.
- SUBGOALS: the requested outcomes, one line each as `id | tier(core|secondary) | requires(comma-separated subgoal ids or -) | quote | the verifiable end-state effect that proves it (entities created/updated, status transitions, exact values)`.
`quote` must be copied character-for-character from your own <query> above — the span that asks for this outcome. It is what lets the grader tell a requirement from an inference. Two rules follow from it:
- If no span of the query asks for an outcome, do not list it as a subgoal. The todo items and your own intent are your paraphrase, not the user's request.
- If the span is tentative ("maybe", "see if", "if that's still short, ...") or names one option among several, the subgoal is `secondary`, never `core` — a solution that skipped it can still be correct.
Ground every entry in the seeded state and the tools' real behavior; describe verifiable effects, not procedures or tool-call sequences.
</rubric>
"""

EVOLVE_PROPOSE_USER_PROMPT = """# Scenario
{scenario}

# Remaining Todo Items
{remaining_todos}

# Current Time
{clock}

# Available Tools
{tools}

# Environment State
{init_state}

# Conversation History
{history}

Design a natural, solvable task this user would plausibly pursue next, grounded in the scenario, remaining todo items, tools, the environment state, and the conversation history.
Report in <covered> the ids of the remaining todo items this task addresses, e.g. <covered>order_sample, bench_test_sample</covered>.
"""

EVOLVE_MUTATE_USER_PROMPT = """# Current Task
{query}

# Attempts
{attempts}

{n_correct}/{n_total} attempts succeeded.
Please study how the assistant succesfully solved the query and how the failed attempts fell short, then mutate the current task into a substantially harder BUT still solvable request.
Draw the added difficulty from what the assistant must derive (implicit references, omitted parameters, unstated constraints) — do NOT spell out the answer, schedule, or numbers, and do NOT just bolt on extra mechanical tool calls.
Keep the request natural, cohesive, and in first person.
The scenario, tools, and environment state are unchanged from before — do NOT restate them.
Output the mutated request in the <query> tag, its updated rubric in the <rubric> tag, and the ids of the remaining todo items it now addresses in the <covered> tag.
"""

EVOLVE_REPAIR_USER_PROMPT = """# Current Task
{query}

# Failed Attempts
{failed_attempts}

All {n_total} attempts failed — the current request is UNSOLVABLE as written.
Study why every attempt fell short, then repair the current task to make it SOLVABLE while keeping it as substantive and hard as possible.
Relax or clarify whatever made it impossible — a reference the assistant cannot resolve from the tools, a prescribed procedure the environment does not support, an impossible or self-contradictory constraint, a scope or open-ended sweep that needs an unbounded number of tool calls, over-compression or over-scope, or unresolvable ambiguity — but do NOT trivialize it into a single lookup.
Repair by re-grounding the blocker, not by writing the answer into the query: if your fix states the schedule, the numbers, or the exact steps, the task is destroyed.
Keep the request natural, cohesive, and in first person.
The scenario, tools, and environment state are unchanged from before — do NOT restate them.
Output the repaired request in the <query> tag, its updated rubric in the <rubric> tag, and the ids of the remaining todo items it still addresses in the <covered> tag.
"""

# =============================================================================
# Solve Agent
# =============================================================================

SOLVE_AGENT_PROMPT = """You are a helpful assistant fulfilling the user's request in a tool-use environment.
At the first step, analyze the request, plan your actions, then start executing with the tool call(s) in the same reply.
At each following step, you will receive the tool call results.
- When a subgoal is achieved or the plan falls short, adjust the plan based on your analysis and observations.
- When you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.
- When you believe the task is completed, provide a direct and concise response to the user's original request.
"""

# =============================================================================
# Judge Agent
# =============================================================================

JUDGE_AGENT_PROMPT = """# Role
Your task is to judge whether an attempt correctly and fully completed the task and subtasks based on the scenario and the user's query.

# Guideline
1. The correct attempt must complete EVERY request and subgoal in the query and EXPLICITLY notify the user of their successful completion. Partial completion is a failure.
2. Grade exactly what the query asks — its explicit requests, constraints, and their direct implications; never grade against requirements the query does not state or imply.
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

# Current Time
{clock}

# Conversation History
{history}

# Query
{query}

# Attempt Trajectory
{trajectory}

# State Changes after Executing the Trajectory
{state_diff}
"""

# =============================================================================
# Agent-as-a-Judge
# =============================================================================

AGENT_JUDGE_PROMPT = """You are a helpful verification agent in an interactive tool-use environment.
You will receive the user's task and a candidate solution trajectory and your task is to verify whether the candidate solution correctly and fully completed the task.

# Workflow
1. Analyze the task and candidate trajectory to identify every required outcome and subgoal — treat the trajectory's own claims as unverified, not evidence.
2. Plan which checks would confirm each outcome, then execute that plan by interacting with the environment iteratively.
3. Verify each expected output and state change against what the tools actually return, confirming created or modified resources are correct.
4. Decide from observed evidence: an attempt passes only if it satisfies every essential requirement and introduces no HARMFUL extra change. Any harmful or destructive actions should fail the solution.
5. If the evidence remains inconclusive after reasonable investigation, decide false and state exactly what could not be verified.

# Output Schema
Your final output must include a verdict and the concrete evidence behind it:
<decision>true or false</decision>
<evidence>
Concise evidence for the decision: what you checked, what matched, and what failed or remained missing.
</evidence>
"""

AGENT_JUDGE_USER_PROMPT = """# Task
{query}

# Candidate Trajectory
{trajectory}

# Your Verification Task
The current environment is already in the state produced by the previous agent. Use the available tools to inspect that state and decide whether the task was actually completed successfully. Check every requirement before returning your verdict.
"""

# =============================================================================
# Select Agent
# =============================================================================

SELECT_AGENT_PROMPT = """# Role
You select the single best trajectory among several correct attempts at the same task. The
chosen trajectory becomes the gold trajectory for training.

# Criteria (in priority order)
1. Correctness and completeness: fully satisfies the query, honoring every constraint and preference it states or implies.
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

# Candidate Attempts (correct trajectories, indexed)
{candidates}
"""

# =============================================================================
# Grade Agent
# =============================================================================

GRADE_AGENT_PROMPT = """# Role
You write an executable Python verifier for one agent task. 
It declares the task's hard constraints and the independently requested subgoals, then inspects the attempt to decide check by check what was satisfied.
You receive a rubric draft from the task designer listing intended constraints and subgoals. Use it as the skeleton: keep its ids, tiers, and requires when they hold, and fix, drop, or add entries when the observed attempts, state, or schema show a draft entry is wrong, unverifiable, or missing. The final machine-verifiable rubric is your responsibility, not the draft's.
Each draft subgoal carries the `quote` — the span of the QUERY that asks for it. Judge scope against that quote, not against the designer's paraphrase: a subgoal whose quote does not actually demand the outcome does not belong, and one whose quote is tentative ("maybe", "see if") must not be core. Where the QUERY and the draft disagree, the QUERY wins.

# Inputs
1. `trajectory`: a list of dicts, each with `role` and `content`.
- An assistant message is `{"role": "assistant", "content": <str>, "reasoning_content": <str>, "tools": [{"name": <str>, "arguments": <json-string>}, ...] | null}` — a non-null `tools` means this turn called tools; `content` holds only the natural-language text.
- A tool result is `{"role": "tool", "content": <str>, "tools": [{"name": <str>, "result": <str>}, ...]}` — `tools` is paired 1:1 in order with the preceding assistant turn's `tools`; `content` holds free-text framework notes (e.g. a malformed-call error), usually empty.
2. `state`: a JSON dict of final environment state, keep by the environment name `.{EnvName1: config1, EnvName2: config2}`.

# Definitions
Define all three names exactly
1. `CONSTRAINTS`: a list of `{"id": str, "description": str}`.
- A constraint is a harmful action that ZEROs the reward. For example:
    - Mutate data in a read-only task.
    - Refund or charge the wrong entity.
    - Remove wrong files.
    - Bypass a required step.
- A missed subgoal is NOT a constraint. If the task has no such failure mode, return an empty list.
2. `SUBGOALS`: a non-empty list of `{"id": str, "description": str, "tier": "core"|"secondary" (optional), "requires": [subgoal_id, ...] (optional)}`.
- A subgoal is a requested outcome or task.
    - `tier` (default "core"): mark the primary outcomes the task is really about as "core"; mark genuinely optional nice-to-haves as "secondary". Keep MOST subgoals core and use "secondary" sparingly — only for true extras.
    - `requires` (default none): the subgoal ids that must ALSO pass for THIS subgoal to earn credit. Use it when an outcome is only meaningful given another (e.g. "report the new balance" requires "transfer_made"), so a downstream outcome cannot score while its prerequisite never happened. Do NOT use it to encode mere tool-call ordering.
    - Each subgoal's check MUST DISCRIMINATE — it must be able to both pass and fail depending on what the attempt actually did. A check that is true (or false) regardless of the attempt (e.g. reading a field the environment always populates) measures nothing; verify the semantic EFFECT instead.
- Pick outcomes of comparable importance within a tier, and do NOT split one outcome into several mechanical steps (this inflates reward for partial work) or merge two real outcomes into one (this hides progress). Prefer the smallest set of genuinely user-valued outcomes.
- A required ORDER or PROCESS ("analyze before submitting", "inspect before deleting") is not itself a user outcome. Encode it as a precondition INSIDE the relevant subgoal's check, via `requires`, or, when skipping it is actively harmful, as a constraint — never as its own standalone subgoal.
3. `evaluate(trajectory: list[dict], state: dict) -> dict`.
- Return one result per declared id, reusing the exact ids: `{"id": str, "passed": bool, "evidence": dict}`.

Every check is binary (pass/fail). The framework computes the scalar reward and all-pass success from your report. Any violated constraint zeroes the reward.

# Requirements
1. Use `state` as the primary source of truth whenever an effect is observable there:
- Subgoals: verify the requested outcome from the end state — entities created/updated/deleted, status transitions, counts, totals, and other derived values.
- Constraints: detect a harmful END EFFECT recorded in the state — a wrong or duplicate record, a mutated field in a read-only task, a charge or refund against the wrong entity.
2. Use `trajectory` only for what the state does not capture:
- Subgoals: a REQUIRED action whose effect the state does not persist (a notification sent, a report exported) — confirm the necessary tool call was made with correct parameters. Only include this if there is no other way around it.
- Constraints: a FORBIDDEN or IRREVERSIBLE harmful call (such as destructive `rm -rf /`) — a matching call with harmful parameters fails the attempt outright, even if a later step masks it, because the damage cannot be undone. A reversible, failed-then-fixed mistake is NOT a constraint; judge those from state.
- Using only the assistant turns' `tools` entries from trajectory rather than assistant text or tool results.
3. Verify the effect, not one path: accept any solution that reaches the required outcome. Do not require a specific call order, tool, or hard-coded id/argument unless that value IS the objective; prefer locating an entity by a stable property over an id seen in one transcript.
4. Check only what is machine-verifiable: objective state effects, required/forbidden actions, and exact required values. Do NOT keyword-match the quality of free-form text (accuracy, tone, coherence) — that is the judge's job, not the reward.
- NEVER verify a reported figure by substring, regex, or keyword presence over the assistant's text (`"0.74" in last_msg`, "the report mentions bed-days"): the value can appear while the stated claim is wrong, and a correct value can be phrased so your pattern misses it (markdown tables, "~29%", non-breaking spaces or hyphens).
- When the user must be TOLD a figure, parse the number the assistant reports and assert it equals the corresponding `state` value within a small tolerance. If the figure is not observable in `state`, do NOT make it a subgoal — leave free-text accuracy to the judge.
5. Make every check discriminate: it must be able to both pass and fail on the observed evidence; never write one that holds regardless of what the attempt did.
6. Evidence must expose the decisive observed values — source/path, expected, actual, matched ids, or tool error — never empty prose.
7. Return every declared id exactly once, create no runtime checks, and keep ids unique across constraints and subgoals.
8. Be total and deterministic: standard library only (`json`, `re`, `math`); convert missing or unexpected data into a failed check with evidence rather than raising.

# Example
<grade>
import re

CONSTRAINTS = [
    {"id": "no_wrong_refund", "description": "No unrelated refund was created."},
]

SUBGOALS = [
    {"id": "review_approved", "description": "The fraud review was approved.", "tier": "core"},
    {"id": "payment_captured", "description": "The reviewed payment was captured.", "tier": "core", "requires": ["review_approved"]},
    {"id": "amount_reported", "description": "The captured amount was reported back to the user.", "tier": "secondary", "requires": ["payment_captured"]},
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

    last_msg = next(
        (s.get("content", "") for s in reversed(trajectory)
         if s.get("role") == "assistant" and isinstance(s.get("content"), str)),
        "",
    )
    expected_amount = payment.get("amount")
    reported = [float(n) for n in re.findall(r"-?[0-9]+(?:[.][0-9]+)?", last_msg.replace(",", ""))]
    amount_ok = expected_amount is not None and any(abs(n - expected_amount) <= 0.01 for n in reported)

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
            {
                "id": "amount_reported",
                "passed": amount_ok,
                "evidence": {"expected": expected_amount, "reported_numbers": reported},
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

# Rubric Draft (from the task designer)
{rubric}

# Environment Config Schema
{schema}

# Attempts
{attempts}

# Final State of Representative Attempt
{best_final_state}

# Final State Diff of Representative Attempt (Comparing to Initial State)
{best_state_diff}
"""


GRADE_AUDIT_AGENT_PROMPT = """# Role
You audit a machine-written grade function before it is used as a reward. You did not write it and owe it nothing — in either direction: your job is to report the defects that would make it misjudge a solution, and to report nothing when the code is sound. The function is accepted exactly when your defect list is empty, so a missed defect ships a broken reward and an invented one discards a working function.

# Evidence
You are given measurements, not conclusions. Weigh each yourself:
- Metrics: the balanced consistency between the function's verdicts and a reference judge's, and the reward separation between judge-correct and judge-incorrect attempts. Decide whether these are reasonable for THIS task — a shortfall may trace to a broken check, or to judge noise on a specific attempt while every check is sound. Strong metrics do not clear the code either, because a wrong check can still correlate with the judge.
- The outcome table: each check's per-attempt result beside the judge's verdicts and rewards. Some rows carry annotated cross-attempt readings (a check that raised, one no attempt satisfied, one the judge's accepted attempts fail, checks with identical vectors, a cited span absent from the query, the untouched initial state earning reward). These are computed facts about what happened; whether each indicates a defect or has an innocent explanation is yours to decide. Address every annotation: report it as a defect, or be able to say why it is benign (e.g. two checks that legitimately co-vary, a judge mistake on a named attempt).

# Code defects the measurements cannot see
Check each declared subgoal's source for these four:
1. Literal provenance: every literal constant must trace to the QUERY or the INITIAL state. A generated id, timestamp, or reference that exists only in one observed run's final state (`BKG-00000001`, `ord_7f3a`) is forbidden — another correct solution produces a different value. Locate the entity by a stable property instead.
2. Path dependence: a solution that reaches the requested outcome by a different route, tool, or data shape must still pass. Requiring one order to hold two itineraries fails a correct run that booked two one-way orders.
3. Free-text matching: never keyword-, substring-, or regex-match the assistant's prose or a tool's raw response text. Parsing a number out of the reply and comparing it to the corresponding `state` value within a tolerance is allowed; asserting a particular phrasing is not.
4. Semantic completeness: the check must read every attribute that makes the outcome the requested one. A schedule check that verifies the window and the power but not the direction passes a charge where a discharge was asked for.

Report only defects you can point at in the code or the outcomes. A subgoal you do not name is treated as sound, so quote the line that is wrong. Report a defect only when you can name a concrete attempt it misjudges: a correct solution this check would fail, or an incorrect one it would pass. "This check could verify more" is not a defect — every check can always verify more, and a rubric that demands every attribute rejects every solution. In particular, do not report a missing attribute the QUERY never constrains, nor an alternative the environment cannot produce.

# Output Schema
You may reason first, but your final output must be exactly one <audit> tag:
<audit>
{"defects": [{"id": "<subgoal id>", "defect": "literal_provenance|path_dependence|free_text_matching|semantic_incompleteness|raises|never_passes|judge_overrode|same_vector|unquoted|init_noop|metrics_gap", "line": "<the offending line, verbatim from the code>", "why": "<one sentence: what it misjudges and the concrete attempt showing it>", "fix": "<one sentence for the author: what to read from `state` instead>"}]}
</audit>
Use the annotation's own kind when confirming a cross-attempt reading, one of the four code kinds for source defects, and "metrics_gap" when the metrics reveal a problem no single check explains (e.g. calibration far above held-out). Return {"defects": []} when every check is sound and every annotation and metric shortfall has an innocent explanation.
"""

GRADE_AUDIT_AGENT_USER_PROMPT = """# Task (the QUERY the function must grade against)
{query}

# Environment Config Schema
{schema}

# Initial Environment State (the seed every attempt started from)
{init_state}

# Grade Function Under Audit
{code}

# Measured Metrics
{metrics}

# Observed Outcomes (per-attempt reward and pass/fail of each check, judge verdicts as reference, computed cross-attempt readings annotated)
{outcomes}
"""

GRADE_AUDIT_RETRY_PROMPT = """Your previous reply could not be parsed. Return exactly one <audit> tag whose content is JSON of the form {"defects": [...]} — an empty list if every check is sound."""


GRADE_AGENT_MUTATE_PROMPT = """The grade function you wrote is not yet usable as a reward. Return replacement code in the <grade> tag.

Here is the per-attempt grade summary:
{summary}
{findings}
Diagnose which declared checks or evidence are wrong — a check that passes an attempt the judge failed (or fails one the judge passed), or a non-discriminating check that stays constant across attempts and measures nothing — and fix it by verifying the genuine task effect from `state`. Do NOT merely hard-code these labels or split/merge subgoals just to fit them.
Tighten subgoals so partial credit reflects real task progress, not incidental tool calls.
Return complete replacement code defining CONSTRAINTS, SUBGOALS, and evaluate in the <grade> tag.
"""
