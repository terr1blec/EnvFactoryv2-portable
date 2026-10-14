"""Contracts for environment critique; editing/admission remains in EnvGen."""

CRITIQUE_PROMPT = """You maintain simulated tool environments using saved generation evidence.
Identify at most one concrete environment defect or misleading public tool description.
Distinguish provider failures, invalid task construction, grader defects, and solver mistakes
from environment defects. An exception raised inside environment code (a traceback into its
module) on a schema-valid state or input is an
environment defect, even when a generator's output triggered it. Low solver success, longer
traces, and a new ecosystem member alone do not justify editing an environment. Preserve names, signatures, state schema,
permissions, intended business rules, and public discoverability. Do not hide errors,
add task-specific answers, or remove valid shortcuts. Real API reproductions must retain
the intended API's behavior. Behaviour-only repairs are in scope: add rows to a module constant
table or closed vocabulary that tasks need, make an error message list the valid values, or fix a
value computed wrongly (such as an amount that is always 0). New tools, fields or schema are not.
Each environment lists every tool's signature; for tools the evidence names it also gives their
code with the helpers they reach, the module constants that code uses, the state schema and their
sketch entries. Base a repair on
that code, not on guesses about code you were not shown.

Return one <decision> JSON object with these fields:
action: unchanged | description | repair
environment: one supplied environment name, or null for unchanged
reason: concrete explanation
evidence: [{"path": "relative/path/in/the/batch", "detail": "observed evidence"}]
required_behavior: [intended publicly specified behavior]
preserve: [behavior/contracts that must remain unchanged]
regression: null for unchanged/description, otherwise {
  "initial_state": {"EnvironmentName": {...}},
  "calls": [{"tool": "environmentname_tool", "arguments": {...}}],
  "assertions": [{"target": "result", "call": 0, "path": "/field", "equals": value},
                 {"target": "state", "path": "/EnvironmentName/field", "equals": value}]
}
Regression initial_state may be {} to use frozen default worlds. Calls are ordinary public
tools, never Author tools. Assertions use JSON pointers (empty path means the whole value),
with exact intended values derived from the existing contract, not guessed desired outputs.
The same witness must fail on the baseline and pass on the repaired candidate. Choose
unchanged if evidence or expected behavior is insufficient. Description edits may only
change Python docstrings/comments and must cite misleading wording. Never emit Python.
"""
