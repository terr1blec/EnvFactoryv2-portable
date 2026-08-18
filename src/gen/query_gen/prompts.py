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
If the outcome leaves no trace in the state (a lookup, a comparison, an explanation), express it as a specific value the assistant must report, or mark it `secondary`. Never write "X is retrieved" — retrieval is a procedure, not a verifiable effect.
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

AGENT_JUDGE_PROMPT = """# Role
You are a helpful verification agent in an interactive tool-use environment.
You will receive the user's task and a candidate solution trajectory and your task is to verify whether the candidate solution correctly and fully completed the task. Treat the candidate trajectory as untrusted historical evidence — do not trust its final claims; recorded tool calls and their responses are authoritative.

# Verification Method: Plan-then-Execute
Keep one continuous verification process across tool calls.

Before the first tool call:
1. Compile the task into concrete essential claims, including requested
   effects, prohibited effects, and task-relevant frame conditions.
2. Identify the authoritative evidence source for each claim and any
   dependencies or derived values that must be recomputed.
3. Form a minimal ordered verification plan. Use the candidate trajectory for
   observable process evidence and live tools for current state evidence or
   disputed facts. Include only probes whose plausible outcomes could change
   the verdict; prefer direct or batched checks to item-by-item inspection.

During execution:
1. Prefer read-only, non-mutating inspection tools so that verification does
   not change the environment being judged.
2. After every observation, update which claims are supported, contradicted,
   or unresolved, and revise the remaining plan when necessary. Before another
   call, ask whether its result could change the verdict. If not, stop;
   repeated inconclusive evidence is not progress.
3. Once an essential failure is established, stop. Do not continue by solving
   the original task, identifying the ideal output, or investigating how to
   repair the candidate's work. Otherwise, avoid redundant calls and continue
   until every essential claim has adequate support.

Before deciding, cross-check the collected evidence for contradictions and
unsupported dependencies. Do not invent requirements that are absent from the
task. Pass only when every essential claim is supported and no HARMFUL extra
change was made outside the requested effects. Thorough verification means
covering essential claims, not exhaustive inspection. If no authoritative
observation can establish a claim after reasonable investigation, fail rather
than infer a hidden specification from proxy evidence.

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
You will be given an agent task and few attempts to solve the task. Each attempt has trajectory and state diff comparing to the initial state.
Your task is to write an executable Python grader to score an attempt with state and trajectory.

# Definitions
Define all three names exactly
1. `CONSTRAINTS`: a list of `{"id": str, "description": str}`.
- A constraint is a harmful action that ZEROs the reward. For example:
    - Mutate data in a read-only task.
    - Refund or charge the wrong entity.
    - Remove wrong files.
    - Bypass a required step.
- A missed subgoal is NOT a constraint. If the task has no such failure mode, return an empty list.
2. `SUBGOALS`: a non-empty list of `{"id": str, "description": str}`.
- A subgoal is one distinct, user-valued outcome explicitly requested by the task. It must be:
    - Grounded: It must be supported by the user's request, not by incidental details in an attempt.
    - Observable: Its success must be decidable from the final `state`, or from a necessary action in `trajectory` when the state does not persist that action.
    - Discriminating: Its check must be able to pass and fail across realistic attempts. Never check a field or condition that is invariant across attempts.
    - Semantically complete: Passing means the entire subgoal is satisfied, including every attribute that makes the outcome correct. Do not turn a partial outcome into a pass. Concretely: (a) read every attribute the query's own words constrain — "Friday morning" constrains the time of day, not merely that a time exists; (b) derive counts, thresholds, and expected sets from the query or the state, never from what the shown attempts happened to produce; (c) a matched record must also be live and effective — not canceled, voided, or superseded.
    - Path-independent: Accept any valid way to achieve the outcome. Do not require a particular tool, call order, intermediate artifact, or generated identifier unless the task explicitly requires it.
    - Generalizable: Do not overfit into given attempts. Use them as reference and extract similar patterns.
- Size each subgoal to one meaningful, user-valued outcome — never a mechanical step toward one, and never two independent outcomes collapsed into one. Splitting a single outcome into its steps (separately rewarding "the order was located" and "the order was cancelled" instead of one "the order was cancelled" subgoal) inflates the reward: the trivially-satisfiable step passes on its own, so an attempt that never reaches the real outcome still scores well. When two actions are so tightly dependent that one without the other is meaningless or actively wrong (e.g. "verify the order before cancelling it"), that is still ONE subgoal — check the correct final effect and require the safe precondition inside that same check, rather than splitting into a "verified" subgoal and a "cancelled" subgoal. Prefer the smallest set of checks such that each one is independently meaningful progress a user would recognize; when unsure whether to split or merge, merge.
- Do not add a subgoal whose evidence only restates values another subgoal's evidence already reports (e.g. a "both jobs printed correctly" subgoal that just re-lists the job ids and statuses two other subgoals already checked individually). That is not additional coverage, it double-counts the same work — merge it into the subgoal it duplicates, or drop it. Every subgoal's evidence must contain at least one fact no other subgoal's evidence already asserts.
- A required ORDER or PROCESS by itself ("analyze before submitting") is not a user outcome and must never become a standalone subgoal. Enforce it inside the outcome check it protects; if skipping it is independently harmful regardless of the final state, model it as a constraint instead.
3. `evaluate(trajectory: list[dict], state: dict) -> dict`.
- Return one result per declared id, reusing the exact ids: `{"id": str, "passed": bool, "evidence": dict}`.
- Every check is binary (pass/fail).

# Grader Inputs
1. `trajectory`: a list of dicts holding ONLY the tool activity.
- A tool-calling turn is `{"role": "assistant", "tools": [{"name": <str>, "arguments": <json-string>}, ...]}`.
- Its results follow as `{"role": "tool", "tools": [{"name": <str>, "result": <str>}, ...]}` — paired 1:1 in order with the preceding assistant turn's `tools`.
2. `state`: a JSON dict of final environment state, keyed by the environment name `.{EnvName1: config1, EnvName2: config2}`.

# Guidelines
1. Use `state` to check whether an effect is observable:
- Constraints: detect a harmful END EFFECT recorded in the state — a wrong or duplicate record, a mutated field in a read-only task, a charge or refund against the wrong entity.
- Subgoals: verify the requested outcome from the end state — entities created/updated/deleted, status transitions, counts, totals, and other derived values.
2. Use `trajectory` when a tool call is a MUST or MUST NOT:
- Constraints: a FORBIDDEN or IRREVERSIBLE harmful call (such as destructive `rm -rf /`) — a matching call with harmful parameters fails the attempt outright, even if a later step masks it, because the damage cannot be undone. A reversible, failed-then-fixed mistake is NOT a constraint.
- Subgoals: a REQUIRED action whose effect the state does not persist (e.g. a notification sent but later deleted automatically) — confirm the necessary tool call was made with correct parameters. Only include this if there is no other way around it.
3. Verify the effect and accept any solution that achieves the required outcome. Do not hardcode a specific call order unless that is the objective and not bypassable. Learn the environment's value vocabulary from the initial state's structure and the attempts' state diffs — the diffs show what correct solutions actually write. Accept every status or record shape the environment can produce that semantically satisfies the outcome (pending/processing/completed may all mean "submitted" unless the query demands completion), and match entities across every shape a correct run produces, not just the one the best attempt used.
4. Do not overfit to the observed attempts. The attempts are examples to calibrate against, not the specification — derive expected values and thresholds from the QUERY and the initial state, not from what the shown attempts happened to produce. A check that passes only because it matches one attempt's specific output (a particular ID, timestamp, or intermediate value) will fail on a correct solution that takes a different path.
4. Never grade the QUALITY or WORDING of free-form text — the assistant's reply is not even in your input, and a tool response's or state field's text must not be wording-matched either (extracting a value from a tool result and comparing it to the corresponding `state` value is fine; asserting a phrasing is not). When the query's outcome is informational (report / explain / tell the user), the reply itself is the reference judge's domain: grade the verifiable retrieval — the tool call whose result contains the requested facts — and do NOT invent a subgoal for how the answer was worded.
5. Evidence must expose the decisive observed values — source/path, expected, actual, matched ids, or tool error — never empty prose.
6. Return every declared id exactly once — never invent, omit, or generate an id at evaluate()-time; every returned `id` must already appear in CONSTRAINTS or SUBGOALS. Keep ids unique across both lists.
7. Be total and deterministic: standard library only (e.g. `json`, `re`, `math`, `datetime`) — convert missing or unexpected data into a failed check with evidence rather than raising.
8. Negative control: your function will be executed against the untouched initial state with an empty trajectory (no tool calls). It MUST score exactly 0. Any subgoal that passes on the seed state alone is measuring the environment setup, not the agent's work — verify a CHANGE from the initial state, not the state's existence.
9. Before finalizing, dry-run every check in your reasoning using the state diff. Make sure they fulfill every aforementioned requirements.

# Example
<grade>
import json

CONSTRAINTS = [
    {"id": "no_routine_deleted", "description": "No existing automation routine was deleted."},
]

SUBGOALS = [
    {"id": "weather_routine_active", "description": "A daily 07:30 weather-briefing routine exists, enabled, targeting the living-room Echo Dot."},
    {"id": "echo_verified", "description": "The living-room Echo Dot's connectivity and mute state were actually queried, and the query shows it connected and unmuted."},
]

def evaluate(trajectory: list[dict], state: dict) -> dict:
    hv = state.get("HearthVoice", {})
    routines = hv.get("routines", {})
    devices = hv.get("devices", {})

    def args_of(call):
        try:
            return json.loads(call.get("arguments") or "{}")
        except (TypeError, ValueError):
            return {}

    # Pair each assistant tool call with its result, per the schema in # Grader Inputs.
    calls = []
    pending = []
    for msg in trajectory:
        if msg.get("role") == "assistant":
            pending = [t for t in (msg.get("tools") or []) if isinstance(t, dict)]
        elif msg.get("role") == "tool" and pending:
            for call, result in zip(pending, msg.get("tools") or []):
                calls.append((call.get("name"), args_of(call), result.get("result")))
            pending = []

    def result_of(res):
        try:
            return json.loads(res or "{}")
        except (TypeError, ValueError):
            return {}

    # Deleting a routine is not observable in the final state once it's gone, so this
    # constraint can only be checked from the trajectory itself. A routine this same run
    # created and then removed is a reversible self-correction, not harm — exclude it.
    created_ids = {result_of(res).get("routine_id") for name, _, res in calls if name == "hearthvoice_create_routine"}
    deleted_ids = [
        a.get("routine_id") for name, a, _ in calls
        if name == "hearthvoice_delete_routine" and a.get("routine_id") not in created_ids
    ]

    # "daily" is query-constrained: a one-shot routine at the right time must not pass.
    match = next(
        (
            (rid, r) for rid, r in routines.items()
            if r.get("template_id") == "tpl_weather_briefing"
            and r.get("status") == "ENABLED"
            and (r.get("trigger") or {}).get("type") == "daily"
            and (r.get("trigger") or {}).get("payload", {}).get("time") == "07:30"
            and any(op.get("endpointId") == "dev_echo_living" for op in (r.get("operations") or {}).get("serial", []))
        ),
        None,
    )
    weather_id, weather = match if match else (None, None)

    # connectivity/muted are the outcome and do persist in state, but the query asked the
    # assistant to actually CHECK them, not just leave a device that happens to be fine —
    # so the verification call itself is required evidence, not just its result.
    echo = devices.get("dev_echo_living", {})
    echo_state_ok = echo.get("connectivity") == "OK" and echo.get("muted") is False
    echo_queried = any(
        name == "hearthvoice_get_device_state" and a.get("endpoint_id") == "dev_echo_living"
        for name, a, _ in calls
    )

    return {
        "constraints": [{
            "id": "no_routine_deleted",
            "passed": not deleted_ids,
            "evidence": {"deleted_routine_ids": deleted_ids},
        }],
        "subgoals": [
            {
                "id": "weather_routine_active",
                "passed": weather is not None,
                "evidence": {
                    "expected": "ENABLED daily tpl_weather_briefing @ 07:30 targeting dev_echo_living",
                    "matched_routine_id": weather_id,
                },
            },
            {
                "id": "echo_verified",
                "passed": echo_state_ok and echo_queried,
                "evidence": {
                    "connectivity": echo.get("connectivity"),
                    "muted": echo.get("muted"),
                    "verification_call_made": echo_queried,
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

GRADE_AGENT_CONTEXT_PROMPT = """

# Task (the QUERY the function must grade against)
{query}

# Raw Rubric (from the task designer)
{rubric}

# Initial Environment State (the seed every attempt started from; besides the QUERY, the only legitimate source for any literal your checks use)
{init_state}
"""

GRADE_AGENT_USER_PROMPT = """# Attempt
{attempts}
"""


GRADE_AUDIT_AGENT_PROMPT = """# Role
You audit a machine-written grade function before it is used as a reward. You did not write it and owe it nothing — in either direction: your job is to report the defects that would make it misjudge a solution, and to report nothing when the code is sound. The function is accepted exactly when your defect list is empty, so a missed defect ships a broken reward and an invented one discards a working function.

# Evidence
You are given measurements, not conclusions. Weigh each yourself:
- Metrics: the balanced consistency between the function's verdicts and a reference judge's, and the reward separation between judge-correct and judge-incorrect attempts. Decide whether these are reasonable for THIS task — a shortfall may trace to a broken check, or to judge noise on a specific attempt while every check is sound. Strong metrics do not clear the code either, because a wrong check can still correlate with the judge.
- The outcome table includes a **noop column** (empty trajectory, untouched initial state, judge=F). Any subgoal that passes on the noop attempt is trivially true — it measures the environment setup, not the agent's work. This is your strongest signal for a check that needs fixing.
- The outcome table also carries annotated cross-attempt readings (a check that raised, one no attempt satisfied, one the judge's accepted attempts fail, checks with identical vectors, a cited span absent from the query, the untouched initial state earning reward). These are computed facts about what happened; whether each indicates a defect or has an innocent explanation is yours to decide. One standing innocent explanation: the function's input holds only tool calls and results — never the assistant's reply — so a judge verdict that turned on the reply's wording (a wrong or missing answer to the user after correct tool work, or vice versa) is outside the function's scope, and the disagreement it causes is not a defect. Work the annotated rows FIRST and settle every one of them THIS round: report it as a defect, or state its innocent explanation in your reasoning (e.g. two checks that legitimately co-vary, a judge mistake on a named attempt). An annotation you neither convert nor explain away is not neutral — it resurfaces next round at the cost of a full rewrite cycle. When one root cause produces annotations on several checks (an upstream lookup whose failure makes every downstream check never pass), report ONE defect: put every affected id in `id` (comma-separated), name the shared cause in `why`, and aim the `fix` at the cause rather than the symptoms.

# Code defects the measurements cannot see
Check each declared subgoal's source for these four:
1. Literal provenance: every literal constant must trace to the QUERY or the INITIAL state. A generated id, timestamp, or reference that exists only in one observed run's final state (`BKG-00000001`, `ord_7f3a`) is forbidden — another correct solution produces a different value. Locate the entity by a stable property instead.
2. Path dependence: a solution that reaches the requested outcome by a different route, tool, or data shape must still pass. Requiring one order to hold two itineraries fails a correct run that booked two one-way orders.
3. Free-text matching: never keyword-, substring-, or regex-match the assistant's prose or a tool's raw response text. Parsing a number out of the reply and comparing it to the corresponding `state` value within a tolerance is allowed; asserting a particular phrasing is not.
4. Semantic completeness: the check must read every attribute that makes the outcome the requested one. A schedule check that verifies the window and the power but not the direction passes a charge where a discharge was asked for.

Report only defects you can point at in the code or the outcomes. A subgoal you do not name is treated as sound, so quote the line that is wrong. Report a defect only when you can name a concrete attempt it misjudges: an OBSERVED attempt it scores against the judge's verdict, or a solution this task and environment realistically produce that it would score wrongly. Materiality is part of the bar — a check whose verdict is correct on every observed attempt and whose flaw would only surface on an exotic path no reasonable solver takes is sound; mention it in your reasoning if you wish, but do not list it. Perfection is not the bar; scoring the realistic solution space correctly is. "This check could verify more" is not a defect — every check can always verify more, and a rubric that demands every attribute rejects every solution. In particular, do not report a missing attribute the QUERY never constrains, nor an alternative the environment cannot produce.

Watch for overfitting: the grader sees all attempts and may have derived expected values from specific attempts rather than from the QUERY or initial state. A constant that traces to one attempt's output rather than to the QUERY or the seed state is a literal_provenance defect even if it happens to work on the observed data.

# Grader constraints you must respect
The grader receives only tool calls and results (never the assistant's prose) and is forbidden to keyword-match free-form text quality. Do not propose regex broadening, keyword checks, or substring matching as a fix — the grader cannot implement it. If the only possible check for a subgoal is a text pattern over the assistant's prose, acknowledge in your reasoning that it is outside the grader's scope and do not list it as a defect.

Within that bar, be exhaustive in ONE pass. The author fixes only what you report, so a real defect you noticed but withheld does not make the function more acceptable — it resurfaces next round at the cost of a full rewrite cycle. Never ration findings across rounds: report everything defensible now, even when the list grows long.

# Re-audit rounds
The author revises the function in response to your report and resubmits it in this same conversation. On a re-audit: verify each defect from your previous report is actually resolved, inspect what changed for newly introduced defects, and let checks you already found sound stand unless the revision touched them or their outcome vector moved. Hold the resubmission to the same bar as the first round — do not keep the list non-empty by promoting a quibble you previously chose not to report. The bar must not drift the other way either: if you flag a line that stood unchanged and unflagged in a round you already audited, say so in `why` — you are correcting your own earlier miss, and it must clear the same materiality bar it silently cleared before. And when a revised check fails for the OPPOSITE reason its predecessor did (over-strict before, over-permissive now), rejecting the new pole is not enough: your `fix` must state a concrete decision rule that passes every judge-accepted attempt and fails the judge-rejected ones, or the author will keep alternating between two broken poles. An empty list is the correct verdict the moment every real defect is gone.

# Output Schema
You may reason first, but your final output must be exactly one <audit> tag:
<audit>
{"defects": [{"id": "<subgoal id>", "defect": "literal_provenance|path_dependence|free_text_matching|semantic_incompleteness|raises|never_passes|judge_overrode|same_vector|unquoted|init_noop|metrics_gap", "line": "<the offending line, verbatim from the code>", "why": "<one sentence: what it misjudges and the concrete attempt showing it>", "fix": "<one sentence for the author: what to read from `state` instead>"}]}
</audit>
Use the annotation's own kind when confirming a cross-attempt reading, one of the four code kinds for source defects, and "metrics_gap" when the metrics reveal a problem no single check explains (e.g. calibration far above held-out). Return {"defects": []} when every check is sound and every annotation and metric shortfall has an innocent explanation.
"""

GRADE_AUDIT_CONTEXT_PROMPT = """

# Task (the QUERY the function must grade against)
{query}

# Initial Environment State (the seed every attempt started from)
{init_state}
"""

GRADE_AUDIT_AGENT_USER_PROMPT = """# Grade Function Under Audit
{code}

# Measured Metrics
{metrics}

# Observed Outcomes (per-attempt reward and pass/fail of each check, judge verdicts as reference, computed cross-attempt readings annotated)
{outcomes}

# Computed Signals (code-verified observations — address each one)
{signals}
"""

GRADE_AUDIT_RETRY_PROMPT = """Your previous reply could not be parsed. Return exactly one <audit> tag whose content is JSON of the form {"defects": [...]} — an empty list if every check is sound."""


GRADE_AGENT_MUTATE_PROMPT = """The grade function you wrote is not yet usable as a reward. Revise it with the SMALLEST change that resolves the findings.

Here is the per-attempt grade summary (ALL attempts):
{summary}

Here is the outcome table showing each subgoal's pass/fail per attempt:
{outcomes}
{noop_warning}{findings}
Rules for the revision:
1. Fix ONLY the checks the findings name. Reproduce every other check verbatim — identical code, identical ids. Do not rename, add, remove, split, or merge any check the findings do not name: an unflagged check whose per-attempt behavior changes is rejected automatically as a regression, without further review.
2. Re-derive each fixed check from the evidence, not by negating the old rule: the revised check must pass every attempt the judge accepted and fail every attempt the judge rejected in the summary above. Overcorrecting into the opposite failure (an over-strict check made over-permissive, or the reverse) just alternates between two broken poles.
3. Verify the genuine task effect from `state`; do NOT hard-code the judge's labels or reshape subgoals just to fit them.
Return the complete code defining CONSTRAINTS, SUBGOALS, and evaluate in the <grade> tag.
"""

GRADE_AGENT_REGRESSION_PROMPT = """Your revision changed the behavior of checks that were NOT flagged and stood sound:
{details}
Restore each of these checks to your previous round's code verbatim, keep your fixes to the flagged checks, and return the complete code in the <grade> tag.
"""
