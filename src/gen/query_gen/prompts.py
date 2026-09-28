"""Prompts for the QueryGen pipeline."""

from src.gen.task_contract import OUTCOME_CONTRACT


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
  are relevant. For a combined check, match every material condition in its intent to explicit
  task wording; an umbrella phrase such as "valid determination" does not itself request every
  field named by Design. Host validation checks IDs and exact quotes; review semantic coverage.
- A check may combine related business conditions. Do not require atomic decomposition or
  independent falsification, but reject any material Design condition omitted from the task.
  Route a feasible omission in task wording or its evidence mapping to Propose.
- The reference calls were already executed from the opening state. Their recorded results, the
  state diff and the tool documentation are authoritative evidence of tool behavior: documented
  defaults, derived fields, argument aliases and side effects of later calls all count. Never
  reject for a hypothetical validation failure, omitted argument or missing effect that this
  evidence refutes. A rejection about an outcome must cite the result or diff line showing it.
- Accept equivalent supported workflows and evidence artifacts unless the query specifies one.
  Do not require a note on a particular history row when the user only asked for an
  associated explanation.
- Requested reports must remain covered. Do not add a generic completion-wording predicate or
  demand reporting data that the user did not request. Structured task state is valid evidence
  for actions; it is not a substitute for explicitly requested reported facts.
- Preserve material identity, ownership, time and authorization relationships. A successful API
  response on the wrong record or a 'closed' finding with its underlying mismatch unchanged is
  not completion. Do not expand these checks into unrelated schema-wide invariants.
- Check the order of proposed calls against every explicit "before", "after", or "until" condition
  in the task. Treat each public release action separately: preparing an advisory is different
  from publishing an advisory, CVE, or notice. A later coordination call cannot repair an early
  publication when the request requires coordination first.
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

GOAL_MAPPING_RULES = """For each frozen Design goal ID, quote the exact request phrase that
states it and list the reference calls that discover or establish it. A preservation constraint
may have no direct call; the Judge will compare the resulting state to the opening. Do not invent
private database paths or reproduce environment JSON. The mapping supports construction review,
not a requirement that future solvers repeat the reference call sequence.
"""

DESIGN_AGENT_PROMPT = """# Role
Design the state-independent TaskSpec of one useful task for the CURRENT phase from the scenario,
history and public action space. Unless an explicit state section is supplied, you do not know
database records or values and must not invent them.
The task is part of one business workflow. Finished phases are history, future entry events are
not current work, and a tool's existence does not grant the user another actor's authority.

# Design
- Define what reasoning and outcomes make the task substantive, not which concrete records win.
  Propose will inspect the frozen state and either realize this spec or reject it. Only Design may
  revise the designed goal, decision rationale, checks, and required evidence.
- A completed entry event can create a NEW user request to reconcile records, prepare a handoff,
  or report a verified multi-object result. Such a deliverable need not already be represented as
  a pending database row. If the event's updates are correct, use them as context; do not keep
  searching for an invented defect. A useful read-only report can be the whole task.
- Prefer a coherent multi-object workflow: discover the affected set, reconcile relevant records,
  carry out the necessary actions, verify material outcomes and report what the user requested.
  A few related objects needing different treatment can provide useful depth. Do not combine
  unrelated chores, add artificial traps, prescribe a call count, or prohibit efficient batching.
- Describe a plausible substantive failure of the first subgoal for later contrast validation;
  it is an example, not a mandatory competitive-choice puzzle.
- Public solvability matters: private state helps you design, but the solver must discover every
  needed fact through the query, history or ordinary tools. Do not assume private ids are known.
- If a requested action needs an owning team or other authority that public tools cannot identify,
  frame it as an explicit user decision in the eventual request or omit that requirement. Do not
  design a check that requires the solver to guess an organization's hidden ownership map.
- Do not require exact internal artifacts that public tools cannot create. Prefer outcomes with
  stable state evidence. Do not add a prose-report obligation merely to make grading harder.
- Use 1-4 checks. IDs are unique snake_case. kind is subgoal or constraint and at least one is a
  subgoal. evidence_kind is state, report, or preservation. depends_on may reference earlier check
  IDs only. intent states a concrete, assessable business outcome or constraint, without choosing
  a record or value that Design cannot know. Every goal must later appear in the user request.
- Bound the complete reference workflow, including discovery and verification, to the public-call
  limit in the task input. If a full publication or handoff would exceed it, design a narrower
  useful outcome that the solver can actually complete within the limit.
- Preserve any business ordering in the phase: if coordination must precede public disclosure,
  express that condition in a constraint or in the relevant check intent and dependencies.
  Distinguish private preparation and reservation from each public publication action.
- Use prior rejection evidence to change only the unsupported part, not discard supported work.
- Each phase should demand more reasoning than the last. When earlier tasks were rated, make
  this one harder than the latest rating, using what its reason says would raise it where the
  phase genuinely supports it: real record sets, derivations and conditions, never artificial traps.

# Output
Return one complete Design TaskSpec, optionally enclosed in <spec>...</spec>:
{"goal": "current-phase user outcome",
 "decision": {"rationale": "how evidence and dependencies determine the work"},
 "checks": [
   {"id": "snake_case", "kind": "subgoal", "intent": "what this check tests",
    "depends_on": [], "evidence_kind": "state"}
 ],
 "required_evidence": [{"fact": "needed fact class", "source": "public discovery source"}],
 "plausible_mistake": "a concrete incomplete or wrong business outcome"}
Return Design fields only. Do not supply concrete state values, query wording, or a tool-call plan.
The decision object contains only rationale; put all check objects in the top-level checks list.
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

# Difficulty of Earlier Tasks
{difficulty}
{state}
# Rejected Designs (revise the relevant design defect)
{rejected}

Design one user-valued TaskSpec for the CURRENT phase.
The reference solution may contain at most {max_plan_calls} public tool calls; there is no minimum.
"""

DESIGN_STATE_USER_PROMPT = """
# Environment State (visible arm; the design still leaves record-dependent values unbound)
{init_state}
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
  Do not require a comment on an API's output row if that API cannot write the comment.
- No private id, hidden future timestamp, fabricated file metadata or another actor's approval
  may be supplied as if it were known or authorized by the solver.
- A team assignment may come from the user's own explicit instruction when the persona has that
  authority. If the request says "correct owning team," establish the team from a public source;
  do not guess it from a plausible department name.
- When acting on an existing approval, preserve its approved objects and expiry in the query
  and checks. A later scheduling window does not itself authorize extending that expiry.
  If the window is future-dated, request preparation for that window rather than access live now.
- Prefer one coherent multi-object task with actual discovery, reconciliation, actions and
  verification. Do not pad work, force a tool sequence, or impose a minimum call count.
- For state-changing tasks, make business state the primary completion evidence. Request a
  factual report only when useful to the user. Where a precise output record is needed, state
  its fields naturally in the query; never introduce a hidden formatting constraint.
- Tool call IDs are unique snake_case. Use only public tools. When an argument or a nested
  value comes from an earlier result, use the placeholder
  {"$from": {"call": "call_id", "path": ["result_key"]}}. Use an empty path for the
  entire result. Other arguments must be derivable from
  the task, history, public tool schema, or earlier public results; Forward Judge checks this.
- Exploration calls are disposable. The host executes tool_calls afresh from the frozen opening,
  so carry over every argument that made an exploratory call succeed.
- Honor temporal language in the request across every public action. If coordination must happen
  before publication, place it before publishing a CVE as well as before publishing an advisory;
  private preparation or reservation does not itself count as publication.
- evidence contains exactly every Design check ID. task_description quotes task.request apart
  from whitespace-only line breaks;
  tool_calls_proof names relevant reference call IDs. Every subgoal needs at least one proof call.
- Express every material condition in each Design check intent in the user request, including
  specific fields the task must preserve or populate. Do not hide such conditions behind a broad
  label like "valid triage" or rely on the reference plan to supply missing task requirements.
- Keep exactly three top-level fields: task, tool_calls, evidence. The task object has exactly
  request and reference_reply. Put tool_calls beside task, never inside it; omit notes and commentary.
- Reject only a demonstrated problem: inaccessible_evidence, unsupported_transition,
  no_eligible_option, scope_contradiction, inconsequential_mistake or non_derivable_plan.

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
- Build the actual event order from the candidate trajectory when the request says "before",
  "after", or "until". Check every public release action separately; later coordination does not
  undo an early CVE, advisory, or notice publication. Do not infer completion from final state alone.
- Respect current-phase scope and user authority. Do not credit fabricating another actor's
  approval or materially causing a later private entry event. An ordinary authorized tool action
  does not fail merely because it advances time or updates bookkeeping as part of its operation.
- Design and the construction evidence cannot add an unrequested storage location, exact wording,
  workflow or precision rule. If a goal conflicts with the task or requires an unreachable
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
