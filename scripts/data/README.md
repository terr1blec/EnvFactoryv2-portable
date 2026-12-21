# Data processing and validation

The supported entrypoints are `scripts/data/process_data.sh` and
`scripts/data/validate_data.sh`. They call `src.data.process_data` and
`src.data.validate_data` using `.venv/bin/python` when available.
Set `PYTHON_BIN` to override the interpreter. Relative paths resolve from the caller's working directory.

## Convert task folders

From the ToolAgent repository:

```bash
bash scripts/data/process_data.sh \
  ../ToolAgent-data/tasks ../ToolAgent-data/tasks_hard \
  --output-dir data/data_2532
```

One task root, a batch/cohort folder, a lifecycle folder, or a committed phase folder
is also supported. Equivalent Python command:

```bash
.venv/bin/python -m src.data.process_data \
  --task-root ../ToolAgent-data/tasks ../ToolAgent-data/tasks_hard \
  --target-folder data/data_2532
```

If the target is omitted, use `data/data_<valid-source-count>`.
`OUTPUT_DIR` is a shell alternative to `--output-dir`; an explicit CLI target takes precedence.
Existing targets are rejected. Build and validate in a temporary sibling directory,
then rename into the target only after all checks pass. No training, tokenization,
or train/dev/test partition happens here.

Options:

- `--student-solvers qwen9b qwen9b_base`: ordered aliases; choose the first valid complete evaluation.
- `--teacher-solver deepseek41`: teacher evaluation ID.
  Only known solver aliases are normalized in row metadata; custom IDs stay explicit.
- `--reasoning-loss-weight 1`: finite nonnegative reasoning weight; zero masks reasoning.
- `--workers 8`: local conversion processes.
- `--seed 42`: deterministic phase ordering.

The old output-file flags remain available for direct conversion callers.
Folder conversion always performs the formal SFT/RL split.

## Admission and split

Canonical key: `lifecycle_id + phase`. The scanner reconciles equivalent copies
and rejects conflicting copies. A mirror can supply missing evaluations only when
its fresh grade binds identical frozen inputs.

A valid source has a fresh standalone grade matching the current input/reward
hashes, `decision.status=passed` and `decision.eval_grade_safe=true`.
Both teacher and selected student must have eight complete, currently bound
attempt/judgment pairs. Cached success counts must agree with all eight verdicts.
Missing or stale evaluations are recorded as unassigned.

| Student successes | Teacher successes | Split |
| --- | --- | --- |
| 6–8 | Any | SFT |
| 0 | 1–8 | SFT |
| 0 | 0 | RL |
| 1–5 | Any | RL |

SFT selects all eligible distinct teacher trajectories, then falls back to one
student attempt or an audited reference. Signatures use ordered tool names and
canonical JSON arguments. Strict reasoning-action admission runs before ranking
and deduplication. Failed, already masked, adjacent identical, or malformed tool
batches mask their tool calls and corresponding reasoning together.
Generated reasoning and replies are checked on Unicode characters, so the rule does
not depend on a tokenizer. A message is masked (`loss=false`) when it contains garbled
text (U+FFFD, private-use or unassigned characters, mojibake), a run from another
script (for example Chinese words or Cyrillic look-alikes), or fullwidth/CJK
punctuation. Runs quoted verbatim from earlier prompts or tool responses are data and
stay supervised, and single Greek letters such as Δ are symbols. An attempt is rejected
when its final reply is affected, because the final reply must carry loss, or when no
supervised reasoning remains. U+FFFD in supervised tool-call arguments also rejects
the attempt. Latin-script languages other than English are not detected.

RL retains one admitted task row with its prompt/history, states, grader source
and bundled frozen environment files. Assignment can produce zero rows when
training admission fails; routing and the reason are kept in the manifest and
zero-row files. A package with no trainable rows is rejected.

## Outputs

```text
target/
  README.md
  manifest.json                 # policy, phase routing, counts, source evidence and hashes
  task_split.csv
  validation.json
  sft_zero_rows.jsonl
  rl_zero_rows.jsonl
  sft/
    swift_train.jsonl           # training view: messages/tools only
    train.jsonl                 # audit view with metadata
    swift_train.row-map.jsonl   # training row -> source phase/example
  rl/
    train.jsonl
    envs/*.py                   # frozen files, named by source hash
```

Use only `sft/swift_train.jsonl` for Swift training. Set `TOOLAGENT_ROOT` to
`target/rl` when consuming RL rows. Future train/dev/test splits should group by
lifecycle to keep different phases of one lifecycle together.

## Validate

```bash
# Entire package, including manifest hashes, row counts, phase membership and Swift projection
bash scripts/data/validate_data.sh data/data_2532

# SFT only
bash scripts/data/validate_data.sh data/data_2532 --split sft

# RL only
bash scripts/data/validate_data.sh data/data_2532 --split rl

# A single file; explicitly select its kind
bash scripts/data/validate_data.sh data/data_2532/sft/swift_train.jsonl --split sft
bash scripts/data/validate_data.sh data/data_2532/sft/train.jsonl --split sft --sft-format export
bash scripts/data/validate_data.sh data/data_2532/rl/train.jsonl --split rl

# Save summary counts
bash scripts/data/validate_data.sh data/data_2532 --report-json validation-summary.json
```

Equivalent Python entrypoint: `python -m src.data.validate_data`.
Errors return exit code 1; invalid CLI usage returns 2; warnings alone return 0.
Validation never runs tools, graders, training or tokenization.
Nullable schemas use the same normalization as export, unknown top-level tool kwargs
are checked, and external schema references are never fetched. A report target may
not overwrite training files, environment files, the manifest, or other dataset inputs.

SFT checks strict JSON, native message roles, visible supervised final replies,
loss/weight semantics, call/response pairing, batch masks, tool schemas/arguments,
garbled or non-English text in supervised messages and exact duplicate trajectories.
RL checks prompt/history pairing, unique IDs, states, grader hashes and local frozen
environment paths/hashes. Whole-package validation also checks recorded split rules,
per-phase row counts, ownership, SFT/RL phase disjointness, manifest hashes and the
exact Swift projection.

## Files used

| File | Responsibility |
| --- | --- |
| `scripts/data/process_data.sh` | Interpreter selection and conversion CLI forwarding |
| `src/data/process_data.py` | Folder scan, fresh evaluation checks, split, trajectory conversion, environment bundling and package writing |
| `scripts/data/validate_data.sh` | Interpreter selection and validation CLI forwarding |
| `src/data/validate_data.py` | SFT/RL and package validation |
| `src/data/task_bundle.py` | Lifecycle and phase layout |
| `src/data/sft_messages.py` | Shared reasoning/final-reply and failed-result semantics |
| `src/grade/scanner.py` | Canonical phase discovery and frozen input hashing |
| `src/grade/admission.py`, `src/grade/quarantine.json` | Grade freshness and quarantine constraints |
| `src/eval/toolagent/core/tasks.py`, `task_eval_store.py` | Evaluation prompt/state/source fingerprints |
| `src/tools/tool_manager.py`, `tool_schema.py` | Frozen registry and schema loading |
| `src/utils/query_sample.py`, `qwen_tool_serialization.py` | Source loading and native tool-call serialization |
| `src/utils/data_root.py`, `run_metadata.py`, `provenance.py` | Path resolution, atomic writes and source provenance |

Source inputs are each lifecycle's `lifecycle.json`, optional `plan.json`, frozen
`envs/*.py`, and committed phase `task.json`, `task.md`, `state.json`,
`reward.py`, `grade.json`, `eval/solvers/*.json`,
`eval/attempts/*.json` and `eval/judgments/<judge>/*.json`.
The standard entrypoints have no runtime dependency on temporary wrappers or
the December 11 frozen source checkout.
