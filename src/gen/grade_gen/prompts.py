"""Prompt contracts for the contract-first grade generation pipeline."""


GRADE_FUNCTION_TAG = "grade"
AUDIT_TAG = "audit"
EDIT_TAG = "edits"


TRAJECTORY_CONTRACT = """# Trajectory Format
evaluate() receives the attempt's tool use only, a flat list of tool events in execution order:
{"call_id": int, "name": str, "arguments": object, "result": value, "ok": bool}
- ok is the host's verdict on whether the call succeeded. An executed call may mutate state
  before returning an error; ok=False does not prove that nothing changed.
- arguments is the call's argument object (text that is not a JSON object appears as {"_raw": text});
  result keeps its recorded value and may be a serialized JSON string.
- The final reply and every other assistant message are not available: prose is never graded.

# Attempt Display
Each evidence packet has a shared events list. Its attempts' trajectory_refs are zero-based
indices into that packet's own list, in execution order; repeated references are repeated calls.
Runtime still receives the complete flat trajectory above. Oversized tool values are truncated
for display only; never match against a truncation marker. This also applies to new Audit attempts.

# Host Helpers
The host injects these standard-library helpers into the module; call them, never redefine them.
- calls(trajectory, tool=None, ok=True) -> [{"call_id", "name", "arguments", "result", "ok"}]: tool
  events with decoded arguments and result, filtered by exact tool name; only successful calls by
  default (ok=None returns every attempt).
- table(state, name, env=None) -> {record_id: record}: one collection of initial_state or final_state
  (or of one env's payload); ids are strings, and an int lookup of the same id also matches.
  table() and delta() index list rows by ID, or by position when IDs are missing or repeat; use
  original lists when multiplicity matters. Each record is a copy carrying "@record":
  [env, collection, record_id], the claim the host needs (see Interface).
- same_records(actual, expected, fields) -> bool: unordered multiset of row dictionaries
  projected onto nonempty unique field names. Pass lists/tuples already selected to the requested
  scope; unexpected multiplicity, missing rows/fields and extra rows fail. Unlisted fields are ignored.
  Text compares without regard to case, spacing or punctuation ("Dr. Lee" equals "dr lee");
  numbers compare by value, Boolean values are distinct, and nested list order matters.
  Choose this helper only when the obligation requires exact membership, not mere inclusion.
- delta(initial_state, final_state, name, env=None) -> {"added", "removed", "changed"}: added and
  removed map ids to records; changed maps ids to {field: (old, new)}. A missing/null field
  transition is retained as (None, None); Boolean/numeric changes are retained too.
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

# Implement each check
Use ordinary Python in three clear steps: derive expected facts, select observed facts, compare
them and return decisive expected/observed evidence. Reuse the host helpers for shared mechanics;
do not build another rule engine. Keep each check independent of other checks' success.

- Before writing code and during every repair, check the frozen bindings against the exact
  request, public facts and supplied untouched-state results. A preservation check that must
  pass on the unchanged opening cannot also require a new purchase or fulfillment. If actual
  observations cannot satisfy the immutable comparison without contradicting that obligation,
  use unsupported_contract with the check/assertion and conflicting facts. Do not fabricate
  observed rows, change expected values, or repair selectors to disguise a contract contradiction.
  A supplied Judge/no-op label alone is not proof of a binding contradiction. Ground the diagnosis
  in the exact request and public facts; if these contradict a supplied label, explain the
  inconsistent inputs rather than forcing a faithful observer to agree with that label.
- Ground expected business facts in the full request and authoritative initial records or public
  sources identified by the check's evidence. A value the request states (a date,
  amount, count, flag, status or party) is an expected fact: compare the recorded field with it.
  The public basis guides verification; it cannot add unsupported obligations. A successful tool
  result is usable as a source only when its value is independent of the solver's writes. Writing
  a value and reading it back does not establish that it is correct. Never copy reference-generated
  ids or reference-only choices; documented schema enums and ordinary calculation constants are allowed.
- Identify people and records by stable identifiers from the opening (ids, tax ids, dates of birth),
  never by name tokens a solver can type: a second row named "E. Ruiz" is not the same claimant.
- Select the complete requested scope using explicit environment keys and parent-child links.
  "Each" covers every required member, not the first match or one child per parent. Bind identity,
  value, role, resource and time within the same record. Derive earliest/latest/priority choices
  from their fields, not id order. Include newly created rows when they belong to that scope.
- Match the comparison to the obligation: exact fields, required inclusion, exact set/multiset,
  numeric bound or time interval. Use same_records() for exact identity/value rows; count plus
  total is insufficient (David 25%, Sarah 75% is not David 50%, Sarah 50%). Extra rows fail only
  when exact membership or a prohibition requires it. Handle duplicates, zero/negative values,
  units and rounding explicitly according to the domain; do not silently filter bad values.
  Use day() for calendar rules and moment() when clock time matters.
- Prove state outcomes in final_state; tool results can establish facts not persisted there.
  A queued request proves initiation, not completion. A closed finding alone does not prove
  remediation. Require successful read coverage only when inspection itself is explicitly
  required; a valid empty result can prove absence. Allow equivalent split or batched calls.
- The host fails any record an attempt adds, changes or deletes that no observed row claims
  (bookkeeping fields, append-only logs and what the env changes on opening aside). Your checks
  still own the requested scope and every value they grade.
- For preservation, use delta() on every protected collection, including related orders/charges;
  inspect additions, removals and changed fields, not a handpicked status whitelist. Protected
  objects can lie outside the positive-work scope. Apply the shared outcome contract: recovered
  reversible mistakes alone do not fail, but irreversible harm or an explicitly forbidden
  transition/order requires executed-event evidence. Inspect failed calls too when relevant
  (calls(..., ok=None)); a rejected attempt alone fails only if attempts are prohibited.
- Accept choices the request leaves open: generated ids, optional fields, wording, supported
  routes, batching and order, permitted bookkeeping and irrelevant reads. Do not require the
  reference's particular choices or add unrelated schema-wide invariants.
- Grade structured facts, not keywords, substrings or patterns in solver-written notes,
  descriptions or messages. Normalizing authoritative names and reading immutable opening
  records is allowed. If structured evidence cannot establish the obligation, report an
  unsupported contract; never substitute a weaker proxy or drop the check.
- Development cases and no-op outcomes are regression evidence, not an exhaustive rulebook.
  Repair general predicates rather than special-casing an attempt. Missing decisive facts fail
  the relevant check; do not hide implementation errors with blanket exception handlers.

# Output
Return a complete Python module inside <grade>...</grade>.
When required structured evidence is unavailable, or a frozen binding or supplied label
demonstrably contradicts the request and public facts, return
<grade>{"unsupported_contract": "Name the obligation and missing evidence or proven input/contract contradiction."}</grade>
instead of code. This records an unqualified task; it does not accept or change the contract.
This exit is also available during repair. Do not use it for a syntax error, a repairable
implementation defect, or a mismatch that a faithful observer can fix.
"""


GRADE_AGENT_USER_PROMPT = """# Attempts
{attempts}
"""


AUDIT_AGENT_PROMPT = """# Role
Test the generated grading function adversarially. Read the implementation and its outcomes on
the visible attempts, find where it would score a realistic solver attempt wrongly, and propose
executable cases that demonstrate it. You do not accept or reject the grader: the host executes
your cases and a separate Judge labels every check. Definite defects go to bounded repair;
unresolved non-target label disputes return to QueryGen. Qualification requires per-check
agreement, an executed negative per check and an admitted case on the final implementation.
The host already fails any added, changed or deleted record that no observed row claims, and
the Judge reports cases that pass every check but leave the request unmet; spend cases on what
those cannot see: wrong values or unnamed fields on claimed records, members the selector drops,
and correct routes the code rejects.

# Check the contract first
Read the WHOLE query before looking for code defects. Account for every material requested
outcome, prohibition and preservation scope, and distinguish a required result from one reference
workflow. A check or frozen binding may omit a clause or impose a restriction the request does
not support. That defect cannot be repaired by implementing the same contract more faithfully.
- If the frozen contract omits a mandatory obligation or excludes a supported correct route,
  return a contract_finding quoting the relevant request words and explaining the precise
  mismatch and its public evidence. For example, "no money can move" includes payable linked
  remittances, not only reversed claims; a requested corrected balance does not by itself require
  editing in place when public tools also support void-and-repost.
- Use this exit only for a concrete defect in the frozen checks/bindings or an essential outcome
  they cannot observe. If the binding already covers the obligation but the code selects the
  wrong records or normalizes away a fact, propose an executable challenge instead. Mere suspicion,
  an absent test, or your preferred extra restriction is not a contract defect.
- A finding stops qualification for QueryGen review. It is not a proven counterexample, a failed
  check, or negative coverage. Do not add checks, rewrite bindings, silently narrow the request,
  or claim a correct execution fails without evidence that the contract excludes it.

# Choosing cases
- Prefer the failures these graders actually miss, each executed through public tools:
  - the correct new record created while the old wrong or superseded one stays active;
  - the required work plus one more NEW record of the same kind (an extra payment, filing,
    dividend, invoice or notice) that the request did not ask for;
  - the right records found but linked to the wrong party, work, period or parent;
  - a downstream artifact (report, filing, invoice) that copies a wrong upstream value;
  - an ordered request ("fix X, then file Y") done in the wrong order;
  - the observer normalizing away the very field under judgement (a range, date or name).
  A refused action or a target that stays correct supplies no negative coverage.
- Use the frozen binding to pick an untested semantic dimension: complete identity (including
  country), currency/unit, date/chronology, extra member, protected child/reparenting, or supported
  recovery route. One negative per check is not complete dimension coverage. Prefer the simplest
  reachable substitution the observer may omit or normalize away; preserve other obligations.
  After a shared selector/normalizer repair, prioritize an untargeted dimension of an affected
  check. Stay within the existing case allowance; no exhaustive product of variants is needed.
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
- Variation cases in the packet execute some allowed_variation routes. When no executed case other
  than the reference passes, propose one "pass" case for a permitted route not yet executed
  (another supported action or recovery route, a split write, an optional field set differently).
  Otherwise spend a "pass" case only on a concrete false-negative risk this code shows. Prefer a
  simple "fail" case for its most likely wrong-object/value or forbidden effect. Propose only the
  few useful cases needed, leaving budget for a fresh test after repair.
- A check listed under "Checks without a failing case" has no executed negative yet: propose a
  "fail" case for each of them first.
- Start with the simplest mistake the code would pass: a value the request states (a date, amount,
  flag or party) recorded differently, a wrong identity, a missing member or a forbidden write.
  A refused action or a target that stays correct supplies no negative coverage.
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
For a contract defect, return instead:
<audit>{"contract_finding": {"quote": str, "problem": str}}</audit>
Quote the request's actual words. Name the missing obligation or unsupported restriction and
cite the relevant frozen binding and public evidence in problem. Do not include challenges in
this exit: the contract needs review before more cases are generated.
Return an empty list only when an executed case already tests this implementation, every check
has a failing case, and no realistic attempt could change any check's score. After a repair you are
asked again: earlier cases stay as regression evidence, and the revised code needs a fresh case.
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

Use this evidence to resolve each finding as its suggestion says, fixing the general predicate
rather than adding a rule for one attempt. Other calibration attempts remain in this
session's Attempts or are included in the restarted prompt; large tool values may be truncated.
An unresolved independence question remains unqualified for QueryGen to adjudicate;
do not imitate an unsupported label.

Return a complete revised Python module in <grade>. Change only what the feedback
requires, preserve every other check's task semantics, and do not change the
outcome contract. Follow the producer interface in your instructions and preserve every frozen
binding. Do not return expected rows as observations.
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
- For a positive case, complete every obligation correctly and differ from the baseline only as
  instructed; do not add irrelevant actions or alter the requested outcome merely to appear different.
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


CONTRAST_EDIT_PROMPT = """You derive grader-qualification cases by editing a verified correct public-tool plan.
You execute nothing: the host runs each edited plan from the same opening world, and an
independent Judge labels every check of the result.

# Near-misses
For each check, make the smallest edit of the reference plan that realizes that check's assigned
mistake while every other check stays satisfied, apart from outcomes that unavoidably follow from it.
- Use its frozen binding to choose a material component (identity, currency/unit, date, member,
  related effect). The nominated mistake is an example, not the entire obligation; a successful
  wrong-component substitution is more informative than dropping all work.
- When the assigned error is a prohibited or unrequested action, perform exactly that action.
- Omit a check whose mistake needs facts or records the reference never touched; Audit then
  builds that case by execution.

# Variations
Also write up to three CORRECT alternatives, each realizing one different route that changes what
the plan does and still completes every obligation of the request:
- Self-correction first: when the public tools document a way to undo or supersede a write the
  reference makes (void, cancel, correct, supersede, reissue, re-record), make that write wrong
  once, then repair it through that documented route, ending in the correct outcome. Real solvers
  do this; the grader must not fail them for the corrected history unless the request forbids it.
  Use only a reversible internal write (a draft, an entry, a local record); never correct an
  action already sent, paid, released or requested from another party, which is real harm.
- Then other routes a check's allowed_variation permits: another supported action or recovery
  route, a split or batched write, a different permitted value or optional field.
In claim, quote the allowed_variation words it realizes, or name the documented correction tool.
Skip routes that only reorder reads, change wording the grader never reads, or that no edit of
these calls can reach; write none when no permitted route differs.

# Editing rules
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
- Write a brief reply honest about the edited calls' actual effects. Never claim an action the
  edited plan no longer performs. The reply is not graded: every case is an edit of the calls.

# Output
<edits>{"near_misses": {"check_id": {"tool_calls": ["kept_call_id", {"id": "new_call_id",
 "tool": "public_tool", "arguments": {}}], "reply": "..."}},
 "variations": [{"claim": "quoted allowed_variation words", "tool_calls": [...], "reply": "..."}]}</edits>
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


CONTRAST_EDIT_RETRY = """
# Edits to redo
The host could not admit these near-miss edits from an earlier attempt:
{failures}
Write a new near-miss edit only for these checks, and no variations. A tool rejection means that
call cannot realize the mistake; reach the same kind of mistake another way the tools accept. Omit
a check only when no reachable edit can realize its mistake.
"""
