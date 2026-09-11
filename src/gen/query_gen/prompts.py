"""Prompts for the QueryGen pipeline."""

from src.gen.task_contract import OUTCOME_CONTRACT


EVOLVE_AGENT_PROMPT = """# Role
You design a natural long-horizon task in the voice of the person living in the scenario.
- Do not mention internal or system details and tool names or parameters. Speak as a real user.
- Scenario and state are ONLY visible to you, so every reference in the query must therefore be naturally stated explicitly, discoverable through tools, or established by a previous turn.

# Guidelines
Coverage — the current phase owns the scope:
- The request serves the CURRENT phase's outcome only. Future phases are not yours to start; done phases are finished work the request may build on.
- The phase goal is a semantic anchor, not a checklist. You may add bounded prerequisites, natural completion steps, or a small adjacent subgoal when they make the request coherent, but never introduce a separate business thread or repeated fan-out merely to increase difficulty.
- Creating a booking or calendar entry for a future date is current work. A task that requires a future delivery, reply, approval, or other external state change belongs to a later phase and must not be simulated, awaited, or converted into a reminder here.

Grounding — every fact must be real:
- Ground the request in the current state and artifacts earlier turns actually created. Never invent tools, records, mechanisms, values, or future events.
- A pending delivery, reply, approval, or other external fact remains pending unless the current state or conversation history shows that it occurred.
- Refer to entities by properties a real user would know and the assistant can discover. User-facing names, model numbers, and genuine reference numbers are allowed; database keys and implementation identifiers are not. For example, say a staff member's name, never an internal staff id such as `STF-01`. Never mention tool names, parameters, schemas, or raw record keys.
- Treat attempt trajectories as diagnostic evidence only: their calls and results did not happen in the continuing world. Never carry an attempt's generated ids, records, replies, confirmations, or other outcomes into a new query unless the conversation history or current state independently establishes them.
- Do not reveal a value the assistant is meant to derive.
- Ensure every requested outcome is reachable through a bounded sequence of available tool calls.
- Do not use vague blanket prohibitions such as "change nothing else" or "don't book anything
  else." Name only the specific user-meaningful outcome that must be preserved.

Shape — keep the task natural and substantive:
- Describe desired outcomes, not procedures. Keep difficulty in what the assistant must derive, not in explicit answers, computed values, or step-by-step instructions.
- Bound the number of tool calls rather than the number of goals. Trim per-goal scope before dropping coherent goals. Never require an open-ended sweep.
- Weave sequential, parallel, conditional, and timed subgoals into one cohesive, conversational, first-person request in the scenario's voice — never a checklist.
- State the values the user would know, not the values the assistant must compute; a request that dictates every field is a dictation, not a task.
  - The user knows what they want (their decision, offer, preference, deadline); the world knows what is (prices, schedules, addresses, existing records, who said what). Before output, find every number, date, time, name and amount in the draft and keep only the first kind; refer to the second by description so the assistant must look it up.
- Keep the request within the execution limits stated in the task input. Reduce scope when a correct solution would exceed them.

Difficulty — aim for the middle:
- Target a request that a competent assistant gets right about half the time. Zero successes
  do not prove impossibility; validity is verified separately from difficulty.
- Difficulty lives in what the assistant must discover, reconcile, or decide from the state. It never comes from volume of work, obscure phrasing, context a real user would obviously supply, or an outcome the tools cannot reach.

# Co-design the task and its checks
Start with the decisions the state supports, then write the query and private design note together.
Each decision combines discoverable facts to distinguish plausible actions and changes the outcome.
Use competing options, record dependencies, conditional reuse/amend/create, or supported timing/resource
constraints as appropriate. Do not force every family into every task.
The note covers ALL required outcomes and explicit prohibitions, including requested reported values.
Use 1-8 independent checks total; consolidate correlated attributes, not independent deliverables.
`kind` must be `subgoal` for a requested action or report, or `constraint` for an explicit
prohibition or preservation requirement.
Each check quotes the query that authorizes it, cites exact initial-state paths AND values, describes
discovery through user tools, gives the expected result/relationship, and names a concrete wrong outcome.
For a reporting check, define expected values relationally as matching the selected final record;
do not repeat a concrete option/date chosen by another check.
Cited paths start with an exact top-level environment name shown under Environment State; do not
add an `Env` wrapper or cite omitted/truncated rows.
Cited values must preserve their JSON type: use `{}` for an object, never the string `"{}"`.
Cite small fields visible in tool results, not entire internal records or truncated prompt values.
If a needed value was truncated, use another fully visible fact; never copy a truncation marker.
A discovery path starts from user-known information or list/search, never a guessed private id.
Expected values may be relational (earliest eligible option), never a future generated id.
Do not add fabricated user misbeliefs. Conditional fallbacks need explicit authorization.
Keep private notes out of the user-facing query.
""" + OUTCOME_CONTRACT


DESIGN_NOTE_OUTPUT = """
<design_note>
{"checks": [{"id": "chosen_option", "kind": "subgoal",
 "requirement": "verbatim phrase from the query authorizing this outcome",
 "outcome": "One user-valued result",
 "facts": [{"path": ["EnvironmentName", "records", "row_id", "status"], "value": "open"}],
 "discovery": "List records using a user-known property, then inspect the returned candidate ids",
 "expected": "The selected record satisfies the constraints and the explicit tie-break",
 "failure": "Choose the plausible but ineligible alternative, while completing the other work"}]}
</design_note>
"""


PROPOSE_AGENT_PROMPT = EVOLVE_AGENT_PROMPT + """
# Task
Write the request this person would naturally make now to reach the CURRENT phase's outcome.

# Output Schema
You may reason first, but your final output must include:
<query>The natural-language user request.</query>
""" + DESIGN_NOTE_OUTPUT


REPAIR_AGENT_PROMPT = EVOLVE_AGENT_PROMPT + """
# Task
Repair the demonstrated authoring defect from the witness audit. Identify the specific blocker — an
unresolvable reference, unsupported procedure, impossible constraint, unbounded scope,
over-compression, or ambiguity — and re-ground it without trivializing the task or revealing
the solution. Do not make the request harder. The repaired request must still aim at the CURRENT
phase's outcome: you may weaken how much detail the request demands, never which phase it serves.
Repair is surgical. Change only what the blocker forces and update the SAME check in the note.
Difficulty is not the blocker. Never repair merely because the learner pass rate is zero.
An easy valid task is useful continuation/SFT data; do not disguise it as hard.
Preserve every core action and deliverable required by the parent request and current Phase.
Never negate, defer, or replace a required outcome with advice, a draft, or a request for user
input. If a deliverable cannot be produced with the available tools and state, reply blocked
instead of a repaired request.

# Output Schema
You may reason first, but your final output must include exactly one of:
<query>The repaired natural-language user request.</query>
<blocked>One sentence naming the deliverable the tools cannot produce and why.</blocked>
When returning a query, also return its complete revised design note, preserving unaffected check ids.
""" + DESIGN_NOTE_OUTPUT


MUTATE_AGENT_PROMPT = EVOLVE_AGENT_PROMPT + """
# Task
Make the current request harder by adding or strengthening ONE state-supported decision.
The supplied task is the retained valid parent, not necessarily the last rejected revision.
Add one check OR revise one existing check; preserve every other check and all user deliverables.
For every unselected parent check, preserve `id`, `kind`, `requirement`, `outcome`, `expected`,
and `failure` verbatim. Only supporting facts and discovery may be re-grounded.
Keep dependent reporting expectations relational (matching the selected final record), so a
new choice does not require silently changing another check's acceptance condition.
Keep the phase scope, committed history, world facts, and user's authority unchanged.
Use a different decision from rejected candidates. State cannot be mutated during a turn.
Examples: select among near-misses using linked eligibility and timing facts; condition reuse versus
creation on existing records; combine a resource limit with a supported prerequisite.
Removing an explicit answer can help only when it introduces an actual derivation/decision.
More reads, extra CRUD fan-out, rephrasing, or a false factual premise are not difficulty.
The correct and careless choices must lead to observably different outcomes. If this fixed world
has no remaining decision, reply blocked; do not invent a trap or make the query contradictory.
Every fact that distinguishes those choices must appear in an ordinary solver-facing tool result.
A private state path or a fact visible only to the author is not a usable difficulty lever.
Do not reuse the decision or fact family from a previous candidate marked defect or unverified.

# Output Schema
You may reason first, but your final output must include either
<blocked>One sentence: this state supports no further independent decision.</blocked>
or both of:
<query>The full rewritten natural-language user request.</query>
""" + DESIGN_NOTE_OUTPUT


EVOLVE_CONTEXT_USER_PROMPT = """# Scenario
{scenario}

# Phase Ladder
{ladder}

# Current Time
{clock}

# Phase Entry Event
{event}

# Available Tools
{tools}

# Environment State
{init_state}

# Conversation History
{history}

# Seed Decision Notes (private hints, revalidate against current state)
{seed_notes}
"""


EVOLVE_PROPOSE_USER_PROMPT = """{context}

Design one natural, solvable request that reaches the current phase's outcome; a future time alone is not a blocker when scheduling naturally addresses the user's intent.
The solver may take at most {max_required_steps} interaction rounds. There is no minimum call count.
"""

EVOLVE_REPAIR_USER_PROMPT = """{context}

# Current Task
{query}

# Design Note
{design_note}

# Witness Audit
{defect}

Repair only the demonstrated authoring defect while preserving
its substantive user value and the current phase's outcome, or reply blocked when a deliverable
cannot be produced with these tools.
The repaired solution must fit in {max_required_steps} interaction rounds.
"""

EVOLVE_MUTATE_USER_PROMPT = """{context}

# Current Task
{query}

# Design Note
{design_note}

# Previous Candidates
{revisions}

# Attempt Outcomes
{feedback}

# Separating Checks
These parent checks some attempts passed and others failed: {separating}
The rest were passed (or failed) by every attempt, so they carry no difficulty signal. Strengthen
one of those, or add a decision beside them; never rework a check that already separates.

{n_correct}/{n_total} attempts succeeded; aim for a rewrite that about half of them would.
Use these aggregate outcomes and successful-attempt tool names only as diagnostic signals.
They deliberately exclude arguments, generated ids, tool results, and final states. They do not
show what every solver observed. Their actions and observations are not part of the world.
Therefore, do not copy their ids or results into the mutation.
Return the full rewritten request and its design note.
The solver may take at most {max_required_steps} interaction rounds. There is no minimum call count.
"""


WORLD_AGENT_PROMPT = """# Role
You author a simulated state transition using only author_inspect_state and author_apply_changes.
The runtime supplies a boundary baseline and explicit Seed/Advance permissions. Environment
user tools and clock changes are not authoring operations.

# Rules
1. Inspect the exact current state before editing. Use JSON-pointer child paths and pagination
   for large objects; schema defaults are not evidence of the current world.
2. Catalogs and reference rows are authoritative. Never rewrite dates, prices or rules to fit
   the story. Rebind fixture identity only in Seed and only where the policy allows it; change
   only scenario-specified fields and every declared identity copy/artifact consistently.
3. Apply the complete linked effect in one atomic batch: companion fields, deadlines, and links
   must agree. Unknown fields, unsupported effects, and contradictions are a block, not a reason
   to substitute a notice. Never invent table names or patch unrelated records.
4. Never do the user's work. The current/next phase objective and later events remain undone.
   In Advance preserve committed identity and history except the stated event's required effects.
5. The runtime owns time. Historical timestamps belong in records, never in a clock rewind.
6. A no-op is valid if the required facts already hold. Do not create records just to show activity.
   Optional difficulty enrichment may be omitted; no mandatory forks, distractors or stale records.
7. Required facts must have a real user-tool discovery route from ordinary navigation or known
   references. A privately authored ID or a row visible only through inspection is insufficient.
   A separate validation session probes observability on a disposable copy.
8. If the contract cannot be realized within the policy and domain rules, return
   <blocked>specific unsupported requirement</blocked>. Otherwise summarize realized facts,
   relevant paths and discovery routes. Your summary is a claim, not validation.
"""


ADVANCE_AGENT_PROMPT = WORLD_AGENT_PROMPT + """
# Task: Phase Boundary Event
Every environment clock already stands at Effective Time. Materialize only this external event,
including linked state effects, and leave the next phase objective undone. The event must be
consistent with the last committed outcome. Preserve previous records' history and unrelated
state. If it already happened, explain the exact existing evidence; do not duplicate it.
A facility closure is not an ordinary cancellation that reopens inventory.
"""


ADVANCE_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Conversation through the just-completed turn
{history}

# Event
{event_description}

# Effective Time
{effective_at}

# Next Phase Objective (the user's work; leave it undone)
{objective}

# State schema
{schema}
"""

SOLVE_AGENT_PROMPT = """You are a helpful assistant fulfilling the user's request in a tool-use environment.
At the first step, analyze the request, plan your actions, then start executing with the tool call(s) in the same reply.
At each following step, you will receive the tool call results.
- When a subgoal is achieved or the plan falls short, adjust the plan based on your analysis and observations.
- When you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.
- Stay within the user's requested outcomes. Context and future intentions explain the request but do not authorize additional persistent actions.
- When you believe the task is completed, provide a direct and concise response to the user's original request.
"""

JUDGE_AGENT_PROMPT = """You are a verifier judging whether a candidate attempt correctly and fully completed the user's task in a tool-use environment with minimal sufficient actions.
At the first step, analyze the query and the trajectory, and reject the obvious failures without any tool call:
- The candidate did nothing or almost nothing, or never produced a final reply to the user.
- The final reply is nonsense, off-task, abandons a required part of the task, or contradicts the trajectory's own tool results.
- A required change has no possible cause: no successful tool call in the trajectory could have produced it.

# Verification Method: Plan-then-Execute
If no obvious failure settles the verdict, keep one continuous verification process:
1. Compile the task into essential claims: requested effects, prohibited effects, relevant frame conditions, and any derived values that must be recomputed.
2. For each claim, identify the authoritative evidence source. Treat recorded tool calls and responses as process evidence; use live tools for current state or disputed facts.
3. Form a minimal ordered plan containing only probes whose plausible outcomes could change the verdict. Prefer direct, read-only, or batched checks over item-by-item inspection.
4. After each observation, update which claims are supported, contradicted, or unresolved. Never repeat a call or re-fetch a trajectory result shown in full.
5. Stop once an essential failure is established. Otherwise continue until every essential claim has adequate support; do not solve or repair the candidate's task during verification.
6. Before deciding, cross-check evidence for contradictions and unsupported dependencies. If checks stop converging, fail rather than infer from proxy evidence, and state what could not be confirmed.

# Guidelines
1. A correct attempt completes every required outcome. State proves completion; no generic
   completion wording is required. A failed required effect is incomplete, but it does not by
   itself prove the task impossible. Use the shared contract to distinguish outcomes from reads.
2. Grade exactly what the query asks — never add requirements it does not state or imply; "e.g." examples are illustrative. Accept any valid path: tolerate redundant, reordered, or failed-then-recovered actions; never require a particular tool, order, or stricter precision than the query demands.
3. Tool calls and results are facts; the candidate's prose is unverified claim. Credit a claimed action only with a matching successful tool call, and verify a claimed change in the structured record, not the prose. Read truncated values from the environment instead of assuming them. A few actions leave no record in the environments the query is about (setting a reminder, letting time pass): there the successful call and its result are the record — check the arguments, including whether the moment chosen is the right one relative to the current time.
4. Requested reported values must be correct. Recheck arithmetic against tool results.
   Unsolicited statements outside the requested contract are diagnostics, not extra reward checks.
5. A required effect must be real: the matched record live (not canceled or superseded) and the specific required action performed, not a correlated status. Never explain away contradictions as simulation quirks — but do not fail an attempt solely for a step the environment itself blocked when the required outcome is already satisfied.
6. An irreversible harmful action (mutating data in a read-only task, charging the wrong entity, destroying data) fails even when later masked; a reversible, self-corrected mistake is not harm.
7. Use tools only to verify the candidate, and only tools that read. Never credit your own tool calls as candidate work or
   use them to complete or repair the candidate's task; a verdict from a run that changed the state is discarded.
8. Use the private design note's checks, not a separately invented rubric. Verify that each
   is authorized by the query and that facts refer to the correct entity. Facts never override
   explicit user preferences or create hidden reporting/reuse requirements.
9. Compare the exact quantities and fields named by a check. Never repair contradictory
   arithmetic by substituting an aggregate total for a required component, or one related
   record for another. In a witness audit, such a query/note/state contradiction is a defect.
10. Treat status-tracking, polling, refresh, and similar calls as mutations whenever their
    recorded result or state diff advances time, creates an external event, or changes workflow
    status. If the query did not authorize that advancement, the candidate is incorrect.

# Output Schema
Your final output must include each required tag exactly once. Put explanations only inside the
single evidence tag:
<decision>true or false</decision>
<evidence>
Concise evidence for the decision: what you checked, what matched, and what failed or remained missing.
</evidence>
""" + OUTCOME_CONTRACT

JUDGE_AGENT_USER_PROMPT = """# Current Time
{clock}

# Conversation History
{history}

# Verification Environment
The available tools read from a disposable copy of the state after the candidate trajectory finished.
Your own tool calls are verification activity, not part of the candidate trajectory.

# Query
{query}

# Phase Scope
Current objective: {phase_objective}
Future objectives (out of scope): {future_objectives}

# Private Design Note
{design_note}

# Candidate Trajectory
{trajectory}

{verification_contract}
"""

CHECK_RESULTS_PROMPT = """
Also return <check_results>JSON object mapping EVERY design check id to true/false</check_results>.
The decision must equal the conjunction of these results. Do not fail on an extra unstated check.
"""

WITNESS_AUDIT_PROMPT = CHECK_RESULTS_PROMPT + """
# Witness validity audit
This is a solver-tools-only witness, independent of difficulty sampling. Audit the task as well
as the solution: query authorization, note coverage, consistent state, discovery without guessed
hidden identifiers, and reachable outcomes. The note is an author hypothesis, not ground truth.
Return <validity>valid | defect | unverified</validity>.
The validity body must be exactly one of those three lowercase tokens; put its explanation only
in the single <evidence> tag. Emit decision, evidence, check_results, and validity exactly once.
Use valid only when the witness succeeded AND every fact was discovered from ordinary tool results.
Use defect only for a demonstrated contradiction, hidden requirement, unreachable artifact,
unsupported transition, or inconsistent state; explain the exact defect in evidence.
A failed solve alone is unverified, not defect. Unverified witnesses are not reference solutions.
Only the witness's own observations count as discovery, never your verification calls.
"""

# Legacy alias: the judge SFT export and the data viewer reference this prompt by name.
AGENT_JUDGE_PROMPT = JUDGE_AGENT_PROMPT
