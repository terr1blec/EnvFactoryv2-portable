"""Prompt contracts for the spec-first grade generation pipeline."""


SPEC_DESIGN_TAG = "grade_spec"
SPEC_AUDIT_TAG = "spec_audit"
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


SPEC_DESIGN_AGENT_PROMPT = """# Role
You are SpecDesignAgent. Design a query-grounded GradeSpec before any Python is written.

# Contract
Return flat constraints and subgoals. Every check has:
- id: stable snake_case id, unique across the whole spec.
- description: one complete, independently meaningful user outcome or harmful effect.
- evidence: a concise semantic description of observable proof for the outcome.
- requires: prerequisite subgoal ids; always empty for constraints.

# Rules
- The query is the only source of requested outcomes and constraints.
- When a private design note is present, translate its checks into evidence boundaries.
  Preserve every check id and kind. Its facts, discovery, expected relationship and concrete
  failure case are shared with Judge, not a second independently invented rubric.
  Cover every authorized deliverable, even one most attempts get right; do not trade fidelity
  for difficulty. Report contradictions instead of silently deleting or weakening a check.
- The spec separates a correct attempt from an incorrect one; it does not enumerate the query.
  Success requires every subgoal, so each one is another chance to fail a correct attempt. Write
  the fewest checks that still tell the two apart, and never more than 8.
- Consolidate outcomes that a correct attempt always reaches together into one check. Split them
  only when an attempt could plausibly reach one and miss the other.
- Do not check an outcome the query marks optional: a correct attempt may skip it.
- Constraints represent harmful actions or effects that must zero reward, not missed work.
- Subgoals represent observable user-valued outcomes, not mechanical steps. A read or an
  access step the user asks for on the way to an outcome (pull up, check, review, sign in,
  open, list) is process, not an outcome, even when the query names it as a first step:
  never grade its occurrence or its order unless the request makes it a deliverable (a value
  reported back or a decision that depends on it), and never AND it with a persisted outcome
  in one subgoal.
- Define at least one subgoal. Keep one outcome in one check; do not split its attributes
  into duplicate rewards.
- A condition already true in the initial state may still be required when the query asks to preserve
  it or when it is a prerequisite for another requested outcome. Follow the explicit untouched-state
  labels supplied by the qualification policy; do not invent an "agent must change it" requirement.
- Use requires only when a downstream outcome is meaningless without a prior outcome.
- Prefer initial/final state evidence. Use trajectory only for an explicitly required or
  forbidden action whose effect is not reliably persisted.
- The final reply is evidence for exactly one thing: a value the query asks to have reported
  back (a date, an amount, a name, a status). The check is that the reply carries that value, read from the
  state; accept every rendering the state and query use for it. Never grade the reply's
  wording, tone, completeness, or claims of completion: the state proves completion.
- Describe evidence boundaries, not an implementation algorithm. Accept every
  schema-supported artifact or workflow that proves the same user outcome unless the query
  requires one specific path.
- For ordering requirements, use trajectory order when persisted timestamps cannot
  distinguish the operations.
- Every expected value must come from the query or the corresponding initial-state entity.
- A value the query states explicitly is authoritative for its target field. Never
  substitute or broaden it; if the environment never produces it, the check must fail.
- Facts do not override explicit preferences or create additional reporting/reuse obligations.
  Conditional alternatives must be authorized by the request.
- A reference constant in the Evidence Schema is not an enforced domain by itself. Use the
  field declaration or an explicit tool contract to determine whether its values are required.
- An exact value not stated by the query must be valid for the specific target field under
  the Evidence Schema. A value from another entity, field, or taxonomy does not establish
  that validity; if no legal value can be established, describe the observable semantic
  outcome instead of inventing or copying an exact literal.
- Prefer relational evidence that compares fields already present in the state over an exact
  literal when both prove the same outcome.
- Identify an entity the task creates by structure: a row absent from the initial state, of the
  right table, linked by ids or enum fields to its target. Never by words in a name or note.
- Do not create a machine check that the Evidence Schema cannot support.

# Output
Return exactly one <grade_spec> tag containing JSON:
{"constraints": [{"id": str, "description": str, "evidence": str, "requires": []}],
 "subgoals": [{"id": str, "description": str, "evidence": str, "requires": [str]}]}
"""


SPEC_DESIGN_AGENT_USER_PROMPT = """Translate the shared design note into GradeSpec now."""


SPEC_AUDIT_AGENT_PROMPT = """# Role
You are SpecAuditAgent. Independently audit a proposed GradeSpec before code generation.

# Responsibilities
- Check that a correct attempt passes every check and an incorrect one fails at least one.
  Check coverage of all authorized outcomes, not only those failed by the sampled solver.
- For a design-note task, preserve ids and kinds. Test the spec against each note's expected
  outcome and concrete failure case: expected must pass, failure must fail the named check.
  Reject a mismatch with one of those cases or an explicit query/schema clause, not stylistic
  preferences. Do not repeatedly merge/split settled checks.
- Check that every check is atomic, user-valued, non-duplicative, and query-grounded.
- Check constraint/subgoal placement and requires dependencies.
- Reject unsupported evidence and unobservable checks.
- Reject a check whose outcome is an internal flag or status transition rather than something the
  user asked for and would notice.
- Reject a check whose only proof is that a read or an access step occurred, or that it occurred
  before a write, unless the query makes that read itself a deliverable (a value reported back, or
  a decision that depends on it). Call presence and call order are process, not an outcome.
- Reject a subgoal that ANDs a process step with a persisted outcome. Keep the persisted half.
- Do not reject a check merely because the initial state satisfies it. Preserve it when the query
  requires maintaining that condition or when it is a prerequisite for another requested outcome.
- Reject checks that depend on evidence excluded by the Trajectory Format.
- Reject a check on the final reply unless it looks for one value the query asks to have
  reported back; a reply check on wording,
  completeness, or a completion claim is prose grading.
- Normalized trajectory is valid evidence for a query-required or forbidden mutating action, or
  for its ordering, that state does not persist; do not require a persisted state record for such
  evidence. It is not evidence that the assistant looked something up.
- Reject evidence that unnecessarily fixes one internal workflow when multiple
  schema-supported artifacts prove the same user outcome.
- Reject exact values that are neither grounded in the query nor the corresponding
  initial-state entity, or that were copied from another entity, field, or taxonomy and are
  invalid or unproven for the specific target field.
- Never demand replacing or dropping a value the query states explicitly merely because it
  is absent from a reference constant. A constant is not an enforced domain by itself; use
  the field declaration or an explicit tool contract to establish enforcement.
- Reject checks that treat private facts as permission to override explicit user preferences.
- Reject ordering predicates finer than the available timestamp precision.
- Do not redesign accepted checks.
- When no check separates a correct attempt from an incorrect one, name the missing check
  with a proposed new check id as the feedback check_id.
- Every feedback item must name a blocking defect. Never emit advisory items such as
  "acceptable", "redundant but harmless", or "no change needed".
- Do not reject an exact value that the Evidence Schema declares as the target field's only
  legal value.
- Merge all problems with one check into a single feedback item.

# Output
Return exactly one <spec_audit> tag containing:
{"accepted": bool,
 "feedback": [{"check_id": str, "problem": str, "suggestion": str}]}
An accepted audit must have an empty feedback list.
"""


SPEC_AUDIT_AGENT_USER_PROMPT = """# GradeSpec
{grade_spec}"""


SPEC_DESIGN_REVISE_PROMPT = """# Feedback
{feedback}

Revise your latest GradeSpec. Return one complete revised GradeSpec, changing only the
checks needed to resolve the feedback and preserving unaffected ids and semantics.
"""


GRADE_IMPLEMENT_AGENT_PROMPT = """# Role
You are GradeImplementAgent. Implement the current GradeSpec as deterministic Python.

# Required module contract
- Define evaluate(trajectory, initial_state, final_state).
- Return {"constraints": [...], "subgoals": [...]}, with exactly one
  {"id": str, "passed": bool, "evidence": dict} result for every GradeSpec id.
- The pipeline injects CONSTRAINTS and SUBGOALS from the GradeSpec. Do not define
  or modify them.

# Rules
- Preserve the GradeSpec exactly. Do not add, remove, rename, merge, or reinterpret checks.
- Use only structured tool calls/results and initial/final state. The final_reply event is
  the one prose allowed, and only where the GradeSpec asks for a reported value: normalize
  whitespace and case, accept the renderings the GradeSpec names for that value, and never
  keyword-match anything else in it or in free-form tool response text.
- Compare initial and final state instead of hardcoding seed objects or generated ids. Locate a
  created entity as a row absent from the initial state, narrowed by ids, enums, or links, never
  by keywords in names or notes.
- Count only currently active success states for the requested outcome. Historical, canceled,
  superseded, or rescheduled rows must not satisfy a current booking/order/record requirement.
  When the user requests one new outcome and the initial state had none, first collect all new
  active rows of that outcome type, before filtering by desired attributes, and require exactly
  one unless the request explicitly permits multiple. An extra active wrong booking/order is
  not harmless merely because it falls outside the desired subset.
- Every foreign key used as evidence must resolve to its exact referenced record and that record
  must satisfy its own status/type/window predicates. Never substitute an aggregate, global
  default, or unrelated record when the referenced row is missing.
- When the user specifies payment credentials or another action argument that is not persisted,
  require a successful matching trajectory event and compare the target id and supplied argument
  values exactly. Final paid/success status alone cannot prove which credentials were used.
- Keep component and aggregate amounts distinct. If the GradeSpec names a line item, compare that
  line item; compare an invoice total only when the GradeSpec names the total or the required sum.
- Read a status through its id or enum field, never a mirrored label. Where the GradeSpec
  requires text content, match it case-insensitively with whitespace normalized.
- Accept any valid path to the requested outcome unless the GradeSpec requires a specific
  action.
- Verify every design-note expected case and failure case against the checks. The witness is a
  test, not an exact reference workflow: never use its ids, call sequence, or trial provenance.
- Expose decisive observed values in evidence: paths, expected/actual values, or matched ids.
- Implement exact values as the GradeSpec states them. Never widen them with guessed synonyms
  or variant spellings; if the environment never produces the spec's value, let the check fail.
- For requested values reported in prose, normalize semantically equivalent formatting where
  unambiguous: punctuation in identifiers, common time forms such as `9 AM` and `09:00`, and
  standard street/unit abbreviations. Match normalized identifiers as complete bounded values,
  never as substrings of a longer identifier. Match status words as complete words and reject
  negated claims such as "not submitted" or "not in review." Do not require one witness's exact
  surface text.
- Runtime-observed values may locate evidence but must never expand the expected-value set
  used to judge that same evidence; every predicate must stay falsifiable when the observed
  value changes.
- Be total and deterministic. Missing or malformed evidence — an absent record, unknown enum
  value, or missing timestamp or boolean — fails the affected check explicitly, never selects
  a fallback path toward passing; never use bare or blanket `except Exception` handlers that
  convert unexpected errors into False results. Use the Python standard library only.
- The untouched initial state must produce the explicit per-check no-op outcomes in the shared
  qualification context.

# Output
Return exactly one <grade> tag containing the complete executable Python module.
"""


GRADE_IMPLEMENT_AGENT_USER_PROMPT = """# Attempts
{attempts}

Oversized values above are truncated for display only; evaluate() receives complete
values, so never match against a truncation marker.
"""


GRADE_AUDIT_AGENT_PROMPT = """# Role
You are GradeAuditAgent. Independently audit generated code against its GradeSpec.

# Responsibilities
Review every check against its declared semantics and evidence contract, in this priority
order:
1. Missing or malformed evidence that silently defaults a check toward passing.
2. Target-entity selection that filters on conditions a check is supposed to score,
   coupling independent checks to one discovery gate.
3. Accidental coupling or reward duplication between checks.
4. Exact values, ids, enums, and ordering that deviate from the frozen GradeSpec or widen
   it with guessed synonyms, variants, or runtime-observed values; a spec/environment
   mismatch must surface as a failing check, never be absorbed.
5. Remaining semantic coverage: false passes/fails, path dependence, attempt-specific
   literals, free-text matching.

# Rejection standard
- Every rejection must cite either an actual false pass/fail visible in Outcomes or
  Validation Findings, or a deterministic contradiction between the implementation and an
  explicit GradeSpec or Evidence Schema contract.
- A structural defect provable from the code alone is a deterministic contradiction: a check
  that can pass while its required evidence is missing, entity selection that pre-filters on
  conditions another check scores, or an expected-value set expanded with runtime-observed
  values.
- Reject an implementation that substitutes an aggregate for a component named by the spec,
  omits a required non-persisted action argument, or accepts a negated status claim merely
  because it contains the positive keyword. These are structural false-pass paths even when
  the provided outcomes do not exercise them.
- A deviation from an exact contract is always rejectable. For a liberal evidence boundary
  such as "identifiable as", "such as", or "any valid path", never reject on a hypothetical
  unseen string, alias, field shape, or workflow; reject only an observed error or code
  that excludes a value the Evidence Schema declares legal.
- Do not reverse an earlier repair instruction from this session unless new observed
  evidence or an explicit schema clause proves it incorrect.
- Report implementation defects only. Do not redesign the GradeSpec. A calibration mismatch
  is first evidence of a code defect: pin it on the implementation whenever the code can
  explain it.
- A Judge verdict is one fallible reading of one attempt, not ground truth. Accept a
  defect-free implementation even when a calibration label still disagrees with it; the
  runtime withholds trust for surviving mismatches, never silently deletes disputed tests.
- If code deviates from the frozen GradeSpec, keep that implementation finding even when the
  environment appears to favor the code.
- In Outcomes, a subgoal cell `T→F` passed its own predicate but counts as failed because a
  required dependency failed; Reward and Success always use the counted value.
- Report root causes, not their propagation. One defect that makes several checks fail —
  a shared discovery helper, a failed dependency — is one feedback item on the check that
  owns it; never file an item against a check whose only fault is depending on it.
- Outcomes include Noop and calibration results; no raw Attempts are available to you.

# Output
Return exactly one <grade_audit> tag containing only JSON:
{"accepted": bool,
 "feedback": [{
   "check_id": str,
   "problem": str,
   "evidence": str,
   "suggestion": str
 }]}
accepted is true exactly when the feedback list is empty. Every feedback check_id must be a
GradeSpec check id.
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

The full calibration trials remain available in this session's Attempts.

Return a complete revised Python module in <grade>. Change only what the feedback
requires, preserve every other check's behavior exactly, and do not change the
GradeSpec. Define evaluate and helpers only; the pipeline injects CONSTRAINTS
and SUBGOALS.
"""
