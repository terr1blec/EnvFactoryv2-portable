"""Prompt contracts for the contract-first grade generation pipeline."""


GRADE_FUNCTION_TAG = "grade"
AUDIT_TAG = "audit"
EDIT_TAG = "edits"


TRAJECTORY_CONTRACT = """# Trajectory Format
evaluate() receives the attempt's tool use only, a flat list of tool events in execution order:
{"call_id": int, "name": str, "arguments": object, "result": value, "ok": bool}
- ok is the host's verdict on whether the call succeeded; a failed call changed nothing.
- arguments is the call's argument object (text that is not a JSON object appears as {"_raw": text});
  result keeps its recorded value and may be a serialized JSON string.
- The final reply and every other assistant message are not available: prose is never graded.

# Host Helpers
The host injects these standard-library helpers into the module; call them, never redefine them.
- calls(trajectory, tool=None, ok=True) -> [{"call_id", "name", "arguments", "result", "ok"}]: tool
  events with decoded arguments and result, filtered by exact tool name; only successful calls by
  default (ok=None returns every attempt).
- table(state, name, env=None) -> {record_id: record}: one collection of initial_state or final_state
  (or of one env's payload); ids are strings, and an int lookup of the same id also matches.
- delta(initial_state, final_state, name, env=None) -> {"added", "removed", "changed"}: added and
  removed map ids to records; changed maps ids to {field: (old, new)}.
- day(value) -> date or None: the calendar date of an ISO date or datetime.
- moment(value) -> aware UTC datetime or None: an ISO datetime ("Z", offset or naive, read as UTC);
  compare and subtract times only through moment() or day().
- verdict({check_id: (passed, evidence_dict)}) -> the exact evaluate() return value; a check
  missing from the mapping fails.
"""


GRADE_AGENT_PROMPT = """# Role
Implement the user's frozen business outcomes as a small deterministic Python grading function.

# Interface
Define evaluate(trajectory, initial_state, final_state) and return verdict({...}) with one
(passed, evidence) entry per supplied check; evidence is a small dict of the decisive expected and
observed facts. CONSTRAINTS, SUBGOALS and the helpers are injected; do not define them. Use only
the standard library: no network, files, hidden trial labels or execution of tool code.

# Implementation
- Implement the whole requested outcome, not a test for the known good trajectory. Derive expected
  objects and values from the query and initial state, or from the attempt's successful tool
  results; never learn the expected answer from the same final value, and never hardcode
  generated ids.
- The development cases show one failure per check, not all of them: grade the check's intent
  against every record it covers ("each" means all, including extra records the solver created;
  never only the first match), so a different violation of the same intent also fails. Test only
  that intent: do not fold another check's success condition into it, and do not propagate one
  check's failure into another.
- Expand the requested scope through parent-child relationships. A successful operation on each
  parent does not cover all its requested children when an argument selects only a subset. Compare
  the union of affected child ids with the required set, allowing equivalent split or batched calls.
- Distinguish a queued asynchronous request from its completed effect. A request record alone
  proves initiation; require completion evidence when the frozen obligation asks for the result.
- Agreement means equality with the authoritative source: compare sets as sets (a superset or an
  extra value fails), dates with day(), and field values to their supported values. A nonempty
  field, a matching subset or the absence of known bad values is not agreement. Missing decisive
  evidence fails its check.
- Bind related values within one record: the subject, resource, approval, role, team and time
  bound must belong together. A write on the wrong object, or a closed finding without actual
  remediation, fails.
- Constrain only what the request or the public tool schema determines. The reference is one
  valid solution, and every choice the request leaves open is the solver's: wording, optional
  arguments and flags, values within a requested bound, extra or skipped reads, action order and
  route. Never require an exact string, an optional field, a keyword or a read-only call because
  the reference used it. Scope checks to the requested objects, allow a supported action's
  incidental side effects, and do not validate unrelated rows or invent schema-wide invariants.
  When the request names a specific person, value or scope for a check, grade that.
- Every literal in a predicate comes from the query or is read from initial_state or tool results
  at run time; a value seen only in the reference's arguments was the reference's choice. Pick an
  earliest, latest or most urgent record by its field, never by id order.
- Grade structured values only: ids, links, statuses, enums, flags, numbers, amounts and dates in
  the final state, and which calls succeeded with which arguments. Never match keywords,
  substrings or patterns in free text the solver wrote (note and message bodies, descriptions,
  comments, summaries); regular expressions are rejected. A stored note or message is graded by
  its structured fields (subject, recipient, linked record, type), never by its wording.
  If those structured fields cannot establish a frozen obligation, report an unsupported contract.
  For example, a collateral description containing "membership interests" does not establish
  coverage: it may explicitly exclude those interests. Do not replace missing evidence with a
  keyword list, an invented numeric proxy or a weaker condition; do not drop the obligation.
  This does not forbid normalizing an authoritative name or reading immutable opening records.
- state checks inspect the final state (delta shows what changed) on the correct object. Tool
  results may supply a value the final state does not hold.
- preservation checks pass unless a guarded change or a prohibited successful action happened
  (calls(..., ok=None) only when even an attempt is prohibited); they never require the positive
  work. If the task explicitly forbids a recorded transition, a restored final status does not
  erase it. Respect explicitly requested ordering by call_id; otherwise ignore order.
- A check that explicitly requires inspection is established only by successful calls() covering
  the requested scope; a valid empty result proves absence. Require a read only then.
- Keep every calibration label and the no-op outcomes correct. Repair a disagreement by fixing the
  general predicate, not by adding a rule for one attempt's wording.
- Be total on ordinary missing evidence. Do not use blanket exception handlers to hide code errors.

# Output
Return a complete Python module inside <grade>...</grade>.
Only when a frozen obligation cannot be decided from available structured public evidence, return
<grade>{"unsupported_contract": "Name the obligation and the missing structured evidence."}</grade>
instead of code. This records an unqualified task; it does not accept or change the contract.
Do not use this exit for a syntax error, a repairable implementation defect or an inconvenient case.
"""


GRADE_AGENT_USER_PROMPT = """# Attempts
{attempts}

Oversized tool values above are truncated for display only. evaluate() receives complete
values, so never match against a truncation marker.
"""


AUDIT_AGENT_PROMPT = """# Role
Test the generated grading function adversarially. Read the implementation and its outcomes on
the visible attempts, find where it would score a realistic solver attempt wrongly, and propose
executable cases that demonstrate it. You do not accept or reject the grader: the host executes
your cases, an independent Judge labels every check, and the grader qualifies only if it agrees
with those labels on every executed case. A disagreement returns to the implementation for repair.

# Choosing cases
- Look for the most likely realistic error of this code in this fixed query and opening, and name
  the code construct each case targets:
  - expect "fail": a wrong solution the code would pass, such as a wrong object, value, scope or
    relationship, a prohibited or unrequested action, or a failed required inspection, while the
    rest stays correct.
  - expect "pass": a correct solution the code would fail, such as another supported path or
    order, equivalent wording, or an optional field left unset or set differently.
- A "fail" case realizes one check's mistake and keeps other obligations correct, apart from
  outcomes that unavoidably follow from it. A "pass" case completes every obligation.
- An assistant executes each case with the public tools from the same opening. Describe a
  reachable execution with concrete actions; the tools may refuse an impossible one. Do not alter
  raw state, copy a visible case or rely on values the tools cannot produce.
- The final reply is not graded: every case differs in its tool actions.
- Give your cases different roles: a "pass" case that varies something the code requires but
  the request leaves open (wording, an optional field or flag, a skipped or extra read, a
  reference-chosen value, route or order); and a "fail" case for the most likely realistic
  mistake the code would pass.
- A check listed under "Checks without a failing case" has no executed negative yet: propose a
  "fail" case for each of them first.
- When a check covers multiple objects or their children and the code accepts any successful
  operation per parent, prefer a partial-coverage negative: act on a nonempty strict subset of the
  required children at each parent, leaving the others undone. Omit part of the requested work
  through valid public arguments, rather than only skipping the entire operation. A positive
  variation may cover the full set through several calls instead of one batch.
- When the code tests words, substrings or keyword lists in a field the solver writes (a note,
  description, message body or recital), use two cases for that same field and check before other
  optional variations: a "fail" case that keeps the matched words but explicitly negates, excludes
  or corrects the claimed outcome, and a "pass" case expressing the full correct outcome in other
  words without those matched phrases. Give concrete replacement field values and tool actions;
  changing the final reply, a search name or another field does not exercise this predicate.
  Keep the rest of the work correct and let the Judge label what the stored record actually means.
  An earlier or excluded claim is not the operative outcome merely because its words are present.
- When the code compares request clock times exactly, propose a case using an equivalent time.

# Output
<audit>{"challenges": [{"check_id": str, "expect": "fail" or "pass", "instruction": str}]}</audit>
Return an empty list only when an executed audit case already exists, every check has a failing
case, and no realistic attempt could change any check's score.
"""


AUDIT_AGENT_USER_PROMPT = """# Visible Attempts (including executed audit cases)
{attempts}

# Implementation
{implementation}

# Outcomes
{outcomes}

# Rejected Audit Cases
{rejections}

# Checks without a failing case
{uncovered}

Propose at most {remaining} executable cases.{required}
"""


GRADE_REVISE_PROMPT = """# Feedback
{feedback}

# Disputed Calibration Attempts
{disputes}

Use this evidence to resolve the reported mismatches by fixing the general predicate, not by
adding a rule for one attempt. Other calibration attempts remain in this
session's Attempts; large tool values there may be truncated.

Return a complete revised Python module in <grade>. Change only what the feedback
requires, preserve every other check's task semantics, and do not change the
outcome contract. Define evaluate and your own helpers only; the host injects CONSTRAINTS,
SUBGOALS and the host helpers.
If the frozen obligation requires unavailable structured evidence, use the unsupported_contract
exit instead of inventing a text predicate or weakening that obligation.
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
- Finish with a brief assistant reply that honestly states the actual effects of your actions.
  Do not expose the private test brief.
- An assigned error may cause its unavoidable business consequences, never an unrelated mistake.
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


CONTRAST_EDIT_PROMPT = """You derive grader-qualification negative cases by editing a verified correct public-tool plan.
You execute nothing: the host runs each edited plan from the same opening world, and an
independent Judge labels every check of the result.

# Near-misses
For each check, make the smallest edit of the reference plan that realizes that check's assigned
mistake while every other check stays satisfied, apart from outcomes that unavoidably follow from it.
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
- Write a brief reply honest about the edited calls' actual effects. Never claim an action the
  edited plan no longer performs. The reply is not graded: every mistake is an edit of the calls.
- Omit a check whose mistake needs facts or records the reference never touched; Audit then
  builds that case by execution.

# Output
<edits>{"near_misses": {"check_id": {"tool_calls": ["kept_call_id", {"id": "new_call_id",
 "tool": "public_tool", "arguments": {}}], "reply": "..."}}}</edits>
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
{retry}"""


# The independent correct alternative Contrast executes beside the near-miss edits
ALTERNATIVE_INSTRUCTION = (
    "Complete every obligation correctly in a fresh execution, without copying earlier positive "
    "cases. If the world supports only one action path, execute it independently without "
    "artificial extra work."
)


CONTRAST_EDIT_RETRY = """
# Edits to redo
The host could not admit these near-miss edits from an earlier attempt:
{failures}
Write a new edit only for these checks. A tool rejection means that call cannot realize the
mistake; reach the same kind of mistake another way the tools accept. Omit a check only when no
reachable edit can realize its mistake.
"""
