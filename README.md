# ToolAgent

ToolAgent builds stateful tool-use environments and generates long-horizon,
multi-turn training tasks with executable graders.

## Pipeline

1. **EcoGen** designs ecosystems and calls EnvGen to build missing members.
2. **EnvGen** researches and implements individual tool environments.
3. **ScenGen** selects an ecosystem through EcoGen and plans a coherent lifecycle.
4. **QueryGen** creates, solves, judges, and advances each lifecycle phase.
5. **GradeGen** implements and qualifies executable rewards against public trials.

Pipeline settings live in [`configs/gen/`](configs/gen/). Generated environments
are registered through `configs/environment_config.json`.

## Setup

Python 3.12 is recommended.

```bash
git clone --recurse-submodules https://github.com/RolandXMR/ToolAgent.git
cd ToolAgent

conda create -n toolagent python=3.12
conda activate toolagent
pip install -r requirements.txt
```

Configure provider API keys, concrete model identifiers and base URLs in `.env`.
All generation model/runtime defaults, per-agent settings, shared library paths,
runner scheduling and output paths live in [`configs/gen/run.yaml`](configs/gen/run.yaml);
pass `--config PATH` to select a different YAML file for an experiment.
Legacy `GEN_*` generation tuning variables and per-parameter CLI overrides are removed;
provider connection settings remain in `.env`.
Generation config selects `model` and `api_mode` (`chat_completions` by default, or
`responses`). Both APIs receive structured SDK tools; system instructions contain
business guidance, not model-specific function-calling templates.

## Generate

Generate tasks using the configured `run.yaml`:

```bash
python scripts/gen/run_gen.py
python scripts/gen/run_gen.py --config path/to/experiment.yaml
```

This runs ScenGen, QueryGen, GradeGen, and phase advancement. Environment development
and ecosystem maintenance are separate commands:

```bash
python scripts/gen/run_ecogen.py --config configs/gen/run.yaml
python scripts/gen/run_envgen.py --config configs/gen/run.yaml
```

See the [generation guide](src/gen/README.md) for model identifiers, registry
and lifecycle overrides, checkpoint replay, GradeGen debugging, outputs, and run
verification. Stage behavior is documented beside the implementation:

- [EcoGen](src/gen/eco_gen/README.md): ecosystem design, member retries, and binding.
- [EnvGen](src/gen/env_gen/README.md): individual environment construction and guidance.
- [ScenGen](src/gen/scen_gen/README.md): scheduling, Plan, and Seed.
- [QueryGen](src/gen/query_gen/README.md): Design, public execution, judging, and Advance.
- [GradeGen](src/gen/grade_gen/README.md): Contrast, executable Audit, and qualification.

A valid task can have a failed grader; a completed lifecycle can have no qualified
grader. Lifecycle advancement follows accepted reference outcomes, not grader
qualification. No independent solver runs during generation. Graders read tool use
and final state only, never the final reply.

## Grade existing tasks

Filter existing bundles in-place without running a generation agent or solver:

```bash
python -m src.grade tasks \
  --provider deepseek --max-output-tokens 32768
```

The standalone package judges solvability, task authenticity, grader precision,
grader recall, and reasoning challenge. It accepts task roots, cohort symlinks,
batches, or individual committed phases, including minimal bundles without
`construction.json`. Environment/ecosystem quality remains a separate assessment.

`_cohorts/*` are optional task-batch views grouped by environment provenance and
bundle type. They are not environment sources; pass task paths, not `envs_*` libraries.
Copies of the same lifecycle phase may omit optional construction evidence, but
conflicting reward sources or nonempty construction evidence are rejected instead
of silently sharing a grade. Malformed bundles are reported separately without
preventing valid siblings from being scanned.

Each phase gets one JSON completion, with at most one repair of malformed rubric
rows. Unassessed rubrics escalate once against unabridged `initial_state`,
frozen environment implementations, and full reference trajectory; candidate
correctness failures get a separate confirmation pass over the same full evidence.
Only model-confirmed material defects and audited `src/data/grade_quarantine.json`
hashes are automatic quality exclusions; invented fixture variants and unsupported
counterexamples are dismissed or retained for review.
`.env` provider settings are reused; `--model`, `--endpoint`, and `--api-key-env`
override them. `--max-output-tokens` (default 16384) includes model reasoning tokens.
Requests negotiate uncompressed responses to avoid gateway decompression failures.
Truncation, refusal, missing evidence and API errors keep runnable tasks for review,
even when the interrupted response contains parseable rubric JSON; they cannot
mark a reference safe for SFT.
A retained-for-review task is not an assessed quality pass. Reasoning-model output
budgets can be exhausted before any rubric JSON appears; many `finish_reason=length`
reviews mean incomplete assessment. Raise a suitable model's budget or use a judge
that completes the JSON, rather than loosening correctness criteria to hide truncation.

`--precheck-only` checks frozen files, saved reference/noop rewards, repeat-call
grader determinism, prose-only final replies, failed tool-call reward hacking, and
partial-prefix crash safety without an API key, retaining mechanically valid inputs
without claiming assessed quality. Prechecks execute saved grader Python under the
existing timeout, not a sandbox.

Each graded phase receives an in-place `tasks/<id>/<phase>/grade.json` recording its
frozen `input_sha256`, `grade_fcn_sha256`, static signals, rubric verdicts, and
`decision` (`status`, `rl_tier`, `eval_grade_safe`, `sft_reference_safe`); `--summary-path`
optionally writes an aggregate `summary.json`. Non-dictated multi-tool workflows
(`>= 3` unique tools, `>= 4` calls) calibrate hindsight `low` labels to `rl_tier="A"`
so genuine operational tasks are not discarded before empirical solver evaluation.
Complete judgments are reused when their inputs, rubric prompts and model settings
match (`grade.json` and `eval/` are ignored when hashing phase inputs); `--force`
rejudges all phases and `--retry-review` rejudges only phases whose saved
`self_decision` is `review`.
Missing current runnable artifacts or failed runtime prechecks are separately
classified as invalid inputs, not proven low-quality tasks. A missing prior reward
(including draft-only `reward_draft.py` ancestors) does not block or taint the current task.
Prior task/reference uncertainty or defects flag later phases for review instead of
automatically excluding them.
Grader-only review does not flag descendants when solvability and reference
authenticity are already assessed and provider output is complete.

To keep task bundles unchanged, pass `--output-dir outputs/grade/tasks`.
External mode writes per-phase `grade.json`, `retained_tasks.json`,
`rl_training_tasks.json`, `excluded_tasks.json`, `summary.json`, and
`source_exclusions.json`. `rl_training_tasks.json` selects clean `passed` tasks
with `rl_tier` in `{"S", "A"}`; it excludes `sft_only`, `review`, export-blocked
`disputed`/stale-receipt phases, near-duplicate queries within an environment group,
and over-concentrated `(env_group, workflow, task_family)` templates above
`--max-per-template`. Difficulty tiers in `retained_tasks.json` are diagnostic.

Use exclusions with the same input scope when exporting, or pass exact curated
phase paths from `rl_training_tasks.json`:

```bash
python -m src.data.process_data \
  --raw_data_folder tasks_usable \
  --source_exclusions_path outputs/grade/tasks/source_exclusions.json \
  --slime_output_train_path data/slime_rl/train.jsonl --bundle_envs
```

Standalone exclusions match `(lifecycle_id, phase, input_sha256, grade_fcn_sha256)`.
An exclusion cannot follow a corrected request, fixture or public history merely
because its reward bytes stayed the same. Regenerate task-scoped reports that lack
`input_sha256`; the existing `sources[]` format is intentional source-wide quarantine.
Use newly generated version-5 reports, not over-strict version-1 exclusion lists.
Raw LLM judgments remain separate from audited and lifecycle decisions. Only quality
defects enter the persistent exclusion manifest. Missing or invalid runnable artifacts
remain in `excluded_tasks.json` as diagnostics, not unbound quarantines that could
block a later repaired task; exporter qualification still applies.

Downstream evaluation (`python -m src.eval.toolagent --task-dir tasks/`) automatically
reads `tasks/<id>/<phase>/grade.json`, skips excluded/review phases, and writes
per-phase `pass@k` metrics and solver rollouts into `tasks/<id>/<phase>/eval/`.
Dataset export then curates RL and SFT splits directly from `<phase>/grade.json`
and `<phase>/eval/`:

```bash
python -m src.data.process_data \
  --raw_data_folder tasks \
  --require_grade \
  --rl_eval_solver qwen9b --rl_min_reward 0.0 --rl_max_reward 1.0 --rl_require_variance \
  --slime_output_train_path data/slime_rl/train.jsonl --bundle_envs
```

The exporter still enforces its own qualification receipts. In-place `grade.json`
records are bound to `input_sha256` and `grade_fcn_sha256`, so stale decisions
never carry over after editing a task request, fixture, or reward file.
`--source_exclusions_path` remains available for intentional source-wide quarantine.

Model confirmation is static review, not execution proof. Accepted source/execution
audits are stored as `adjudication` inside `<phase>/grade.json`, bound to the complete
input and grader hashes. They survive cached reuse and forced rejudging while those
inputs match; changed inputs invalidate them, and invalid runtime prechecks cannot
be overridden.


## Environment visualization

Generate a local PCA atlas from environment names, existing summaries and public
tool descriptions, using an open embedding model without LLM calls:

```bash
pip install -r src/analysis/requirements.txt
python scripts/analysis/visualize_envs.py
# Watch the environment library and refresh the browser as inputs change:
python scripts/analysis/visualize_envs.py --watch
```

Set `EMBEDDING_MODEL` in `.env` to a local model directory or a Hugging Face model
ID. See the [analysis guide](src/analysis/README.md) for model settings, the pinned
benchmark reference, caching and offline HTML exports.

## Independent evaluation

Run independent solver attempts, judge their executed evidence, and aggregate planned-sample
success rates over the final exported RL JSONL dataset. See [ToolAgent Evaluation](src/eval/toolagent/README.md)
for terminal input/trajectory visualization, offline replay, resumable runs, separate judging and server-side Qwen/SGLang configuration.

```bash
TOOLAGENT_ROOT="$PWD/data/slime_rl" python -m src.eval.toolagent --input data/slime_rl/train.jsonl
# Existing local model service (QWEN_CHECKPOINT and QWEN_ENDPOINT must be set):
TOOLAGENT_ROOT="$PWD/data/slime_rl" python -m src.eval.toolagent --input data/slime_rl/train.jsonl --backend sglang
```

These runs measure performance on the exported training tasks. Raw local evaluation
and Slime select a textual parser with `tool_format` and use the official tokenizer
to render tools. MiMo is not Qwen-equivalent for full-history replay; DeepSeek raw
rendering requires the official encoder rather than hand-written DSML.

An async pipeline can call the same runner after exporting RL data:

```python
from src.eval.toolagent import evaluate
result = await evaluate(exported_rl_path, backend="api", samples=4)
# result contains run_dir, complete, per-judge reports, and comparison.
```

## Prepare Data

Keep raw task bundles in `tasks/` or `tasks_recovered/`, not in `data/`.
Recovered historical variants live in `tasks_recovered/_history/`; their supporting
evidence and migration receipts live in `tasks_recovered/_artifacts/`.
These task roots are excluded from source/runtime packages. Export them explicitly
when preparing RL/SFT data; relocation alone does not add them to training datasets.

```bash
python -m src.data.process_data \
  --raw_data_folder tasks/ tasks_2/ \
  --slime_output_train_path data/slime_rl/train.jsonl \
  --bundle_envs \
  --train_val_split_ratio 1.0 \
  --seed 42 \
  --shuffle
```

The command exports all eligible phases from the specified task roots into
`data/slime_rl/train.jsonl` and bundles their frozen Python files:

```text
data/slime_rl/
  train.jsonl
  manifest.json
  envs/
    <EnvName>_<source_sha256>.py
```

Set `--slime_output_train_path` to choose a different dataset path.
All exported rows are training data; no validation split is created. Each RL row
contains only its phase's active environments:

```json
"envs": {
  "ExampleDesk": {
    "path": "envs/ExampleDesk_<source_sha256>.py",
    "sha256": "<SHA-256 of the frozen source>"
  }
}
```

RL admission requires `best_task.grade_trustworthy: true`, a valid judged reference and a
matching saved qualification receipt for the current grader, contract, grade specification,
execution evidence and frozen candidate inputs. Input identity is recomputed once at export;
there is no model rejudge, runtime NLP or policy-version whitelist. Current-source or ambiguous
material negative assessments block admission. Historical missing/stale receipts need genuine
offline requalification, not retagging. Pass `--source_exclusions_path` with a source-bound
quarantine report to exclude its `sources[].grade_fcn_sha256` without modifying saved tasks.
The row's metadata retains qualification/input/source identities and its curation decision.
Rows expose `metadata.grade_trustworthy: true`. `manifest.json` records excluded
phases and their reasons. Overlapping roots, lifecycle files, phase folders, and
their file/symlink aliases do not duplicate rows. A standalone phase exports only
its own row while retaining earlier committed references as frozen history; a
whole-lifecycle input supersedes overlapping phase inputs. An explicit held-out
split requires both `--slime_output_val_path` and a ratio below 1; all phases of a
lifecycle stay in the same split. SFT export retains its validity, reference-judge,
termination, and usable-trajectory requirements, with no loss on prior history.

Paths in `metadata.envs` resolve against `TOOLAGENT_ROOT`. Training loads and verifies
these files directly; it never selects tools from the evolving shared registry.
RL export requires recorded frozen-source hashes and checks task-local `envs/`
containment before importing environment code. Absolute/traversal bindings and
symlinks escaping that boundary are rejected; builtin tools remain forbidden in
rows and history. Bundling likewise cannot redirect writes outside the dataset
through an `envs/` symlink, and keeps one `envs/<EnvName>_<sha256>.py` file per
environment name and source version. Move the
training JSONL and its bundled `envs/` directory together. For training, existing
datasets with environment-name lists must be re-exported from their saved task folders;
ToolAgent Evaluation still evaluates them through their recorded registry.
Shared environment publication history is recorded in the configured library's
`evolution/<Env>.json` (currently `envs_new/evolution/<Env>.json`);
each task's `envs/` remains frozen.

### Success-count RL / MS-Swift split

Split the current grade-safe training pool using each phase's bound evaluation results.
Fix the train/holdout boundary before selecting task roots; use a fresh output directory:

```bash
python -m scripts.data.split_training_data \
  --task-root /path/to/training-task-roots \
  --student-solver qwen9b --teacher-solver deepseek41 \
  --split-policy success-count-v1 \
  --output-dir /path/to/new-export --workers 4
```

Both models must have **eight complete attempts per task phase**. The default
`success-count-v1` policy uses full-success verdict counts, not `mean_grade_reward`:
SFT receives student **0/8 with teacher >0/8**, plus student **6/8, 7/8 or 8/8**;
all other grade-safe tasks go to RL, including double-zero. Rewards remain audit
metadata. No static RL-tier or reward-variance filter is added. Task phases are
deduplicated across cohorts by the existing scanner.

Both evaluations must be complete GradeFCN runs bound to the current prompt,
initial state, reward source, and frozen environment hashes. A current standalone
`grade.json` with `status="passed"` and `eval_grade_safe=true` is required. This
explicit empirical workflow uses standalone grading as RL admission authority,
not historical generation qualification receipts; neither receipts nor task files
are rewritten. The general `src.data.process_data` entrypoint retains its original
generation-qualification admission policy.
Both exporters validate the full evaluation fingerprint and match each selected
rollout to its successful judgment session; a cached passing index alone is not evidence.

SFT exports **one trajectory per task**: prefer a clean, fully passing teacher
rollout, then a clean, fully passing student rollout; otherwise use the audited-safe
authoring reference. Eval trajectories must still match their successful judgment's
session. Calls must use known tools, object arguments and matching tool responses;
otherwise selection continues to the next valid rollout or the safe reference.
Reference-only selections are identified in the manifest, never represented as
model successes. Partial-reward rollouts are not SFT targets.

To retain **all distinct full-reward teacher tool-call trajectories**, while explicitly
replaying a historical **reward-based** task split and keeping its RL rows unchanged:

```bash
python -m scripts.data.split_training_data \
  --task-root ../ToolAgent-data/tasks \
  --split-manifest ../ToolAgent-data/data/manifest.json \
  --split-policy legacy-reward \
  --sft-policy all-distinct-teacher \
  --student-solver qwen9b --teacher-solver deepseek41 \
  --rl-min 0.2 --rl-max 0.8 \
  --output-dir data/exports/toolagent_multi_teacher_20261205 --workers 4
```

For a new success-count manifest, retain `--split-policy success-count-v1` and omit
`--rl-min/--rl-max`. Old reward manifests are rejected unless `legacy-reward` is explicit;
legacy replay preserves routing, not the previous SFT loss masks.

This opt-in SFT selection policy deduplicates **within each task/teacher** by the complete ordered
sequence of tool names and canonical JSON argument objects. It ignores reasoning,
final-answer wording, observation text, call IDs, JSON whitespace/object-key order,
and batching boundaries. Different call order, argument values and array order remain
distinct. The existing quality/efficiency ranking chooses the representative of an
identical call sequence. All selected evaluation attempts must independently satisfy
`reward == 1.0`, successful matching judgments, proper termination and the existing
structural/known-tool checks. If no teacher trajectory is usable, the existing
one-student-or-one-audited-reference fallback remains; fallback sources are not expanded.

`--split-manifest` fixes membership and phase order from that manifest rather than
adding newly discovered tasks. Export still checks fresh grades, input fingerprints,
solver scores and routing; drift fails publication. It also requires the RL JSONL's
row count and SHA-256 to equal the baseline. The output directory must not exist.

In multi-teacher exports, `manifest.counts` still counts task phases, whereas
`row_counts`, `files[*].rows` and `sft_sources` count examples. Each SFT phase records
its `samples` and exact JSONL `lines`; `sft_task_sources` counts source tasks. Row
metadata includes a stable `example_id` and `sft_selection`: original attempt/judgment
file hashes, selected session/reward, call-sequence hash and duplicate sample indices.
References retain null evaluation reward/session provenance rather than fabricated
model successes. `task_example_count` and `uniform_task_weight` are **metadata hints
only**: plain SFT row sampling does not automatically apply these weights.

`--sft-schema auto` keeps the legacy action contract for `single`, but selects
`reasoning-action` for `all-distinct-teacher`. The latter requires saved current-phase
reasoning and at least one schema-valid supervised tool call. Failed calls and the
later of adjacent identical calls (same tool, arguments and response) trigger
`loss=false` for their entire tool-call batch, including normal siblings. Existing
false flags and damaged pairing also mask the whole batch; no failed call is restored.
The batch's associated reasoning is also `loss=false`, including separate preceding
reasoning fragments. Observations remain context; independent recovery and final
answers retain their own supervision. Prior
assistant/tool-call history remains `loss=false`. If no teacher, student or safe
reference meets this contract, the phase keeps its SFT split membership but exports
zero rows with an explicit exclusion reason;
`manifest.sft_zero_row_phases` reports that count. Set `--sft-schema legacy-action`
explicitly when the older contract is intended; the strict mode does not invent reasoning.
New larger exports require a fresh tokenizer/context-length audit before training;
these commands build data, not a new training job.

Outputs:

```text
../ToolAgent-data/data/
  manifest.json       # rules, counts, exclusions, source task/trajectory and JSONL hashes
  rl/train.jsonl      # Slime prompts, initial states, reward code and frozen bindings
  rl/envs/*.py        # move together with the RL JSONL
  sft/train.jsonl     # MS-Swift native agent messages, tools and provenance metadata
```

All rows are training data. Output order is seeded (`--seed`, default 42).
The processor refuses an existing destination and publishes only after every
selected task has exported successfully; missing/stale evaluations fail rather
than being treated as zero or silently dropped.

SFT export is native **MS-Swift 4.6.2 agent JSONL**: `assistant`, `tool_call`,
and `tool_response` messages, JSON-encoded `tools`, current reasoning, and
`loss=false` on earlier committed assistant/tool-call history. Failed or otherwise
masked calls mask their entire parallel call batch and its associated reasoning,
not later independent recovery or final answers. Swift's native backend preserves
these fragment masks and renders JSON null/bool literals; no ToolAgent training
plugin, preparation pass, offline label renderer, or saved-Jinja patch is needed.
Use `--template_backend swift`, not the Jinja backend. Re-export old data from source
so batch-and-reasoning masks and strict candidate admission are applied together.

Both data CLIs accept `--reasoning_loss_weight` / `--reasoning-loss-weight` (default `1`).
The default is identical to the previous reasoning supervision. `0.5` writes native
`loss_scale=0.5`; `0` writes `loss=false, loss_scale=0` while keeping reasoning text.
Existing hard masks always win. Tools, ordinary content and final answers are unchanged.
Candidate selection is performed before this ablation, so zero does not remove samples.
Swift normalizes by unmasked label count, not sum of weights; zero also removes reasoning
from that denominator. See the [weight contract and export command](<scripts/README.md>).

The [launcher](<scripts/ms-swift/run_sft.sh>) checks paths and GPU/SP/GBS settings
before launching with the selected Python interpreter. Install the pinned Swift
4.6.2 environment separately with the manual setup script; dry-run does not import
Swift, encode data, or validate model weights.

```bash
MODEL_SIZE=4 MODEL_PATH=/path/to/local/Qwen3.5-4B \
TRAIN_FILE=../ToolAgent-data/data/data_2069/sft/train.jsonl DRY_RUN=1 bash scripts/ms-swift/run_sft.sh
TRAIN_FILE=../ToolAgent-data/data/data_2069/rl/train.jsonl bash scripts/slime/run_grpo.sh
```

Remove `DRY_RUN=1` only when ready to train. This entrypoint never installs an
environment or rewrites model assets. External HF/Jinja inference must independently
use correct template assets; the Swift upgrade does not rewrite old saved Jinja.
Native numeric message weights use `loss_scale` with `--is_binary_loss_scale false`;
positive parallel calls must have the same weight.
See [SFT contracts and validation](<scripts/README.md>). The default SP2/SP4 layouts
and context length still need GPU validation. Running jobs are not modified.


## Train

RL training uses the pinned `slime` submodule with plain GRPO or PPO. Self-refinement
has been removed. Set `MODEL_PATH`, `MEGATRON_LM_DIR`, and `REF_LOAD` for your cluster;
`TRAIN_FILE` defaults to `data/slime_rl/train.jsonl`. The launchers set
`TOOLAGENT_ROOT` to the dataset's directory unless explicitly supplied. Set
`EXPERIMENT_NAME` to resume a particular run; the default creates a new run name.
Project, Slime, Megatron, model, checkpoint, and dataset paths must be accessible
on every Ray node. Set `NNODES` and `NGPUS_PER_NODE` in the environment; pass
training options such as learning rate, context length, and batch size through
CLI flags. `configs/slime/slime_config.yaml` is the default configuration;
set `CUSTOM_CONFIG` to override adapter, reward, and evaluation settings:
Slime applies it after checking its core training arguments, so core training
settings belong in the launcher environment or CLI. Training retains full tool
observations within the total token context budget, avoiding character cuts that
could remove evidence needed by the policy or grader. SFT uses MS-Swift 4.6.2
with native agent messages/loss masks and no ToolAgent runtime plugin.

Data-processing entrypoints live under `scripts/data/`: `process_data.sh` exports
generation-qualified RL tasks; `python -m scripts.data.split_training_data` splits
audited tasks using solver rewards. Judge-SFT export and its viewer preview are
removed; ordinary task trajectories, grade reports and state diffs remain available.
Training entrypoints include `scripts/ms-swift/run_sft.sh`,
`scripts/slime/convert_ckpt.sh`, and the GRPO/PPO launchers;
`scripts/slime/common.sh` contains shared RL setup. HF export uses Slime's
existing `tools/convert_torch_dist_to_hf.py`, not dated experiment-specific wrappers.

Task rewards grade only host-recorded executed calls and final state. Environment
or grader infrastructure failures are excluded from prompt-group baselines and
token losses. Malformed calls receive negative advantages only on their original
sampled assistant tokens; reasoning, observations, EOS, and critic targets retain
the task objective. Format weights have per-call, per-sample, and per-token caps,
without weakening stronger negative task advantages.
`reward_validate_tool_schema` enables advertised-schema feedback by default without changing
execution parsing; OpenAPI `nullable` inputs and nested JSON Schema unions retain
their advertised null semantics. Completed malformed calls still receive feedback if later
text exhausts a budget; unfinished fragments at the cut are not format errors.
An observation closing tag inside unfinished arguments does not complete that call.
The default YAML preserves host-graded partial credit at known
response/context/turn/step budget stops, deducts a single 0.05 truncation cost,
and removes the completion bonus. Set `reward_preserve_truncated_partial: false`
to zero truncated rewards; unrecognized termination reasons always receive zero.
Benchmark parsing/grading does not consume
training format spans or these shaping options. Reward component means exclude
removed outcomes; grader health, termination rates, and generated-token counts
still describe all requests. Group activity uses the configured reward key, and
format-only groups count only enabled local feedback.

The default Slime YAML also enables local repetition feedback: unchanged failed
single-call retries, short cycles of up to four calls, and consecutive identical
tool-call batches receive feedback from the third occurrence onward. Detection
uses canonical arguments, actual results and environment-state hashes; successful
state changes and new user turns break the stall segment. Only reviewed,
nonretryable input/version errors are eligible. `penalty_repetition` reports a
nominal auxiliary budget and is not deducted from scalar task reward. See
[Slime configuration](configs/slime/slime_config.yaml) for the feedback settings.

GRPO and PPO share Ray startup, native-argument preflight, and experiment overrides
(`TOOLAGENT_RAY_AGENT_PORT`, `TOOLAGENT_RAY_SUBMISSION_ID`, `TENSORBOARD_DIR`).
For concurrent jobs on a shared-network GPU host, assign distinct
`TOOLAGENT_RAY_GCS_PORT`, `TOOLAGENT_RAY_DASHBOARD_PORT`,
`TOOLAGENT_RAY_AGENT_PORT`, and `TOOLAGENT_RAY_CLIENT_PORT`, plus a private
`TOOLAGENT_RAY_TEMP_DIR`. Job submission uses the selected dashboard port;
do not stop a sibling job's Ray cluster to reclaim the default ports.
With an explicit GCS port, startup waits for the head node and its job agent to
register in that cluster's GCS before submitting training. Set
`TOOLAGENT_RAY_AGENT_WAIT_TIMEOUT` to a positive integer number of seconds (default 120).
Failure preserves the error and prints diagnostics only from the configured
private Ray directory; a listening dashboard alone does not prove agent readiness.
Set `TOOLAGENT_PREFLIGHT_ONLY=1` to validate native Slime arguments without starting Ray.

GRPO also supports `MODEL_SIZE=2B`. Its default CP2 layout uses 49,152 tokens
per GPU, a 98,304-token context and a 32,768-token response budget; forwarded
lengths must still fit the selected parallel layout. Other model sizes retain
their existing default context capacity.

Training evaluates on AutomationBench's 600 public tasks using simulated API tools
and executable assertions. Its CPU evaluation worker uses a separate Python 3.13
environment, so the Slime training environment can stay on Python 3.12. Install it
once on shared storage before launching:

```bash
# EVAL_PYTHON_BIN must point to a Python 3.13 interpreter.
EVAL_PYTHON_BIN=python3.13 bash scripts/eval/setup_automationbench.sh
# For a different shared checkout/runtime, export the paths printed by setup.
```

The default checkout is `../AutomationBench`, with its runtime in `.venv/`. Both
paths must be available on every Ray node. Evaluation uses one rollout per task,
sampled at temperature 0.6, top-p 0.95 and top-k 20, with up to 50 interaction rounds,
and retains full tool responses. Reward is computed from the executed final world without an LLM judge.
The adapter removes credentials and blocks network access in the tool worker;
optional upstream LLM helper tools therefore use their offline simulated responses.
These public tasks provide development feedback, separate from AutomationBench's
private leaderboard.
See the [training evaluation guide](src/eval/README.md) for the pinned protocol,
metrics, runtime options, and adding another benchmark.

```bash
bash scripts/slime/run_grpo.sh
bash scripts/slime/run_ppo.sh
TRAIN_FILE=/path/to/native-agent.jsonl bash scripts/ms-swift/run_sft.sh
```

## Tests

Run the complete first-party suite from the repository root:

```bash
python -m pytest -q tests
```

Install `pytest` and `pytest-asyncio` in the project environment. Tests cover
state transitions, frozen task/source boundaries, grading, native tool protocols,
and error/rollback paths. Optional upstream benchmark and saved-dataset checks
skip when their local runtime or data is absent; skips are not integration proof.
Keep prompt wording, incidental defaults, mock forwarding, and one-off experiment
checks out of the permanent suite. The retired tool-equivalence and tool-framing
experiment launchers were removed because their implementation no longer exists.
