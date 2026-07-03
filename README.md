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

### TODO
- [] The TestAgent and EvoluateAgent for both EnvGen and QueryGen only evaluate the lastest solution or environment.
- [] Update the QueryTurn logics for QueryGen. Save every evolving trajectories.