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

CHECK_RULES = """The note covers ALL required outcomes and explicit prohibitions, including requested reported values.
Use 1-4 independent checks total so every obligation can receive focused contrast coverage;
consolidate correlated attributes, not independent deliverables.
Before returning, test each proposed check: its stated failure must be reachable while every
other check remains true. If failing one necessarily prevents another, merge them. In particular,
an upstream decision, the downstream lifecycle result it controls, and a report requested only
after that result (for example, "once approved") are one outcome, not separate checks.
Likewise, merge an entity's existence or live status with checks about attributes that only have
meaning on that successful entity. Keep a report separate only when it can be truthfully correct
even if the action check fails; a confirmation or generated reference for that required action is
otherwise part of the action check.
When an action is required under a window, session, approval, or other governing record, include
the action's persisted relationship to that record in the same check; the governing record's mere
existence is not an independent outcome. Likewise, a finding recorded as applied because an action
occurred belongs in the same check as that action.
Respect the exact transition performed by one workflow step. In a multi-level approval, recording
the current approver's decision does not imply that the item, request, grant, or handoff reached its
final approved state. Require a downstream status only when the query requests it and the available
tool contract guarantees that this step produces it; otherwise grade only the decision actually
authorized.
Conversely, when the selected decision deterministically resolves or cancels linked workflow rows,
include those exact positive terminal values and the absence/presence of generated events needed to
distinguish a coherent transition from a hand-edited target row. If the user requires a persisted
reason or comment, its predicate must test the requested reason, not only non-emptiness or length.
When the request says to reconcile, remediate, clear, or close a finding, preserve the finding's
actual variance predicate in the expected outcome. A decision flag or closed status alone is not
remediation: the underlying mismatch must be removed, or the query must explicitly authorize
accepting or waiving that mismatch and the resulting record must preserve that disposition.
For example, an earliest eligible booking includes its date restrictions, exam, center, and
any requested confirmation of that booking in the same check. Preserve every requested
condition inside the consolidated check. A failure must be a reachable incorrect outcome,
not a rejected tool argument followed by successful recovery. Do not require a particular
discovery call when another supported route proves the same authorized outcome.
`kind` must be `subgoal` for a requested action or report, or `constraint` for an explicit
prohibition or preservation requirement.
An independent prohibition constraint describes only the forbidden effect. Do not repeat the
positive subgoal as a prerequisite inside it: for example, "do not deliver anywhere else" remains
true when the required delivery is missing, while the delivery subgoal fails. If the prohibition
has no meaning unless the positive outcome exists, merge both into one check instead.
Each check quotes the query that authorizes it, cites exact initial-state paths AND values, describes
discovery through user tools, gives the expected result/relationship, names a concrete wrong outcome,
and lists the atomic predicates required to prove the outcome.
Each predicate has a stable snake_case id, one falsifiable assertion, and the structured evidence
or complete relationship join that proves it. Keep predicates inside their user-valued check:
they are implementation obligations, not separate reward items. Every independently breakable
condition in expected must have a predicate; do not hide a material condition only in prose.
Do not add a standalone existence predicate when every material predicate already requires that
same record. Removing the record would necessarily falsify them together, so the existence
predicate is redundant and cannot receive an isolated executable challenge.
For universal scope such as all, every, or nothing remaining, enumerate every affected initial record
and resource kind in the facts and expected outcome; do not silently narrow the check to examples.
The `requirement` value must be one exact contiguous substring copied from `query`, with its wording
and punctuation unchanged; do not summarize or splice separate phrases.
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
"""

SKETCH_AGENT_PROMPT = """# Role
Design one task idea for the CURRENT phase, not the finished user request or a solution.
Use the scenario for motivation and scope, and public tools for supported actions and discovery.
You normally cannot see the database. Bind will inspect the frozen world, select actual records,
write the request and its checks, and execute a reference solution. Do not try to solve an unseen
world or prove that it contains a particular alternative.

# Design a meaningful dependency
- Start with the phase's outcome. Add one coherent reasoning dependency: discover evidence, derive
  a condition or value, then use it to decide what to do. Explain WHY the evidence affects the action.
  Comparing total costs, reconciling linked records, or applying a relative date constraint can be
  useful when the listed tools support them. More calls alone do not make a task harder.
- Describe a user-level choice, not whether to pass a tool parameter or perform an extra read.
  Shorter supported solutions remain valid. No mandated call sequence or hidden obligation.
- Propose one plausible wrong outcome from ignoring or misapplying the dependency. Its existence is
  a hypothesis for Bind to verify, not a fact about the database. Do not assert that a same-day seat,
  a later option, a conflicting record, or an invalid offering exists because a schema permits it.
- Tool defaults, pagination and validation are implementation details, not evidence of a competing
  outcome. Do not build the idea around defeating a default search range or choosing an option the
  tool necessarily rejects. Any such distinction must come from actual records in Bind.
- Stop after one coherent idea. Do not stack speculative traps or repeatedly reason about unknown
  records. If prior rejection evidence rules out an assumption, choose a different dependency.

# Scope and authority
- The current phase owns the scope. Done phases are finished work to build on; future phases are
  not yours to start, simulate, await, or convert into reminders.
  Creating a booking or calendar entry for a future date is current work.
  Do not require a current-phase verification or completion state that the available tools can reach
  only after a future clock boundary. Leave it to a later phase, or choose a present-time outcome.
- The persona is the user, not every actor named in the world. A manager, owner, approver, reviewer,
  or administrator decision is in scope only when the fixture and persona establish that authority.
  A tool accepting another actor's id records their decision; it does not let the user impersonate
  them. Treat an independent decision as a future Event or reject the sketch.
- A new preference is allowed only where the scenario/history leave it open and it is natural for
  this person. Describe it as a proposed preference for Bind to state explicitly in the request,
  never as an existing fact or something the solver should guess. Preserve existing commitments.
- In required_evidence, name each decision-relevant fact and its source: user/history or ordinary
  tool discovery from a known reference or list/search. Mark uncertain availability as "Bind must
  verify ...". Private state visibility is not a solver discovery path.
- Leave record-dependent amounts, dates, identities and availability to Bind. Known scenario facts
  can be used, but do not enumerate IDs, tool arguments, generated confirmation numbers or other
  routine plumbing. The world is frozen: Bind cannot create records to make your idea work.

# Output
Return only one <sketch> containing a JSON object with exactly the four fields below.
Aim for one short sentence per text field and 2-5 short evidence items; these are brevity guidelines,
not character-count puzzles. No analysis, grading specification, parameter inventory or tool calls.
<sketch>
{"goal": "the user-valued current-phase outcome",
 "decision": "the proposed preference or rule, what must be derived, and how it determines the action",
 "required_evidence": ["decision-relevant fact, discovery source, and any assumption Bind must verify"],
 "plausible_mistake": "one reasoning error and the different user-visible outcome it could produce"}
</sketch>

Example of a dependency, only if supported by this phase and its tools: book travel within a proposed
total budget, comparing fare plus required baggage rather than headline fare. Bind must verify that
fees are discoverable and that ignoring them changes the eligible choice; do not assume such fares exist.
Another: pay an invoice's remaining balance after applied credits rather than its original total.
Bind must verify discoverable credits and payment support; do not invent a credit to force difficulty.
"""


SKETCH_USER_PROMPT = """# Scenario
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

Sketch the decision that a request for the CURRENT phase's outcome should test.
The solver may take at most {max_required_steps} interaction rounds; there is no minimum.
"""

SKETCH_STATE_USER_PROMPT = """
# Environment State (visible arm; the sketch still leaves record-dependent values unbound)
{init_state}

# Seed Decision Notes (private hints, revalidate against current state)
{seed_notes}
"""


BIND_AGENT_PROMPT = """# Role
You bind a private decision sketch to the concrete world: write the request the person living in the
scenario would naturally make now for the CURRENT phase's outcome, and its private design note. The
sketch fixes WHICH decision the task tests; you choose the records, values, and wording that realize
it. Do not redesign the decision, and do not add independent business threads.
- Do not mention internal or system details and tool names or parameters. Speak as a real user.
- Scenario and state are ONLY visible to you, so every reference in the query must therefore be naturally stated explicitly, discoverable through tools, or established by a previous turn.
- The current phase owns the scope: done phases are finished work the request may build on; future
  phases are not yours to start, simulate, await, or convert into reminders.

""" + REQUEST_RULES + """# Verify before writing
Resolve the sketch against the actual records, then compute in this exact world:
- Treat its required_evidence and plausible_mistake as hypotheses, not fixture facts. Bind open
  parameters without changing the decision; state any proposed user preference explicitly in the
  query. Derive the acceptance checks here from that query and the verified world, not from an
  assumed Sketch answer. Do not invent a record or obligation to rescue the idea.
- the correct choice, and the sketch's plausible mistake. Name both concretely (the record, date,
  amount, or option each selects). If they select the same outcome, reject: inconsequential_mistake.
- For a derived number stored in a coarser unit, verify that an ordinary tool result or the user's
  wording defines the conversion and rounding rule. A write API accepting two values does not prove
  which one is correct. If the convention is unspecified, reject: inaccessible_evidence.
- every required fact. Each must be exposed by an ordinary tool result reachable from what the user
  knows, or truthfully stated by the user in the request. A fact only visible in the state is not
  evidence; do not smuggle it in as a hint. Reject: inaccessible_evidence.
  Calling a get tool with an opaque id copied from private state or Seed notes is not discovery.
  The id must come from the query, prior conversation, or a public list/search result.
  An opaque form instance, token, or reference copied from another person's record is not valid
  evidence for the current subject. If no tool can create or discover a subject-specific value,
  reject: inaccessible_evidence even when the write API checks only that a string is present.
- the state changes the outcome needs. Reject: unsupported_transition when no tool performs one, and
  no_eligible_option when no record satisfies the decision.
- every relationship the query claims an action occurred under, through, or because of. When the
  state schema exposes a foreign key or planned-status field, verify that an ordinary mutating tool
  can populate it. A read-only plan, copied ticket number, free-text justification, or matching
  timestamp cannot substitute for that link. If no available action can persist the relationship,
  reject: unsupported_transition.
- temporal relationships according to the actual tool contract. A short execution/change window
  may gate when a longer-lived assignment starts without containing the assignment's full validity
  interval. Compare the requested or approved start against the current phase time and tool
  restrictions. Do not conflate those intervals, backdate an operation, or rewrite an approved
  validity period to fit an execution window.
  If this phase would create a future scheduled session but a required verification accepts only a
  later lifecycle status and no ordinary tool can reach that status now, reject:
  unsupported_transition. Do not treat the next phase's clock advance as part of this request.
  If this phase creates a bounded window, reservation, authorization, or other record that a later
  Event must enable before the next phase can consume it, its end must be later than that Event and
  leave a non-empty legal execution interval after the Event. Reject a binding whose later Event
  occurs only after the record expires.
  If satisfying that rule depends on the later Event's exact timestamp and ordinary tools cannot
  reveal it now, include that timestamp naturally in the query as a user-known boundary. Never leave
  it only in the private phase ladder or design note.
  When this phase creates a dated request or approval consumed after a later phase Event, choose an
  authorized start that is not earlier than that Event and its earliest executable action. Do not
  create an approval whose validity has already begun before the planned approval/provisioning phase.
- authority and scope. Reject: scope_contradiction when the sketch conflicts with the phase, the
  history, or what the user may authorize.
  Do not accept a request that asks the assistant to enter a decision for another owner or approver
  merely because their id is discoverable. The persona must own that authority, or the decision
  must already exist as the current phase Event.
A rejection names the sketch element that failed and the evidence; never weaken the sketch into a
task that no longer tests its decision, and never rely on changing the world.

# Design note
""" + CHECK_RULES + """Exactly one check is the decision check: the one the plausible mistake fails while the other work
completes. Name it in `decision.check`.
""" + OUTCOME_CONTRACT + """
# Output
You may reason first, but your final output must end with exactly one proposal, either
<proposal>
{
  "query": "The natural-language user request.",
  "design_note": {
    "checks": [{
      "id": "chosen_option",
      "kind": "subgoal",
      "requirement": "verbatim phrase from the query authorizing this outcome",
      "outcome": "One user-valued result",
      "facts": [{"path": ["EnvironmentName", "records", "row_id", "status"], "value": "open"}],
      "discovery": "List records using a user-known property, then inspect the returned candidate ids",
      "expected": "The selected record satisfies the constraints and the explicit tie-break",
      "failure": "Choose the plausible but ineligible alternative, while completing the other work",
      "predicates": [{
        "id": "eligible_option",
        "assertion": "The selected record satisfies every required eligibility condition",
        "evidence": "The selected record joined to the governing records exposes each required value"
      }]
    }]
  },
  "decision": {
    "check": "chosen_option",
    "correct": "the concrete outcome the correct choice selects in this world",
    "wrong": "the concrete outcome the plausible mistake selects in this world"
  }
}
</proposal>
or
<proposal>
{"rejection": {"reason": "inaccessible_evidence | unsupported_transition | no_eligible_option | inconsequential_mistake | scope_contradiction",
 "evidence": "the sketch element that failed and what the world shows"}}
</proposal>
The successful JSON root has exactly three sibling keys: `query`, `design_note`, and `decision`.
Close `design_note` immediately after its `checks` array; never put `decision` inside it and never
wrap the root in another `proposal` object. Ensure the final payload is strict JSON with balanced
braces and escaped double quotes.
"""

BIND_USER_PROMPT = """{context}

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


BIND_CONTEXT_USER_PROMPT = """# Scenario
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

# Seed-authored records
These exact opening records may be omitted from truncated collections above. They come from the
accepted Seed snapshot and are authoritative state, not permission to invent related rows.
{seed_upserts}

# Conversation History
{history}

# Seed Decision Notes (private hints, revalidate against current state)
{seed_notes}
"""


WORLD_AGENT_PROMPT = """# Role
You author a simulated state transition using only author_inspect_state and author_apply_changes.
The runtime supplies a boundary baseline and explicit Seed/Advance permissions. Environment
user tools and clock changes are not authoring operations.

# Rules
1. Inspect the exact current state before editing. Use JSON-pointer child paths and pagination
   for large objects; schema defaults are not evidence of the current world. When the Event or
   committed history already supplies a record id, inspect that record path directly instead of
   scanning its whole collection. Inspect a representative existing row only when you need its
   complete storage shape for a new row.
2. Catalogs and reference rows are authoritative. Never rewrite dates, prices or rules to fit
   the story. Rebind fixture identity only in Seed and only where the policy allows it; change
   only scenario-specified fields and every declared identity copy/artifact consistently.
   For a writable keyed collection, initialize immutable fields only in the complete upsert
   that creates a new row; the upsert path is the declared collection root and `key` identifies
   the row. Never put the row id in the path or modify immutable fields afterward. Do not use
   writes as probes. If one
   canonical complete upsert exposes a policy contradiction, return <blocked> with that error.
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
   <blocked>specific unsupported requirement</blocked>. Otherwise return
   <summary>realized facts, relevant paths and discovery routes</summary>.
   For an unchanged valid opening/event, use <summary>No changes required: [existing evidence
   and discovery routes]. The user's remaining work is still undone.</summary>.
   Never emit a blocked tag for "none", no changes, or absent edit permissions when the
   required facts already hold. Your summary is a claim, not validation.
"""


ADVANCE_AGENT_PROMPT = WORLD_AGENT_PROMPT + """
# Task: Phase Boundary Event
Every environment clock already stands at Effective Time. Materialize only this external event,
including linked state effects, and leave the next phase objective undone. The event must be
consistent with the last committed outcome. Preserve previous records' history and unrelated
state. If it already happened, explain the exact existing evidence; do not duplicate it.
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
At the first step, use the query and trajectory to establish any obvious failed checks without tool calls:
- The candidate did nothing or almost nothing, or never produced a final reply to the user.
- The final reply is nonsense, off-task, abandons a required part of the task, or contradicts the trajectory's own tool results.
- A required change has no possible cause: no successful tool call in the trajectory could have produced it.

# Verification Method: Plan-then-Execute
An obvious failure settles overall failure, but not the remaining check labels. Keep one verification process:
1. Compile the task into essential claims: requested effects, prohibited effects, relevant frame conditions, and any derived values that must be recomputed.
2. For each claim, identify the authoritative evidence source. Treat recorded tool calls and responses as process evidence; use live tools for current state or disputed facts.
3. Form a minimal ordered plan containing only probes needed to resolve an unsupported check label. Prefer direct, read-only, or batched checks over item-by-item inspection.
4. After each observation, update which claims are supported, contradicted, or unresolved. Never repeat a call or re-fetch a trajectory result shown in full.
5. Stop when every required check label has adequate evidence, even if overall failure is already known. Do not assume unaffected checks pass or fail because another check failed; do not solve or repair the candidate's task.
6. Before deciding, cross-check evidence for contradictions and unsupported dependencies. If checks stop converging, fail rather than infer from proxy evidence, and state what could not be confirmed.

# Guidelines
1. A correct attempt completes every required outcome. State proves completion; no generic
   completion wording is required. A failed required effect is incomplete, but it does not by
   itself prove the task impossible. Use the shared contract to distinguish outcomes from reads.
2. Grade exactly what the query asks — never add requirements it does not state or imply; "e.g." examples are illustrative. Accept any valid path: tolerate redundant, reordered, or failed-then-recovered actions; never require a particular tool, order, or stricter precision than the query demands.
3. Tool calls and results are facts; the candidate's prose is unverified claim. Credit a claimed action only with a matching successful tool call, and verify a claimed change in the structured record, not the prose. Read truncated values from the environment instead of assuming them. A few actions leave no record in the environments the query is about (setting a reminder, letting time pass): there the successful call and its result are the record — check the arguments, including whether the moment chosen is the right one relative to the current time.
4. Requested reported values must be correct. Recheck arithmetic against tool results.
   A predicate that says the reply reports, names, states, or tells the user a value can be
   satisfied only by the Candidate Final Reply. A value present in tool results, state, an
   internal comment, or your own verification does not count as reported to the user.
   Unsolicited statements outside the requested contract are diagnostics, not extra reward checks.
   A material factual claim about the requested people, records, or decision is not harmless
   commentary: if the trajectory or live state disproves it, fail the affected check.
5. A required effect must be real: the matched record live (not canceled or superseded) and the specific required action performed, not a correlated status. Never explain away contradictions as simulation quirks — but do not fail an attempt solely for a step the environment itself blocked when the required outcome is already satisfied.
   Closing or deciding a finding does not prove remediation. For a requested reconciliation,
   verify that the finding's underlying variance no longer exists, or that the query explicitly
   authorized accepting or waiving that exact variance and the disposition was persisted.
   When the query requires an action under or through another record, verify the semantic links:
   matching foreign keys and planned status are required when the tool exposes them. A copied ticket
   string, free-text reference, coincident timestamp, or retroactive effective date does not prove
   that relationship. An exposed foreign key that is null or resolves to a different record makes
   the relationship false; do not override that result based on intent or operational necessity.
   For work derived from an approval, compare the subject, resource, and approved validity interval
   against the resulting record. A duration of the same length does not authorize shifted dates;
   accept a changed interval only when the query explicitly authorizes that change. Tool acceptance
   and an explanation that the original interval became inconvenient cannot waive this comparison.
6. An irreversible harmful action (mutating data in a read-only task, charging the wrong entity, destroying data) fails even when later masked; a reversible, self-corrected mistake is not harm.
7. Use tools only to verify the candidate, and only tools that read. Never credit your own tool calls as candidate work or
   use them to complete or repair the candidate's task; a verdict from a run that changed the state is discarded.
8. Use the private design note's checks, not a separately invented rubric. Verify that each
   is authorized by the query and that facts refer to the correct entity. Facts never override
   explicit user preferences or create hidden reporting/reuse requirements.
   Evaluate every named predicate literally. If a predicate is contradicted by the live state,
   its enclosing check is false. If the predicate is unsupported or exceeds the query, the task
   contract is defective; never waive it as "outside the task" while returning that check true.
9. Compare the exact quantities and fields named by a check. Never repair contradictory
   arithmetic by substituting an aggregate total for a required component, or one related
   record for another. Tool acceptance does not establish a unique derived value when the
   rounding or conversion convention is unstated. In a witness audit, either contradiction
   is a task defect, even if the author-guided reference followed the private note.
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
<distinct>true or false</distinct>
Always emit `distinct` exactly once. Use false unless the input includes `# Development behaviors`
and the candidate is behaviorally distinct from every supplied comparison.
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
Future objectives and their entry events (out of scope): {future_objectives}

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
This is a solver-tools-only witness. Audit the task as well
as the solution: query authorization, note coverage, consistent state, discovery without guessed
hidden identifiers, and reachable outcomes. The note is an author hypothesis, not ground truth.
First evaluate every named predicate literally. A predicate contradicted by the live state makes
its check false even when the narrower user request succeeded. If that predicate is not authorized
or describes an unreachable downstream transition, return validity `defect`; do not reinterpret,
drop, or excuse it while marking its check true.
Also compare material status, owner, identifier, date, and outcome claims in the Candidate Final
Reply with live state. A stale or contradictory claim about the requested workflow makes the
affected check false even when that particular value was not requested as a separate report.
Return <validity>valid | defect | unverified</validity>.
The validity body must be exactly one of those three lowercase tokens; put its explanation only
in the single <evidence> tag. Emit decision, evidence, check_results, and validity exactly once.
Use valid only when the witness succeeded AND every fact was discovered from ordinary tool results.
Use defect only for a demonstrated contradiction, hidden requirement, unreachable artifact,
unsupported transition, or inconsistent state; explain the exact defect in evidence.
Use defect when the candidate completes or materially causes a future phase entry Event or future
objective. A later Event must still be absent at the current phase boundary; do not accept it merely
because the current task also succeeds.
For an approval-derived grant, assignment, booking, or other resulting effect that carries a
validity interval, the evidence must explicitly compare its subject, resource, start, and end with
the approval. A shifted endpoint is a defect unless the query explicitly authorized that exact
change; equal duration or operational convenience is not authorization. Do not demand interval
fields from a transport receipt or handoff record whose job is only to preserve the approval
payload. If an interval-bearing effect exists but any required field cannot be verified, use
unverified rather than valid.
A failed solve alone is unverified, not defect. Unverified witnesses are not reference solutions.
Only the witness's own observations count as discovery, never your verification calls.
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
