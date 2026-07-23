## Installation

### 1. Clone with submodules

Clone the repository together with the VeRL submodule:
```
git clone --recurse-submodules https://github.com/RolandXMR/ToolAgent.git
cd ToolAgent
```

If you already cloned without `--recurse-submodules`, initialize the submodule:
```
git submodule update --init --recursive
```

After pulling updates that change the submodule reference, sync and update it:
```
git pull
git submodule sync --recursive
git submodule update --init --recursive
```

Verify the submodule is checked out at the expected commit:
```
git submodule status verl
```

### 2. Environment

The most convenient way is to install [VeRL dependencies from Docker image](https://verl.readthedocs.io/en/latest/start/install.html) plus a few more dependencies from [requirements.txt](requirements.txt).

If you are unable to install from Docker, you may also install in a conda environment:

1. Create the conda environment
```
conda create -n toolagent python=3.12
conda activate toolagent
```

2. Install [VeRL v0.7.1](https://verl.readthedocs.io/en/latest/start/install.html)
```
cd verl
bash scripts/install_vllm_sglang_mcore.sh
```

3. Add extra dependencies
```
cd ..
pip install -r requirements.txt
```

## VeRL

We use [VeRL v0.7.1](https://github.com/RolandXMR/verl/tree/release/v0.7.1) for GRPO and PPO training and we keep our changes minimal as follow:
```
📁 verl/
├── 📁 experimental/
│   ├── 📁 agent_loop/
│   │   └── 📄 tool_agent_loop.py
└── 📁 utils/
    └── 📁 dataset/
        └── 📄 rl_dataset.py
```

## Agent-as-a-Judge data

Query generation supports two judge backends. The default `judge_backend="llm"`
keeps the original static JudgeAgent behavior. Set `judge_backend="agent"` to use
the tool-capable AgentJudgeTeacher as the canonical judge. With the default backend,
`run_agent_judge_teacher=True` runs the teacher in shadow mode without changing the
canonical labels.

SolveAgent uses `max_tool_rounds` as the limit on executed tool-call rounds. The
deprecated `max_solve_turns` setting remains a compatibility alias. If the final
allowed round still calls tools, QueryGen executes those calls and then runs one
extra no-tools finalization inference. Attempts persist `termination_reason` as
`assistant_final`, `max_tool_rounds`, or `error`.

AgentJudgeTeacher uses the same tool-round budget and receives its own no-tools
finalization inference before verdict validation. Successful retry traces are
preserved in `judge_all_*` with retry metadata, but are excluded from
`judge_verified_*`; legacy retry prompts are detected during export as well.

The default `judge_trajectory_mode="full"` gives AgentJudgeTeacher the complete
observable candidate trajectory, including tool calls, full tool responses, and
the final answer, while excluding actor `reasoning_content`. The judge prompt does
not include synthetic scenario, goals, reference answer, checklist, or state diff.
Use `judge_trajectory_mode="ajbench"` to reproduce the compact AJ-Bench DS-style
trajectory summary for ablations.

AgentJudgeTeacher trajectories are stored in each query sample, and EnvGen's
agent-as-judge verdicts are stored per environment under `envs/judges/`. Export
both as portable tool-use SFT JSONL with:

```bash
python -m src.data.process_judge_sft \
  --data-dir data/queries_v1 \
  --judges-dir envs/judges \
  --output-path data/sft/judge_sft.jsonl
```

`--data-dir` accepts one or more QueryGen sample directories. Each row contains
standard `messages` and `tools` fields plus a `meta_info` block whose `source`
is `"QueryGen"` or `"EnvGen"`.

## Structured Grade functions

GradeAgent generates an executable verifier with named `CONSTRAINTS`, named
equal-weight binary `SUBGOALS`, and `evaluate(trajectory, state)`. Each attempt
stores a diagnostic `grade_report` plus two separate aggregate signals:

- `grade_score`: the fraction of completed subgoals, or zero after a constraint
  violation, for RL reward;
- `grade_success`: whether every constraint and subgoal passed, for completion
  checks and verified-data filtering.

The data viewer exposes the generated verifier at task level and the complete
per-attempt Grade Report, including expected/actual evidence for failed checks.
