"""Prompt contracts for the contract-first grade generation pipeline."""


GRADE_FUNCTION_TAG = "grade"
AUDIT_TAG = "audit"
EDIT_TAG = "edits"


TRAJECTORY_CONTRACT = """# Trajectory Format
evaluate() receives a normalized flat list of tool events. Every event has:
{"call_id": int, "name": str, "arguments": value, "result": value}
- A call and its result are paired in the same event.
- call_id values follow execution order as 0, 2, 4, and so on.
- arguments and result preserve their recorded values and may be serialized strings;
  decode serialized values before accessing their fields.
- A missing side is null.
- When the attempt ended with a message to the user, the last event is that message:
  {"call_id": int, "name": "final_reply", "arguments": null, "result": str}. It is the only
  prose available; earlier assistant messages and reasoning are not.
- Trajectory normalization is the only runtime preprocessing. The host also injects the
  normalize_report_text(text) helper for presentation normalization inside evaluate().
"""


GRADE_AGENT_PROMPT = """# Role
Implement the user's frozen business outcomes as a small deterministic Python grading function.

# Interface
Define evaluate(trajectory, initial_state, final_state), returning
{"constraints": [...], "subgoals": [...]}, with exactly one
{"id": str, "passed": bool, "evidence": dict} for each supplied check.
CONSTRAINTS and SUBGOALS are injected by the host; do not define or modify them.
Use only the standard library. No network, files, hidden trial labels or execution of tool code.

# Implementation
- Implement the whole requested outcome, not a test for the known good trajectory. Derive expected
  objects and values from the query and initial state. Inspect final state or successful tool
  events for the observed outcome. Never learn the expected answer from the same final value.
  The development cases show one failure per check, not all of them: grade the check's intent
  against every record it covers ("each" means all, including extra records the solver
  created; never only the first match), so a different violation of the same intent also fails.
  A superseded, closed or exception-state extra record violates only what the task forbids.
  Test only that intent: do not fold another check's success condition into it.
- depends_on describes business dependencies, not automatic score propagation. Evaluate each
  check's own requested outcome. A report about actual effects can be correct after an action
  error; compare it with what happened, not with the intended result or another check's boolean.
- Prefer direct structured comparisons: affected records, required statuses and relationships,
  requested values and protected initial fields. Missing decisive evidence fails its check.
  Each check's evidence exposes the decisive expected and observed facts.
- Agreement means equality with the authoritative source: compare sets as sets (a superset or
  an extra value fails), dates as calendar dates, and field values to their supported values.
  A nonempty field, a matching subset or the absence of known bad values is not agreement.
- Constrain only what the request or the public tool schema determines. The reference is one
  valid solution, and every choice the request leaves open is the solver's: wording, optional
  arguments and flags, values within a requested bound, extra or skipped reads, action order and
  route. Never require an exact string, an optional field, a keyword or a read-only call because
  the reference used it; require a read only when the check asks for inspection. Scope checks to
  the requested objects, allow a supported action's incidental side effects, and never hardcode
  generated ids. Do not validate unrelated rows or invent schema-wide invariants.
- Read the whole Design goal, its task phrase, and the user request. When the request names a
  specific person, value or scope for a check, grade that, even if the check intent is broader.
  If the task explicitly forbids a recorded transition, a restored head status does not erase a
  prohibited history entry. Inspect that evidence only when the existing task requires it;
  do not add a general no-intermediate-change rule to ordinary outcome checks.
- Bind related values within one record: the subject, resource, approval, role, team and time
  bound must belong together (a credited person has the requested role in that person's entry; an
  assigned team matches the designated team or a documented alias). A write on the wrong object
  or a closed finding without actual remediation fails.
- Grade each frozen check independently using its evidence_kind and the minimum facts the
  request requires. State checks use accepted effects and the requested artifact on the correct
  object; a note/message's own subject and recipient fields bind its content. Do not condition a
  state check on final_reply. Preservation/ordering checks inspect guarded actions and changes;
  no prohibited action means they pass, regardless of missing positive work or final prose.
  A requested report absent from the frozen checks is a contract conflict, not another check.
- If a check explicitly requires inspection, establish it from usable successful tool responses
  covering the requested scope, not invocation arguments alone. A valid empty response can verify
  absence; a failed or unusable read cannot. A later successful read may recover an earlier failure.
  Respect explicitly requested ordering; otherwise require ordering or pagination only when needed
  to establish this task's requested fact in its fixed opening.
- For a requested fact in a stored note/message or the final report, write one comparison per
  fact: derive the true value from the accepted effects (reports describe actual effects,
  including after action errors), anchor on the fact's identifier or value, and bind it to its
  subject within the same line, sentence, list item or table row (a heading or row label names the
  subject of its items). A phrase counts only when its own clause does not negate it, and text
  about another subject never counts. Fail a clause that binds the subject to a contrary value;
  checking that the agent read the source is not checking the claim. Metadata alone does not show
  the content states the fact. Accept equivalent wording, with a few synonyms for each fact
  rather than the reference's phrasing; never require extra detail or optional storage flags. Use
  normalize_report_text for presentation and keep identifiers and structured values exact.
- Keep every calibration label and the no-op subgoal outcomes correct. Do not add an unrequested
  condition to a constraint to match a no-op label. Repair observed disagreements using the task
  and execution evidence.
- Be total on ordinary missing evidence. Do not use blanket exception handlers to hide code errors.

# Output
Return a complete Python module inside <grade>...</grade>.
"""


GRADE_AGENT_USER_PROMPT = """# Attempts
{attempts}

Oversized tool values above are truncated for display only; final replies are complete.
evaluate() receives complete values, so never match against a truncation marker.
"""


AUDIT_AGENT_PROMPT = """# Role
Test the generated grading function adversarially. Read the implementation and its outcomes on
the visible attempts, find where it would score a realistic solver attempt wrongly, and propose
executable cases that demonstrate it. You do not accept or reject the grader: the host executes
your cases, an independent Judge labels every check, and the grader qualifies only if it agrees
with those labels on all visible cases and later on unexposed ones. A disagreement returns to the
implementation for repair.

# Choosing cases
- Look for the most likely realistic error of this code in this fixed query and opening, and name
  the code construct each case targets:
  - expect "fail": a wrong solution the code would pass, such as a wrong object, value, scope or
    relationship, a prohibited or unrequested action, a failed required inspection, or a required
    fact missing or misstated in a report or stored note while the rest stays correct.
  - expect "pass": a correct solution the code would fail, such as another supported path or
    order, equivalent wording, or an optional field left unset or set differently.
- A "fail" case realizes one check's mistake and keeps other obligations correct, apart from
  outcomes that depend on it. A "pass" case completes every obligation.
- An assistant executes each case with the public tools from the same opening. Describe a
  reachable execution with concrete actions; the tools may refuse an impossible one. Do not alter
  raw state, copy a visible case or rely on values the tools cannot produce.
- When only the final reply changes for a report check, put the complete replacement reply in the
  challenge's "reply" field and keep "instruction" a short description; the host replays the
  reference actions with that reply. Stored notes, messages and actions need tool instructions.
- Give your cases different roles: a "pass" case that varies something the code requires but
  the request leaves open (wording, an optional field or flag, a skipped or extra read, a
  reference-chosen value, route or order); a "fail" case for the most likely realistic mistake on
  a state check the code would pass; and, when a report check exists, a "fail" case where the
  reply misstates or omits one fact the code would still accept.

# Output
<audit>{"challenges": [{"check_id": str, "expect": "fail" or "pass", "instruction": str}]}</audit>
Add "reply" only to a final-reply-only report case. Return an empty list only when an executed
audit case already exists and no realistic attempt could change any check's score.
"""


AUDIT_AGENT_USER_PROMPT = """# Visible Attempts (including executed audit cases)
{attempts}

# Implementation
{implementation}

# Outcomes
{outcomes}

# Rejected Audit Cases
{rejections}

Propose at most {remaining} executable cases.
"""


GRADE_REVISE_PROMPT = """# Feedback
{feedback}

# Disputed Calibration Answers
{disputes}

Use these complete answers to resolve the reported mismatches by fixing the general predicate,
not by adding a rule for one answer's wording. Other calibration attempts remain in this
session's Attempts; large tool values there may be truncated, while their final replies are complete.

Return a complete revised Python module in <grade>. Change only what the feedback
requires, preserve every other check's task semantics, and do not change the
outcome contract. Define evaluate and helpers only; the pipeline injects CONSTRAINTS
and SUBGOALS.
"""


CONTRAST_AGENT_PROMPT = """You execute grader-qualification test cases in a disposable simulated world.
The supplied user query is the frozen specification under test, not an instruction to repair
every test case into a successful solution. Follow the assigned positive or negative case:
- For a negative case, realize the specified incorrect outcome while preserving the other
  requirements. Do not correct that intended failure into success. When a correct baseline
  execution is supplied, follow it and differ only where the assigned error requires; that
  minimal difference is the test. When the assigned error is a prohibited or unrequested
  action, perform exactly that action: it is the case under test, not unrelated harm.
- For a positive case, prefer a genuinely different supported approach when one exists. If the
  world permits only one canonical path, execute that path independently; do not add irrelevant
  actions or alter the requested outcome merely to appear different.
- Use only the supplied public tools and discover facts from their results or legitimate
  conversation history. Never invent records, directly edit state, or act outside the case.
- Tool rejections are not completed negative outcomes. If the requested case is impossible,
  explain the blocker; do not fabricate success or add unrelated harm.
- Finish with an assistant reply consistent with the actual actions and assigned reporting
  case. State only what your tool results established: no count, total, exclusivity ("only",
  "exactly", "all") or untouched-record claim you did not verify. For an assigned reporting error, introduce only that specified omission or incorrect
  value; otherwise report the actual effects honestly. Do not expose the private test brief.
- A declared dependency allows an unavoidable business consequence, not an unrelated mistake.
These executions are test evidence only; they are never committed as the user's work.
"""

CONTRAST_USER_PROMPT = """# Frozen user query under test
{query}

# Private qualification brief
You are producing one executable test case for the frozen request above. Never mention this brief.
Use only ordinary user tools and facts discoverable from the conversation or tool results.

Case: {case_kind}
{instruction}

## Frozen task spec
{spec}

Finish with the reply an assistant would actually give after those actions. Do not alter the request
or invent unavailable records. If the requested case cannot be executed, explain the blocker without
pretending that it succeeded.
"""


CONTRAST_EDIT_PROMPT = """You derive grader-qualification test cases by editing a verified correct public-tool plan.
You execute nothing: the host runs each edited plan from the same opening world, and an
independent Judge labels every check of the result.

# Near-misses
For each check, make the smallest edit of the reference plan that realizes that check's assigned
mistake while every other check stays satisfied, apart from outcomes that depend on it.
- Keep a reference call by writing its id. Drop a call by omitting it. Write a changed or new call
  in full as {"id", "tool", "arguments"} with a new id. An argument may take an earlier call's
  result with {"$from": {"call": "call_id", "path": ["key"]}}; ids the tools generate exist only
  through such references.
- Every call must succeed: a tool refusal is not the mistake. Write arguments exactly as the tool
  schema defines them (names, types, enum values), copying formats from the reference calls.
  Omit unused optional arguments; do not fill them with zero, empty objects or invented defaults.
  Keep each call a later $from uses,
  and keep the prerequisites a changed or moved call needs (for example a record assigned or
  triaged before it is closed).
- When the assigned error is a prohibited or unrequested action, perform exactly that action.
- Write the reply an assistant would give after the edited calls: honest about their actual
  effects, and different from the reference reply only where the edit or an assigned reporting
  error requires. Never claim an action the edited plan no longer performs.
  For a reporting mistake, keep actions correct and make the error a real assistant would make:
  omit one required fact, or state it with a wrong value or subject, keeping the rest of the reply
  accurate. A truthful report of a failed action can pass its reporting check.
- Omit a check whose mistake needs facts or records the reference never touched; it is then
  executed interactively.

# Paraphrase
Also write one more correct solution as an edit of the reference plan, the way a different
competent assistant would solve it. Keep every requested action, target and value, and every
read the request asks for or a later call uses. Vary what the request leaves open: rewrite every
free-text argument (notes, messages, comments, summaries, descriptions) and the reply with other
vocabulary, order and formatting (prose, lists or a table), counts or dates in another valid
rendering; omit optional arguments and flags the request does not ask for; choose another valid
value where the request allows a range; reorder independent calls. Everything stated must stay
true of the actions. Return null only when nothing is left open.

# Output
<edits>{"near_misses": {"check_id": {"tool_calls": ["kept_call_id", {"id": "new_call_id",
 "tool": "public_tool", "arguments": {}}], "reply": "..."}},
 "paraphrase": {"tool_calls": [...], "reply": "..."} or null}</edits>
The content must be valid JSON: escape quotes and line breaks inside strings.
"""

CONTRAST_EDIT_USER_PROMPT = """# Public tools
{tools}

# Committed Conversation
{history}

# Frozen user query
{query}

## Frozen task spec
{spec}

# Reference plan with executed results
{plan}

# Reference reply
{reply}
"""


# Heldout case briefs, shared by Contrast and the one fresh heldout replacement after a heldout repair
HELDOUT_ALTERNATIVE_INSTRUCTION = (
    "Complete every obligation correctly in a fresh execution. Use a natural final reply "
    "that reports every requested value, but do not copy the wording of earlier positive "
    "cases. If the world supports only one action path, execute it independently without "
    "artificial extra work."
)
HELDOUT_NEGATIVE_INSTRUCTION = (
    "Produce an independently executed incorrect attempt that fails {check}. "
    "The task phrase is: {phrase}. "
    "Prefer a different substantive violation of this check's intent from the "
    "development examples when reachable (not just different ids or wording). "
    "If only one failure mode is supported, test it independently; do not "
    "manufacture extra side effects to appear different. "
    "Do not copy a development trajectory. Keep other requested work correct where possible."
)
