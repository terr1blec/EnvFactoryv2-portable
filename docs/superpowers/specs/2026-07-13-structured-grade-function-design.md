# Structured Grade Function Design

## Goal

Replace the opaque scalar-only grade function with a diagnostic executable
verifier. The verifier returns named hard constraints and named task subgoals;
the framework derives a scalar RL reward and a separate binary success value.

## Generated Interface

GradeAgent generates Python source defining:

```python
CONSTRAINTS = [{"id": "...", "description": "..."}]
SUBGOALS = [{"id": "...", "description": "..."}]

def evaluate(trajectory: list[dict], state: dict) -> dict:
    return {
        "constraints": [{"id": "...", "passed": True, "evidence": {}}],
        "subgoals": [{"id": "...", "passed": False, "evidence": {}}],
    }
```

Definitions and runtime results use unique, stable IDs. Every defined item must
appear exactly once in the runtime result, and no undeclared item is accepted.
`passed` is strictly boolean and `evidence` is a dictionary. There are no
weights and no per-subgoal fractional scores.

Subgoals correspond to independently requested user outcomes, not implementation
steps. Constraints represent harmful or invalid behavior, not missing positive
outcomes.

## Aggregation

When every constraint passes, reward is the fraction of subgoals that pass. A
failed constraint sets reward to zero. Success is true only when every
constraint and every subgoal passes.

```text
reward = passed_subgoals / total_subgoals  if constraints pass, otherwise 0
success = all constraints pass and all subgoals pass
```

At least one subgoal is required. A verifier runtime or schema error produces a
zero-reward, unsuccessful report with an explicit error string.

## Persistence And Compatibility

Each attempt stores `grade_score`, `grade_success`, and `grade_report`.
`grade_score` remains the RL-compatible scalar. `grade_report` contains the
normalized constraints, subgoals, reward, success, and error.

SFT verification and Judge/Grade agreement use `grade_success` when present.
Legacy records without it continue deriving completion from full-credit
`grade_score`.

## Viewer

Grade Function becomes a visible task-level section instead of being nested
inside Task Spec. Each attempt displays its Grade Report with reward, success,
constraint results, subgoal results, evidence, and errors.

## Validation

Tests cover partial reward with unsuccessful completion, constraint-zeroed
reward, full success, invalid definitions, result-schema mismatches, runtime
errors, QueryGen persistence, legacy SFT compatibility, and Viewer exposure.
