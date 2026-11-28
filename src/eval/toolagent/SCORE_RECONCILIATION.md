# Saved score reconciliation

The standalone reconciler reads saved ToolAgent evidence without running a grader, an environment, or a model. It creates a score-only copy outside the source run. It does not change existing evaluation or training semantics.

## Create and check an independent copy

Run these commands from the repository root. Use an output path outside the original run. The output must not already exist.

```bash
python3 src/eval/toolagent/reconcile.py /path/to/run --output /separate/path/scores.json
python3 src/eval/toolagent/reconcile.py /path/to/run --check /separate/path/scores.json
```

Both a run with a `details` directory and a flat evidence directory are accepted. `--judge-id` selects one saved judge directory. The default is `grade`.

`--check` rebuilds the reconciliation from source and compares the complete payload. Changed inputs, sessions, judgments, settings, implementation snapshots, and environments invalidate the saved copy. Run this check immediately before reading a saved snapshot. A plain JSON read bypasses this guard. No existing training consumer reads this new format.

For read-only remote access, execute the same standard-library module on the source host and redirect `--stdout` into a new local file. Do not copy the script into the production run. Serialize remote scans. The reconciler reads complete attempt files to hash and validate them, so allow enough time and memory for the largest task, private metadata file, and attempt.

## Artifact fields

The output contains one row for every planned task, solver, and sample slot. Missing attempts, running attempts, API errors, and absent judgments retain null scores. A completed grader error also retains null scores. The summary keeps both the planned and valid denominators. `valid` means a complete, session-bound saved grade with numeric reward and boolean verdicts. It does not mean historical input or implementation provenance has been verified.

- `raw_reward` and `raw_success` preserve the saved grade report.
- `strict_success` preserves the saved evaluation verdict. A raw reward of one can coexist with strict failure after a stopping rule.
- `training_reward` remains null. The reconciler has no update-linked training consumption records and does not infer consumption from evaluation scores.
- `identities` records task source identity, canonical input hashes, private grader text hashes, and environment snapshot hashes separately.
- `provenance` separates the execution revision from the judge revision and their implementation snapshots. A missing judge revision is `unknown`, even when the execution revision exists.
- `source_inventory` records SHA256 hashes for the authoritative files read. The payload also has its own digest. These digests detect changes, not malicious forgery.

The input hash covers `query`, `messages`, `envs`, `initial_state`, and `tools` using sorted, compact, UTF-8 JSON. A hash calculated during reconciliation identifies the present saved input. It does not establish that the historical judge used that input. Legacy input and grader bindings remain explicitly `unknown`.

Explicit input, grader, judge implementation, and settings hash attestations are checked when present on saved records. Slot identity, nonempty session identity, and requested model when recorded must match. Explicit backend and trajectory contract attestations must match the saved settings. Missing historical attestations remain unknown. Stale judgments cause rejection rather than silent reuse. Duplicate JSON keys, duplicate planned identities, duplicate sessions, unplanned artifact files, and malformed rewards also cause rejection. Archived retries are not promoted into current slots or included in current aggregates.

The export excludes task prompts, grader source, replies, trajectories, and final states. Source identifiers and hashes can still be sensitive. Keep real exports local and publish only synthetic fixtures.

## Evaluation and training paths

Saved-run regrading follows [the evaluation runner](<run.py#L216-L267>). The runner grades complete saved attempts, summarizes their judgments, and calls [the results exporter](<core/results.py#L64-L107>). The exporter writes an evaluation snapshot. It does not calculate training rewards. A different judge configuration needs a separate judge ID. Reconciliation does not invoke this runner or reuse its side effects.

[The saved Grade judge](<evaluation/grade.py>) keeps the raw grade report and separately overrides strict success for non-final termination. The reconciler preserves both values without regrading or applying current rules retroactively.

Slime launchers select [the reward adapter](<../../rollout/slime/reward.py>) and [the reward postprocessor](<../../rollout/slime/reward_post_process.py>). The adapter reads sample response, label, and metadata containing host-recorded execution evidence. It does not read the evaluation snapshot.

The adapter can add a success bonus, subtract length costs, exclude failures, and handle truncated samples according to effective arguments. Postprocessing can center or standardize rewards across valid samples in a prompt group. These operations require the original effective configuration, complete group membership, ordering, and removal flags. Current defaults cannot establish historical values. Local format and repetition feedback can also affect policy advantages without being scalar reward deductions.

Current code establishes a code path, not a historical training event. To claim actual consumption, retain the original sample identities, reward dictionaries, effective arguments, converted batch values, masks, and an update-linked dispatch record. An optimizer completion claim needs additional completion evidence. This command intentionally makes neither claim.

## Synthetic regression checks

```bash
python3 -m unittest discover -s tests -p test_score_reconciliation.py -v
```

The fixtures cover stale sessions, stale hashes, duplicate keys and identities, unknown versions, raw-full strict failure, unresolved slots, payload tampering, and byte-identical reruns. No private rollout data belongs in these tests.
