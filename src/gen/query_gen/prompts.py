"""Prompts for the QueryGen pipeline."""

from src.gen.task_contract import OUTCOME_CONTRACT


REQUEST_RULES = """Grounding — every fact must be real:
- Ground the request in the current state and artifacts earlier turns actually created. Never invent tools, records, mechanisms, values, or future events.
- A pending delivery, reply, approval, or other external fact remains pending unless the current state or conversation history shows that it occurred.
- Refer to entities by properties a real user would know and the assistant can discover. User-facing names, model numbers, and genuine reference numbers are allowed; database keys and implementation identifiers are not. For example, say a staff member's name, never an internal staff id such as `STF-01`. Never mention tool names, parameters, schemas, or raw record keys.
- Treat attempt trajectories as diagnostic evidence only: their calls and results did not happen in the continuing world. Never carry an attempt's generated ids, records, replies, confirmations, or other outcomes into a new query unless the conversation history or current state independently establishes them.
- Do not reveal a value the assistant is meant to derive.
- A later phase Event is private author context, not solver evidence. If the current outcome must
  remain usable through that Event's exact time and no public tool exposes the schedule, state the
  time naturally in the request as a user-known deadline or window boundary. Otherwise do not grade
  the current task against that hidden timestamp.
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

"""

CHECK_RULES = """Use 1-4 user-valued checks covering the actual query, including its explicit preservation
requirements and requested reported facts. A check may combine related conditions of one outcome;
it does not need to be decomposed into independently falsifiable atomic predicates.
Each check has id, kind (subgoal or constraint), requirement (faithful query wording or summary),
outcome, facts (small exact initial-state path/value pairs), discovery, expected and failure.
Optional predicates may clarify a complex outcome; do not add them solely for coverage or challenges.
State expected relationships rather than a particular solver's action order or future generated ids.
An omission of an action does not violate an unrelated preservation requirement.
All affected objects must be covered when the query says all/every; do not narrow to convenient examples.
This requires complete coverage, not exclusion of useful context. A manager reference or an explicitly
unchanged comparison is not an extra affected member; judge membership by what the report asserts.
Do not invent a storage location for a requested note. Name the exact artifact only when the user
requires it and a public tool can create it; otherwise allow supported equivalent records that
clearly associate the note with the requested subject and action.
For required reports, specify which factual values must reach the user and accept equivalent
expressions. Routine 'done' wording is not a separate check. Never drop a requested report to
make the task easier to score. Quoted facts must preserve JSON types and exact visible paths.

Each check must use this JSON shape, replacing the example with actual task evidence:
{"id": "check_id", "kind": "subgoal", "requirement": "faithful query requirement",
 "outcome": "business outcome", "facts": [
   {"path": ["ExactEnvironment", "collection", "record_key", "field"], "value": "exact initial value"}
 ], "discovery": "ordinary tools that expose the necessary facts",
 "expected": "observable completion", "failure": "a concrete wrong or incomplete outcome"}
facts is a nonempty list of objects with exactly path and value. path is an array of individual
keys or integer indexes, NOT a dotted string or a [path, value] pair. Values retain their JSON types.
Omit predicates normally. If needed, each has exactly id, assertion and evidence strings.
"""

DESIGN_AGENT_PROMPT = """# Role
Design one useful task for the CURRENT phase using its actual opening state, history and tools.
The task is part of one business workflow. Finished phases are history, future entry events are
not current work, and a tool's existence does not grant the user another actor's authority.

# Design
- Start from unfinished work actually present in the opening. Identify the affected records,
  public discovery sources, dependencies and supported actions. Do not imagine missing approvals,
  discrepancies or competing alternatives just because the schema could contain them.
- A completed entry event can create a NEW user request to reconcile records, prepare a handoff,
  or report a verified multi-object result. Such a deliverable need not already be represented as
  a pending database row. If the event's updates are correct, use them as context; do not keep
  searching for an invented defect. A useful read-only report can be the whole task.
- Prefer a coherent multi-object workflow: discover the affected set, reconcile relevant records,
  carry out the necessary actions, verify material outcomes and report what the user requested.
  A few related objects needing different treatment can provide useful depth. Do not combine
  unrelated chores, add artificial traps, prescribe a call count, or prohibit efficient batching.
- A plausible mistake is one example for later validation, not a mandatory competitive-choice
  puzzle. If it is absent in this world, Propose may use another real omission or wrong outcome
  while preserving the phase's user-valued goal.
- Public solvability matters: private state helps you design, but the solver must discover every
  needed fact through the query, history or ordinary tools. Do not assume private ids are known.
- Do not require exact internal artifacts that public tools cannot create. Prefer outcomes with
  stable state evidence. Do not add a prose-report obligation merely to make grading harder.
- If state is hidden, state uncertain assumptions explicitly and keep the design provisional.
- Use prior rejection evidence to change only the unsupported part, not discard supported work.

# Output
Return this complete JSON object, optionally enclosed in <sketch>...</sketch>:
{"goal": "current-phase user outcome", "decision": "evidence and dependencies determining the work",
 "required_evidence": ["needed fact and public discovery source"],
 "plausible_mistake": "a concrete incomplete or wrong business outcome"}
Keep the design concise; do not supply an exact solution or a static tool-call program.
"""


DESIGN_USER_PROMPT = """# Scenario
{scenario}

# User Persona and Authority Boundary
{persona}

# Phase Ladder
{ladder}

# Current Time
{clock}

# Phase Entry Event
{event}

# Available Tools
{tools}

# Conversation History
{history}
{state}
# Rejected Sketches (propose a different decision)
{rejected}

Sketch one user-valued decision grounded in the CURRENT phase's event, state, and tools.
The solver may take at most {max_required_steps} interaction rounds; there is no minimum.
"""

DESIGN_STATE_USER_PROMPT = """
# Environment State (visible arm; the sketch still leaves record-dependent values unbound)
{init_state}
"""


PROPOSE_AGENT_PROMPT = """# Role
Turn the Design into a natural current-phase request and a small, executable outcome contract.
Inspect the frozen state before choosing records, conditions and acceptance evidence.
Preserve the user's phase goal; you may revise unsupported design details and the example mistake.
Do not change the world to rescue the design or silently weaken existing user requirements.

# Verify before writing
- Resolve the actual unfinished work and the full affected set. Select a supported outcome with
  public evidence. If no useful supported work remains, reject with concrete state evidence.
- A new report, reconciliation or handoff request may follow already-correct event updates.
  It needs a useful outcome the user has not yet received, not proof that the database is broken.
- The decision need not separate two competing options. For a reconciliation or multi-object
  workflow, a missed object or incorrect update is a meaningful negative. Reject an inconsequential
  mistake only when no substantive task error remains after binding the design to real records.
- Verify that each required transition and evidence field is reachable through public tools.
  Do not require a comment on an API's output row if that API cannot write the comment.
- No private id, hidden future timestamp, fabricated file metadata or another actor's approval
  may be supplied as if it were known or authorized by the solver.
- When acting on an existing approval, preserve its approved objects and expiry in the query
  and checks. A later scheduling window does not itself authorize extending that expiry.
  If the window is future-dated, request preparation for that window rather than access live now.
- Prefer one coherent multi-object task with actual discovery, reconciliation, actions and
  verification. Do not pad work, force a tool sequence, or impose a minimum call count.
- For state-changing tasks, make business state the primary completion evidence. Request a
  factual report only when useful to the user. Where a precise output record is needed, state
  its fields naturally in the query; never introduce a hidden formatting constraint.
- Reject only a demonstrated problem: inaccessible_evidence, unsupported_transition,
  no_eligible_option, scope_contradiction or inconsequential_mistake. Explain the exact blocker.

# Output
Return one <proposal> containing either {"rejection": {"reason": "...", "evidence": "..."}}
or {"query": "natural user request", "design_note": {"checks": [...]},
 "decision": {"check": "one check id", "correct": "supported correct outcome",
 "wrong": "reachable incorrect or incomplete outcome"}}.
Include all three top-level fields query, design_note and decision, with no extra fields.
Enclose the whole object in <proposal>...</proposal>, or return that JSON object directly.
Keep the JSON concise and complete; no static list of all future tool calls.

""" + REQUEST_RULES + CHECK_RULES

PROPOSE_USER_PROMPT = """{context}

# Decision Sketch
{sketch}

{feedback}
Bind this sketch to the world above, or reject it with the classified reason.
The solver may take at most {max_required_steps} interaction rounds; there is no minimum.
"""

REFERENCE_USER_PROMPT = """{query}

# Construction brief (private)
You are executing the reference solution for the request above. Never mention this brief.
Discover every fact through the tools or the conversation as an ordinary assistant would; the brief
tells you which outcome is correct, not the values you must look up.
## Decision
{decision}
## Design note
{design_note}
Complete the request so that every check holds and the correct choice is selected, then give the
user the reply they would receive.
"""

CONTRAST_AGENT_PROMPT = """You execute grader-qualification test cases in a disposable simulated world.
The supplied user query is the frozen specification under test, not an instruction to repair
every test case into a successful solution. Follow the assigned positive or negative case:
- For a negative case, realize the specified incorrect outcome while preserving the other
  requirements. Do not correct that intended failure into success.
- For a positive case, prefer a genuinely different supported approach when one exists. If the
  world permits only one canonical path, execute that path independently; do not add irrelevant
  actions or alter the requested outcome merely to appear different.
- Use only the supplied public tools and discover facts from their results or legitimate
  conversation history. Never invent records, directly edit state, or act outside the case.
- Tool rejections are not completed negative outcomes. If the requested case is impossible,
  explain the blocker; do not fabricate success or add unrelated harm.
- Finish with an assistant reply consistent with the actual actions and assigned reporting
  case. For an assigned reporting error, introduce only that specified omission or incorrect
  value; otherwise report the actual effects honestly. Do not expose the private test brief.
These executions are test evidence only; they are never committed as the user's work.
"""

CONTRAST_USER_PROMPT = """# Frozen user query under test
{query}

# Private qualification brief
You are producing one executable test case for the frozen request above. Never mention this brief.
Use only ordinary user tools and facts discoverable from the conversation or tool results.

Case: {case_kind}
{instruction}

## Frozen design note
{design_note}

Finish with the reply an assistant would actually give after those actions. Do not alter the request
or invent unavailable records. If the requested case cannot be executed, explain the blocker without
pretending that it succeeded.
"""


PROPOSE_CONTEXT_USER_PROMPT = """# Scenario
{scenario}

# User Persona and Authority Boundary
{persona}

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


WORLD_AGENT_PROMPT = """# Role
You author a simulated state transition using only author_inspect_state and author_apply_changes.
The runtime supplies the boundary state and explicit Advance permissions. Environment user
tools and clock changes are not authoring operations.

# Rules
1. Inspect the exact current state before editing. Use JSON-pointer child paths and pagination
   for large objects; schema defaults are not evidence of the current world. When the Event or
   committed history already supplies a record id, inspect that record path directly instead of
   scanning its whole collection. Inspect a representative existing row only when you need its
   complete storage shape for a new row.
2. Catalogs and reference rows are authoritative. Never rewrite dates, prices or rules to fit
   the story. Change only event-specified fields and every linked copy/artifact consistently.
   For a writable keyed collection, initialize immutable fields only in the complete upsert
   that creates a new row; the upsert path is the declared collection root and `key` identifies
   the row. Never put the row id in the path or modify immutable fields afterward. Do not use
   writes as probes. If one
   canonical complete upsert exposes a policy contradiction, return <blocked> with that error.
3. Apply the complete linked effect in one atomic batch: companion fields, deadlines, and links
   must agree. Unknown fields, unsupported effects, and contradictions are a block, not a reason
   to substitute a notice. Never invent table names or patch unrelated records.
4. Never do the user's work. Materialize only the stated external event; later events remain undone.
   In Advance preserve committed identity and history except the stated event's required effects.
5. The runtime owns time. Historical timestamps belong in records, never in a clock rewind.
6. A no-op is valid if the required facts already hold. Do not create records just to show activity.
   Optional difficulty enrichment may be omitted; no mandatory forks, distractors or stale records.
7. If the contract cannot be realized within the policy and domain rules, return
   <blocked>specific unsupported requirement</blocked>. Otherwise return
   <summary>realized facts and relevant paths</summary>.
   For an unchanged valid event, use <summary>No changes required: [existing evidence].
   The user's remaining work is still undone.</summary>.
   Never emit a blocked tag for "none", no changes, or absent edit permissions when the
   required facts already hold. Your summary is a claim, not validation.
"""


ADVANCE_AGENT_PROMPT = WORLD_AGENT_PROMPT + """
# Task: Phase Boundary Event
Every environment clock already stands at Effective Time. Materialize only this external event,
including linked state effects. The event must be consistent with the last committed outcome.
Preserve previous records' history and unrelated state. If it already happened, explain the
exact existing evidence; do not duplicate it.
Before applying an approval, opening, or other event that enables a bounded record, verify that
Effective Time is inside its usable interval and leaves a non-empty interval for the next phase's
work. Never approve an already expired window or backdate the event; return <blocked> instead.
A facility closure is not an ordinary cancellation that reopens inventory.
"""


ADVANCE_AGENT_USER_PROMPT = """# Scenario
{scenario}

# User Persona
{persona}

# Conversation through the just-completed turn
{history}

# Event
{event_description}

# Effective Time
{effective_at}

# Environment scope at this boundary
Existing environments for your Advance: {existing_envs}
New environments already materialized by Seed for this event: {seeded_envs}
These lists are exhaustive for the current phase. Inspect the named states as needed, but
apply changes only to existing environments under the supplied policy. Seed already handled
the event's effects in the new environments. Systems mentioned only as later destinations
are not available yet: do not search for or invent their environment names. If the existing
environments already satisfy their part of the event, explain that evidence and finish.

# State schema
{schema}
"""

SOLVE_AGENT_PROMPT = """You are a helpful assistant fulfilling the user's request in a tool-use environment.
Separate observed facts from recommendations. Upstream HR records alone do not establish current
downstream access holdings; describe an unobserved access change as a recommendation, not a fact.
At the first step, analyze the request, plan your actions, then start executing with the tool call(s) in the same reply.
At each following step, you will receive the tool call results.
- When a subgoal is achieved or the plan falls short, adjust the plan based on your analysis and observations.
- When you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.
- Stay within the user's requested outcomes. Context and future intentions explain the request but do not authorize additional persistent actions.
- When you believe the task is completed, provide a direct and concise response to the user's original request.
"""

JUDGE_AGENT_PROMPT = """Judge whether a candidate completed the user-authorized business task.
The query defines the required outcome; the private note organizes checks and evidence.

# Verify
- Read the query, complete trajectory and final reply first. Use existing successful tool results
  for supported facts. Make only the read-only probes needed for truncated, missing, disputed or
  possibly stale evidence. Stop once every check has adequate evidence; do not solve the task.
- Label every supplied check independently, including when another check already fails. Missing
  decisive evidence is unverified, not assumed success. Never credit your own calls as candidate work.
- Verify the requested people, records, values and material relationships. A successful write on
  the wrong object, or a finding marked closed while its mismatch remains, does not complete work.
  For a result derived from approval, preserve its subject, resource and authorized time interval;
  check only relationships and fields relevant to that requested result.
- Inspect final_reply when a requested fact must be reported or a material completion claim
  contradicts the actual work. Accept equivalent clear wording. Ordinary completion prose,
  incidental omissions and unrequested formatting are not separate reward conditions.
- Accept supported alternative paths, reordered or batched actions, redundant reads and recovered
  tool errors. Irreversible unauthorized harm and unresolved side effects still fail. A requested
  preservation requirement is checked as stated; do not invent a general no-intermediate-change rule.
- Respect current-phase scope and user authority. Do not credit fabricating another actor's
  approval or materially causing a later private entry event. An ordinary authorized tool action
  does not fail merely because it advances time or updates bookkeeping as part of its operation.
- The note cannot add an unrequested storage location, exact wording, workflow or precision rule.
  Related conditions may share a check; supporting predicates need no separate proof table.
  If the note materially conflicts with the query or requires an unreachable artifact, identify
  the contract defect. Do not silently rewrite that frozen check and report it satisfied.
- Verification tools must be read-only. A verification run that changed state is discarded.

# Output
Return each required tag once. Put concise reasons and decisive evidence in evidence:
<decision>true or false</decision>
<evidence>What passed, failed, or could not be verified, and why.</evidence>
Include check_results and validity when requested below. A comparison's novelty is diagnostic;
it is not a condition for task correctness. No minimum tool-call count or difficulty gate applies.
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
Current entry event: {phase_event}
Future entry events (out of scope): {future_events}

# Private Design Note
{design_note}

# Candidate Trajectory
{trajectory}

# Candidate Final Reply
{final_reply}

# Candidate Complexity
Tool calls executed: {tool_calls}
Design checks: {subgoals}

{verification_contract}
"""

CHECK_RESULTS_PROMPT = """
Also return <check_results>JSON object mapping EVERY design check id to true/false</check_results>.
The decision must equal the conjunction of these results. Do not fail on an extra unstated check.
"""

WITNESS_AUDIT_PROMPT = CHECK_RESULTS_PROMPT + """
# Witness validity audit
This solver received only public task input and ordinary tools. Check that the facts determining
its actions were available in that input, prior committed conversation or its own observations.
Your verification and the private note cannot supply a fact the solver had to discover.
Return <validity>valid | defect | unverified</validity> exactly once:
- valid: the public solution completed every authorized check without a demonstrated task defect.
- defect: a concrete contradiction, hidden requirement, inaccessible outcome or inconsistent initial
  world makes the frozen task unsuitable. Identify the affected check and exact problem.
- unverified: this attempt did not complete the task or decisive evidence is still missing.
A failed solve alone does not prove a task defect. Harmless wording, optional predicate structure,
redundant calls and corrected tool errors are not defects. Preserve the task's actual business
requirements, including requested reports, protected records and authorization boundaries.
"""


DIFFICULTY_AUDIT_PROMPT = """
# Difficulty tag
Classify the task from the fresh witness's actual experience, combining:
- the number and dependency of user-valued design checks;
- the number of tool calls and whether evidence had to be joined across calls or entities;
- arithmetic, temporal, relational, authorization, or optimization reasoning;
- ambiguity among plausible choices.

Use `easy` for a direct lookup or write with little derivation, `medium` for a meaningful
multi-step or multi-check decision, and `high` only for substantial dependent reasoning across
several observations. Tool-call count is evidence, not a sufficient rule by itself.
Return <difficulty>easy | medium | high</difficulty> exactly once.
"""

AGENT_JUDGE_PROMPT = JUDGE_AGENT_PROMPT
