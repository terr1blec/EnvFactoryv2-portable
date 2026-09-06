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
