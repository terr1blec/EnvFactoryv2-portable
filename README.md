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
