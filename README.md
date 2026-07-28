## Installation

Setup has three parts: 1) [VeRL](https://github.com/RolandXMR/verl/tree/release/v0.7.1)
for RL training; 2) [MS-Swift](https://github.com/modelscope/ms-swift) for SFT training;
3) extra dependencies for environment and task generation. Set up only what you need.

### 1. Clone with submodules for VeRL

If you need to reproduce RL training, clone with the VeRL submodule included:
```
git clone --recurse-submodules https://github.com/RolandXMR/ToolAgent.git
cd ToolAgent
```
* Sync the submodule with `git submodule update --init --recursive`.

### 2. Environment Setup
#### ToolAgent Environment
```
conda create -n toolagent python=3.12
conda activate toolagent
pip install -r requirements.txt
```

#### VeRL Environment
We use [VeRL v0.7.1](https://github.com/RolandXMR/verl/tree/release/v0.7.1). The most convenient way to
install is from the [VeRL Docker image](https://verl.readthedocs.io/en/latest/start/install.html).
If Docker is not an option:
```
cd verl
bash scripts/install_vllm_sglang_mcore.sh
```

#### MS-Swift Environment
```
conda create -n swift python=3.12
conda activate swift
bash scripts/sft/setup_swift.sh
```
Keep the [MS-Swift](https://github.com/modelscope/ms-swift) environment separate from
VeRL as they do not tolerate.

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

## MS-SWIFT

```bash
conda activate swift
bash scripts/sft/run_swift.sh
```