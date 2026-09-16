"""Prompt contracts for the contract-first grade generation pipeline."""


CONTRACT_REVIEW_TAG = "contract_review"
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


CONTRACT_REVIEW_AGENT_PROMPT = """# Role
Check whether the proposed criteria faithfully and feasibly express the user's current task.
The query and actual tool capabilities take precedence over private design assumptions.

# Review
- Reject only a concrete missing user requirement, wrong subject, unauthorized/future action,
  contradictory condition, inaccessible fact or outcome no public tool can produce.
- Permit Propose to adapt unsupported design details while preserving the phase's business goal.
- A check may combine related business conditions. Optional predicates are implementation notes;
  do not require atomic decomposition, independent falsification or a coverage proof.
- Accept equivalent supported workflows and evidence artifacts unless the query specifies one.
  For notes, verify the tool can write the proposed field; do not require a note on a particular
  history row when the user only asked for an associated explanation.
- Requested reports must remain covered. Do not add a generic completion-wording predicate or
  demand reporting data that the user did not request. Structured task state is valid evidence
  for actions; it is not a substitute for explicitly requested reported facts.
- Preserve material identity, ownership, time and authorization relationships. A successful API
  response on the wrong record or a 'closed' finding with its underlying mismatch unchanged is
  not completion. Do not expand these checks into unrelated schema-wide invariants.
- Return actionable feedback for the affected check only. Harmless redundancy, formatting and
  lack of novel mistake types are not blockers. Do not solve the task or rewrite criteria here.

# Output
Return <contract_review>{"accepted": bool,
 "feedback": [{"check_id": str, "problem": str, "suggestion": str}]}</contract_review>.
Acceptance has empty feedback; rejection explains at least one concrete blocker.
"""


CONTRACT_REVIEW_AGENT_USER_PROMPT = """Review the authoritative outcome contract now."""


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
- Prefer direct structured comparisons: affected records, required statuses and relationships,
  requested values and protected initial fields. Missing decisive evidence fails its check.
- Scope checks to the requested objects. Do not validate unrelated rows or invent schema-wide
  invariants. Accept any supported action order and recovered failures with a correct result.
- Read the whole check, including expected and failure, rather than only its short outcome.
  If it explicitly forbids a recorded transition, a restored head status does not erase a
  prohibited history entry. Inspect that evidence only when the existing task requires it;
  do not add a general no-intermediate-change rule to ordinary outcome checks.
- Preserve essential subject/resource/approval relationships and user-authorized time bounds.
  A write on the wrong object or a closed finding without actual remediation must fail.
- Supporting predicates, when present, describe the check; a separate evidence.predicates map
  and one implementation branch per atomic clause are not required. Evidence should expose the
  decisive expected and observed facts, so actual failures are diagnosable.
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
- If the contract itself is materially wrong, identify the conflict; do not ask the implementation
  to invent an inaccessible field or reinterpret the query.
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
