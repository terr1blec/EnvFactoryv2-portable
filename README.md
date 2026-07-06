### Quick Start
```
# Clone the repository with submodules
git clone --recurse-submodules https://github.com/RolandXMR/ToolAgent.git
cd ToolAgent

# If already cloned without submodules
git submodule update --init --recursive

# After pulling updates with changed submodule references
git pull
git submodule sync --recursive
git submodule update --init --recursive

# Verify submodule status
git submodule status verl

# Set up environment
conda create -n toolagent python=3.12
conda activate toolagent
pip install -r requirements.txt
```

### VeRL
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