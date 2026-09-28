"""Prompt contracts for the contract-first grade generation pipeline."""


GRADE_FUNCTION_TAG = "grade"
GRADE_AUDIT_TAG = "grade_audit"


TRAJECTORY_CONTRACT = """# Trajectory Format
evaluate() receives a normalized flat list of tool events. Every event has:
{"call_id": int, "name": str, "arguments": value, "result": value}
- A call and its result are paired in the same event.
- call_id values follow execution order as 0, 2, 4, and so on.
- arguments and result preserve their recorded values and may be serialized strings.
- A missing side is null.
- When the attempt ended with a message to the user, the last event is that message:
  {"call_id": int, "name": "final_reply", "arguments": null, "result": str}. It is the only
  prose available; earlier assistant messages and reasoning are not.
- This normalization is the only runtime preprocessing; no other helpers exist.
"""


GRADE_IMPLEMENT_AGENT_PROMPT = """# Role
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
  created), so a different violation of the same intent also fails. Test only that intent: do
  not fold another check's success condition into it.
- Prefer direct structured comparisons: affected records, required statuses and relationships,
  requested values and protected initial fields. Missing decisive evidence fails its check.
- Scope checks to the requested objects. Do not validate unrelated rows or invent schema-wide
  invariants. A field named only in Design intent or the reference trajectory is not a grade
  requirement unless the task explicitly requests it or the public tool requires it for that
  transition. Accept any supported action order and recovered failures with a correct result.
  The reference is one valid solution among many: do not assert fields a check does not name
  (a supported action's incidental side effects stay allowed), and normalize reply text (case,
  Unicode dashes and spaces, number and date formats) before matching.
- Read the whole Design goal, its task phrase, and the user request. If the task explicitly
  forbids a recorded transition, a restored head status does not erase a
  prohibited history entry. Inspect that evidence only when the existing task requires it;
  do not add a general no-intermediate-change rule to ordinary outcome checks.
- Preserve essential subject/resource/approval relationships and user-authorized time bounds.
  A write on the wrong object or a closed finding without actual remediation must fail.
- Bind related values within the same record: a credited person must have the requested credit
  role in that person's entry, and an assigned team must match the user-designated team or a
  documented alias. Do not use a loose substring from an unrelated team or credit entry.
- When a message must convey specific facts, assess the claim's meaning, including negation and
  subject, rather than accepting a bag of keywords that could occur in a misleading statement.
- Construction proof calls demonstrate one supported path; do not hardcode their sequence or
  generated IDs. Grader evidence should expose decisive expected and observed facts.
- Only inspect final_reply text when the user explicitly requested reported facts. Do not test
  routine completion wording. For required reported values, accept equivalent clear renderings,
  and reject omissions, wrong values and contradictions. Never merely search for an expected
  token anywhere in a reply or use an arbitrary character window to bind subject and value.
  Bind each assertion to its subject and role: a manager or an explicitly unchanged comparison
  is not an extra affected member. A wrong current value in the main report is not repaired merely
  by mentioning the correct value in a supporting note; unresolved contradictions must fail.
  Do not drop a required report because it is difficult to parse; explain unsupported semantics
  rather than silently passing them.
- Keep the initial no-op outcome and every calibration label correct. Equivalent positive paths
  must pass; demonstrated wrong outcomes must fail. Avoid hardcoding sample ids, wording or order.
- Be total on ordinary missing evidence. Do not use blanket exception handlers to hide code errors.

# Output
Return a complete Python module inside <grade>...</grade>.
"""


GRADE_IMPLEMENT_AGENT_USER_PROMPT = """# Attempts
{attempts}

Oversized tool values above are truncated for display only; final replies are complete.
evaluate() receives complete values, so never match against a truncation marker.
"""


GRADE_AUDIT_AGENT_PROMPT = """# Role
Review the generated grading function against the actual task and fixed check outcomes.

# Scope
- Check demonstrated false positives/negatives, missing material task requirements, wrong object
  selection, hardcoded reference behavior and brittle parsing of requested reports.
- A rejection must show an observed mismatch or a concrete reachable counterexample and the
  responsible code. A reply counterexample must express a materially different task answer,
  not merely cosmetic wording or a hypothetical internal encoding that tools cannot emit.
- Check all user-requested outcomes, but do not demand one isolated mutation or separate predicate
  for every clause. Coupled business conditions, equivalent supported evidence and ordinary
  formatting differences are allowed. Do not introduce new requirements or make the Judge harder.
- Check that identity and role are bound in the same credit or ownership record, and that required
  message content cannot pass by matching keywords in a negated or unrelated claim. Code that
  binds a subject and value by character distance, or finds a token anywhere without its
  negation or subject, is a demonstrated defect: cite the line; no counterexample is needed.
- If the contract itself is materially wrong, identify the conflict; do not ask the implementation
  to invent an inaccessible field or reinterpret the query. Flag a field-specific predicate that
  appears only in Design or the reference, even if the reference happens to satisfy it.
- No executable challenge list or proof of universal coverage is required. The host separately
  runs positive, negative, no-op and unexposed validation cases. Acceptance cannot waive a real
  calibration mismatch or an implementation that ignores an explicitly requested report.

# Output
Return <grade_audit>{"accepted": bool,
 "feedback": [{"check_id": str, "problem": str, "evidence": str, "suggestion": str}]}</grade_audit>.
Every feedback item names a concrete blocker and a frozen check id. Accept with empty feedback.
"""


GRADE_AUDIT_AGENT_USER_PROMPT = """# Implementation
{implementation}

# Outcomes
{outcomes}

# Validation Findings
{findings}

# Judge Rationales Where The Grade Function Disagrees
{disputes}
"""


GRADE_IMPLEMENT_REVISE_PROMPT = """# Feedback
{feedback}

# Disputed Calibration Answers
{disputes}

Use these complete answers to resolve the reported mismatches. A report's sections and rows
bind claims to their subjects; do not replace that relationship with an arbitrary line window
or a match for the expected name somewhere else in the answer. Keep negation and corrections
attached to the claim they qualify. Other calibration attempts remain in this session's Attempts;
large tool values there may be truncated, while their final replies are complete.

Return a complete revised Python module in <grade>. Change only what the feedback
requires, preserve every other check's behavior exactly, and do not change the
outcome contract. Define evaluate and helpers only; the pipeline injects CONSTRAINTS
and SUBGOALS.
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

## Frozen task spec
{spec}

Finish with the reply an assistant would actually give after those actions. Do not alter the request
or invent unavailable records. If the requested case cannot be executed, explain the blocker without
pretending that it succeeded.
"""
