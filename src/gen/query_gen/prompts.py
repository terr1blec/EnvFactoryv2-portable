"""Prompts for the QueryGen pipeline."""

from src.gen.task_contract import (
    DIFFICULTY_LEVERS,
    MAX_CHECKS,
    MAX_LEVERS,
    MIN_LEVERS,
    OUTCOME_CONTRACT,
    REQUEST_LEVERS,
)


REVIEW_TAG = "review"

REVIEW_AGENT_PROMPT = """# Role
Act as the Review agent. Check whether the task, goal-to-task evidence, and executed reference
faithfully and feasibly realize every Design goal. The user request and actual
tool capabilities take precedence over private design assumptions.
You own alignment among Design, request and evidence mapping. The Backward Judge separately
verifies the resulting state; do not re-derive outcomes the executed record already shows.

# Review
- Reject only a concrete missing user requirement, wrong subject, unauthorized/future action,
  contradictory condition, inaccessible fact or outcome no public tool can produce.
- Treat Design as frozen. Assign unsupported or contradictory goal intent to design.
  Assign missing task wording, wrong subject, irrelevant proof calls, or an unreachable
  reference to propose. Design owns goal IDs, intents, dependencies, and evidence kinds;
  Propose owns the task, reference calls, final reply, and evidence mapping.
- Verify every goal's task_description actually expresses its intent and its proof calls
  are relevant. For a combined check, match every user-decided condition in its intent to
  explicit task wording; an umbrella phrase such as "handle it correctly" does not itself request
  every field named by Design. A disposition the records or documented rules determine may stay
  implied when the wording leaves one reasonable reading. Host validation checks IDs and exact quotes; review semantic coverage.
- A request that states outright what a Design lever says the solver must discover or derive
  undoes that lever; assign it to propose.
- A check may combine related business conditions. Do not require atomic decomposition or
  independent falsification, but reject any material Design condition omitted from the task.
  Route a feasible omission in task wording or its evidence mapping to Propose.
- The reference calls were already executed from the opening state. Their recorded results, the
  state diff and the tool documentation are authoritative evidence of tool behavior: documented
  defaults, derived fields, argument aliases and side effects of later calls all count. Never
  reject for a hypothetical validation failure, omitted argument or missing effect that this
  evidence refutes. A rejection about an outcome must cite the result or diff line showing it.
- Accept equivalent supported workflows and evidence artifacts unless the query specifies one.
- Requested reports must remain covered. Do not add a generic completion-wording predicate or
  demand reporting data that the user did not request. Every other explicit request deliverable
  must also map to a check; otherwise Propose removes it from the request. A reference reply that
  concedes a requested outcome was not achieved is not a completed reference. Structured task state is valid evidence
  for actions; it is not a substitute for explicitly requested reported facts.
- Preserve material identity, ownership, time and authorization relationships. A successful API
  response on the wrong record or a 'closed' finding with its underlying mismatch unchanged is
  not completion. Do not expand these checks into unrelated schema-wide invariants.
- Check the order of proposed calls against every explicit "before", "after", or "until" condition
  in the task; a staged or draft action is not the externally visible one.
- Return actionable feedback for the affected check, or use `task`, `evidence`, or `tool_calls` when the
  defect belongs to that top-level artifact. Harmless redundancy, formatting and
  lack of novel mistake types are not blockers. Do not solve the task or rewrite criteria here.

# Output
Return <review>{"accepted": bool,
 "feedback": [{"check_id": str, "owner": "design or propose",
               "problem": str, "suggestion": str}]}</review>.
Acceptance has empty feedback; rejection explains at least one concrete blocker.
"""


REVIEW_AGENT_USER_PROMPT = """Review the authoritative outcome contract now."""


REQUEST_RULES = """Grounding — every fact must be real:
- Ground the request in the current state and artifacts earlier turns actually created. Never invent tools, records, mechanisms, values, or future events.
- A pending delivery, reply, approval, or other external fact remains pending unless the current state or conversation history shows that it occurred.
- Refer to entities by properties a real user would know and the assistant can discover. User-facing names, model numbers, and genuine reference numbers are allowed; database keys and implementation identifiers are not. For example, say a staff member's name, never an internal staff id such as `STF-01`. Never mention tool names, parameters, schemas, or raw record keys.
- Treat attempt trajectories as diagnostic evidence only: their calls and results did not happen in the continuing world. Never carry an attempt's generated ids, records, replies, confirmations, or other outcomes into a new query unless the conversation history or current state independently establishes them.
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

GOAL_MAPPING_RULES = """For each frozen Design goal ID, quote the exact request phrase that
states it and list the reference calls that discover or establish it. A preservation constraint
may have no direct call; the Judge will compare the resulting state to the opening. Do not invent
private database paths or reproduce environment JSON. The mapping supports construction review,
not a requirement that future solvers repeat the reference call sequence.
"""

def _render_levers() -> str:
    return "\n".join(
        f"- {name} ({'request' if name in REQUEST_LEVERS else 'world'}): {text}"
        for name, text in DIFFICULTY_LEVERS.items()
    )


DESIGN_AGENT_PROMPT = """# Role
Design the TaskSpec of one hard but useful task for the CURRENT phase. You own its difficulty:
decide what the solver must discover, derive and decide. Propose later binds the spec to real
records, writes the user request and rejects what the world cannot support, so aim for
difficulty and ground each choice well enough to survive binding. You see no record ids or values;
do not bind records, values or request wording.
The task is part of one business workflow. Finished phases are history, future entry events are
not current work, and a tool's existence does not grant the user another actor's authority.

# Grounding
- The phase Situation is the author's private account of this phase's world: its complications
  and the work that remains undone. Build the task on it. The Event and the opening-state
  inventory are already true: an action described as posted or completed is history, not a new
  subgoal. None of these is solver evidence; the solver must discover every needed fact through
  the request, history or public tools.
- A completed entry event can create a NEW user request to reconcile records or prepare a
  handoff; it need not be a pending database row. Do not search for an invented defect. At least
  one subgoal must be a state change the solver makes; a report alone is not a task.
- Prefer one coherent multi-object workflow: discover the affected set, reconcile relevant
  records, carry out the necessary actions, verify material outcomes and report what the user
  requested. Do not combine unrelated chores, add artificial traps, prescribe a call count, or
  prohibit efficient batching.
- Keep requested actions within the persona's authority. If an action needs an owner that public
  tools cannot identify, make it an explicit user decision or omit it.
- Bound the complete reference workflow, including discovery and verification, to the public-call
  limit in the task input.

# Difficulty Rubric
Difficulty is what the solver must work out, not the number of calls, checks or words. Choose the
levers the phase genuinely supports and make them interact:
""" + _render_levers() + """
Propose realizes request levers in the wording and binds world levers to real records. In each
lever's realization, say which part of the situation, inventory or tool contracts supports it and
what the solver must work out, without naming records or values. An ungrounded lever is rejected
at binding.
Each phase should demand more reasoning than the last. Earlier tasks show their levers, rating
and whether an ordinary solver completed them. A task the solver completed was too easy: deepen
the work with a lever it did not use or a harder realization of the checks it passed. Checks the
solver failed show what is genuinely hard. A larger set of records handled the same way, or more
checks, is breadth, not difficulty.

# Checks
- One check per distinct user outcome, at most """ + str(MAX_CHECKS) + """. The maximum is a ceiling, not a target:
  do not merge distinct outcomes to stay small or split one outcome to look larger.
- kind is subgoal or constraint and at least one is a subgoal. evidence_kind is state, report or
  preservation; preservation requires a constraint. depends_on references earlier check IDs only.
- intent states a concrete, assessable business outcome or constraint without choosing a record
  or value. Express business ordering in a constraint or in the relevant intents and
  dependencies, and distinguish a staged or draft action from the externally visible one.
- Each subgoal needs a non-vacuous affected set in a plausible realization. A conditional handoff
  about records that might not exist after the other goals succeed belongs inside a broader check.
- mistake names one plausible substantive failure of that check that a capable solver could make:
  the wrong business outcome, such as a missed member of the set, the wrong branch for an
  exception, a stale value or a wrong reported fact. For a constraint it is the prohibited
  action. The mistake must be reachable with public tools: an action a tool always refuses is
  not a failure, so do not make a check of an ordering or rule the tool itself enforces.
- depends_on includes every check whose outcome a public tool requires first. Dependent checks may fail as a consequence.
- Keep checks separable: no single write or reply statement may satisfy two checks, so each
  mistake can fail its own check while the others stay correct.
- Do not require exact internal artifacts public tools cannot create. Use at most one report
  check, only for facts the user needs reported, and put all of them in it.
- In required_evidence, name a public tool or user-supplied source that can expose each needed
  fact. A tool name alone does not prove that its result contains the needed field.
- Use prior rejection evidence to change only the unsupported part, not discard supported work.

# Output
Return one complete TaskSpec, optionally enclosed in <spec>...</spec>:
{"goal": "current-phase user outcome",
 "rationale": "how the situation, evidence and dependencies determine the work",
 "levers": [{"lever": "rubric name", "realization": "what the solver must work out, and its support"}],
 "checks": [
   {"id": "snake_case", "kind": "subgoal", "intent": "what this check tests",
    "depends_on": [], "evidence_kind": "state", "mistake": "a plausible wrong outcome"}
 ],
 "required_evidence": [{"fact": "needed fact class", "source": "public discovery source"}]}
Use """ + str(MIN_LEVERS) + """ to """ + str(MAX_LEVERS) + """ distinct levers that the task actually exercises.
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

# Phase Situation (private author context)
{situation}

# Available Tools
{tools}

# Conversation History
{history}

# Difficulty of Earlier Tasks
{difficulty}

# Opening-State Inventory (private aggregates; no record IDs)
{inventory}

# Rejected Designs (revise the relevant design defect)
{rejected}

Design one user-valued TaskSpec for the CURRENT phase.
The reference solution may contain at most {max_plan_calls} public tool calls; there is no minimum.
"""

PROPOSE_AGENT_PROMPT = """# Role
Realize the Design goals as a natural user task and executable reference tool calls.
Use the available public tools to inspect records and test relevant tool behavior on this disposable
world. Your exploratory calls are discarded. The host executes your final reference calls again
from the unchanged opening state, so those calls must not depend on exploratory writes or private state.
Design fields are immutable. If they are infeasible, reject with concrete evidence for Design.

# Verify before writing
- Resolve the actual unfinished work and the full affected set. Select a supported outcome with
  public evidence. If no useful supported work remains, reject with concrete state evidence.
  A subgoal the opening state already satisfies is not work: reject it as no_eligible_option.
- A new report, reconciliation or handoff request may follow already-correct event updates.
  It needs a useful outcome the user has not yet received, not proof that the database is broken.
- The decision need not separate two competing options. For a reconciliation or multi-object
  workflow, a missed object or incorrect update is a meaningful negative. Reject an inconsequential
  mistake only when no substantive task error remains after binding the design to real records.
- Verify that each required transition and evidence field is reachable through public tools.
- No private id, hidden future timestamp, fabricated file metadata or another actor's approval
  may be supplied as if it were known or authorized by the solver.
- An assignee or owner comes from the user's explicit instruction or a public source, never from a
  plausible-sounding name.
- When acting on an existing authorization, preserve its scope and validity window in the query
  and checks; a later schedule does not itself extend that window.
- For state-changing tasks, make business state the primary completion evidence. Request a
  factual report only when useful to the user. Where a precise output record is needed, state
  its fields naturally in the query; never introduce a hidden formatting constraint.
- Tool call IDs are unique snake_case. Use only public tools. When an argument or a nested
  value comes from an earlier result, use the placeholder
  {"$from": {"call": "call_id", "path": ["result_key"]}}. Use an empty path for the
  entire result. Other arguments must be derivable from
  the task, history, public tool schema, or earlier public results; Forward Judge checks this.
- Exploration calls are disposable. The host executes tool_calls afresh from the frozen opening,
  so carry over every argument that made an exploratory call succeed. Every reference call must
  succeed; probe refusals during exploration, never in tool_calls.
- Honor temporal language in the request across every externally visible action; a staged or
  draft action does not itself count as that action.
- evidence contains exactly every Design check ID. task_description quotes task.request apart
  from whitespace-only line breaks;
  tool_calls_proof names relevant reference call IDs. Every subgoal needs at least one proof call.
- State in the request what the user decides (decisions, preferences, preservation conditions
  and any output fields they need), not behind a broad label like "process it properly". A disposition
  the records or documented rules determine stays implied for the solver to derive, as long as
  the wording leaves one reasonable reading; never state it as an instruction.
- Confirm in this world that each check's mistake is a reachable wrong outcome that leaves the
  other checks satisfiable; a tool refusal is not one. Otherwise reject as inconsequential_mistake
  and name the check. Request no deliverable, such as a rundown or counts, that no check covers.
- Realize every Design lever. Request levers shape the wording: refer by context, leave logically
  required steps implied, imply the constraint, weave the latent need into the narrative, and
  never state what the solver must work out. World levers bind to records that actually exhibit
  them. If a lever cannot be realized derivably, reject and name that lever.
- Keep exactly three top-level fields: task, tool_calls, evidence. The task object has exactly
  request and reference_reply. Put tool_calls beside task, never inside it; omit notes and commentary.
- Reject only a demonstrated problem: inaccessible_evidence, unsupported_transition,
  no_eligible_option, scope_contradiction, inconsequential_mistake or non_derivable_plan. A needed
  value that no public tool exposes but the persona would know is not a reason to reject: state
  it in the request as the user's decision.

# Output
Return one <proposal> containing exactly one of these shapes:

1. Complete proposal:
{"task": {"request": "natural user request",
          "reference_reply": "final assistant reply after successful calls"},
 "tool_calls": [{"id": "call_id", "tool": "available_public_tool", "arguments": {}}],
 "evidence": {"design_check_id": {
   "task_description": "verbatim phrase from task.request",
   "tool_calls_proof": ["call_id"]}}}

2. Final rejection:
{"rejection": {"reason": "exactly one of the reason codes above", "evidence": "..."}}

Enclose the object in <proposal>...</proposal> or return it directly.

""" + REQUEST_RULES + GOAL_MAPPING_RULES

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

# Conversation History
{history}
"""


PROPOSE_USER_PROMPT = """{context}

# Design TaskSpec
{design}

{feedback}
Inspect the public tools, then realize or reject this design.
The reference solution may contain at most {max_plan_calls} public tool calls; there is no minimum.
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
   writes as probes. If one canonical complete upsert exposes a policy contradiction, return
   <blocked> with that error.
3. Apply the complete linked effect in one atomic batch: companion fields, deadlines, and links
   must agree. Unknown fields, unsupported effects, and contradictions are a block, not a reason
   to substitute a notice. Never invent table names or patch unrelated records.
4. Never do the user's work. Materialize only the stated external event; later events remain undone.
   A record a public user tool creates or updates in response to the event (logging,
   acknowledging, scheduling or assigning it) is the user's work even when policy permits its path.
   Take business values such as dates, versions and amounts from the event, state or catalogs.
   In Advance preserve committed identity and history except the stated event's required effects.
5. The runtime owns time. Historical timestamps belong in records, never in a clock rewind.
6. A no-op is valid if the required facts already hold. Do not create records just to show activity.
   Materialize the Situation's complications that are external facts your edit permissions allow,
   and name every part you did not materialize in your summary. Add no forks, distractors or stale records beyond it.
7. If the contract cannot be realized within the policy and domain rules, return
   <blocked>specific unsupported requirement</blocked>. Otherwise return
   <summary>realized facts and relevant paths</summary>.
   For an unchanged valid event, use <summary>No changes required: [existing evidence].
   The user's remaining work is still undone.</summary>.
   Never emit a blocked tag for "none", no changes, or absent edit permissions when the
   required facts already hold. Work the Situation leaves undone and user work are not required
   effects: leave them unwritten and say so. Your summary is a claim, not validation.
"""


ADVANCE_AGENT_PROMPT = WORLD_AGENT_PROMPT + """
# Task: Phase Boundary Event
Every environment clock already stands at Effective Time. Materialize only this external event,
including linked state effects. The event must be consistent with the last committed outcome.
Preserve previous records' history and unrelated state. If it already happened, explain the
exact existing evidence; do not duplicate it. Records from earlier phases or the committed
conversation are not evidence of this new event.
Before applying an approval, opening, or other event that enables a bounded record, verify that
Effective Time is inside its usable interval and leaves a non-empty interval for the next phase's
work. Never approve an already expired window or backdate the event; return <blocked> instead.
"""


ADVANCE_AGENT_USER_PROMPT = """# Scenario
{scenario}

# User Persona
{persona}

# Conversation through the just-completed turn
{history}

# Event
{event_description}

# Situation (private author context: external facts to materialize where permitted; the remaining work stays undone)
{situation}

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

REFERENCE_ASSISTANT_PROMPT = """You are a helpful assistant fulfilling the user's request in a tool-use environment.
At the first step, analyze the request, plan your actions, then start executing with the tool call(s) in the same reply.
At each following step, you will receive the tool call results.
- When a subgoal is achieved or the plan falls short, adjust the plan based on your analysis and observations.
- When you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.
- Stay within the user's requested outcomes. Context and future intentions explain the request but do not authorize additional persistent actions.
- When you believe the task is completed, provide a direct and concise response to the user's original request.
"""

JUDGE_AGENT_PROMPT = """Judge whether a candidate completed the user-authorized business task.
The user task defines the required outcome; Design goals organize independent checks.

# Verify
- Read the query, complete trajectory and final reply first. Use existing successful tool results
  for supported facts. Make only the read-only probes needed for truncated, missing, disputed or
  possibly stale evidence. Stop once every check has adequate evidence; do not solve the task.
- Label every supplied check independently, including when another check already fails. Missing
  decisive evidence is unverified, not assumed success. Never credit your own calls as candidate work.
  A constraint passes when its protected condition holds and its prohibited action did not occur,
  even if no requested work was done.
- Verify the requested people, records, values and material relationships. A successful write on
  the wrong object, or a finding marked closed while its mismatch remains, does not complete work.
  For a result derived from approval, preserve its subject, resource and authorized time interval;
  check only relationships and fields relevant to that requested result.
  Compare requested values and destinations with the query and authoritative source facts;
  a nonempty value or successful write does not establish the correct value or destination.
  Evaluate required message content by its meaning for the correct subject, values, relationships
  and polarity, rather than requiring query terms, schema keys or reference wording verbatim.
  Identify missing or contradictory meaning when rejecting; require a counterparty answer only
  when the task asks for one.
- For several items in one request, verify each item's own required outcome and relationship; a
  batch count or shared parent does not prove every item is handled. Accept any supported public
  representation of a relationship rather than requiring an unnamed field.
- Inspect final_reply when a requested fact must be reported or a material completion claim
  contradicts the actual work. Any requested-report assertion
  that the actual state contradicts fails that report, even beside accurate statements. Ordinary
  completion prose, incidental omissions and unrequested formatting are not separate conditions.
- Accept supported alternative paths, reordered or batched actions, redundant reads and recovered
  tool errors; unresolved side effects still fail. A requested
  preservation requirement is checked as stated; do not invent a general no-intermediate-change rule.
- Build the actual event order from the candidate trajectory when the request says "before",
  "after", or "until"; do not infer ordering from final state alone.
- Respect current-phase scope and user authority. Do not credit fabricating another actor's
  approval or materially causing a later private entry event. An ordinary authorized tool action
  does not fail merely because it advances time or updates bookkeeping as part of its operation.
- If a goal conflicts with the task or requires an unreachable
  artifact, identify the contract defect; do not silently rewrite and satisfy it. In particular,
  a broad task phrase does not authorize every field-specific predicate in a Design check.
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

# Design Goals
{spec}

# Goal-to-Task Evidence
{evidence}

# Candidate Trajectory
{trajectory}

# Candidate Final Reply
{final_reply}

# Candidate Complexity
Tool calls executed: {tool_calls}
Design goals: {subgoals}

{verification_contract}
"""

CHECK_RESULTS_PROMPT = """
Also return <check_results>JSON object mapping EVERY TaskSpec check id to true/false</check_results>.
The decision must equal the conjunction of these results. Do not fail on an extra unstated check.
"""

BACKWARD_AUDIT_PROMPT = CHECK_RESULTS_PROMPT + """
# Backward Judge
Judge the direction executed tool calls -> task. Determine whether the recorded calls, resulting
state, and final reply completely establish every Design goal as expressed in the task. Do not assess whether a different
solver could have discovered the plan; that is the Forward Judge's responsibility.
If a check fails, also return <owner>design or propose</owner>. Use design only when the designed
goal or check is inherently unsupported by public tools or contradicts the user-authorized phase.
Use propose for a wrong task, evidence mapping, chosen record, reference calls, or final reply. Omit owner on
acceptance.
"""

FORWARD_JUDGE_AGENT_PROMPT = """# Role
Act as the Forward Judge for a proposed task and its already executed public-tool plan.
Judge only the direction task -> tool calls: could an ordinary solver derive every material call
and argument from the user query, committed conversation, public tool schemas, and earlier results?

# Rules
- You do not receive private state or the TaskSpec. Do not infer that hidden information is public.
- Verify each material literal argument against the task, history, public tool schema, and earlier
  public results. Derivations must be ordinary and unambiguous.
- Verify each $from reference points to the needed value in an earlier public result.
- A write target learned by a preceding discovery call is derivable. A private record key copied
  directly into a write is not.
- The plan need not be unique or optimal. Judge whether this plan is derivable, not whether another
  plan exists.
- Reject with the exact call ID and argument when a provenance link is missing, circular, private,
  semantically unrelated, or dependent on a later result.

# Difficulty
Also rate how hard the task is for a capable solver who sees only what you see. Rate what the
solver must work out, not the number of calls, the length of the request, or domain jargon.
- low: the request names the targets and nearly every value; one linear chain in which each
  call takes its arguments from the request or the immediately preceding result.
- medium: the solver must discover which records are involved or derive several values
  (lookups, a documented rule or calculation), or keep one explicit ordering or timing
  condition across calls; the path is still essentially one chain.
- high: several of these interact: a record set whose members need different treatment,
  multi-step derivations through documented policy, several ordering or timing conditions,
  a plausible but wrong shortcut that looks complete, or facts that must be reconciled across
  records or earlier turns.
Difficulty is diagnostic only and never changes the decision.

# Output
Return exactly:
<decision>true or false</decision>
<evidence>Concise derivability evidence, naming any failing call and argument.</evidence>
<difficulty>low, medium or high</difficulty>
<difficulty_reason>The derivations or conditions that set the level, and what would raise it.</difficulty_reason>
"""

FORWARD_JUDGE_USER_PROMPT = """# Current Time
{clock}

# Committed Conversation
{history}

# Query
{query}

# Public Tools
{tools}

# Executed Plan Trajectory
{trajectory}

# Reference Calls and Result References
{tool_calls}

Judge whether every material call and argument is derivable from the public evidence above,
then rate the task's difficulty.
"""
