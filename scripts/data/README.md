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
  --tool-protocol mixed \
  --student-solvers qwen9b_base \
  --teacher-solver deepseek41_1214 --teacher-solver deepseek41_1017 \
  --output-dir data/data_2664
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

- `--student-solvers qwen9b qwen9b_base`: ordered student candidates; choose the first valid complete evaluation. `--student-solver` is a singular alias.
- `--teacher-solver deepseek41_1214 --teacher-solver deepseek41_1017`: repeat for one or more teachers, or use `--teacher-solvers deepseek41_1214 deepseek41_1017` in priority order. The default is `deepseek41`.
  Only known solver aliases are normalized in row metadata; custom IDs stay explicit.
- `--teacher-policy all-valid|require-all`: default `all-valid` uses every configured teacher that has a complete evaluation bound to the phase's current fingerprints (missing or stale teachers are recorded and ignored). `require-all` excludes a phase unless every configured teacher is current and complete.
- `--sft-selection-policy clean-first|all-distinct`: default `clean-first` ranks candidates by `(masked_tool_calls, masked_text_messages, num_rejected_calls, current_tool_call_count, steps, completion_tokens, sample_index)`, keeps only 0-masked distinct teacher trajectories when a phase has at least one clean candidate, and otherwise falls back to the minimal-masked tier (cleanest then shortest-first within the tier). Pass `all-distinct` to keep all distinct eligible teacher trajectories regardless of masking.
- `--hierarchical-teacher-solver`: legacy single-teacher override for `eval_hierarchical/` phases; prefer the multi-teacher options above.
- `--rl-tool-protocol direct|hierarchical|mixed`: RL export protocol. Default `direct`; `hierarchical` exports discovery-protocol RL rows; `mixed` follows each phase's evaluation protocol (`hierarchical` phases become hierarchical RL, direct phases stay direct). Every RL row records `metadata.tool_protocol`; legacy rows without it are treated as `direct`.
- `--reasoning-loss-weight 1`: finite nonnegative reasoning weight; zero masks reasoning.
- `--reasoning-weight-policy constant|dynamic_cap_v2`: default `constant` (legacy). `dynamic_cap_v2` is DRAW v2 per-block reasoning weighting; requires `--reasoning-tokenizer <local Qwen3.5 tokenizer dir>`.
- `--reasoning-t0 400`, `--reasoning-alpha 1.0`, `--reasoning-final-scale 0.4`, `--reasoning-poison-scale 0.1`, `--reasoning-token-basis auto|hf-content`: DRAW v2 parameters; see [scripts/README.md](../README.md) and `analysis/benchmark/draw-audit.md`.
- `--tool-name-style-policy fixed|diverse_v1`: default `fixed` (`<server>_<tool>`). `diverse_v1` deterministically re-renders direct-protocol SFT menus and trajectories across five styles (40% `snake_lower`, 15% `kebab_server`, 15% `bare_unique`, 15% `camel_server`, 15% `mixed_menu`) with collision-safe fallbacks and synchronized text/history rewrites.
  Tool calls, schemas, and explicit assistant tool mentions are synchronized. Argument values, observation payloads, and business references such as `tool@timestamp` or `tool:record-id` are preserved literally; only explicit runtime error prefixes (`Error calling <tool>`, `Unknown function <tool>`) rename the callable identifier. `mixed_menu` falls back to an identity `snake_lower` plan when the menu cannot expose two namespaced styles. Rows record their sampling `style_key`, server hints, and deterministic plan metadata so package validation can replay the plan and reverse-map calls to the canonical selection signature. Validators also report `sft_canonical_tool_names` and `sft_canonical_exact_trajectory` duplicates separately from rendered-name duplicates.
- `--tool-name-style-weights`, `--tool-name-style-granularity row|phase`, `--tool-name-style-seed`: optional overrides for `diverse_v1` weights (JSON or `style=weight,...`), per-row vs per-phase assignment (default `row`), and deterministic RNG seed.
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

With multiple teachers, every configured teacher is checked strictly against the
phase's current fingerprints; legacy/stale rollouts never contribute a success
count or an SFT trajectory. Known solver aliases for the same weights resolve in
precedence order: `deepseek41_1017` can use a `deepseek41` direct evaluation when
an exact `deepseek41_1017` evaluation is absent, while an exact current
`deepseek41_1017` hierarchical evaluation always wins. Per-teacher successes and
rejections are recorded on every phase; the routing success count is the best
valid teacher (`max` successes). SFT ranks and deduplicates distinct tool-call
trajectories from every valid teacher. The default `clean-first` policy keeps
only the minimal mask tier per phase (`(0, 0)` when any candidate is clean);
`all-distinct` keeps every distinct eligible teacher trajectory. If no teacher
trajectory is eligible, SFT falls back to one cleanest student attempt or an
audited reference.

`manifest.json` records the teacher policy under `policy.teacher_solvers`,
`policy.teacher_policy` (`name`, `validity`, `routing`, `sft_trajectory_policy`,
`solver_aliases`), `policy.sft_selection_policy` / `policy.sft_policy` and
`sft_selection_tiers`, plus per-phase `teacher_evaluations` /
`teacher_solvers_actual` / `teacher_solver_rejections`.

| Student successes | Teacher successes | Split |
| --- | --- | --- |
| 6–8 | Any | SFT |
| 0 | 1–8 | SFT |
| 0 | 0 | RL |
| 1–5 | Any | RL |

SFT selects distinct eligible teacher trajectories under the configured
`--sft-selection-policy`, then falls back to one student attempt or an audited
reference. Signatures use ordered tool names and canonical JSON arguments.
Strict reasoning-action admission runs before ranking and deduplication. Failed,
already masked, adjacent identical, or malformed tool batches mask their tool
calls and corresponding reasoning together.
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

RL rows carry `metadata.tool_protocol: "direct" | "hierarchical"` (default
`direct` for legacy rows). Hierarchical RL rows:

- add `### Using Agent Tools` instructions and the hierarchical `TOOLS` menu to
  the prompt/Slime runtime (Slime reads `metadata.tool_protocol` per sample);
- render prior-turn reference history with `load_environment_tools`,
  `unlock_agent_tool`, and `call_agent_tool` (unlock state resets per user turn);
- freeze all ecosystem member environments into `metadata.envs`, initialize
  missing members from their default worlds, and retain native reference
  tool calls in `label.ground_truth` for grading/length accounting;
- execute only native business calls into `metadata.executed_trajectory` for
  bound graders while exposing discovery calls to the policy.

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
    train.jsonl                 # rows carry metadata.tool_protocol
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
| `src/data/tool_name_styles.py` | Deterministic direct-SFT tool-name style diversity and style/menu validation |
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
