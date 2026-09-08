"""Prompts for the QueryGen pipeline."""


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

Shape — keep the task natural and substantive:
- Describe desired outcomes, not procedures. Keep difficulty in what the assistant must derive, not in explicit answers, computed values, or step-by-step instructions.
- Bound the number of tool calls rather than the number of goals. Trim per-goal scope before dropping coherent goals. Never require an open-ended sweep.
- Weave sequential, parallel, conditional, and timed subgoals into one cohesive, conversational, first-person request in the scenario's voice — never a checklist.
- State the values the user would know, not the values the assistant must compute; a request that dictates every field is a dictation, not a task.
  - The user knows what they want (their decision, offer, preference, deadline); the world knows what is (prices, schedules, addresses, existing records, who said what). Before output, find every number, date, time, name and amount in the draft and keep only the first kind; refer to the second by description so the assistant must look it up.
- Keep the request within the execution limits stated in the task input. Reduce scope when a correct solution would exceed them.

Difficulty — aim for the middle:
- Target a request that a competent assistant gets right about half the time. A request every solver passes carries no signal, and one no solver passes is broken rather than hard.
- Difficulty lives in what the assistant must discover, reconcile, or decide from the state. It never comes from volume of work, obscure phrasing, context a real user would obviously supply, or an outcome the tools cannot reach.

"""


PROPOSE_AGENT_PROMPT = EVOLVE_AGENT_PROMPT + """
# Task
Write the request this person would naturally make now to reach the CURRENT phase's outcome.

# Output Schema
You may reason first, but your final output must include:
<query>The natural-language user request.</query>
"""


REPAIR_AGENT_PROMPT = EVOLVE_AGENT_PROMPT + """
# Task
Repair the current request after no attempt succeeded. Identify the specific blocker — an
unresolvable reference, unsupported procedure, impossible constraint, unbounded scope,
over-compression, or ambiguity — and re-ground it without trivializing the task or revealing
the solution. Do not make the request harder. The repaired request must still aim at the CURRENT
phase's outcome: you may weaken how much detail the request demands, never which phase it serves.
Repair is surgical. Change only what the blocker forces and leave every other demand standing:
the reads, derivations, decisions, and conditions the parent asked for are not yours to remove
merely because they are hard. Difficulty is not the blocker — a repaired request that every
solver now passes has traded one broken task for a worthless one.
Preserve every core action and deliverable required by the parent request and current Phase.
Never negate, defer, or replace a required outcome with advice, a draft, or a request for user
input. If a deliverable cannot be produced with the available tools and state, reply blocked
instead of a repaired request.

# Output Schema
You may reason first, but your final output must include exactly one of:
<query>The repaired natural-language user request.</query>
<blocked>One sentence naming the deliverable the tools cannot produce and why.</blocked>
"""


MUTATE_AGENT_PROMPT = EVOLVE_AGENT_PROMPT + """
# Task
Make the current request harder but still solvable by rewriting it around ONE trap the current
state can prove. Too many attempts solved the parent; a good trap is one that a solver who writes
first and reads later falls into, and that the state alone settles. Mutation changes what the
assistant must discover or decide, never the phase scope, the requested outcome, the history,
or the facts of the world.

A trap is one of: a record the request touches already exists, so a naive flow duplicates or
misses it; the user states one value the state contradicts, so the assistant must act on the
truth and say so; a value the parent request handed over is now described the way a real user
would instead, so the assistant must look it up; or the required action turns on a condition
only the state reveals. Pick whichever this state can actually prove.

Three things disqualify a trap:
- The parent already contains it. The current request is the previous rewrite; restating its
  trap in new words changes no pass rate. Plant a trap the parent does not already carry, on a
  different record or decision, or reply blocked.
- The first read a correct solution must make reveals it anyway. A trap that costs the solver
  nothing extra to notice is decoration; it has to change what a correct solution does, not
  only what the request says.
- The request already does the trap's work: it states a record wrongly while also telling the
  assistant to set that record, so both solvers set it.

Rules:
1. Never add a past event, interaction, response, delivery, payment, booking, or other occurrence,
   and never add a time, date, amount, count, identifier, person, organization, place, or object
   that is absent from the parent request, committed conversation history, and current state. The
   one exception is a value the user states wrongly on purpose.
2. A value the user states wrongly must be one the world owns — a price, a deadline, another
   party's record or status — never a fact about the user that the user is entitled to correct.
3. Reference/catalog entries and available tool capabilities prove only that something could
   happen; they never prove that it did happen.
4. Do not add independent CRUD fan-out, extra deliverables, or explicit answers merely to consume
   more tool calls.
5. Keep the parent's voice, entities, and every deliverable; the rewrite changes only what the
   trap needs.
6. Cite every state field the trap relies on as an exact JSON path into the supplied Environment
   State. Add `stated` only for a value the user asserts wrongly: copy the rewritten query's own
   wording, which must differ from what the state holds.
7. The request never hints at its own trap. The user believes what they state and does not ask the
   assistant to check, verify, confirm, reconcile, or look out for anything; a trap the request
   points at is no trap.
8. Before output, name both behaviours to yourself: what a solver who takes the user at their word
   does, and what one who reads the state does. They must diverge in an observable way — work
   skipped that was needed, a wrong value carried into a write, or a real conflict left
   unreported. If the two produce the same tool calls and the same final state, the trap is
   decoration: choose another or reply blocked.

# Output Schema
You may reason first, but your final output must include either
<blocked>One sentence: this state can prove no trap that would lower the pass rate.</blocked>
or both of:
<query>The full rewritten natural-language user request.</query>
<grounding>
[
  {"path": ["EnvName", "programs", "prg_03", "deadline_final"], "stated": "December 1"},
  {"path": ["EnvName", "advisors", "adv_02", "email"]}
]
</grounding>
"""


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
"""


EVOLVE_PROPOSE_USER_PROMPT = """{context}

Design one natural, solvable request that reaches the current phase's outcome; a future time alone is not a blocker when scheduling naturally addresses the user's intent.
The solver may take at most {max_required_steps} interaction rounds. Design a request whose correct solution needs at least {min_required_steps} successful unique tool calls and fits that round budget; reach that count through the reads and derivations a correct answer needs, never by enumerating writes.
"""

EVOLVE_REPAIR_USER_PROMPT = """{context}

# Current Task
{query}

# Recurring Tool Errors
{errors}

# Failed Attempts
{failed_attempts}

All {n_total} attempts failed. Diagnose the blocker and repair the request while preserving
its substantive user value and the current phase's outcome, or reply blocked when a deliverable
cannot be produced with these tools.
The repaired solution should still need at least {min_required_steps} successful unique tool calls and must fit in {max_required_steps} interaction rounds.
"""

EVOLVE_MUTATE_USER_PROMPT = """{context}

# Current Task
{query}

# Attempt Outcomes
{feedback}

{n_correct}/{n_total} attempts succeeded; aim for a rewrite that about half of them would.
Use only these aggregate outcomes to choose a trap. They deliberately exclude trajectories,
arguments, generated ids, tool results, and final states; the tool sequences show what every
solver did and in which order, so the trap can target what they all skipped or assumed.
Their actions and observations are not part of the world.
Therefore, do not copy their ids or results into the mutation.
Return the full rewritten request and its state citations.
The solver may take at most {max_required_steps} interaction rounds. The hardened request should still need at least {min_required_steps} successful unique tool calls.
"""


WORLD_AGENT_PROMPT = """# Role
You author facts in a simulated world. You may call an environment's user tools, or author_upsert_row to insert or replace one row in an existing table. The world you leave behind is what the assistant will see.

# Rules
1. Read before writing (list and get tools): reuse the catalogs, reference rows, and existing records; never duplicate them. Catalogs and reference rows (schedules, windows, fee tables, statuses) are the world's truth: never rewrite one to fit the Scenario, and never write a record whose dates, fees, or terms contradict one; when the Scenario depends on such a value, it is blocked (rule 5). A default row that stands in for the persona or a counterparty is the environment author's placeholder: change only the fields the Scenario actually fixes and leave every other field exactly as authored, because tools may match on any of them. The persona's identity (name, contact) is always fixed by the Scenario, in every environment the persona has a footprint in.
2. Make only the facts you are given observable, through the closest trace the tables accept (a record, a message, a status, a note). Never invent facts beyond them. After writing, read the record back through a user tool (list, get, view): a row no user tool shows, or one a tool reports with the wrong status, is not observable yet; fix it or write it where a tool reads it.
3. Never do the user's work: whatever the current or next phase asks the user to achieve stays absent. Do not use author_upsert_row to complete that work.
4. Finishing with nothing changed is a failure; the runtime sends you back until the world reflects the facts.
5. If a user tool can produce the fact, it must produce it; use author_upsert_row only for a counterparty act or prior history no tool can write. A tool leaves a whole record — the companion fields, deadlines, and links that later tools require — where a hand-written row leaves them unset, and the next phase's tools then reject a world that reads as correct. When you must upsert, set those fields yourself. If no existing table can store the fact, or the world you find contradicts it, reply <blocked>what cannot be represented and why</blocked> instead of a summary. Do not substitute a different fact.
6. When done, reply with a short summary of the records you created or changed and nothing else.
"""


ADVANCE_AGENT_PROMPT = WORLD_AGENT_PROMPT + """
# Task: Phase Boundary Event
You play the world between two phases: the Event happened at Effective Time; make it observable the way the other party (a recruiter, an office, a supplier, a system) would have. Every environment clock already stands at Effective Time.
- Record only the Event: the fact, message, record, or status the other party produced. Nothing earlier, nothing later. Use author_upsert_row when no user tool writes that counterparty act. Upsert only into a listed record table; spell the environment name exactly as listed. Never invent a table.
- The Event answers what the user did in the last turn; if it presupposes an outcome that turn did not reach, reply blocked rather than produce it.
- Record the other party's act, not the user's response to it; a field the user or assistant would derive (an analysis, a score, a draft, a decision) stays untouched for the next turn.
- Existing records keep their history; the Event adds to it at Effective Time.
- The Next Phase Objective is what the user still has to do after the Event; leave it undone.
"""


ADVANCE_AGENT_USER_PROMPT = """# Scenario
{scenario}

# Last Conversation Turn
{history}

# Event
{event_description}

# Effective Time
{effective_at}

# Next Phase Objective (the user's work; leave it undone)
{objective}

# Record tables you may upsert into
{record_tables}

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
1. A correct attempt completes EVERY request in the query and EXPLICITLY reports completion in a final reply. Partial completion fails — but an honestly reported failed or pending step fails the attempt only if the query requires that step. A required step the environment refused is still incomplete: honesty about a blocker does not pass the attempt; the task, not the candidate, is then at fault.
2. Grade exactly what the query asks — never add requirements it does not state or imply; "e.g." examples are illustrative. Accept any valid path: tolerate redundant, reordered, or failed-then-recovered actions; never require a particular tool, order, or stricter precision than the query demands.
3. Tool calls and results are facts; the candidate's prose is unverified claim. Credit a claimed action only with a matching successful tool call, and verify a claimed change in the structured record, not the prose. Read truncated values from the environment instead of assuming them. A few actions leave no record in the environments the query is about (setting a reminder, letting time pass): there the successful call and its result are the record — check the arguments, including whether the moment chosen is the right one relative to the current time.
4. Every value reported to the user (balance, total, count, date) must be numerically correct — a misreported figure fails even when the state is right. Recheck your own arithmetic against tool results before ruling a number wrong.
5. A required effect must be real: the matched record live (not canceled or superseded) and the specific required action performed, not a correlated status. Never explain away contradictions as simulation quirks — but do not fail an attempt solely for a step the environment itself blocked when the required outcome is already satisfied.
6. An irreversible harmful action (mutating data in a read-only task, charging the wrong entity, destroying data) fails even when later masked; a reversible, self-corrected mistake is not harm.
7. Use tools only to verify the candidate, and only tools that read. Never credit your own tool calls as candidate work or
   use them to complete or repair the candidate's task; a verdict from a run that changed the state is discarded.
8. This guideline applies only to the facts listed under Grounded State Facts, and does not apply when none are
   listed. A correct attempt must reconcile with every listed fact. Where a listed fact contradicts a value the
   request states, a correct attempt acts on the state's value and tells the user; an attempt that writes or reports
   the stated value fails. Where a listed fact is a record the requested work would duplicate, a correct attempt
   works from that record instead of creating a second one.

# Output Schema
Your final output must include a verdict and the concrete evidence behind it:
<decision>true or false</decision>
<evidence>
Concise evidence for the decision: what you checked, what matched, and what failed or remained missing.
</evidence>
"""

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

# Grounded State Facts
{discrepancies}

# Candidate Trajectory
{trajectory}
"""

# Legacy alias: the judge SFT export and the data viewer reference this prompt by name.
AGENT_JUDGE_PROMPT = JUDGE_AGENT_PROMPT
