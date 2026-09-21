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

### Run one rollout

QueryGen code is organized by stage; see [the module guide](src/gen/query_gen/README.md).

Run a saved task using the same Reference, Witness, or Contrast execution used
by QueryGen. Indices are zero-based; `--task` selects an entry in `turn.tasks`.

```bash
python scripts/gen/run_rollout.py --checkpoint path/to/sample.json --mode witness
python scripts/gen/run_rollout.py --checkpoint path/to/sample.json --mode reference
python scripts/gen/run_rollout.py --checkpoint path/to/sample.json --mode contrast \
  --case-kind near_miss --instruction "Leave the requested update undone and report that accurately."
```

Use `--scenario`, `--turn`, and `--task` to select a task, `--model` to override
the solve-model alias, and `--max-steps` to override the interaction budget.
Reference uses saved construction guidance; Witness keeps its public input and
temperature 0; Contrast uses the supplied behavior instruction. The command
restores the selected turn's initial state, active tools, and preceding committed
assistant memory. It supports the current checkpoint format's committed turns.

Results default to `data_v5/rollouts/`; `--output result.json` selects the result
file, with execution logs under the sibling `logs/` directory. Each result contains
the source selection, initial state/history, and an `Attempt` with trajectory,
final state, termination reason, and tool-call statistics.

This command only executes: it does not run Replay/Judge, advance phases, or
export training data. `audited: false` marks this distinction. Exit 0 means an
assistant final reply was produced, not that the task passed. The normal pipeline
continues to apply its existing role-specific audits and qualification gates.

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
