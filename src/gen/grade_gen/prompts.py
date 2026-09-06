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
- Assistant prose, reasoning, and messages without tool calls are unavailable.
- This normalization is the only runtime preprocessing; no other helpers exist.
"""


SPEC_DESIGN_AGENT_PROMPT = """# Role
You are SpecDesignAgent. Design a query-grounded GradeSpec before any Python is written.

# Contract
Return flat constraints and subgoals. Every check has:
- id: stable snake_case id, unique across the whole spec.
- description: one complete, independently meaningful user outcome or harmful effect.
- tier: gate for constraints; core or secondary for subgoals.
- evidence: a concise semantic description of observable proof for the outcome.
- requires: prerequisite subgoal ids; always empty for constraints.

# Rules
- The query is the only source of requested outcomes and constraints.
- Constraints represent harmful actions or effects that must zero reward, not missed work.
- Subgoals represent observable user-valued outcomes, not mechanical steps.
- Define at least one core subgoal. Use secondary only for an outcome the query itself
  marks as optional or preference-level; otherwise every subgoal is core.
- Keep one outcome in one check. Do not split its attributes into duplicate rewards.
- Use requires only when a downstream outcome is meaningless without a prior outcome.
- Prefer initial/final state evidence. Use trajectory only for an explicitly required or
  forbidden action whose effect is not reliably persisted.
- Describe evidence boundaries, not an implementation algorithm. Accept every
  schema-supported artifact or workflow that proves the same user outcome unless the query
  requires one specific path.
- For ordering requirements, use trajectory order when persisted timestamps cannot
  distinguish the operations.
- Every expected value must come from the query or the corresponding initial-state entity.
- A value the query states explicitly is authoritative for its target field. Never
  substitute or broaden it; if the environment never produces it, the check must fail.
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
{"constraints": [{"id": str, "description": str, "tier": "gate",
  "evidence": str, "requires": []}],
 "subgoals": [{"id": str, "description": str, "tier": "core|secondary",
  "evidence": str, "requires": [str]}]}
"""


SPEC_DESIGN_AGENT_USER_PROMPT = """Design the GradeSpec now."""


SPEC_AUDIT_AGENT_PROMPT = """# Role
You are SpecAuditAgent. Independently audit a proposed GradeSpec before code generation.

# Responsibilities
- Check complete coverage of the query.
- Check that every check is atomic, user-valued, non-duplicative, and query-grounded.
- Check gate/core/secondary classification and requires dependencies.
- Reject unsupported evidence and unobservable checks.
- Reject checks that depend on evidence excluded by the Trajectory Format.
- Normalized trajectory is valid evidence for query-required actions and ordering that state
  does not persist. Do not require a persisted state record for such evidence.
- Reject evidence that unnecessarily fixes one internal workflow when multiple
  schema-supported artifacts prove the same user outcome.
- Reject exact values that are neither grounded in the query nor the corresponding
  initial-state entity, or that were copied from another entity, field, or taxonomy and are
  invalid or unproven for the specific target field.
- Never demand replacing or dropping a value the query states explicitly merely because it
  is absent from a reference constant. A constant is not an enforced domain by itself; use
  the field declaration or an explicit tool contract to establish enforcement.
- Reject ordering predicates finer than the available timestamp precision.
- Do not redesign accepted checks.
- For a coverage gap in the query, use a proposed new check id as the feedback check_id.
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
- Use only structured tool calls/results and initial/final state. Never grade assistant prose
  or keyword-match free-form tool response text.
- Compare initial and final state instead of hardcoding seed objects or generated ids. Locate a
  created entity as a row absent from the initial state, narrowed by ids, enums, or links, never
  by keywords in names or notes.
- Read a status through its id or enum field, never a mirrored label. Where the GradeSpec
  requires text content, match it case-insensitively with whitespace normalized.
- Accept any valid path to the requested outcome unless the GradeSpec requires a specific
  action.
- Expose decisive observed values in evidence: paths, expected/actual values, or matched ids.
- Implement exact values as the GradeSpec states them. Never widen them with guessed synonyms
  or variant spellings; if the environment never produces the spec's value, let the check fail.
- Runtime-observed values may locate evidence but must never expand the expected-value set
  used to judge that same evidence; every predicate must stay falsifiable when the observed
  value changes.
- Be total and deterministic. Missing or malformed evidence — an absent record, unknown enum
  value, or missing timestamp or boolean — fails the affected check explicitly, never selects
  a fallback path toward passing; never use bare or blanket `except Exception` handlers that
  convert unexpected errors into False results. Use the Python standard library only.
- The untouched initial state with no tool calls must earn zero reward.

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
- A deviation from an exact contract is always rejectable. For a liberal evidence boundary
  such as "identifiable as", "such as", or "any valid path", never reject on a hypothetical
  unseen string, alias, field shape, or workflow; reject only an observed error or code
  that excludes a value the Evidence Schema declares legal.
- Do not reverse an earlier repair instruction from this session unless new observed
  evidence or an explicit schema clause proves it incorrect.
- Report implementation defects only. Do not redesign the GradeSpec. A calibration mismatch
  that survives a defect-free implementation rejects the task, never the spec.
- If code deviates from the frozen GradeSpec, keep that implementation finding even when the
  environment appears to favor the code.
- In Outcomes, a subgoal cell `T→F` passed its own predicate but counts as failed because a
  required dependency failed; Reward and Success always use the counted value.
- Emit one feedback item per affected check id.
- Outcomes include Noop and calibration results; no raw Attempts are available to you.

# Output
Return exactly one <grade_audit> tag containing only JSON:
{"review": [{"check_id": str, "status": "pass|reject", "basis": str}],
 "accepted": bool,
 "feedback": [{
   "check_id": str,
   "problem": str,
   "evidence": str,
   "suggestion": str
 }]}
review must cover every GradeSpec check id exactly once; basis names the decisive evidence
or contract clause for that verdict in one sentence. Every rejected review item needs one
matching feedback item, and accepted is true exactly when every status is pass.
"""


GRADE_AUDIT_AGENT_USER_PROMPT = """# Implementation
{implementation}

# Outcomes
{outcomes}

# Validation Findings
{findings}
"""


GRADE_IMPLEMENT_REVISE_PROMPT = """# Feedback
{feedback}

The full calibration trials remain available in this session's Attempts.

Return a complete revised Python module in <grade>. Change only what the feedback
requires, preserve every other check's behavior exactly, and do not change the
GradeSpec. Define evaluate and helpers only; the pipeline injects CONSTRAINTS
and SUBGOALS.
"""
