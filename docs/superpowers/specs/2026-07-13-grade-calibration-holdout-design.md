# Grade Calibration And Held-Out Evaluation Design

## Goal

Prevent GradeAgent from copying Judge labels in its initial verifier while retaining a bounded calibration loop, then report Judge/grade agreement on rollouts that were never exposed to GradeAgent.

## Split

- Add `grade_holdout_ratio`, defaulting to `0.25` and constrained to the open interval `(0, 1)`.
- Split attempt indices deterministically from the query-generation seed and task query.
- With the default eight rollouts, use six calibration attempts and two held-out attempts.
- Persist both index lists on `Task` so the split is auditable and stable after serialization.
- When fewer than two attempts exist, keep all attempts in calibration, leave held-out empty, and record held-out consistency as unavailable.

## GradeAgent Visibility

The initial GradeAgent request contains only calibration data:

- query, goals, and reference answer;
- calibration trajectories without `Judge: Correct` or `Judge: Failed` labels;
- a representative calibration attempt's final state and state diff.

The global best attempt must not be included when it belongs to held-out. Held-out trajectories, final states, diffs, decisions, and aggregate metrics must never be inserted into the GradeAgent session.

## Calibration

The first verifier is compiled and evaluated only on calibration attempts. Judge decisions are used by the pipeline to calculate calibration agreement but are not present in the first prompt.

If calibration agreement is at or below the existing `0.8` threshold, the retry prompt may expose per-attempt Judge decisions and structured grade reports for calibration attempts only. This is supervised calibration, not independent evaluation. Compile, runtime, and schema failures continue through the existing retry mechanism.

The highest-agreement calibration verifier remains the current candidate across retries. A verifier must exceed the calibration threshold before held-out evaluation occurs.

## Held-Out Evaluation

After calibration succeeds, freeze the verifier and run it once on held-out attempts. Do not send held-out results back to GradeAgent and do not retry based on held-out performance.

Persist:

- `grade_calibration_indices`;
- `grade_heldout_indices`;
- `grade_calibration_consistency`;
- `grade_heldout_consistency`;
- backward-compatible `consistency`, equal to held-out consistency when available;
- `grade_acc`, retaining its existing meaning as mean reward over all attempts.

Run the frozen verifier on every attempt to populate the existing `grade_score`, `grade_success`, and `grade_report` fields used by the viewer and SFT exporter.

## Viewer And Compatibility

- Existing query JSON without split metadata remains readable.
- The viewer labels the main consistency metric as held-out when split metadata exists and exposes calibration agreement and split sizes nearby.
- The SFT exporter continues using per-attempt grade reports without changing its row schema in this iteration.

## Tests

Use standard-library `unittest` and fake GradeAgent outputs. Tests must establish that:

1. deterministic splitting produces disjoint calibration and held-out indices covering all attempts;
2. the initial prompt contains only calibration trajectories and no Judge labels;
3. retry feedback contains calibration labels but no held-out indices, trajectories, or decisions;
4. held-out performance cannot trigger another GradeAgent call;
5. the frozen verifier populates reports for all attempts;
6. persisted calibration and held-out metrics are correct;
7. one-attempt tasks remain executable and mark held-out consistency unavailable;
8. legacy viewer data remains compatible.
