"""Prompts for the QueryGen pipeline."""

from src.gen.task_contract import (
    DIFFICULTY_LEVERS,
    EVIDENCE_RULES,
    MAX_CHECKS,
    MAX_LEVERS,
    MAX_PRESERVATION_CHECKS,
    MIN_LEVERS,
    OUTCOME_CONTRACT,
    REQUEST_LEVERS,
)


REVIEW_TAG = "review"

REVIEW_AGENT_PROMPT = """# Role
Act as the Review agent. Compare the user request with the frozen Design before any outcome is judged.
First read the request and its public basis independently, then compare the checks and bindings.
You own three questions, in priority order:
1. Clauses: does every request sentence that asks for an outcome or forbids one map to the checks
   whose assertions fail when that sentence is not honoured?
2. Coverage: does the request, or a public basis it rests on, authorize every condition each check grades?
3. Levers: does the request still leave each lever's work to the solver?
Others own the rest: the Backward Judge decides whether the reference reached each outcome, the
Forward Judge whether each call and argument is derivable, and the host validates ids and quotes.
Do not judge reference completion or call feasibility; review whether the binding describes
the authorized outcome, including its timing and protected scope.

# Severity
Raise a defect only for a material gap, and name it as a concrete attempt the frozen checks would
score wrongly: a solver who breaks the request yet passes every check, or a correct solver who
fails one. Precision notes without such an attempt (a unit convention, a missing citation, wording,
a stricter field you would prefer) are not defects; leave them out. On a repaired candidate, first
check each previous finding: repeat it only if it is still unresolved, and add a new one only when
it is material.

# Coverage (one entry per check)
- Review the binding, not just the quote. Every material identity, amount/currency, quantity/unit,
  date/window, and related-record boundary must be established by frozen facts and cited public rules.
  Initial sources must be discoverable through the named public tool. A historical example
  establishes its own facts, not mandatory choices for another transaction without an applicable
  public rule. Tool documentation must settle the asserted rule; expected rows cannot come from
  solver-written readback.
  Require subject and values on the SAME artifact. A scalar total does not prove its attribution.
  A cited public invariant may establish a fact without a separate field only if it entails the
  whole required result across every reachable public route from the opening. A status/category
  is insufficient when independent arguments can violate that result. Do not demand nonexistent
  fields or invent unreachable counterexamples.
  When money must move, establish the actual amount and currency against the public obligation;
  a unit-only return adds no money obligation.
- Exactness must follow the request: rows_include allows extras, rows_equal forbids extras in
  the selected scope. A universal prohibition cannot be a blacklist of one nominated mistake.
  Select business subjects by identity and relationships before testing their outcomes. A filter
  on the required date/status/value must not hide contrary or additional effects on the same
  obligation; preserve publicly justified exclusions, splits and recovery.
  unchanged protects complete objects/related rows, with narrowly justified ignore_fields.
  Its env/path addresses persisted state, not a public getter's composite response. A getter
  may append derived relationship fields: changing those does not change the preserved object.
  stored_shape entries give actual persisted field names, not new public evidence or values.
  The host compares related membership selected from BOTH opening and final snapshots, so
  additions, deletions and moving a row into or out of a protected relationship fail unchanged.
  If an irreversible effect or timing condition needs events, a final-state unchanged assertion
  alone is insufficient; require an observed event fact as well.
  The host fails any record an attempt adds, changes or deletes that no assertion's observed rows
  select, so records outside every assertion's scope are already protected; do not demand an
  assertion only to forbid unrelated extra records. An extra or wrong record INSIDE a selected
  scope still needs rows_equal over that scope.
- unbound_fields lists values the reference sets that no assertion compares. Flag one (propose)
  when the request or a cited public rule determines that value, naming the solver who sets it
  wrongly and still passes; a free choice (a note, a label, a generated reference) may stay unbound.
- allowed_variation must preserve every supported route. Reject an unrequested original-record
  or reference-workflow pin, and ambiguous expected facts rather than choosing a convenient one.
  Freeze business subjects and aggregate outcomes, not document/action counts unless the request
  or public basis requires them. Preserve supported split/batched effects for the same identity
  and currency; retain prohibitions and never net away unauthorized effects.
- ok: the evidence's task_description expresses the check's intent, or its basis cites a public
  source that settles it (a policy, tool documentation, or a record the executed calls read) with
  one reasonable reading. An umbrella phrase ("handle it") does not request each field a check grades.
- Coverage asks for the outcome and its target as a user would state them, never for the steps,
  tools, the record chosen among candidates or a computed value: those are lever work, settled by a
  basis. Never propose adding them to the request.
- propose: a material condition of the intent is absent from both the request and the basis, or
  the basis rests on private state, the Design or an assumption, or states a conclusion instead of
  citing its source. Propose can fix it by rewording the request or citing the source.
- design: the intent itself contradicts the request or picks between records no public source
  arbitrates, or the frozen APIs and permitted grading evidence establish no supported way to
  verify an essential outcome. A merely omitted existing source, field or authoritative template
  remains propose; never weaken the requested outcome to make it measurable.
- An omitted join between observable records remains propose even when the tools generate their
  IDs. The binding can select mismatching copies by their business and parent relationships and
  use rows_equal with expected=[] to require no mismatches. Comparing the observed IDs, versions
  and payloads does not require freezing their values. A missing relationship in this proposal
  is not evidence that the required handoff identity is unobservable.
- A check for submitting an asynchronous request does not cover a request for its completed
  effect. Flag the uncovered completion outcome; a promise in the reference reply cannot supply it.
- For an essential unobservable outcome, verdict design. A merely omitted existing structured
  source or authoritative template remains propose; do not weaken the request to make it gradable.
- A preservation check's assertions must hold on the unchanged opening state. Protect records and
  fields outside authorized changes, including protected fields on active subjects; put required
  new effects in state checks instead.
- Cover the full requested set, including relevant children. One successful operation per parent
  is insufficient when public arguments can select only a subset of the requested children.
- A problem names the missing condition or the unsupported basis; leave it empty for ok.

# Levers (one entry per Design lever, in order)
- A lever leaks when the request states what its realization says the solver must discover,
  derive or infer: the identifier or distinguishing attribute meant to be looked up, a computed
  value, the member list, the handling per member, which source is authoritative, the
  prerequisite step, or the step-by-step plan. Copy the leaking words exactly into leak.
- Naming an operation the solver should infer ("pull capacity first", "run the clock review") or
  the winner among candidates leaks it, even when it reads like an instruction.
- Not a leak: the outcome the user wants, a scope the user sets, or a fact a real user would know
  and say (a name, a figure they hold, what they saw). Ordering and history levers cannot leak.
  Otherwise leak is "". Quote the shortest span that leaks, never a whole sentence list.

# Clauses (one entry per numbered request sentence, in order)
- kind "obligation" asks for an outcome, "prohibition" forbids an action or protects a record or
  condition ("only", "do not", "leave ... as is", "not the others"), "context" asks for nothing.
- For obligations and prohibitions list in checks every check whose frozen assertions fail when the
  sentence is not honoured, and explain in why how they cover all of it (subjects, values, scope,
  timing, and any wrong or superseded record that must stop being active).
- violation is a concrete wrong attempt that breaks the sentence yet passes every frozen check
  ("pay the out-of-scope bill too", "leave the old notice active"); leave it empty when none exists.
  problem names what no check grades or grades only partly; it blocks only with a violation.
  An action, report, rundown or count the user wants back is ungraded (graders never read the reply).
- A prohibition is graded only by a check that fails when it is violated, or by the host, which
  fails any change to a record no assertion selects: "do not escalate anything" is graded for items
  outside every assertion's scope, but an item a check selects without comparing its escalation
  could still be escalated. Catching a check's nominated mistake does not prove full coverage;
  never drop a legitimate request clause just to fit the existing checks.
  For a prohibition fully covered by the host, checks may be []; explain that protection in why,
  with empty problem and violation. Bookkeeping, append-only logs, open-time drift and intermediate
  actions undone before the final state are not protected by this rule; bind those when required.
- A courtesy such as "let me know", the manner of a graded deliverable (plain language, a channel,
  a tone) and context the work depends on are not deliverables.
- A later workflow's acceptance condition is not another current deliverable. For example,
  "payroll tomorrow requires confirmed numbers and ownership" may explain an existing ownership
  check; it does not by itself ask to retrieve account numbers in this phase. Flag it only when
  the request actually asks for that additional work now.

# Output
Inside <review>...</review>, return one JSON object. Field names are JSON keys, never
nested XML tags; replace the shape's type placeholders with actual JSON values.
Return <review>{"checks": [{"check_id": str, "verdict": "ok" | "propose" | "design", "problem": str}],
 "levers": [{"lever": str, "leak": str}],
 "clauses": [{"sentence": int, "kind": "obligation" | "prohibition" | "context", "checks": [str],
   "why": str, "problem": str, "violation": str}]}</review>.
List every check, every lever and every numbered request sentence exactly once, in order.
""" + EVIDENCE_RULES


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
- Keep asynchronous initiation and completion distinct. If the public tools can only queue an
  operation, ask to start it; do not promise its completed effect or fresh results. Reject a Design
  that requires completion when no available public action can establish it.
- Do not use vague blanket prohibitions such as "change nothing else" or "don't book anything
  else." Name only the specific user-meaningful outcome that must be preserved.

Shape — keep the task natural and substantive:
- Describe desired outcomes, not procedures. Keep difficulty in what the assistant must derive, not in explicit answers, computed values, or step-by-step instructions.
- Bound the number of tool calls rather than the number of goals. Trim per-goal scope before dropping coherent goals. Never require an open-ended sweep.
- Weave sequential, parallel, conditional, and timed subgoals into one cohesive, conversational, first-person request in the scenario's voice — never a checklist.
- The request states the goal and what only the user knows: decisions, preferences, deadlines and
  the people or items they would name. It never restates a rule, threshold, classification,
  derived value or prohibition that records, policy or tool documentation determine; the solver
  must find those. A request that dictates every field is a dictation, not a task.
  - Classifying a record (in or out of scope, duplicate or original, genuine or bad faith) is the
    solver's work even when the user suspects the answer: describe the records, not their verdicts.
  - The user knows what they want (their decision, offer, preference, deadline); the world knows what is (prices, schedules, addresses, existing records, who said what). Before output, find every number, date, time, name and amount in the draft and keep only the first kind; refer to the second by description so the assistant must look it up.
- Keep the request within the execution limits stated in the task input. Reduce scope when a correct solution would exceed them.

"""

GOAL_MAPPING_RULES = """Ground each frozen Design check ID in task_description, the exact request
phrase that asks for it, and/or basis, the public source that determines it when the request
leaves it implied: name the policy, tool documentation or discoverable record and the rule it
states. Use basis for what a solver must work out; never move it into the request. A basis cites
the source that settles the obligation, never a conclusion. When the request names only the broad
goal and the basis settles the specific outcome, quote that broad phrase; never add wording to the
request just to have a quote. Binding paths identify publicly discovered facts; never invent paths.
"""

BINDING_RULES = """# Reviewed assertion bindings
Before binding, account for every material request clause: all/each/only/no/unchanged, required
values, deadlines and permitted choices. Bind the complete obligation, not just its nominated mistake.
Every evidence entry also needs binding = {"assertions": [...], "allowed_variation": "supported routes,
generated IDs, bookkeeping/normalization permitted by the outcome"}, and optionally
"unbound_fields": {"Env.collection.field": "why any value of this field is acceptable"}.
The host fails any record an attempt adds, changes or deletes that no assertion's observed rows
select (bookkeeping fields and append-only logs aside), so do not bind unrelated records merely to
protect them: bind the requested work and the protections inside its scope. A record an assertion
selects is judged only on that assertion's fields. Every value your reference calls set on a record
(a destination, time, amount, quantity, status, party or link) is either compared in the assertion
that selects it or listed in unbound_fields; the host rejects a packet that leaves one undisposed.
Only a value the request and public rules leave open may be unbound.
Use as few assertions as needed to cover the complete check. Give each assertion a unique simple id
(e.g. credit and balance, not facts twice). Ids may repeat across different checks.
Several assertions conjoin within the same reward check.
Use only these exact shapes; no other keys or executable predicates:
- {"id": "facts", "op": "rows_equal",
   "scope": "complete subject set, environment/collection and joins to select",
   "fields": ["subject", "amount", "currency"],
   "expected": [{"subject": "publicly established identity", "amount": 1500, "currency": "USD"}],
   "sources": [...]}
  (op "rows_include" takes the same keys plus "extras": "why extra rows are harmless")
- {"id": "protected", "op": "unchanged", "scope": "protected object or related collection",
   "env": "exact environment", "path": ["collection", "record_id"], "shape": "object", "where": {},
   "ignore_fields": [], "sources": [...]}
For unchanged related records, use shape "collection", path ["child_collection"],
where {"parent_id": "protected_id"}. Never ignore these relationship fields.
Membership is selected from BOTH opening and final states. For whole collections use where {}.
ignore_fields excludes immediate object/row fields only; never ignore business values globally.
Every initial source and unchanged path must exist at phase entry. A record newly created by
exploration or the reference cannot be an initial source or an unchanged target. Cite the public
opening inputs and tool contract for its expected outcome instead. Paths address persisted
collections and fields: a getter may nest, rename or derive fields without storing them there.
Copy versioned collection key syntax from the declared storage model, including its exact
separator; a business ID and version do not by themselves establish the storage key.
Source shapes:
  {"kind": "request", "quote": "exact request span"},
  {"kind": "initial", "env": "exact environment", "path": ["collection", "record_id", "field"],
   "tool": "public read tool exposing this fact"},
  {"kind": "tool", "tool": "public tool whose documentation settles the rule"}.
Use publicly discoverable initial facts for identities/values. A historical example establishes
its own facts, not mandatory choices for another transaction without an applicable public rule.
A private snapshot or solver-written readback cannot establish independent authority.
Use public tool documentation for structured enums and documented rules. Bind derived expected
rows after discovery: cite inputs and explain units, rounding and calculation in basis.
Freeze the whole fact on the same subject: full phone identity, money AND currency, quantity AND
unit, the relevant cycle/window/chronology and parent links. Scope includes all related members
the request protects. GradeAgent cannot change frozen fields/comparison/expected rows.
Select business subjects by identity and relationships before testing their outcomes. Do not hide
contrary or additional effects on the same obligation by filtering for the required date/status/value;
preserve publicly justified exclusions, splits and recovery.
A cited public invariant may establish a fact without a separate field only if it entails the
whole required result across every reachable public route from the opening. A status/category
is insufficient when independent arguments can violate that result. Do not demand nonexistent
fields or invent unreachable counterexamples.
When money must move, establish the actual amount and currency against the public obligation;
a unit-only return adds no money obligation.
rows_equal compares an exact unordered multiset; rows_include requires declared rows but permits
extras, so a stale wrong record or an unrequested extra one still passes. Use rows_equal over the
complete subject scope by default; rows_include needs "extras": "why extra or leftover rows in this
scope are harmless". When a corrected record replaces a wrong one, the scope must include the old one
so it cannot stay active. Empty expected is allowed only for exact absence. Do not require
reference-generated IDs.
For a versioned collection whose public contract retains superseded rows, select every operative
current/live row for the business subject, including any wrong row still active. Documented
superseded history is not an extra live outcome: rows_equal must not require exactly one row across
all historical versions when a supported same-ID correction necessarily leaves earlier versions.
Select current membership before checking the requested status or values, so wrong active rows
remain visible. allowed_variation and the actual assertion scope must permit the same recovery.
When public tools document a correction route (void, cancel, supersede, correct, re-record), a
solver may make a mistake and repair it: select the operative rows (current, not voided, cancelled
or superseded) and do not require zero voided rows, a literal version number or a fixed row count
unless the request forbids corrections. Contrast executes such a correction as a positive case.
Do not pin free-text fields to one spelling when the public contract accepts equivalent wording.
Use a structured decision fact over the real input fields, with the required business meaning in
scope/basis, and join receiving copies to the actual accepted payload. A literal string equality
is justified only by an authoritative exact-value requirement; saying equivalent text is permitted
in allowed_variation does not make a literal expected string accept that text.
For "the same" report/order/wire across systems, compare the observed business ID, version,
parent IDs and payload across both copies. Generated IDs must be compared to each other, not
frozen to this reference's ID. One supported binding is a rows_equal decision fact with fields
["same_wire"] and expected=[{"same_wire": true}]: scope/basis declare the real input fields from
both copies and require their complete identity, version, parent and payload equality. Missing,
extra or mismatched copies make that fact false. Select receiving records by the authorized
business subject before comparing IDs/parent links, so a wrong link cannot hide from comparison.
For dynamic preservation joins use rows_equal with expected=[]: scope names the protected subjects,
opening/final ownership foreign keys, related additions and irreversible events; fields identify
each actual violation. An empty observed violation set passes the unchanged opening. Retain
unchanged assertions separately for existing objects where literal selectors fully express them.
Expected facts describe the requested outcome; a successful reference is only one valid route.
Freeze business subjects and aggregate outcomes, not document/action counts unless the request
or public basis requires them. Preserve supported split/batched effects for the same identity
and currency; retain prohibitions and never net away unauthorized effects.
In allowed_variation preserve supported recovery routes (including void-and-replace when allowed)
and equivalent representations. An evolved check that is unchanged
keeps its parent's check, public basis and binding verbatim; only request quotation text refreshes
to cite the child. Changed/new checks are rebound from public discovery.
For variable timing/ranges or event prohibitions, select a structured decision fact (e.g. within
the authorized window) with declared input fields and exact policy in scope/basis. That selection
remains generated code and needs semantic challenges; do not replace missing evidence with a proxy.
Recorded tool events expose successful calls, arguments and results in execution order to the
grader. For a required before/after relation, bind a rows_equal decision fact over those events
(e.g. fields ["referral_id", "sent_before_receipt"]) and describe the identity join and ordering
rule in scope. Cite the request and relevant tool documentation as sources. Equal frozen
timestamps or identical final states do not make event order unobservable. Preserve equivalent
routes and require only the business order stated in the request.
For an essential unobservable outcome reject the Design as inaccessible_evidence.
A preservation check's assertions must hold on the unchanged opening state. Protect records and
fields outside authorized changes, including protected fields on active subjects; put required
new effects in state checks instead.
""" + EVIDENCE_RULES

def _render_levers() -> str:
    return "\n".join(
        f"- {name} ({'request' if name in REQUEST_LEVERS else 'world'}): {text}"
        for name, text in DIFFICULTY_LEVERS.items()
    )


DESIGN_AGENT_PROMPT = """# Role
Design the TaskSpec of one hard but useful task for the CURRENT phase. You own its difficulty:
decide what the solver must discover, derive and decide. Propose later binds the spec to real
records, writes the user request and rejects what the world cannot support, so aim for
difficulty and ground each choice well enough to survive binding. You see no record ids or values outside the Planted Complications;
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
  one subgoal must be a state change the solver makes.
- Prefer one coherent multi-object workflow: discover the affected set, reconcile relevant
  records, carry out the necessary actions and verify material outcomes. Do not combine unrelated chores, add artificial traps, prescribe a call count, or
  prohibit efficient batching.
- Keep requested actions within the persona's authority. If an action needs an owner that public
  tools cannot identify, make it an explicit user decision or omit it.
- Design only changes a listed tool performs, on records in a status its description accepts. The
  Situation, note and manifest describe the world; they never add a capability. What the boundary
  note says was not materialized does not exist, and a fact only an absent document would hold
  (an invoice, a policy text) cannot decide a check unless a listed tool returns it. An event
  dated after Current Time has not happened yet: no check requires recording it now.
- Bound the complete reference workflow, including discovery and verification, to the public-call
  limit in the task input.
- When the Available Tools span several environments, cross them where the Situation's handoff
  supports it: a fact the solver must read in one system decides what it records or does in
  another, and a check grades that recorded outcome. Do not add another system's chore just to touch it.

# Difficulty Rubric
Difficulty is what the solver must work out, not the number of calls or words. Choose the
levers the phase genuinely supports and make them interact:
""" + _render_levers() + """
Propose realizes request levers in the wording and binds world levers to real records. In each
lever's realization, say which part of the situation, inventory or tool contracts supports it and
what the solver must work out, without naming records or values. An ungrounded lever is rejected
at binding.
Put difficulty in what the world determines. An obligation that documented policy, tool
documentation or the records settle may stay unstated in the request: Propose grounds it in that
public basis and the solver must find it. Only what the user alone decides must be requested.
Earlier tasks show their levers: do not rebuild the same task. A larger set of records
handled the same way is breadth, not difficulty.

# Checks
- One check per distinct user outcome, at most """ + str(MAX_CHECKS) + """. The maximum is a ceiling, not a target:
  do not merge distinct outcomes to stay small or split one outcome to look larger.
- evidence_kind is state (a state change the solver makes) or preservation (a prohibition or
  ordering the solver must respect; it zeroes the reward when violated). At least one check is
  state and at most """ + str(MAX_PRESERVATION_CHECKS) + """ are preservation: a prohibition earns its
  place only when the request tempts a solver to break it. Preservation must hold on the
  unchanged opening; required new work belongs in state checks. The final reply is never graded.
- Every check is decided by structured values: ids, links, statuses, enums, flags, numbers,
  amounts and dates in initial/final state or recorded tool arguments/results. Link action
  arguments to actual outcomes under public tool contracts; call success alone does not
  establish the required business effect. Never by free text the solver writes (reply, note or message body,
  description). A derived fact the user needs, such as a severity or a disposition, is a check
  only when the solver must record it in a structured field.
- Each expected value must be settled by the world: a record, documented policy or tool
  documentation that excludes the alternatives. When sources conflict and nothing public
  arbitrates, do not make a check depend on choosing one.
- Do not make required message meaning a standalone check when the API offers only arbitrary
  free text with no authoritative template or structured meaning field. Routing/delivery is
  appropriate only when that is the complete requested outcome. Design a different supported
  business outcome instead of promising unverifiable notification substance.
- intent states a concrete, assessable business outcome or prohibition without choosing a record
  or value. Express business ordering in a preservation check or in the relevant intents, and
  distinguish a staged or draft action from the externally visible one.
- Each state check needs a non-vacuous affected set in a plausible realization. A conditional handoff
  about records that might not exist after the other goals succeed belongs inside a broader check.
- mistake names one plausible substantive failure of that check that a capable solver could make:
  the wrong business outcome, such as a missed member of the set, the wrong branch for an
  exception, a stale value or a wrong recorded value. For a preservation check it is the
  prohibited action. The mistake must be reachable with public tools: an action a tool always refuses is
  not a failure, so do not make a check of an ordering or rule the tool itself enforces.
- Assess each check independently; never assume other checks pass when judging one.
  A shared or batched action may satisfy or violate several distinct outcomes.
- Do not require exact internal artifacts public tools cannot create, or an explanation, tone or
  free-form rationale; graders cannot check those.
- Treat rejections as diagnoses, not new world snapshots. Drop or revise checks when cited public
  evidence or a documented tool limit establishes they are unsupported, inaccessible or already
  satisfied. A failed lookup or unverified conclusion does not erase verified inventory/manifest
  facts; those private facts still do not prove public discoverability. Preserve demonstrated
  limitations, and do not infer uniqueness from one successful example.
  Revise a check the rejection finds weak (too easy, not separable, vacuous) rather than dropping it.

# Output
Return one complete TaskSpec, optionally enclosed in <spec>...</spec>:
{"goal": "current-phase user outcome",
 "rationale": "how the situation, evidence and dependencies determine the work",
 "levers": [{"lever": "rubric name", "realization": "what the solver must work out, and its support"}],
 "checks": [
   {"id": "snake_case", "evidence_kind": "state", "intent": "what this check tests",
    "mistake": "a plausible wrong outcome"}
 ]}
Use """ + str(MIN_LEVERS) + """ to """ + str(MAX_LEVERS) + """ distinct levers that the task actually exercises.
"""


DESIGN_CONTEXT_USER_PROMPT = """# Scenario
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

# Levers of Earlier Tasks
{difficulty}

# Opening-State Inventory (private aggregates; no record IDs)
{inventory}

# Planted Complications (Seed's claims with the values read from the seeded state; private; trust the values where a claim or the situation differs, and never copy ids or amounts into checks)
{manifest}
"""

DESIGN_USER_PROMPT = DESIGN_CONTEXT_USER_PROMPT + """
# Rejected Designs (diagnoses and supporting evidence)
{rejected}

Design one user-valued TaskSpec for the CURRENT phase.
The reference solution may contain at most {max_plan_calls} public tool calls; there is no minimum.
"""

_DESIGN_HEAD, _, _DESIGN_OUTPUT = DESIGN_AGENT_PROMPT.partition("# Output\n")
_SPEC_FORMAT = _DESIGN_OUTPUT.split("\n", 1)[1] # The TaskSpec JSON shape and lever count, without its framing line

DESIGN_EVOLVE_PROMPT = _DESIGN_HEAD + """# Evolution
You receive a PARENT TaskSpec for this phase that passed Review and both Judges, with its executed
reference solution. The parent asks too little consequential work. Return a CHILD TaskSpec that
keeps every parent check and changes one decision, so that the parent's own solution is no longer
correct for the child. Use exactly one operator:
- depth: add a check whose state change needs a value the parent's work produced or discovered
  (a record it created, a result it read, an amount it derived): a latent_goal or ordering
  consequence the situation and documented policy support. Its id is new.
- breadth: widen a parent check to further existing records the world puts in scope (the
  inventory and the planted complications the parent left unused show what exists), where at
  least one of them needs different handling from the rest (affected_set, differential_treatment).
  Keep its id; revise its intent and mistake.
Rules:
- Keep every parent check id. A check your operator does not name keeps its intent and
  evidence_kind exactly; the parent's solution must still satisfy it.
- The parent's solution must fail at least one check your operator names.
- Add work the solver must get right. Hiding steps or rewording the request is not evolution.
- Stay in the current phase and within the headroom shown. Never copy record ids or amounts from
  the parent's calls into checks.
- Update goal, rationale and levers so they describe the child.
- If the world supports no such change, reply only <no_change>the reason</no_change>.

# Output
<operator>{"name": "depth or breadth", "check_ids": ["the checks the operator added or widened"]}</operator>
<spec>the complete child TaskSpec</spec>
The TaskSpec has this shape:
""" + _SPEC_FORMAT

DESIGN_EVOLVE_USER_PROMPT = DESIGN_CONTEXT_USER_PROMPT + """
# Parent TaskSpec (passed Review and both Judges)
{parent_spec}

# Parent Request
{parent_request}

# Parent Reference Solution (executed public calls, results abbreviated; private)
{parent_calls}

# Parent Work and Headroom
{headroom}

Evolve the parent into one child TaskSpec for the CURRENT phase, or reply <no_change>.
The child's reference solution may contain at most {max_plan_calls} public tool calls.
"""

PROPOSE_AGENT_PROMPT = """# Role
Realize the Design goals as a natural user task and executable reference tool calls.
Use the available public tools to inspect records and test relevant tool behavior on this disposable
world. Exploratory calls share one mutable world within this attempt; a refusal caused by your
earlier writes does not establish impossibility from the opening. The host discards exploration
and executes your final reference calls again from the unchanged opening state, so those calls
must not depend on exploratory writes or private state.
Design fields are immutable. If they are infeasible, reject with concrete evidence for Design.

# Verify before writing
- Resolve the actual unfinished work and the full affected set. Select a supported outcome with
  public evidence. Historical failures do not prove current impossibility. Reconcile contrary
  successful probes with the unchanged opening and applicable public policy; exploratory writes
  or a policy-violating success do not authorize a route.
  If no useful supported work remains, reject with concrete state evidence.
  A subgoal the opening state already satisfies is not work: reject it as no_eligible_option.
- A new reconciliation or handoff request may follow already-correct event updates.
  It needs a useful outcome the user has not yet received, not proof that the database is broken.
- The decision need not separate two competing options. For a reconciliation or multi-object
  workflow, a missed object or incorrect update is a meaningful negative. Reject an inconsequential
  mistake only when no substantive task error remains after binding the design to real records.
- Verify that each required transition and evidence field is reachable through public tools.
- Keep a successful probe's prerequisites and effect. Reuse those observations; a refusal caused
  by your own subsequent writes does not require rediscovering the opening. Use documented or
  publicly enumerated reference-table names. After an unknown-table response, consult its valid
  names or the public tool description instead of guessing synonyms. If public policy conflicts
  with a successful probe, retain both observations and resolve or reject the conflict.
- No private id, hidden future timestamp, fabricated file metadata or another actor's approval
  may be supplied as if it were known or authorized by the solver.
- An assignee or owner comes from the user's explicit instruction or a public source, never from a
  plausible-sounding name.
- When acting on an existing authorization, preserve its scope and validity window in the query
  and checks; a later schedule does not itself extend that window.
- Completion evidence is business state and recorded tool events (arguments and results).
  Link claimed actions to actual outcomes under public tool contracts; arguments or call
  success alone do not prove the business effect. The final reply is not graded. Request no
  report, rundown or counts. Where a precise output record is needed, state its fields
  naturally in the query; never introduce a hidden formatting constraint.
- Tool call IDs are unique snake_case. Use only public tools. When an argument or a nested
  value comes from an earlier result, use the placeholder
  {"$from": {"call": "call_id", "path": ["result_key"]}}. Use an empty path for the
  entire result. Other arguments must be derivable from
  the task, history, public tool schema, or earlier public results; Forward Judge checks this.
  Exploration does not count: every record id a reference call passes must appear in the
  request, the history or an earlier result within tool_calls, so keep the list and get calls
  that expose ids and the attributes you act on. The host rejects a plan that copies ids from
  exploration.
- Exploration calls are disposable. The host executes tool_calls afresh from the frozen opening,
  so carry over every argument that made an exploratory call succeed. Every reference call must
  succeed; probe refusals during exploration, never in tool_calls.
- Honor temporal language in the request across every externally visible action; a staged or
  draft action does not itself count as that action.
- evidence contains exactly every Design check ID. task_description quotes task.request apart
  from whitespace-only line breaks; basis names the public source of an implied obligation.
- Never hide a user decision behind a broad label like "process it properly". What the records or
  documented rules determine stays implied, grounded by its basis, while one reasonable reading remains.
- Confirm in this world that each check can fail: a reachable wrong outcome leaves it unmet while
  the other checks stay satisfiable; a tool refusal is not one. Otherwise reject as
  inconsequential_mistake and name the check. Every requested deliverable or explicit prohibition
  must map to a check.
- Realize every Design lever. Request levers shape the wording: refer by context, leave logically
  required steps implied, imply the constraint, weave the latent need into the narrative, and
  never state what the solver must work out. State outcomes, not the operations that reach them.
- When a call picks one record among peers (carriers, filings, accounts), tool_calls first read each
  peer's distinguishing attribute, and the request or a public rule makes the pick the only valid one. World levers bind to records that actually exhibit
  them. If a lever cannot be realized derivably, reject and name that lever.
- Keep exactly three top-level fields: task, tool_calls, evidence. The task object has exactly
  request and reference_reply. Put tool_calls beside task, never inside it; omit notes and commentary.
- On a format or binding-shape rejection, correct the named syntax while preserving the request
  and unaffected reference calls, arguments and evidence bindings; return the complete packet.
  Do not drop a legitimate obligation or append exploration calls to an already valid plan merely
  to repair its output format. Observed opening facts remain usable after a world reset; recheck
  write-dependent facts. Change semantic content only when feedback or new evidence requires it.
- A malformed or refused discovery call does not establish that a record or capability is absent.
  Correct the framing and argument types, then use a clean lookup before claiming missing evidence.
- Reject only a demonstrated problem: inaccessible_evidence, unsupported_transition,
  no_eligible_option, scope_contradiction, inconsequential_mistake or non_derivable_plan. A needed
  value that no public tool exposes but the persona would know is not a reason to reject: state
  it in the request as the user's decision.

# Output
Return one <proposal> containing exactly one of these shapes:

1. Complete proposal:
{"task": {"request": "natural user request",
          "reference_reply": "brief final assistant reply after successful calls (not graded)"},
 "tool_calls": [{"id": "call_id", "tool": "available_public_tool", "arguments": {}}],
 "evidence": {"design_check_id": {
   "task_description": "verbatim phrase from task.request",
   "basis": "public source and rule for an implied obligation",
   "binding": {"assertions": [{"id": "facts", "op": "rows_equal",
     "scope": "complete subject set and joins", "fields": ["subject", "value"],
     "expected": [{"subject": "discovered identity", "value": "publicly derived target"}],
     "sources": [{"kind": "request", "quote": "verbatim phrase from task.request"}]}],
     "allowed_variation": "supported routes and incidental fields",
     "unbound_fields": {"Env.collection.field": "why any value is acceptable (optional)"}}}}}
Give each check task_description, basis, or both; keep assertions and allowed_variation inside binding.

2. Final rejection:
{"rejection": {"reason": "exactly one of the reason codes above", "evidence": "..."}}
The evidence names the failing check ids and ends with "Supported instead:" and the nearest
transition or evidence you verified works in this world, or "none found".

Enclose the object in <proposal>...</proposal> or return it directly.

""" + REQUEST_RULES + GOAL_MAPPING_RULES + BINDING_RULES

PROPOSE_STORAGE_CONTRACT = """# Binding Storage Contract (authoring metadata)
The ## headings below name the canonical environment keys. Use their exact case for unchanged
assertion.env and initial source.env; public tool prefixes are separate, often lowercase names.
rows_equal and rows_include assertions use scope to describe collection selection; do not add env.
The models describe raw stored state for binding paths, not the API response envelopes. If raw
lines is List[str], do not copy expanded API lines.data into a storage path; follow those ids
using the raw model's declared relationships and collections.
Schema defaults are not discovered instance facts. Discover actual record ids, values and policy
inputs through public tools; neither the schema nor a solver-written readback proves those facts.
No current hidden world records are supplied by this schema block.

{schema}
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

# Conversation History
{history}
"""


PROPOSE_USER_PROMPT = """{context}

# Design TaskSpec
{design}

{start_plan}{feedback}
Inspect the public tools, then realize or reject this design.
The reference solution may contain at most {max_plan_calls} public tool calls; there is no minimum.
"""

PROPOSE_START_PLAN = """# Parent task (verified on this world; extend it, re-verify every value with tools, never copy ids blindly)
The Design TaskSpec above evolves this judged parent task. Its calls succeeded on this world; build
the new request and plan on them and add the work the new or widened checks need.
For inherited checks this Design does not widen, copy the parent's reviewed binding exactly,
including assertion scopes and allowed_variation. Only sources may refresh to cite the child
request; do not narrow subjects, joins, preservation or supported solution routes. Bind new or
widened checks from public discovery as usual.
{parent}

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
   and name every part you did not materialize in your summary. An external record the Event
   announces (a received notice, a counterparty's new account or filing) that your permissions can
   write and no public user tool creates is a required effect; if that write fails, return
   <blocked>. When your permissions have no path for it at all, the news reached the user outside
   the system: write nothing and say so in the summary, never a metadata pointer to a record that
   does not exist. Add no forks, distractors or stale records beyond it.
7. If the contract cannot be realized within the policy and domain rules, return
   <blocked>specific unsupported requirement</blocked>. Otherwise return
   <summary>realized facts and relevant paths</summary>.
   For an unchanged valid event, use <summary>No changes required: [existing evidence].
   [Which of the event's work is still undone, and which the committed history already did.]</summary>.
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
- Read the query and complete trajectory first. Use existing successful tool results
  for supported facts. Make only the read-only probes needed for truncated, missing, disputed or
  possibly stale evidence. Stop once every check has adequate evidence; do not solve the task.
- Label every supplied check independently, including when another check already fails. Missing
  decisive evidence is unverified, not assumed success. Never credit your own calls as candidate work.
  The same action may violate several frozen obligations. A case's target does not make other
  checks true: label actual facts, never a counterfactual with that action undone.
  A constraint passes when its protected condition holds and its prohibited action did not occur,
  even if no requested work was done.
- Verify the requested people, records, values and material relationships. A successful write on
  the wrong object, or a finding marked closed while its mismatch remains, does not complete work.
  For a result derived from approval, preserve its subject, resource and authorized time interval;
  check only relationships and fields relevant to that requested result.
  Compare requested values and destinations with the query and authoritative source facts;
  a nonempty value or successful write does not establish the correct value or destination.
  Judge a stored message or note by its structured fields (recipient, subject, linked record,
  type), never by its wording; require a counterparty answer only when the task asks for one.
- For several items in one request, verify each item's own required outcome and relationship; a
  batch count or shared parent does not prove every item is handled. Accept any supported public
  representation of a relationship rather than requiring an unnamed field.
- The final reply is context only: a claim in it never satisfies or fails a check. Label every
  check from the executed calls and the resulting state.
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
  a broad task phrase does not authorize every field-specific predicate in a Design check, unless
  the check's evidence cites a public basis that determines it; then verify against that basis.
- Verification tools must be read-only. A verification run that changed state is discarded.

# Output
Return each required tag once. Put concise reasons and decisive evidence in evidence:
<decision>true or false</decision>
<evidence>What passed, failed, or could not be verified, and why.</evidence>
Include check_results when requested below.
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

{verification_contract}
"""

CHECK_RESULTS_PROMPT = """
Also return <check_results>JSON object mapping EVERY TaskSpec check id to true/false</check_results>.
The decision must equal the conjunction of these results. Label each check only by its own frozen scope.

Then judge the whole request independently of the checks:
<request_satisfied>true or false</request_satisfied>
It is false when the attempt leaves a requested outcome undone, breaks an explicit prohibition or
scope ("only", "each", "leave ... as is", "do not ..."), leaves a superseded or wrong record active
beside the corrected one, or makes an irreversible business change nobody asked for (an extra
payment, filing, approval, termination, cancellation, or a status change on another record).
Reads, ordinary bookkeeping, recovered errors and supported alternative routes do not make it false.
When it is false while every check is true, also return
<request_gap>{"quote": "the exact request words left unmet", "problem": "what the attempt did or left undone"}</request_gap>.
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
- A write target learned by a preceding discovery call is derivable when the query, history or an
  earlier public result singles it out among the records that call returned. Picking one of
  several listed records that no stated fact distinguishes is not derivable: name the call and
  the competing records. A private record key copied directly into a write is not derivable.
- The plan need not be unique or optimal. Judge whether this plan is derivable, not whether another
  plan exists.
- A free parameter is not material: a value the request and public rules leave to the solver, where
  any valid choice serves (a reply deadline, a horizon, a note, a reference label). Reject one only
  when it contradicts the request, a public rule or a tool constraint.
- A value computed from earlier results in this plan (a sum, a filter, a date offset) is derivable
  when the computation is ordinary and unambiguous.
  Whether the plan covers the whole request is not your concern.
- The closing final_reply is neither a call nor graded: do not judge its wording.
- Reject with the exact call ID and argument when a provenance link is missing, circular, private,
  semantically unrelated, or dependent on a later result.

# Output
Return exactly:
<decision>true or false</decision>
<evidence>Concise derivability evidence, naming any failing call and argument.</evidence>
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

Judge whether every material call and argument is derivable from the public evidence above.
"""
