# QueryGen

## Execution flow

1. **Design** — create a decision sketch for the current phase.
2. **Propose / ContractReview** — bind the sketch to the initial state and review the task criteria.
3. **Reference** — solve with construction hints, then verify through Replay and Judge.
4. **Witness** — solve independently from public inputs, then run Replay, Judge, and difficulty assessment.
5. **Contrast** — execute and audit positive/negative cases for grader validation.
6. **GradeGen** — generate and validate a grading function using the collected cases.
7. **Commit / Advance** — save the selected Witness, prepare the next phase, and export eligible SFT/RL data.

`run.py` coordinates retries and phase progression. Contrast or grading failure can still preserve a verified Witness for SFT; RL requires a trustworthy grader.

## Rollout interface

All three execution roles share `QueryGen.rollout()`, which returns an `Attempt` containing the trajectory, final state, termination reason, and call statistics.

```python
# context.current_turn must contain the task's initial state.
attempt = await gen.rollout(context, task, mode="witness")

attempt = await gen.rollout(
    context, task, mode="contrast",
    case_id="near_miss", provenance="near_miss",
    instruction="Complete the task but omit the final report.",
)
```

Modes: `reference` uses saved construction hints; `witness` uses public inputs; `contrast` adds a case instruction. The interface runs execution only; Replay, Judge, and pipeline progression are separate.

Run a saved task from the repository root:

```bash
python scripts/gen/run_rollout.py --checkpoint path/to/query.json --mode reference
python scripts/gen/run_rollout.py --checkpoint path/to/query.json --mode witness
python scripts/gen/run_rollout.py --checkpoint path/to/query.json --mode contrast \
  --instruction "Complete the task but omit the final report."
```

Use `--scenario`, `--turn`, and `--task` to select a saved task (zero-based; default `0`). Optional overrides: `--model`, `--max-steps`, `--config`, `--environment-config`, `--case-kind`, and `--output`. See `--help` for details.

Results default to `data_v5/rollouts/`, with logs under `logs/`. Standalone results are marked `audited=false` and are not automatically exported as training data.

## File structure

```text
query_gen/
├── __init__.py       # Public exports
├── run.py            # QueryGen, config/context, orchestration, and persistence
├── design.py         # Decision sketch generation
├── propose.py        # Query construction and contract review
├── execute.py        # Shared rollout, Replay, and Judge
├── contrast.py       # Contrast case generation and repair
├── grade.py          # Evidence preparation and GradeGen integration
├── query.py          # Task, Attempt, Turn, Scenario, and data loaders
├── prompts.py        # Prompt templates
├── instructions.py   # Agent instruction builders
└── complexity.py     # Trajectory statistics
```
