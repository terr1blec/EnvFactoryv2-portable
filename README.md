# ToolAgent

ToolAgent builds stateful tool-use environments and generates long-horizon,
multi-turn training tasks with executable graders.

## Pipeline

1. **EnvGen** researches and implements tool environments.
2. **ScenGen** plans a coherent lifecycle across one or more environments.
3. **QueryGen** creates, solves, judges, and advances each lifecycle phase.
4. **GradeGen** implements and qualifies executable rewards against public trials.

Pipeline settings live in [`configs/gen/`](configs/gen/). Generated environments
are registered through `configs/environment_config_*.json`.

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
`configs/gen/*.yaml`.

## Generate

Generate tasks using an existing ecosystem:

```bash
ECOSYSTEM_NAME=SocialPlatformOperationsCompany python scripts/gen/run_gen.py
```

This runs ScenGen, QueryGen, GradeGen, and phase advancement. Environment development
and ecosystem maintenance are separate commands:

```bash
python scripts/gen/run_envgen.py --num-envs 1 --concurrency 1
python scripts/gen/run_ecosystemgen.py
```

See the [generation guide](src/gen/README.md) for model identifiers, registry
and lifecycle overrides, checkpoint replay, GradeGen debugging, outputs, and run
verification. Stage behavior is documented beside the implementation:

- [ScenGen](src/gen/scen_gen/README.md): ecosystems, scheduling, Plan, and Seed.
- [QueryGen](src/gen/query_gen/README.md): Design, public execution, judging, and Advance.
- [GradeGen](src/gen/grade_gen/README.md): Contrast, executable Audit, and qualification.

A valid task can have a failed grader; a completed lifecycle can have no qualified
grader. Read those outcomes separately. A qualified grader advances the lifecycle; no
solver runs during generation. Graders read tool use and
final state only, never the final reply.

## Independent evaluation

Run independent solver attempts, judge their executed evidence, and aggregate planned-sample
success rates over the final exported RL JSONL dataset. See [EnvEval](Evalsystem/README.md)
for terminal input/trajectory visualization, offline replay, resumable runs, separate judging and server-side Qwen/SGLang configuration.

```bash
TOOLAGENT_ROOT="$PWD/data/rl" python -m Evalsystem --input data/rl/toolagent_slime_train.jsonl
# Existing local model service (QWEN_CHECKPOINT and QWEN_ENDPOINT must be set):
TOOLAGENT_ROOT="$PWD/data/rl" python -m Evalsystem --input data/rl/toolagent_slime_train.jsonl --backend sglang
```

These runs measure performance on the exported training tasks.

An async pipeline can call the same runner after exporting RL data:

```python
from Evalsystem import evaluate
result = await evaluate(exported_rl_path, backend="api", samples=4)
# result contains run_dir, complete, per-judge reports, and comparison.
```

## Prepare Data

```bash
bash scripts/process_data.sh
# Include older task roots explicitly when needed:
bash scripts/process_data.sh task tasks
```

The script exports all eligible phases from `tasks/` into
`data/rl/toolagent_slime_train.jsonl` and bundles their frozen Python files.
All exported rows are training data; no validation split is created. Each RL row
contains only its phase's active environments:

```json
"envs": {
  "ExampleDesk": {
    "path": "envs/<source_sha256>.py",
    "sha256": "<SHA-256 of the frozen source>"
  }
}
```

Export checks the saved qualification identity and assessment, then requires the
saved reference to score 1 and a no-op to score 0 under the current tool/state
grading contract. `manifest.json` records excluded phases and their reasons.
Rows retain the qualification status, policy version and proof hashes. Before
starting Ray, both launchers reject an empty or legacy export, an unsupported
qualification, changed policy inputs, or changed grader/environment source. A
row digest binds the exported inputs while allowing bundled sources to move.
Re-export from qualified
saved tasks with `scripts/process_data.sh`; adding a version to old rows does not
requalify their graders. Preflight checks provenance, not semantic correctness.

Paths in `metadata.envs` resolve against `TOOLAGENT_ROOT`. Training loads and verifies
these files directly; it never selects tools from the evolving shared registry.
Bundling keeps one `envs/<sha256>.py` file per distinct source version. Move the
training JSONL and its bundled `envs/` directory together. For training, existing
datasets with environment-name lists must be re-exported from their saved task folders;
Evalsystem still evaluates them through their recorded registry.
Shared environment publication history is recorded in `envs/evolution/<Env>.json`;
each task's `envs/` remains frozen.

## Train

RL training uses the pinned `slime` submodule with plain GRPO or PPO. Self-refinement
has been removed. Set `MODEL_PATH`, `MEGATRON_LM_DIR`, and `REF_LOAD` for your cluster;
`TRAIN_FILE` defaults to `data/rl/toolagent_slime_train.jsonl`. The launchers set
`TOOLAGENT_ROOT` to the dataset's directory unless explicitly supplied. Set
`EXPERIMENT_NAME` to resume a particular run; the default creates a new run name.
Project, Slime, Megatron, model, checkpoint, and dataset paths must be accessible
on every Ray node. Set `NNODES` and `NGPUS_PER_NODE` in the environment; pass
training options such as learning rate, context length, and batch size through
CLI flags. Keep `CUSTOM_CONFIG` YAML for adapter, reward, and evaluation settings:
Slime applies it after checking its core training arguments, so core training
settings belong in the launcher environment or CLI. Training retains full tool
observations within the total token context budget, avoiding character cuts that
could remove evidence needed by the policy or grader. SFT training uses MS-Swift.

The local GRPO defaults use `slime_v2`, 128k context, a 16k total assistant-output
budget, BF16 model weights and an FP32 actor LM head. The comparison run is
bounded to 20 rollouts, with learning rate 5e-6, 10 optimizer-update warmup steps,
evaluation every 5 rollouts and checkpointing every 10. At the default batch
sizes there are two optimizer updates per rollout. These defaults need a GPU
smoke test before a full run; local tests do not establish 128k memory fit.

Training reward grades tool execution and structured state. It does not grade
the closing answer, so grader success does not establish that every completion
claim is true. Failed grader executions are excluded from learning. Reference
call-length shaping defaults to zero; malformed-call feedback applies only to
the rejected call's tokens and leaves task rewards and critic targets separate.
API errors inside a parsed call remain ordinary tool observations, not outer
format errors. They require correct endpoint arguments and recovery, rather than
generic rewriting of JSON strings or encoded bodies by the parser.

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
bash scripts/sft/setup_swift.sh
bash scripts/sft/run_swift.sh
```
