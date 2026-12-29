# ToolAgent

ToolAgent builds stateful tool-use environments and generates long-horizon,
multi-turn training tasks with executable graders.

## Pipeline

1. **EcoGen** designs ecosystems and calls EnvGen to build missing members.
2. **EnvGen** researches and implements individual tool environments.
3. **ScenGen** selects an ecosystem through EcoGen and plans a coherent lifecycle.
4. **QueryGen** creates, solves, judges, and advances each lifecycle phase.
5. **GradeGen** implements and qualifies executable rewards against public trials.

Pipeline settings live in [`configs/gen/gen.yaml`](configs/gen/gen.yaml). Verified environments
are registered through `configs/environment_config.json` and `configs/ecosystem_config.json`.

## Setup

Python 3.12 is recommended.

```bash
git clone --recurse-submodules https://github.com/RolandXMR/ToolAgent.git
cd ToolAgent

conda create -n toolagent python=3.12
conda activate toolagent
pip install -r requirements.txt
```

Configure model credentials in `.env`, then select models and output paths in
`configs/gen/gen.yaml`.

## Generate

Generate tasks using an existing ecosystem:

```bash
python scripts/gen/run_gen.py --ecosystem AirCapitalMRO
```

This runs ScenGen, QueryGen, GradeGen, and phase advancement. Environment development
and ecosystem maintenance are separate commands:

```bash
python scripts/gen/run_ecogen.py --ecosystem-guidance "A university and its partners"
python scripts/gen/run_envgen.py --environment-guidance "A payroll office" --num-envs 1
python scripts/gen/bind_eco_env.py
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
grader. Read those outcomes separately. The selected valid reference advances the
lifecycle; grader qualification controls trusted export, not advancement. No solver
runs during generation. Generated graders read tool use and
final state only, never the final reply. When a request explicitly asks to be told facts, the
host alone checks those frozen facts in the final reply; see
[requested answer facts](src/gen/grade_gen/README.md#requested-answer-facts).

## Grade existing tasks

Task-quality review is independent of generation and solver scoring. It follows the
`slime-refinement` version-5 workflow and writes each phase's `grade.json` in place:

```bash
# Mechanical checks only; no model or solver calls.
python -m src.grade ../ToolAgent-data/tasks --precheck-only
# Semantic task-quality review (requires the configured provider). The defaults
# are the daily configuration: deepseek_v41_flash_1214_B200_32card at
# reasoning_effort=high with a 131072-token completion budget and a
# 2,000,000-character evidence budget.
python -m src.grade ../ToolAgent-data/tasks --provider deepseek
```

The default task-grade judge model is pinned in `src/grade/__init__.py`
(`DEFAULT_TASK_GRADE_MODEL`) and does not follow the shared `DEEPSEEK_MODEL`
setting; override it with `TASK_GRADE_MODEL` or `--model`. `grade.json` records
the judge `model` and `reasoning_effort`. Changing either invalidates the cache
key for previously graded phases, so pass only the specific phases that should
be re-judged; running a whole store would re-judge every phase under the new
model and effort.

The scanner accepts task roots, cohort folders, batches and committed phases. It
deduplicates mirrored phases, checks frozen environment/reward inputs and separates
invalid artifacts from low-quality tasks. Cached decisions bind to input and reward
hashes; editing a task or reward invalidates them. `--retry-review` retries review
cases, `--force` ignores cached judgments, and `--output-dir` writes separate reports
without changing input bundles. `--skip-dependencies` judges only the explicitly
named phase targets; their ancestors are still read for context and history review
but are neither re-judged nor rewritten (pass specific phase paths with it).
A mechanical `prechecked` result is not a semantic pass.

`--reasoning-effort` accepts `none`, `low`, `high`, `xhigh` and `max`; the default is
`high`. Values the provider gateway refuses are rejected before any request is sent:
the DeepSeek V4.1 Flash gateway takes `low`, `high`, `xhigh` and `max` and rejects
`medium` outright. A truncated judgment (`finish_reason=length`) means the completion
budget was too small, not that the effort is unsupported, so raise
`--max-output-tokens` rather than lowering the effort.

For solver evaluation, use `--task-dir` and `--require-grade` as shown below. This
requires a current passed decision with explicit `eval_grade_safe: true`, not merely
a generation qualification receipt. Training export retains its own admission gates.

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

Evaluate saved task bundles directly and keep results beside each phase:

```bash
python -m src.eval.toolagent --config configs/eval/eval_ds41.yaml \
  --task-dir ../ToolAgent-data/tasks --require-grade --judge-mode grade
# Rebuild task-local metrics from an existing run, without solver or grader calls:
python -m src.eval.toolagent bind --run-dir /path/to/existing/run \
  --task-root ../ToolAgent-data/tasks --judge-mode grade
```

The same CLI accepts `--task-dir` with `--backend sglang`. Task-local attempts are
reused only when prompt, opening state, environment hashes, solver and runtime
settings match. `phase/eval/` keeps session-bound attempts, judgments, per-solver
pass@k and `summary.json`. Missing/stale judgments are unresolved, not failures.
Use `--no-bind-tasks` to disable task-local reuse and writes.

These runs measure performance on the selected tasks.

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
phases with their stable `reason` strings and structured `diagnostic` objects.
New qualifications declare `construction.evidence_protocol_version: 1`; this
version describes the evidence digest, independently of the tool schema exporter
and qualification policy versions. RL metadata retains the declared version next
to its qualification receipt. An absent marker retains legacy receipt checks.
A legacy evidence mismatch has category `legacy_evidence_mismatch` and unknown
cause because its original digest protocol is undeclared. A mismatch under a
supported explicit protocol has category `evidence_content_drift`. Unknown protocol
versions and incompatible receipt encodings are rejected separately. Missing frozen
files fail the export with a `missing_file` diagnostic; no rows are silently admitted
or receipts repaired. Overlapping roots, lifecycle files, phase folders, and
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
`evolution/<Env>.json` (currently `envs_verified/evolution/<Env>.json`);
each task's `envs/` remains frozen.

### Native MS-Swift SFT export

Export generation-valid judged reference trajectories through the existing data CLI:

```bash
python -m src.data.process_data \
  --raw_data_folder tasks/ \
  --swift_sft_output_path data/sft/train.jsonl \
  --reasoning-loss-weight 0.5
```

The CLI retains `legacy-action` admission. Programmatic calls can pass
`sft_options={"sft_schema": "reasoning-action"}` to require saved current-phase
reasoning, a schema-valid supervised tool call, and a supervised visible final reply.
Neither mode invents reasoning or overrides
existing `loss=false` flags. Failed, repeated, or damaged tool-call batches mask all
parallel siblings and their associated reasoning. Independent recovery and final
answers retain their own supervision. Prior assistant/tool-call history stays masked.

Rows use native MS-Swift 4.6.2 agent messages, JSON tool arguments, and tools metadata.
Use the Swift backend rather than Jinja for training. JSON `null` and booleans are
preserved; literal strings such as `"None"` are not converted to null.

`--reasoning_loss_weight` / `--reasoning-loss-weight` defaults to `1`. A value of
`0.5` writes `loss_scale=0.5`; `0` keeps reasoning text with `loss=false` and
`loss_scale=0`. Existing hard masks always win. Candidate eligibility is checked
before this ablation. Tool calls, ordinary content, and final answers are unchanged.
Swift normalizes by unmasked label count, not by the sum of weights.

The native launcher preserves dataset and context-length overrides and defaults to
safe `delete` truncation. Install the pinned Swift environment separately:

```bash
bash scripts/ms-swift/setup_swift.sh
MODEL_SIZE=4 MODEL_PATH=/path/to/local/Qwen3.5-4B \
TRAIN_FILE=data/sft/train.jsonl DRY_RUN=1 bash scripts/ms-swift/run_sft.sh
```

Dry-run validates launcher settings, not model encoding or GPU training. The launcher
never installs dependencies or rewrites model assets. Remove `DRY_RUN=1` only after
a tokenizer/context-length audit and GPU validation. See [SFT contracts](scripts/README.md).

Standalone task-quality grading and task-local evaluation are available through
`src.grade` and `src.eval.toolagent --task-dir`. The former graded task-directory
training split and multi-teacher selection exporter is not restored by that workflow;
`validate_swift_row` in `src/data/process_data.py` still validates native MS-Swift
rows without replacing the current training admission gates.

## Train

RL training uses the pinned `slime` submodule with plain GRPO or PPO. Self-refinement
has been removed. Set `MODEL_PATH`, `MEGATRON_LM_DIR`, and `REF_LOAD` for your cluster;
`TRAIN_FILE` defaults to `data/slime_rl/train.jsonl`. The launchers set
`TOOLAGENT_ROOT` to the dataset's directory unless explicitly supplied. Set
`EXPERIMENT_NAME` to resume a particular run; the default creates a new run name.
RL rows may set `metadata.tool_protocol` to `direct` (default for legacy rows) or
`hierarchical`; Slime reads the field per sample and uses native tools or the
`load_environment_tools` / `unlock_agent_tool` / `call_agent_tool` discovery
protocol respectively. Hierarchical rows retain native business calls for
bound grading while model-facing history uses the discovery protocol.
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

Training entrypoints include `scripts/data/process_data.sh`, `scripts/ms-swift/run_sft.sh`,
`scripts/slime/convert_ckpt.sh`, and the GRPO/PPO launchers;
`scripts/slime/common.sh` contains their shared setup. HF export uses Slime's
existing `tools/convert_torch_dist_to_hf.py`, not dated experiment-specific wrappers.

Task rewards grade host-recorded executed calls and final state, plus the closing
reply's explicitly requested facts when the frozen task has an answer-fact contract. Environment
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
sampled at temperature 0.6, top-p 0.95 and top-k 20. The default Slime YAML caps
episodes at 40 interaction rounds and retains full tool responses. Reward is computed from the executed final world without an LLM judge.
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

Use Python 3.12 for the CPU offline suite. From the repository root, create a
clean environment and install the runtime and test dependencies:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt pytest==9.0.2 pytest-asyncio==1.3.0
git submodule update --init slime
```

On Linux, install CPU-only Torch before the dependency command to avoid downloading
CUDA packages. Run `python3 -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu`.
No GPU, model credentials, or model service is needed. Run the full first-party suite
with one command:

```bash
python3 -m pytest tests/
```

The repository configures imports and requires `pytest-asyncio`, so a missing async
plugin is an error rather than a skipped async suite. The pinned Slime submodule
supplies source for CPU tensor checks; it does not need its cluster dependencies.
The pinned Torch 2.5.1 has no Python 3.13 wheels, and its Dynamo does not support
Python 3.13. Use Python 3.12 for this dependency set rather than skipping tensor tests.
Optional upstream benchmark and saved-dataset tests can skip when their local inputs
are absent. A run with no collection errors is not necessarily all green. Inspect
failed tests and skip reasons with `python3 -m pytest tests/ -ra`.

New tasks record `construction.schema_exporter_version: 3` and expose nested
TypedDict fields and JSON-value object leaves in tool schemas. Explicit versions 1
and 2 remain unchanged. Tasks without this marker use legacy version 1
for identity checks, qualification, export, and rollout prompts. Existing identities
and qualification receipts are not migrated. Unsupported custom parameter leaves,
including nested Pydantic models and `date` objects, are rejected during generation
and loading. Bare `list`, `dict`, and `object` annotations remain supported.

Tests cover state transitions, frozen task/source boundaries, grading, native tool
protocols, and error/rollback paths. Optional-input skips are not integration proof.
Keep prompt wording, incidental defaults, mock forwarding, and one-off experiment
checks out of the permanent suite. The retired tool-equivalence and tool-framing
experiment launchers were removed because their implementation no longer exists.
