# ToolAgent

ToolAgent builds stateful tool-use environments and generates long-horizon,
multi-turn training tasks with executable graders.

## Pipeline

1. **EnvGen** researches and implements tool environments.
2. **ScenGen** plans a coherent lifecycle across one or more environments.
3. **QueryGen** creates, solves, judges, and advances each lifecycle phase.
4. **GradeGen** produces executable grading functions from successful trials.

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

Run the complete long-horizon pipeline:

```bash
python scripts/gen/run_gen.py
```

Run individual generation stages:

```bash
python scripts/gen/run_envgen.py --num-envs 1 --concurrency 1
python scripts/gen/run_scengen.py
python scripts/gen/run_gradegen.py
```

`run_gradegen.py` is a checkpoint debugging utility; set its target constants
before running it.

For ecosystem maintenance, Plan, Seed, and the QueryGen handoff, see the
[ScenGen module guide](src/gen/scen_gen/README.md).

### Maintain ecosystems after generating environments

```bash
python scripts/gen/run_ecosystemgen.py
# Explicitly plan an unchanged queue, or one below the normal threshold:
python scripts/gen/run_ecosystemgen.py --flush
```

Maintenance checks registered environments for authoring compatibility, then matches
each environment against all eligible ecosystems in one model call. Every genuine fit
is added; membership in one ecosystem does not prevent membership in another. Matches
update descriptions without removing existing members or changing their responsibilities.
Environments with no usable membership persist in
`configs/ecosystem_pending.json`. After all new environments have been considered,
a queue of at least `ecosystem_pending_threshold` (default 8) is planned as one batch.
The agent may create several overlapping ecosystems and reuse existing supporting
environments. Planning favors a few concrete shared settings with several life/work
facets; membership does not imply direct API integration or shared operator access.
After new ecosystems are created, ALL available environments are considered for them,
including members already covered elsewhere. `checked_ecosystems` in the queue file
records completed environment/ecosystem decisions so repeated runs skip the same pairs;
the first run with an older queue file fills in missing cross-ecosystem memberships.
An unchanged, previously planned queue is not submitted for batch planning again
automatically. An interrupted run retains completed assignments and matching decisions.
Maintenance reports record each action's `ecosystems` list and `considered` candidates.
Run one maintenance process at a time; production batches retain their loaded ecosystem.

`max_ecosystem_envs` defaults to 16 and limits ecosystem membership independently of
`max_lifecycle_envs` (8), which limits a persona's actual phase plan. Neither setting
requires a minimum ecosystem size. The existing four-field ecosystem format is retained.
Full model logs, decisions, exclusions, and before/after registry snapshots are written
under `log_v5/EcosystemGen/`. Pending members are a reported outcome, not hidden failures;
excluded environments or API/validation failures cause a nonzero exit.

ScenGen now consumes maintained ecosystems and does not create one implicitly. Set
`ECOSYSTEM_NAME` to select an existing ecosystem; an unknown/unavailable name fails.
Without a name, selection prioritizes environments with fewer recorded scheduling
attempts. Each lifecycle receives a target environment that must occur in its first
phase. Attempts are recorded in ScenGen batch summaries before model work, including
failed attempts; this is scheduling fairness, not a claim of successful tool use.
Seed, environment implementations, and task acceptance criteria are unchanged.

The maintenance command uses the usual `deepseek` model alias. For the official API:

```bash
set -a
source .env
set +a
export DEEPSEEK_MODEL="${DEEPSEEK_V41_MODEL:?missing model}"
export DEEPSEEK_API_KEY="${DEEPSEEK_OFFICIAL_API_KEY:?missing official key}"
export DEEPSEEK_BASE_URL="${DEEPSEEK_OFFICIAL_BASE_URL:?missing official URL}"
python scripts/gen/run_ecosystemgen.py
```

Offline maintenance regression checks:

```bash
python -m unittest discover -s tests -p test_ecosystem_maintenance.py
```

### Replay one reference

QueryGen code is organized by stage; see [the module guide](src/gen/query_gen/README.md).

Replay a saved task's reference plan on its frozen opening state. `--scenario`,
`--turn`, and `--task` select zero-based entries; `--config` and
`--environment-config` override their saved defaults.

```bash
python scripts/gen/run_rollout.py --checkpoint path/to/sample.json
```

The command executes the saved declarative tool-call plan without advancing the
lifecycle. Contrast case construction and grader qualification belong to GradeGen.

Results default to `data_v5/rollouts/`; `--output result.json` selects the result
file, with execution logs under the sibling `logs/` directory. Each result contains
the source selection, initial state, and an `Attempt` with trajectory,
final state, termination reason, and tool-call statistics.

This command only executes: it does not run Replay/Judge, advance phases, or
export training data. `audited: false` marks this distinction. Exit 0 means an
assistant final reply was produced, not that the task passed. The normal pipeline
continues to apply its existing role-specific audits and qualification gates.

## Independent evaluation

Run independent solver attempts, judge their executed evidence, and aggregate planned-sample
success rates over the final exported RL JSONL dataset. See [EnvEval](Evalsystem/README.md)
for terminal input/trajectory visualization, offline replay, resumable runs, separate judging and server-side Qwen/SGLang configuration.

```bash
python -m Evalsystem --input data_v5/rl/your_latest_slime_rl.jsonl
# Existing local model service (QWEN_CHECKPOINT and QWEN_ENDPOINT must be set):
python -m Evalsystem --input data_v5/rl/your_latest_slime_rl.jsonl --backend sglang
```

An async pipeline can call the same runner after exporting RL data:

```python
from Evalsystem import evaluate
result = await evaluate(exported_rl_path, backend="api", samples=4)
# result contains run_dir, complete, per-judge reports, and comparison.
```

## Prepare Data

```bash
bash scripts/process_data.sh
```

## Train

RL training uses the `slime` submodule. SFT training uses MS-Swift. Review the
model, dataset, and cluster paths in each script before launching.

```bash
bash scripts/slime/run_grpo.sh
bash scripts/slime/run_ppo.sh
bash scripts/sft/setup_swift.sh
bash scripts/sft/run_swift.sh
```
